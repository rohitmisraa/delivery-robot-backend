/*
 * Camera board. Drops a frame on any failure. No queue.
 * config.h is generated. Do not edit it.
 */
#include <Arduino.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include "esp_camera.h"
#include "config.h"

#if USE_WSS
#include <WebSocketsClient.h>
WebSocketsClient deviceSocket;
#endif

static const int PIN_LED = 33;
static uint32_t seq = 0;
static int backoff_step = 0;
static uint32_t next_wifi_ms = 0;
static const uint32_t BACKOFF_MS[] = {1000, 2000, 4000, 8000};

static camera_config_t cameraConfig() {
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
  config.frame_size = FRAMESIZE_QVGA;
  config.jpeg_quality = 14;
  config.fb_count = 1;
  return config;
}

static void connectWifi() {
  if (WiFi.status() == WL_CONNECTED) {
    backoff_step = 0;
    return;
  }
  const uint32_t now = millis();
  if (now < next_wifi_ms) return;
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  next_wifi_ms = now + BACKOFF_MS[backoff_step];
  backoff_step = backoff_step < 3 ? backoff_step + 1 : 3;
}

static void noteServerTime(const String &header) {
  if (header.length()) {
    /* X-Server-Time teaches the camera the server clock. */
    Serial.printf("server_time_ms=%s cfg=%s\n", header.c_str(), CONFIG_HASH);
  }
}

static void postFrame(camera_fb_t *fb) {
  HTTPClient http;
  http.setReuse(true);
  const String url = String(SERVER_BASE) + "/frame?seq=" + String(seq) + "&capture_ms=" + String(millis());
  http.begin(url);
  http.addHeader("Content-Type", "image/jpeg");
  http.addHeader("Authorization", String("Bearer ") + DEVICE_TOKEN);
  http.addHeader("X-Proto-Version", "1");
  const int code = http.POST(fb->buf, fb->len);
  if (code > 0) noteServerTime(http.header("X-Server-Time"));
  http.end();
  digitalWrite(PIN_LED, code > 0 ? HIGH : LOW);
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_LED, OUTPUT);
  const camera_config_t config = cameraConfig();
  if (esp_camera_init(&config) != ESP_OK) {
    Serial.println("camera init failed");
  }
  WiFi.mode(WIFI_STA);
#if USE_WSS
  deviceSocket.begin(SERVER_BASE, 443, "/ws/device");
#endif
}

void loop() {
  connectWifi();
  if (WiFi.status() != WL_CONNECTED) {
    digitalWrite(PIN_LED, LOW);
    delay(50);
    return;
  }
  camera_fb_t *fb = esp_camera_fb_get();
  if (!fb) {
    delay(10);
    return;
  }
  seq++;
#if USE_WSS
  deviceSocket.loop();
  deviceSocket.sendBIN(fb->buf, fb->len);
#else
  postFrame(fb);
#endif
  esp_camera_fb_return(fb);
  delay(200);
}
