// SmartOffice room 2 (office) – ESP32-S3 -> ThingsBoard (MQTT)
// Works in Wokwi (paste as sketch.ino) and PlatformIO (src/main.cpp).
// Wokwi libraries.txt:  DHT sensor library / PubSubClient / ArduinoJson
//
// Wiring (matches the Wokwi diagram):
//   DHT22 SDA -> GPIO4   LDR module AO -> GPIO1
//   Yellow LED (room light) -> GPIO6   Blue LED (fan/AC) -> GPIO7
#include <Arduino.h>
#include <WiFi.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <DHT.h>

#if __has_include("secrets.h")
#include "secrets.h"
#else
// Wokwi defaults. Create an "office-01" device on ThingsBoard and paste its token.
#define WIFI_SSID     "Wokwi-GUEST"
#define WIFI_PASSWORD ""
#define MQTT_HOST     "thingsboard.cloud"  // later: your VPS address
#define MQTT_PORT     1883
#define TB_TOKEN      "YOUR_OFFICE_DEVICE_TOKEN"
#endif

#define PIN_DHT       4
#define PIN_LDR       1
#define PIN_LED_LIGHT 6
#define PIN_LED_FAN   7

#define LDR_INVERT        0     // set 1 if the module reads HIGH when dark
#define LIGHT_DARK_PCT    30    // light below this % => lamp ON (auto mode)
#define TEMP_FAN_ON       28.0  // fan ON above (deg C)
#define TEMP_FAN_OFF      27.0  // fan OFF below (hysteresis)
#define SAMPLE_MS         2000  // DHT22 needs >= 2 s
#define PUBLISH_MS        30000  // sparse to stay within the free-plan data limit

#define TOPIC_TELEMETRY "v1/devices/me/telemetry"
#define TOPIC_RPC_REQ   "v1/devices/me/rpc/request/+"
#define TOPIC_RPC_RESP  "v1/devices/me/rpc/response/"

DHT dht(PIN_DHT, DHT22);
WiFiClient espClient;
PubSubClient client(espClient);

bool autoMode = true;
bool lightOn = false;
bool fanOn = false;
float temperature = NAN, humidity = NAN;
int lightPct = 0;
unsigned long lastSample = 0, lastPublish = 0, lastMqttRetry = 0;
bool dirty = true;  // publish immediately on state change

void applyOutputs() {
  digitalWrite(PIN_LED_LIGHT, lightOn);
  digitalWrite(PIN_LED_FAN, fanOn);
}

void publishTelemetry() {
  if (!client.connected()) return;
  JsonDocument d;
  if (!isnan(temperature)) d["temperature"] = temperature;
  if (!isnan(humidity)) d["humidity"] = humidity;
  d["light"] = lightPct;
  d["lightOn"] = lightOn;
  d["fanOn"] = fanOn;
  d["mode"] = autoMode ? "auto" : "manual";
  char buf[256];
  serializeJson(d, buf);
  client.publish(TOPIC_TELEMETRY, buf);
  lastPublish = millis();
  dirty = false;
}

// RPC from ThingsBoard: {"method":"setLight"|"setFan"|"setMode","params":true|false|"auto"|"manual"}
void onMessage(char* topic, byte* payload, unsigned int len) {
  JsonDocument doc;
  if (deserializeJson(doc, payload, len)) return;
  String method = doc["method"] | "";

  if (method == "setMode") {
    autoMode = String((const char*)(doc["params"] | "auto")) == "auto";
  } else if (method == "setLight") {
    autoMode = false;
    lightOn = doc["params"] | false;
  } else if (method == "setFan") {
    autoMode = false;
    fanOn = doc["params"] | false;
  }
  applyOutputs();
  dirty = true;

  // Reply so the dashboard widget gets an answer
  String reqId = String(topic).substring(String(topic).lastIndexOf('/') + 1);
  client.publish((String(TOPIC_RPC_RESP) + reqId).c_str(), "{\"ok\":true}");
}

void connectMqtt() {
  if (client.connected() || millis() - lastMqttRetry < 5000) return;
  lastMqttRetry = millis();
  if (client.connect("smartoffice-room2", TB_TOKEN, nullptr)) {
    client.subscribe(TOPIC_RPC_REQ);
    dirty = true;
  }
}

void sample() {
  float t = dht.readTemperature();
  float h = dht.readHumidity();
  if (!isnan(t)) temperature = t;
  if (!isnan(h)) humidity = h;

  int raw = analogRead(PIN_LDR);  // 0..4095
  lightPct = map(raw, 0, 4095, 0, 100);
  if (LDR_INVERT) lightPct = 100 - lightPct;

  if (autoMode) {
    bool newLight = lightPct < LIGHT_DARK_PCT;
    bool newFan = fanOn;
    if (!isnan(temperature)) {
      if (temperature > TEMP_FAN_ON) newFan = true;
      else if (temperature < TEMP_FAN_OFF) newFan = false;
    }
    if (newLight != lightOn || newFan != fanOn) dirty = true;
    lightOn = newLight;
    fanOn = newFan;
    applyOutputs();
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_LED_LIGHT, OUTPUT);
  pinMode(PIN_LED_FAN, OUTPUT);
  pinMode(PIN_LDR, INPUT);
  dht.begin();

  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  while (WiFi.status() != WL_CONNECTED) delay(300);
  Serial.println("WiFi connected");

  client.setServer(MQTT_HOST, MQTT_PORT);
  client.setCallback(onMessage);
  sample();
}

void loop() {
  connectMqtt();
  client.loop();

  if (millis() - lastSample >= SAMPLE_MS) {
    lastSample = millis();
    sample();
  }
  if (dirty || millis() - lastPublish >= PUBLISH_MS) publishTelemetry();
}
