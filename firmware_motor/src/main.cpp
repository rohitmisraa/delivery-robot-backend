/*
 * Motor board (ESP32 Dev Module). Contract: docs/04_api_contract.md, docs/06_firmware_spec.md.
 *
 * The robot connects OUT to the server (LAN or VPS): every 100 ms it POSTs the ultrasonic
 * reading to SERVER_BASE/sensor and the reply carries the drive command. Nothing on the
 * server can reach into the robot's network, so this outbound loop is the only control path.
 *
 * Safety, checked every motor tick (50 Hz), in this order:
 *   1. armed == false (e-stop)                      -> stop
 *   2. Wi-Fi down > 1 s                             -> stop
 *   3. no command yet, or command older than ttl_ms -> stop   (age measured on the local clock
 *      from when the reply arrived, so server/robot clock skew can never keep motors running)
 *   4. ultrasonic fault                             -> stop
 *   5. obstacle <= STOP_CM                          -> forward blocked, pivots still allowed
 *   6. otherwise drive
 *
 * Also: OTA upload as "robot-main" (motors stop during an update) and a local
 * http://<ip>/status page for debugging on the LAN.
 *
 * Build: Arduino IDE / arduino-cli (board "ESP32 Dev Module", open firmware_motor.ino)
 *        or PlatformIO (platformio.ini). Works on arduino-esp32 core 2.x, 3.x and 4.x.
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

static const char *FW_VERSION = "motor-2.1";
static const char *OTA_HOSTNAME = "robot-main";

/* Pins: the robot as wired (ENB moved off GPIO12, a boot strapping pin). */
static const int PIN_ENA = 13;
static const int PIN_IN1 = 14;
static const int PIN_IN2 = 27;
static const int PIN_ENB = 25;
static const int PIN_IN3 = 33;
static const int PIN_IN4 = 32;
static const int PIN_TRIG = 5;
static const int PIN_ECHO = 18;  /* through a 1k/2k divider: ECHO is 5 V */
static const int PIN_LED = 2;

static const bool INVERT_LEFT = false;   /* flip if a side runs backward on "forward" */
static const bool INVERT_RIGHT = false;

static const uint32_t WIFI_STOP_MS = 1000;
static const uint32_t SENSOR_PERIOD_MS = 1000 / SENSOR_HZ;
static const uint32_t HTTP_TIMEOUT_MS = 1500;

/* ---------- shared state (guarded by mux) ---------- */
struct Command {
  float v = 0, e = 0, spin = 0;
  uint32_t ttl_ms = CMD_TTL_MS;
  uint32_t cmd_seq = 0;
  uint32_t received_ms = 0;  /* local millis() when the reply arrived */
  bool armed = true;
  bool valid = false;
  char mode[12] = "";
  char reason[24] = "";
};

static portMUX_TYPE mux = portMUX_INITIALIZER_UNLOCKED;
static Command command;
static float distance_cm = -1;
static char d_status[8] = "far";
static uint32_t ack_seq = 0;
static volatile bool ota_active = false;

/* link diagnostics (net task writes, others read) */
static volatile int last_http_code = 0;
static volatile uint32_t last_rtt_ms = 0;
static volatile uint32_t posts_ok = 0, posts_failed = 0;
static volatile uint32_t last_ok_ms = 0;
static char last_error[48] = "";
static char drive_state[24] = "stop";
static float out_left = 0, out_right = 0;

static WebServer localServer(80);

/* ---------- small helpers ---------- */
static float clampf(float value, float lo, float hi) {
  return value < lo ? lo : (value > hi ? hi : value);
}

/* Finds "key": in a flat JSON object and returns a pointer to its value, or nullptr. */
static const char *jsonValue(const char *json, const char *key) {
  char pattern[32];
  snprintf(pattern, sizeof(pattern), "\"%s\":", key);
  const char *at = strstr(json, pattern);
  if (!at) return nullptr;
  at += strlen(pattern);
  while (*at == ' ') at++;
  return at;
}

static float jsonFloat(const char *json, const char *key, float fallback) {
  const char *at = jsonValue(json, key);
  if (!at || strncmp(at, "null", 4) == 0) return fallback;
  return strtof(at, nullptr);
}

static bool jsonBool(const char *json, const char *key, bool fallback) {
  const char *at = jsonValue(json, key);
  if (!at) return fallback;
  if (strncmp(at, "true", 4) == 0) return true;
  if (strncmp(at, "false", 5) == 0) return false;
  return fallback;
}

static void jsonString(const char *json, const char *key, char *out, size_t size) {
  out[0] = 0;
  const char *at = jsonValue(json, key);
  if (!at || *at != '"') return;
  at++;
  size_t i = 0;
  while (*at && *at != '"' && i + 1 < size) out[i++] = *at++;
  out[i] = 0;
}

static void setError(const char *text) {
  portENTER_CRITICAL(&mux);
  strncpy(last_error, text, sizeof(last_error) - 1);
  last_error[sizeof(last_error) - 1] = 0;
  portEXIT_CRITICAL(&mux);
}

/* ---------- motors ---------- */
/* speed in m/s (-MAX_V..MAX_V) -> direction pins + PWM with a PWM_MIN floor so slow commands still move. */
static void driveSide(int en, int inA, int inB, float speed, float trim, bool invert) {
  if (invert) speed = -speed;
  if (fabsf(speed) < 1e-3f) {
    digitalWrite(inA, LOW);
    digitalWrite(inB, LOW);
    analogWrite(en, 0);
    return;
  }
  const float mag = clampf(fabsf(speed) / MAX_V, 0.0f, 1.0f);
  const int duty = (int)((PWM_MIN + (1.0f - PWM_MIN) * mag) * trim * 255.0f);
  digitalWrite(inA, speed > 0 ? HIGH : LOW);
  digitalWrite(inB, speed > 0 ? LOW : HIGH);
  analogWrite(en, constrain(duty, 0, 255));
}

static void drive(float left, float right) {
  out_left = left;
  out_right = right;
  driveSide(PIN_ENA, PIN_IN1, PIN_IN2, left, TRIM_L, INVERT_LEFT);
  driveSide(PIN_ENB, PIN_IN3, PIN_IN4, right, TRIM_R, INVERT_RIGHT);
}

static void stopMotors(const char *why) {
  drive(0, 0);
  strncpy(drive_state, why, sizeof(drive_state) - 1);
}

/* docs/11 D1: spin != 0 is a pivot (v ignored), positive spin is CCW (left wheel back). */
static void wheelSpeeds(float v, float e, float spin, float &left, float &right) {
  if (fabsf(spin) > 1e-4f) {
    const float half = WHEEL_BASE_M / 2.0f;
    left = -spin * half;   /* small wheel speeds still turn: driveSide() floors PWM at PWM_MIN */
    right = spin * half;
  } else {
    left = v * (1.0f + K_STEER * e);
    right = v * (1.0f - K_STEER * e);
  }
  left = clampf(left, -MAX_V, MAX_V);
  right = clampf(right, -MAX_V, MAX_V);
}

/* ---------- ultrasonic (own task: pulseIn blocks up to 30 ms) ---------- */
static float readEcho() {
  digitalWrite(PIN_TRIG, LOW);
  delayMicroseconds(2);
  digitalWrite(PIN_TRIG, HIGH);
  delayMicroseconds(10);
  digitalWrite(PIN_TRIG, LOW);
  const unsigned long echo = pulseIn(PIN_ECHO, HIGH, 30000);
  if (echo == 0) return -1;
  const float cm = echo * 0.0343f / 2.0f;
  return cm > MAX_RANGE_CM ? -1 : cm;
}

static void ultrasonicTask(void *) {
  uint32_t none_since = 0;
  for (;;) {
    float samples[3];
    int count = 0;
    for (int i = 0; i < 3; i++) {
      const float s = readEcho();
      if (s > 0) samples[count++] = s;
      vTaskDelay(pdMS_TO_TICKS(10));
    }
    const uint32_t now = millis();
    portENTER_CRITICAL(&mux);
    if (count == 0) {
      /* No echo = nothing in range ("far"). Only a long run of silence (20 x NONE_FAULT_MS) is a
       * "fault": in a real room the HC-SR04 often misses angled or soft surfaces for a few
       * hundred ms, and NONE_FAULT_MS alone would stop the robot constantly. */
      if (none_since == 0) none_since = now ? now : 1;
      distance_cm = -1;
      strcpy(d_status, (now - none_since) >= (uint32_t)NONE_FAULT_MS * 20 ? "fault" : "far");
    } else {
      for (int i = 0; i < count; i++)
        for (int j = i + 1; j < count; j++)
          if (samples[j] < samples[i]) { const float t = samples[i]; samples[i] = samples[j]; samples[j] = t; }
      distance_cm = samples[count / 2];
      strcpy(d_status, "ok");
      none_since = 0;
    }
    portEXIT_CRITICAL(&mux);
    vTaskDelay(pdMS_TO_TICKS(35));
  }
}

/* ---------- network task: POST /sensor, apply the command in the reply ---------- */
static bool isHttps() { return strncmp(NET_SERVER, "https://", 8) == 0; }

static void applyCommand(const char *body) {
  const char *data = strstr(body, "\"data\":");
  if (!data || !jsonBool(body, "ok", false)) return;
  Command next;
  next.v = jsonFloat(data, "v", 0);
  next.e = jsonFloat(data, "e", 0);
  next.spin = jsonFloat(data, "spin", 0);
  next.ttl_ms = (uint32_t)jsonFloat(data, "ttl_ms", CMD_TTL_MS);
  next.cmd_seq = (uint32_t)jsonFloat(data, "cmd_seq", 0);
  next.armed = jsonBool(data, "armed", false);
  jsonString(data, "mode", next.mode, sizeof(next.mode));
  jsonString(data, "reason", next.reason, sizeof(next.reason));
  next.received_ms = millis();
  next.valid = true;
  portENTER_CRITICAL(&mux);
  command = next;
  ack_seq = next.cmd_seq;
  portEXIT_CRITICAL(&mux);
}

static void syncClockOnce() {
  /* TLS certificate dates need a real clock. Non-fatal if NTP is slow. */
  static bool done = false;
  if (done) return;
  configTime(0, 0, "pool.ntp.org", "time.google.com");
  for (int i = 0; i < 50 && time(nullptr) < 1700000000; i++) vTaskDelay(pdMS_TO_TICKS(100));
  done = time(nullptr) >= 1700000000;
  if (!done) setError("ntp not synced yet");
}

static void netTask(void *) {
  WiFiClientSecure secureClient;
  WiFiClient plainClient;
  secureClient.setCACert(CA_ROOTS_PEM);
  secureClient.setTimeout(HTTP_TIMEOUT_MS / 1000 + 1);
  /* Default handshake timeout is 120 s: a server restart left the robot stuck that long. */
  secureClient.setHandshakeTimeout(5);
  HTTPClient http;
  http.setReuse(true);
  http.setTimeout(HTTP_TIMEOUT_MS);
  http.setConnectTimeout(3000);
  const String url = String(NET_SERVER) + "/sensor";
  uint32_t seq = 0;

  for (;;) {
    const uint32_t started = millis();
    if (WiFi.status() != WL_CONNECTED || ota_active) {
      vTaskDelay(pdMS_TO_TICKS(200));
      continue;
    }
    if (isHttps()) syncClockOnce();

    char payload[200];
    portENTER_CRITICAL(&mux);
    const float d = distance_cm;
    char status[8];
    strcpy(status, d_status);
    const uint32_t ack = ack_seq;
    portEXIT_CRITICAL(&mux);
    char dtext[16];
    if (d < 0) strcpy(dtext, "null"); else snprintf(dtext, sizeof(dtext), "%.1f", d);
    snprintf(payload, sizeof(payload),
             "{\"seq\":%lu,\"d\":%s,\"d_status\":\"%s\",\"ack_seq\":%lu,\"uptime_ms\":%lu,\"cfg\":\"%s\",\"fw\":\"%s\"}",
             (unsigned long)++seq, dtext, status, (unsigned long)ack, (unsigned long)millis(), CONFIG_HASH, FW_VERSION);

    bool begun = isHttps() ? http.begin(secureClient, url) : http.begin(plainClient, url);
    if (!begun) {
      setError("http.begin failed");
      posts_failed++;
      secureClient.stop();
      vTaskDelay(pdMS_TO_TICKS(500));
      continue;
    }
    http.addHeader("Content-Type", "application/json");
    http.addHeader("Authorization", String("Bearer ") + NET_TOKEN);
    http.addHeader("X-Proto-Version", "1");
    const uint32_t t0 = millis();
    const int code = http.POST((uint8_t *)payload, strlen(payload));
    last_rtt_ms = millis() - t0;
    last_http_code = code;
    if (code == 200) {
      const String body = http.getString();
      applyCommand(body.c_str());
      posts_ok++;
      last_ok_ms = millis();
      setError("");
    } else {
      posts_failed++;
      char text[48];
      if (code > 0) snprintf(text, sizeof(text), "server replied HTTP %d", code);
      else snprintf(text, sizeof(text), "%s", HTTPClient::errorToString(code).c_str());
      setError(text);
      http.end();  /* drop the connection; the next loop reconnects */
      secureClient.stop();
      plainClient.stop();
      vTaskDelay(pdMS_TO_TICKS(code == 401 || code == 403 ? 3000 : 300));
      continue;
    }
    http.end();  /* with setReuse(true) the TLS connection stays open */

    const uint32_t spent = millis() - started;
    if (spent < SENSOR_PERIOD_MS) vTaskDelay(pdMS_TO_TICKS(SENSOR_PERIOD_MS - spent));
  }
}

/* ---------- Wi-Fi (non-blocking, never stalls the motor loop) ---------- */
static uint32_t wifi_lost_since = 0;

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

/* ---------- safety + drive, every motor tick ---------- */
static void safetyAndDrive() {
  if (ota_active) { stopMotors("ota"); return; }
  Command local;
  char status[8];
  float distance;
  portENTER_CRITICAL(&mux);
  local = command;
  strcpy(status, d_status);
  distance = distance_cm;
  portEXIT_CRITICAL(&mux);

  if (local.valid && !local.armed) { stopMotors("estop"); return; }
  if (WiFi.status() != WL_CONNECTED) {
    if (wifi_lost_since == 0) wifi_lost_since = millis();
    if (millis() - wifi_lost_since > WIFI_STOP_MS) { stopMotors("wifi_lost"); return; }
  } else {
    wifi_lost_since = 0;
  }
  if (!local.valid) { stopMotors("no_command"); return; }
  if (millis() - local.received_ms > local.ttl_ms) { stopMotors("command_expired"); return; }
  if (strcmp(status, "fault") == 0) { stopMotors("sensor_fault"); return; }

  float v = local.v;
  const bool pivot = fabsf(local.spin) > 1e-4f;
  bool blocked = false;
  if (!pivot && v > 0 && strcmp(status, "ok") == 0 && distance >= 0 && distance <= STOP_CM) {
    v = 0;
    blocked = true;
  }
  float left = 0, right = 0;
  wheelSpeeds(v, local.e, local.spin, left, right);
  drive(left, right);
  strncpy(drive_state, blocked ? "obstacle_block" : (fabsf(left) + fabsf(right) > 0 ? "driving" : "idle"),
          sizeof(drive_state) - 1);
}

/* ---------- local debug page: http://<ip>/status ---------- */
static void handleStatus() {
  Command local;
  float d;
  char status[8], err[48];
  portENTER_CRITICAL(&mux);
  local = command;
  d = distance_cm;
  strcpy(status, d_status);
  strcpy(err, last_error);
  portEXIT_CRITICAL(&mux);
  char dtext[16];
  if (d < 0) strcpy(dtext, "null"); else snprintf(dtext, sizeof(dtext), "%.1f", d);
  const uint32_t age = local.valid ? millis() - local.received_ms : 0;
  char json[700];
  snprintf(json, sizeof(json),
           "{\"fw\":\"%s\",\"server\":\"%s\",\"distance_cm\":%s,\"d_status\":\"%s\","
           "\"drive\":\"%s\",\"left\":%.3f,\"right\":%.3f,"
           "\"cmd\":{\"v\":%.3f,\"e\":%.3f,\"spin\":%.3f,\"armed\":%s,\"mode\":\"%s\",\"reason\":\"%s\",\"seq\":%lu,\"age_ms\":%lu},"
           "\"link\":{\"connected\":%s,\"last_http\":%d,\"rtt_ms\":%lu,\"ok\":%lu,\"failed\":%lu,\"error\":\"%s\"},"
           "\"wifi_rssi\":%d,\"uptime_ms\":%lu,\"free_heap\":%u}",
           FW_VERSION, NET_SERVER, dtext, status, drive_state, out_left, out_right,
           local.v, local.e, local.spin, local.armed ? "true" : "false", local.mode, local.reason,
           (unsigned long)local.cmd_seq, (unsigned long)age,
           (last_ok_ms && millis() - last_ok_ms < 2000) ? "true" : "false", (int)last_http_code,
           (unsigned long)last_rtt_ms, (unsigned long)posts_ok, (unsigned long)posts_failed, err,
           WiFi.RSSI(), (unsigned long)millis(), (unsigned)ESP.getFreeHeap());
  localServer.sendHeader("Access-Control-Allow-Origin", "*");
  localServer.send(200, "application/json", json);
}

static void setupOta() {
  ArduinoOTA.setHostname(OTA_HOSTNAME);
  if (strlen(ROBOT_OTA_PASSWORD) > 0) ArduinoOTA.setPassword(ROBOT_OTA_PASSWORD);
  ArduinoOTA.onStart([]() { ota_active = true; stopMotors("ota"); });
  ArduinoOTA.onError([](ota_error_t) { ESP.restart(); });
  ArduinoOTA.begin();
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_IN1, OUTPUT);
  pinMode(PIN_IN2, OUTPUT);
  pinMode(PIN_IN3, OUTPUT);
  pinMode(PIN_IN4, OUTPUT);
  pinMode(PIN_ENA, OUTPUT);
  pinMode(PIN_ENB, OUTPUT);
  pinMode(PIN_TRIG, OUTPUT);
  pinMode(PIN_ECHO, INPUT);
  pinMode(PIN_LED, OUTPUT);
  digitalWrite(PIN_TRIG, LOW);
  stopMotors("boot");

  WiFi.mode(WIFI_STA);
  WiFi.setHostname(OTA_HOSTNAME);
  WiFi.setSleep(false);  /* low, steady latency for commands */
  WiFi.setAutoReconnect(false);
  WiFi.begin(NET_SSID, NET_PASS);
  Serial.printf("\n%s -> %s\n", FW_VERSION, NET_SERVER);

  setupOta();
  localServer.on("/status", handleStatus);
  localServer.begin();

  xTaskCreatePinnedToCore(ultrasonicTask, "ultra", 4096, nullptr, 2, nullptr, 1);
  xTaskCreatePinnedToCore(netTask, "net", 12288, nullptr, 1, nullptr, 0);
}

void loop() {
  static uint32_t next_tick = 0;
  static uint32_t next_log = 0;
  static bool printed_ip = false;
  maintainWifi();
  ArduinoOTA.handle();
  localServer.handleClient();

  if ((int32_t)(millis() - next_tick) >= 0) {
    next_tick = millis() + 1000 / MOTOR_HZ;
    safetyAndDrive();
  }

  const bool connected = WiFi.status() == WL_CONNECTED;
  if (connected && !printed_ip) {
    Serial.printf("WiFi OK, IP %s  (debug: http://%s/status)\n", WiFi.localIP().toString().c_str(),
                  WiFi.localIP().toString().c_str());
    printed_ip = true;
  }
  if (!connected) printed_ip = false;
  /* LED: solid = server link OK, slow blink = Wi-Fi only, off = no Wi-Fi */
  const bool link = last_ok_ms && millis() - last_ok_ms < 2000;
  digitalWrite(PIN_LED, link ? HIGH : (connected ? ((millis() / 500) % 2) : LOW));

  if ((int32_t)(millis() - next_log) >= 0) {
    next_log = millis() + 5000;
    Serial.printf("link=%s http=%d rtt=%lums d=%.1f drive=%s err=%s\n", link ? "up" : "down",
                  (int)last_http_code, (unsigned long)last_rtt_ms, distance_cm, drive_state, last_error);
  }
  delay(2);
}
