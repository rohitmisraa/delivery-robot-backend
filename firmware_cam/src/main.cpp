/*
 * Camera board (AI-Thinker ESP32-CAM). Contract: docs/04_api_contract.md, docs/06_firmware_spec.md.
 *
 * Captures QVGA JPEGs and POSTs them OUT to SERVER_BASE/frame?seq=N&capture_ms=M at about
 * 5 fps (HTTPS keep-alive to the VPS, or plain HTTP on the LAN). Nothing is stored: a frame
 * that fails to send is dropped, there is no queue. The dashboard gets video from the server.
 *
 * Also: OTA upload as "robot-cam", a local http://<ip>/health page (camera state, last reset
 * reason, link stats) and http://<ip>/capture.jpg for a quick look on the LAN. The board
 * stays on Wi-Fi even if the camera fails, and keeps retrying the camera every 5 s.
 *
 * Build: Arduino IDE / arduino-cli (board "AI Thinker ESP32-CAM", Partition Scheme
 *        "Minimal SPIFFS (1.9MB APP with OTA)", open firmware_cam.ino) or PlatformIO.
 * Settings: config.h is generated (tools/gen_config.py). Wi-Fi, server and device token go in
 *           secrets.h (gitignored, copy secrets.example.h).
 */
#include <Arduino.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <WebServer.h>
#include <ArduinoOTA.h>
#include <time.h>
#include "esp_camera.h"
#include "../config.h"
#if __has_include("../secrets.h")
#include "../secrets.h"
#endif
#include "ca_roots.h"

#ifdef ROBOT_WIFI_SSID
#define NET_SSID ROBOT_WIFI_SSID
#define NET_PASS ROBOT_WIFI_PASSWORD
#else
#define NET_SSID WIFI_SSID
#define NET_PASS WIFI_PASSWORD
#endif
#ifdef ROBOT_SERVER_BASE
#define NET_SERVER ROBOT_SERVER_BASE
#else
#define NET_SERVER SERVER_BASE
#endif
#ifdef ROBOT_DEVICE_TOKEN
#define NET_TOKEN ROBOT_DEVICE_TOKEN
#else
#define NET_TOKEN DEVICE_TOKEN
#endif
#ifndef ROBOT_OTA_PASSWORD
#define ROBOT_OTA_PASSWORD ""
#endif

static const char *FW_VERSION = "cam-2.3";
static const char *OTA_HOSTNAME = "robot-cam";
static const int PIN_LED = 33;            /* small red LED on the back, LOW = on */
static const uint32_t FRAME_PERIOD_MS = 110;  /* per sender; server allows 10 frames/s */
static const int SENDERS = 1;  /* 2 hides the VPS round trip, but a 2nd TLS session does not fit in the
                                  ESP32-CAM internal heap (handshakes fail), so keep 1 over HTTPS */
static const uint32_t CAMERA_RETRY_MS = 5000;
static const uint32_t HTTP_TIMEOUT_MS = 2000;

static bool camera_ok = false;
static esp_err_t camera_err = ESP_OK;
static uint32_t last_camera_try = 0;
static volatile bool ota_active = false;

static portMUX_TYPE mux = portMUX_INITIALIZER_UNLOCKED;
static uint32_t seq = 0;
static volatile uint32_t frames_ok = 0, frames_failed = 0, capture_failed = 0;
static volatile int last_http_code = 0;
static volatile uint32_t last_rtt_ms = 0, last_ok_ms = 0, last_frame_bytes = 0;
static char last_error[48] = "";

static void setError(const char *text) {
  portENTER_CRITICAL(&mux);
  strncpy(last_error, text, sizeof(last_error) - 1);
  last_error[sizeof(last_error) - 1] = 0;
  portEXIT_CRITICAL(&mux);
}

static WebServer localServer(80);

static bool isHttps() { return strncmp(NET_SERVER, "https://", 8) == 0; }

static const char *resetReasonText() {
  switch (esp_reset_reason()) {
    case ESP_RST_POWERON: return "power_on";
    case ESP_RST_BROWNOUT: return "brownout (power supply too weak)";
    case ESP_RST_SW: return "software_restart";
    case ESP_RST_PANIC: return "crash";
    case ESP_RST_INT_WDT:
    case ESP_RST_TASK_WDT:
    case ESP_RST_WDT: return "watchdog";
    case ESP_RST_EXT: return "reset_pin";
    default: return "other";
  }
}

static bool initCamera() {
  camera_config_t config = {};
  config.ledc_channel = LEDC_CHANNEL_0;
  config.ledc_timer = LEDC_TIMER_0;
  config.pin_d0 = 5;
  config.pin_d1 = 18;
  config.pin_d2 = 19;
  config.pin_d3 = 21;
  config.pin_d4 = 36;
  config.pin_d5 = 39;
  config.pin_d6 = 34;
  config.pin_d7 = 35;
  config.pin_xclk = 0;
  config.pin_pclk = 22;
  config.pin_vsync = 25;
  config.pin_href = 23;
  config.pin_sccb_sda = 26;
  config.pin_sccb_scl = 27;
  config.pin_pwdn = 32;
  config.pin_reset = -1;
  config.xclk_freq_hz = 20000000;
  config.pixel_format = PIXFORMAT_JPEG;
  config.frame_size = FRAMESIZE_QVGA;  /* 320x240: what the vision pipeline expects */
  config.jpeg_quality = 16;  /* smaller frames upload faster; still clear at QVGA */
  if (psramFound()) {
    config.fb_count = 3;
    config.fb_location = CAMERA_FB_IN_PSRAM;
    config.grab_mode = CAMERA_GRAB_LATEST;  /* always the newest frame, low lag */
  } else {
    config.fb_count = 1;
    config.fb_location = CAMERA_FB_IN_DRAM;
    config.grab_mode = CAMERA_GRAB_WHEN_EMPTY;
  }
  camera_err = esp_camera_init(&config);
  if (camera_err != ESP_OK) {
    Serial.printf("camera init failed 0x%x (ribbon cable / power). Retrying.\n", camera_err);
    esp_camera_deinit();
    return false;
  }
  Serial.println("camera OK");
  return true;
}

static void syncClockOnce() {
  static bool done = false;
  if (done) return;
  configTime(0, 0, "pool.ntp.org", "time.google.com");
  for (int i = 0; i < 50 && time(nullptr) < 1700000000; i++) delay(100);
  done = time(nullptr) >= 1700000000;
}

/* One sender = one keep-alive connection. SENDERS of them run in parallel so a new frame
 * leaves while the previous upload is still waiting for the server's reply. */
static void senderTask(void *arg) {
  const int id = (int)(intptr_t)arg;
  WiFiClientSecure secureClient;
  WiFiClient plainClient;
  secureClient.setCACert(CA_ROOTS_PEM);
  secureClient.setTimeout(HTTP_TIMEOUT_MS / 1000 + 1);
  /* Default handshake timeout is 120 s: a server restart left the robot stuck that long. */
  secureClient.setHandshakeTimeout(5);
  HTTPClient http;
  http.setReuse(true);
  http.setTimeout(HTTP_TIMEOUT_MS);
  http.setConnectTimeout(4000);
  vTaskDelay(pdMS_TO_TICKS(id * FRAME_PERIOD_MS / 2));  /* stagger the senders */

  for (;;) {
    const uint32_t started = millis();
    if (ota_active || !camera_ok || WiFi.status() != WL_CONNECTED) {
      vTaskDelay(pdMS_TO_TICKS(200));
      continue;
    }
    if (isHttps()) syncClockOnce();
    camera_fb_t *fb = esp_camera_fb_get();
    if (!fb) {
      capture_failed++;
      vTaskDelay(pdMS_TO_TICKS(50));
      continue;
    }
    portENTER_CRITICAL(&mux);
    const uint32_t my_seq = ++seq;
    portEXIT_CRITICAL(&mux);
    const String url = String(NET_SERVER) + "/frame?seq=" + String(my_seq) + "&capture_ms=" + String(millis());
    const bool begun = isHttps() ? http.begin(secureClient, url) : http.begin(plainClient, url);
    int code = -1;
    if (begun) {
      http.addHeader("Content-Type", "image/jpeg");
      http.addHeader("Authorization", String("Bearer ") + NET_TOKEN);
      http.addHeader("X-Proto-Version", "1");
      const uint32_t t0 = millis();
      code = http.POST(fb->buf, fb->len);
      last_rtt_ms = millis() - t0;
      last_frame_bytes = fb->len;
    }
    esp_camera_fb_return(fb);  /* nothing is kept: a failed frame is simply dropped */
    last_http_code = code;
    if (code == 204 || code == 200) {
      frames_ok++;
      last_ok_ms = millis();
      setError("");
      http.end();  /* keep-alive: the connection stays open for the next frame */
    } else {
      frames_failed++;
      char text[48];
      if (!begun) snprintf(text, sizeof(text), "http.begin failed");
      else if (code > 0) snprintf(text, sizeof(text), "server replied HTTP %d", code);
      else snprintf(text, sizeof(text), "%s", HTTPClient::errorToString(code).c_str());
      setError(text);
      http.end();
      secureClient.stop();
      plainClient.stop();
      vTaskDelay(pdMS_TO_TICKS(code == 401 || code == 403 ? 3000 : 300));
      continue;
    }
    const uint32_t spent = millis() - started;
    if (spent < FRAME_PERIOD_MS) vTaskDelay(pdMS_TO_TICKS(FRAME_PERIOD_MS - spent));
  }
}

static void handleHealth() {
  char err[48];
  portENTER_CRITICAL(&mux);
  strcpy(err, last_error);
  portEXIT_CRITICAL(&mux);
  char json[640];
  snprintf(json, sizeof(json),
           "{\"fw\":\"%s\",\"cfg\":\"%s\",\"server\":\"%s\",\"camera_ok\":%s,\"camera_error\":\"0x%x\",\"last_reset\":\"%s\","
           "\"link\":{\"connected\":%s,\"last_http\":%d,\"rtt_ms\":%lu,\"frames_ok\":%lu,\"frames_failed\":%lu,"
           "\"capture_failed\":%lu,\"frame_bytes\":%lu,\"error\":\"%s\"},"
           "\"wifi_rssi\":%d,\"uptime_ms\":%lu,\"psram\":%s,\"free_heap\":%u}",
           FW_VERSION, CONFIG_HASH, NET_SERVER, camera_ok ? "true" : "false", (unsigned)camera_err, resetReasonText(),
           (last_ok_ms && millis() - last_ok_ms < 3000) ? "true" : "false", (int)last_http_code,
           (unsigned long)last_rtt_ms, (unsigned long)frames_ok, (unsigned long)frames_failed,
           (unsigned long)capture_failed, (unsigned long)last_frame_bytes, err, WiFi.RSSI(),
           (unsigned long)millis(), psramFound() ? "true" : "false", (unsigned)ESP.getFreeHeap());
  localServer.sendHeader("Access-Control-Allow-Origin", "*");
  localServer.send(200, "application/json", json);
}

static void handleCapture() {
  camera_fb_t *fb = camera_ok ? esp_camera_fb_get() : nullptr;
  if (!fb) {
    localServer.send(503, "text/plain", "camera not working - see /health");
    return;
  }
  localServer.sendHeader("Cache-Control", "no-store");
  localServer.send_P(200, "image/jpeg", (const char *)fb->buf, fb->len);
  esp_camera_fb_return(fb);
}

static void maintainWifi() {
  static uint32_t next_try = 0;
  static uint8_t backoff = 0;
  static const uint32_t BACKOFF_MS[] = {1000, 2000, 4000, 8000};
  if (WiFi.status() == WL_CONNECTED) {
    backoff = 0;
    return;
  }
  const uint32_t now = millis();
  if ((int32_t)(now - next_try) < 0) return;
  WiFi.disconnect(false);
  WiFi.begin(NET_SSID, NET_PASS);
  next_try = now + BACKOFF_MS[backoff];
  if (backoff < 3) backoff++;
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_LED, OUTPUT);
  digitalWrite(PIN_LED, HIGH);
  Serial.printf("\n%s -> %s  last reset: %s\n", FW_VERSION, NET_SERVER, resetReasonText());

  camera_ok = initCamera();
  last_camera_try = millis();

  WiFi.mode(WIFI_STA);
  WiFi.setHostname(OTA_HOSTNAME);
  WiFi.setSleep(false);
  WiFi.setAutoReconnect(false);
  WiFi.begin(NET_SSID, NET_PASS);

  ArduinoOTA.setHostname(OTA_HOSTNAME);
  if (strlen(ROBOT_OTA_PASSWORD) > 0) ArduinoOTA.setPassword(ROBOT_OTA_PASSWORD);
  ArduinoOTA.onStart([]() { ota_active = true; });
  ArduinoOTA.onError([](ota_error_t) { ESP.restart(); });
  ArduinoOTA.begin();

  localServer.on("/health", handleHealth);
  localServer.on("/capture.jpg", handleCapture);
  localServer.begin();

  for (int i = 0; i < SENDERS; i++) {
    xTaskCreatePinnedToCore(senderTask, i ? "send1" : "send0", 10240, (void *)(intptr_t)i, 1, nullptr, i % 2);
  }
}

void loop() {
  static uint32_t next_log = 0;
  static bool printed_ip = false;
  maintainWifi();
  ArduinoOTA.handle();
  localServer.handleClient();
  if (ota_active) return;

  if (!camera_ok && millis() - last_camera_try >= CAMERA_RETRY_MS) {
    last_camera_try = millis();
    camera_ok = initCamera();
  }

  const bool connected = WiFi.status() == WL_CONNECTED;
  if (connected && !printed_ip) {
    Serial.printf("WiFi OK, IP %s  (debug: http://%s/health)\n", WiFi.localIP().toString().c_str(),
                  WiFi.localIP().toString().c_str());
    printed_ip = true;
  }
  if (!connected) printed_ip = false;

  const bool link = last_ok_ms && millis() - last_ok_ms < 3000;
  digitalWrite(PIN_LED, link ? LOW : HIGH);
  if ((int32_t)(millis() - next_log) >= 0) {
    next_log = millis() + 5000;
    Serial.printf("camera=%s link=%s http=%d rtt=%lums sent=%lu failed=%lu err=%s\n", camera_ok ? "ok" : "FAIL",
                  link ? "up" : "down", (int)last_http_code, (unsigned long)last_rtt_ms, (unsigned long)frames_ok,
                  (unsigned long)frames_failed, last_error);
  }
  delay(5);
}
