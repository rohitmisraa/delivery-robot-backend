/*
 * Motor board. Contract: docs/06_firmware_spec.md and server/core/firmware_model.py.
 * Pins match the existing ESP32 Dev Module wiring.
 * config.h is generated. Do not edit it.
 */
#include <Arduino.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <esp_task_wdt.h>
#include "config.h"

#if USE_WSS
#include <WebSocketsClient.h>
WebSocketsClient deviceSocket;
#endif

static const int PIN_ENA = 25;
static const int PIN_IN1 = 26;
static const int PIN_IN2 = 27;
static const int PIN_ENB = 14;
static const int PIN_IN3 = 32;
static const int PIN_IN4 = 33;
static const int PIN_TRIG = 18;
static const int PIN_ECHO = 34;
static const int PIN_LED = 2;

static const uint32_t BACKOFF_MS[] = {1000, 2000, 4000, 8000};

struct Command {
  float v = 0;
  float e = 0;
  float spin = 0;
  int ttl_ms = CMD_TTL_MS;
  uint32_t issued_ms = 0;
  uint32_t server_time_ms = 0;
  uint32_t cmd_seq = 0;
  bool armed = true;
  bool valid = false;
};

static portMUX_TYPE mux = portMUX_INITIALIZER_UNLOCKED;
static Command command;
static float distance_cm = -1;
static char d_status[8] = "far";
static uint32_t none_since = 0;
static bool echo_seen = false;
static uint32_t ack_seq = 0;
static float offset_ms = 0;
static uint32_t wifi_lost_since = 0;
static bool wifi_ok = false;
static uint32_t sensor_seq = 0;
static int backoff_step = 0;
static uint32_t next_wifi_ms = 0;

static float clampf(float value, float lo, float hi) {
  if (value < lo) return lo;
  if (value > hi) return hi;
  return value;
}

/* spin != 0 is a pivot and v is ignored. Positive spin is CCW. */
static void wheelSpeeds(float v, float e, float spin, float &left, float &right) {
  if (fabsf(spin) > 1e-4f) {
    const float half = WHEEL_BASE_M / 2.0f;
    left = -spin * half;
    right = spin * half;
  } else {
    left = v * (1.0f + K_STEER * e);
    right = v * (1.0f - K_STEER * e);
  }
  left = clampf(left, -MAX_V, MAX_V);
  right = clampf(right, -MAX_V, MAX_V);
}

static void drive(float left, float right) {
  auto side = [](int inA, int inB, int ena, int channel, float speed, float trim) {
    const float mag = fabsf(speed) / MAX_V;
    const int duty = speed == 0 ? 0 : (int)((PWM_MIN + (1.0f - PWM_MIN) * mag) * trim * 255.0f);
    digitalWrite(inA, speed >= 0 ? HIGH : LOW);
    digitalWrite(inB, speed >= 0 ? LOW : HIGH);
    ledcWrite(channel, constrain(duty, 0, 255));
  };
  side(PIN_IN1, PIN_IN2, PIN_ENA, 0, left, TRIM_L);
  side(PIN_IN3, PIN_IN4, PIN_ENB, 1, right, TRIM_R);
}

static void stopMotors() { drive(0, 0); }

static float readEcho() {
  digitalWrite(PIN_TRIG, LOW);
  delayMicroseconds(2);
  digitalWrite(PIN_TRIG, HIGH);
  delayMicroseconds(10);
  digitalWrite(PIN_TRIG, LOW);
  const unsigned long echo = pulseIn(PIN_ECHO, HIGH, 30000);
  if (echo == 0) return -1;
  return echo * 0.0343f / 2.0f;
}

static void ultrasonicTask(void *) {
  for (;;) {
    float samples[3];
    int count = 0;
    for (int i = 0; i < 3; i++) {
      const float sample = readEcho();
      if (sample > 0) samples[count++] = sample;
      vTaskDelay(pdMS_TO_TICKS(8));
    }
    portENTER_CRITICAL(&mux);
    const uint32_t now = millis();
    if (count == 0) {
      if (!echo_seen) {
        none_since = now;
        echo_seen = true;
      }
      distance_cm = -1;
      strncpy(d_status, (now - none_since) >= NONE_FAULT_MS ? "fault" : "far", sizeof(d_status));
    } else {
      for (int i = 0; i < count; i++) {
        for (int j = i + 1; j < count; j++) {
          if (samples[j] < samples[i]) {
            const float swap = samples[i];
            samples[i] = samples[j];
            samples[j] = swap;
          }
        }
      }
      distance_cm = samples[count / 2];
      strncpy(d_status, "ok", sizeof(d_status));
      echo_seen = false;
    }
    portEXIT_CRITICAL(&mux);
    vTaskDelay(pdMS_TO_TICKS(50));
  }
}

static void noteServerTime(uint32_t server_time_ms) {
  const float sample = (float)server_time_ms - (float)millis();
  offset_ms = 0.9f * offset_ms + 0.1f * sample;
}

static void applyJson(JsonObject data) {
  Command next;
  next.v = data["v"] | 0.0f;
  next.e = data["e"] | 0.0f;
  next.spin = data["spin"] | 0.0f;
  next.ttl_ms = data["ttl_ms"] | CMD_TTL_MS;
  next.issued_ms = data["issued_ms"] | 0;
  next.server_time_ms = data["server_time_ms"] | 0;
  next.cmd_seq = data["cmd_seq"] | 0;
  next.armed = data["armed"] | true;
  next.valid = true;
  if (next.server_time_ms) noteServerTime(next.server_time_ms);
  portENTER_CRITICAL(&mux);
  command = next;
  ack_seq = next.cmd_seq;
  portEXIT_CRITICAL(&mux);
}

static void postSensor() {
  if (WiFi.status() != WL_CONNECTED) return;
  HTTPClient http;
  http.setReuse(true);
  http.begin(String(SERVER_BASE) + "/sensor");
  http.addHeader("Content-Type", "application/json");
  http.addHeader("Authorization", String("Bearer ") + DEVICE_TOKEN);
  http.addHeader("X-Proto-Version", "1");
  JsonDocument body;
  portENTER_CRITICAL(&mux);
  body["seq"] = ++sensor_seq;
  body["d"] = distance_cm < 0 ? nullptr : distance_cm;
  body["d_status"] = d_status;
  body["ack_seq"] = ack_seq;
  portEXIT_CRITICAL(&mux);
  body["uptime_ms"] = millis();
  body["cfg"] = CONFIG_HASH;
  body["fw"] = "motor-1";
  String payload;
  serializeJson(body, payload);
  const int code = http.POST(payload);
  if (code == 200) {
    JsonDocument doc;
    if (deserializeJson(doc, http.getString()) == DeserializationError::Ok && doc["ok"] == true) {
      applyJson(doc["data"].as<JsonObject>());
    }
    backoff_step = 0;
  }
  http.end();
}

#if USE_WSS
static void onSocket(WStype_t type, uint8_t *payload, size_t length) {
  if (type != WStype_TEXT) return;
  JsonDocument doc;
  if (deserializeJson(doc, payload, length) != DeserializationError::Ok) return;
  if (doc["ok"] == true) applyJson(doc["data"].as<JsonObject>());
}
#endif

static void connectWifi() {
  if (WiFi.status() == WL_CONNECTED) {
    wifi_ok = true;
    backoff_step = 0;
    return;
  }
  const uint32_t now = millis();
  if (now < next_wifi_ms) return;
  WiFi.disconnect(false);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  next_wifi_ms = now + BACKOFF_MS[backoff_step];
  backoff_step = backoff_step < 3 ? backoff_step + 1 : 3;
  wifi_ok = false;
}

static void netTask(void *) {
#if USE_WSS
  deviceSocket.begin(SERVER_BASE, 443, "/ws/device");
  deviceSocket.onEvent(onSocket);
#endif
  for (;;) {
    connectWifi();
#if USE_WSS
    deviceSocket.loop();
    if (WiFi.status() == WL_CONNECTED && deviceSocket.isConnected()) {
      JsonDocument body;
      portENTER_CRITICAL(&mux);
      body["seq"] = ++sensor_seq;
      body["d_status"] = d_status;
      body["ack_seq"] = ack_seq;
      if (distance_cm >= 0) body["d"] = distance_cm;
      portEXIT_CRITICAL(&mux);
      body["cfg"] = CONFIG_HASH;
      String payload;
      serializeJson(body, payload);
      deviceSocket.sendTXT(payload);
    }
#else
    postSensor();
#endif
    vTaskDelay(pdMS_TO_TICKS(100));
  }
}

/* Highest priority, every motor tick. Same order as FirmwareModel.outputs. */
static void safetyAndDrive() {
  Command local;
  char status[8];
  float distance;
  bool link;
  portENTER_CRITICAL(&mux);
  local = command;
  strncpy(status, d_status, sizeof(status));
  distance = distance_cm;
  link = wifi_ok && WiFi.status() == WL_CONNECTED;
  portEXIT_CRITICAL(&mux);

  if (!local.armed) {
    stopMotors();
    return;
  }
  if (!link) {
    if (wifi_lost_since == 0) wifi_lost_since = millis();
    if (millis() - wifi_lost_since > 1000) {
      stopMotors();
      return;
    }
  } else {
    wifi_lost_since = 0;
  }
  if (!local.valid) {
    stopMotors();
    return;
  }
  const float corrected = (float)millis() + offset_ms;
  if (corrected - (float)local.issued_ms >= (float)local.ttl_ms) {
    stopMotors();
    return;
  }
  if (strcmp(status, "fault") == 0) {
    stopMotors();
    return;
  }
  float v = local.v;
  if (strcmp(status, "ok") == 0 && distance >= 0 && distance <= STOP_CM && fabsf(local.spin) < 1e-4f && v > 0) {
    v = 0;
  }
  float left = 0;
  float right = 0;
  wheelSpeeds(v, local.e, local.spin, left, right);
  drive(left, right);
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_IN1, OUTPUT);
  pinMode(PIN_IN2, OUTPUT);
  pinMode(PIN_IN3, OUTPUT);
  pinMode(PIN_IN4, OUTPUT);
  pinMode(PIN_TRIG, OUTPUT);
  pinMode(PIN_ECHO, INPUT);
  pinMode(PIN_LED, OUTPUT);
  ledcSetup(0, 5000, 8);
  ledcSetup(1, 5000, 8);
  ledcAttachPin(PIN_ENA, 0);
  ledcAttachPin(PIN_ENB, 1);
  stopMotors();
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(false);
  esp_task_wdt_init(2, true);
  esp_task_wdt_add(NULL);
  xTaskCreatePinnedToCore(ultrasonicTask, "ultra", 4096, nullptr, 2, nullptr, 1);
  xTaskCreatePinnedToCore(netTask, "net", 8192, nullptr, 1, nullptr, 0);
}

void loop() {
  esp_task_wdt_reset();
  safetyAndDrive();
  digitalWrite(PIN_LED, wifi_ok ? HIGH : LOW);
  /* Wheels-up: type c in serial to print the duty at the current PWM_MIN. */
  if (Serial.available() && Serial.read() == 'c') {
    Serial.printf("PWM_MIN=%0.2f TRIM_L=%0.2f TRIM_R=%0.2f\n", PWM_MIN, TRIM_L, TRIM_R);
  }
  delay(1000 / MOTOR_HZ);
}
