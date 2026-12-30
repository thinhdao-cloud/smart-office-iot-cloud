#include <WiFi.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>

#define PIN_DHT      4
#define PIN_LDR      1
#define PIN_FAN      7
#define PIN_LIGHT    6

// MQTT Security (E10): Set MQTT_USE_TLS to 1 for HiveMQ Cloud (port 8883)
#define MQTT_USE_TLS      0
#define MQTT_TOPIC_PREFIX "finn_smart_office"
// Closed-loop Wokwi thermal feedback: Fan ON gradually cools room temperature (-0.5C / 1.5s)
#define SIMULATE_COOLING  1

#if MQTT_USE_TLS
#include <WiFiClientSecure.h>
#endif

const char* ssid = "Wokwi-GUEST";
const char* password = "";
const char* mqtt_server = "broker.hivemq.com";
const int   mqtt_port   = MQTT_USE_TLS ? 8883 : 1883;
const char* mqtt_user   = "";
const char* mqtt_pass   = "";
const char* topic_telemetry = MQTT_TOPIC_PREFIX "/v1/devices/me/telemetry";
const char* topic_rpc = MQTT_TOPIC_PREFIX "/v1/devices/me/rpc/request/+";

#if MQTT_USE_TLS
WiFiClientSecure espClient;
#else
WiFiClient espClient;
#endif
PubSubClient client(espClient);

unsigned long lastDhtRead = 0;
unsigned long lastFastCheck = 0;
unsigned long lastMqttRetry = 0;

float currentTemp = 24.0;
float currentHum = 50.0;
float lastRawTemp = -999.0;
float coolingOffset = 0.0;
int currentLdr = 0;
int lastPublishedLdr = -1000;

// DECOUPLED AUTO MODES: Lighting and Fan operate independently!
bool autoFan   = true;
bool autoLight = true;
bool fanState   = false;
bool lightState = false;

uint32_t expectPulse(int pin, bool level) {
  uint32_t start = micros();
  while (digitalRead(pin) == level) {
    if (micros() - start > 1000) return 0xFFFF;
  }
  return micros() - start;
}

bool readDHT22(int pin, float &temp, float &hum) {
  uint8_t data[5] = {0, 0, 0, 0, 0};
  uint32_t cycles[80];

  pinMode(pin, OUTPUT);
  digitalWrite(pin, LOW);
  delay(20);

  noInterrupts();
  digitalWrite(pin, HIGH);
  delayMicroseconds(40);
  pinMode(pin, INPUT_PULLUP);
  delayMicroseconds(10);

  if (expectPulse(pin, LOW) == 0xFFFF)  { interrupts(); return false; }
  if (expectPulse(pin, HIGH) == 0xFFFF) { interrupts(); return false; }

  for (int i = 0; i < 80; i += 2) {
    cycles[i]     = expectPulse(pin, LOW);
    cycles[i + 1] = expectPulse(pin, HIGH);
  }
  interrupts();

  for (int i = 0; i < 40; ++i) {
    uint32_t lowCycles  = cycles[2 * i];
    uint32_t highCycles = cycles[2 * i + 1];
    if (lowCycles == 0xFFFF || highCycles == 0xFFFF) return false;
    data[i / 8] <<= 1;
    if (highCycles > lowCycles) data[i / 8] |= 1;
  }

  uint8_t checksum = (data[0] + data[1] + data[2] + data[3]) & 0xFF;
  if (data[4] != checksum) return false;

  hum = ((data[0] << 8) | data[1]) * 0.1;
  int16_t rawTemp = ((data[2] & 0x7F) << 8) | data[3];
  temp = rawTemp * 0.1;
  if (data[2] & 0x80) temp = -temp;
  return true;
}

void applyActuators() {
  digitalWrite(PIN_FAN, fanState ? HIGH : LOW);
  digitalWrite(PIN_LIGHT, lightState ? HIGH : LOW);
}

void publishTelemetry() {
  if (!client.connected()) return;
  StaticJsonDocument<256> doc;
  doc["node"] = "zone2_workspace";
  doc["temperature"] = serialized(String(currentTemp, 1));
  doc["humidity"] = serialized(String(currentHum, 1));
  doc["light_level"] = currentLdr;
  doc["fan"] = fanState;
  doc["light"] = lightState;
  doc["auto_fan"] = autoFan;
  doc["auto_light"] = autoLight;
  doc["auto_mode"] = (autoFan && autoLight);

  char buf[256];
  serializeJson(doc, buf);
  client.publish(topic_telemetry, buf);
  lastPublishedLdr = currentLdr;
}

void mqttCallback(char* topic, byte* payload, unsigned int length) {
  StaticJsonDocument<200> doc;
  if (deserializeJson(doc, payload, length)) return;

  if (doc.containsKey("method")) {
    String method = doc["method"].as<String>();
    bool param = doc["params"].as<bool>();

    if (method == "setFan") {
      autoFan = false;          // Only Fan goes to Manual; Light stays in Auto!
      fanState = param;
    } else if (method == "setLight") {
      autoLight = false;        // Only Light goes to Manual; Fan stays in Auto!
      lightState = param;
    } else if (method == "setAutoFan") {
      autoFan = param;          // Overheat Rule Engine only resets Fan to Auto!
    } else if (method == "setAutoLight") {
      autoLight = param;
    } else if (method == "setAutoMode") {
      autoFan = param;
      autoLight = param;
    }
    applyActuators();
    Serial.printf("[RPC] %s=%s -> Fan:%d(auto=%d) Light:%d(auto=%d)\n",
                  method.c_str(), param ? "true" : "false",
                  fanState, autoFan, lightState, autoLight);
    publishTelemetry();
  }
}

void setup() {
  Serial.begin(115200);
  delay(300);

  pinMode(PIN_FAN, OUTPUT);
  pinMode(PIN_LIGHT, OUTPUT);
  pinMode(PIN_LDR, INPUT);
  pinMode(PIN_DHT, INPUT_PULLUP);

  WiFi.begin(ssid, password);
#if MQTT_USE_TLS
  // For Wokwi/demo TLS; for production hardware, pin the broker root CA with espClient.setCACert(...)
  espClient.setInsecure();
#endif
  client.setBufferSize(512);
  client.setServer(mqtt_server, mqtt_port);
  client.setCallback(mqttCallback);
  Serial.println(">>> ZONE 2 READY (Independent Auto-Fan & Auto-Light) <<<");
}

void loop() {
  if (WiFi.status() == WL_CONNECTED) {
    if (!client.connected() && (millis() - lastMqttRetry > 3000)) {
      lastMqttRetry = millis();
      String id = "ESP32S3_Z2_" + String(random(0xffff), HEX);
      bool connected = (mqtt_user[0] != '\0')
          ? client.connect(id.c_str(), mqtt_user, mqtt_pass)
          : client.connect(id.c_str());
      if (connected) {
        Serial.println("[MQTT] Zone 2 Connected!");
        client.subscribe(topic_rpc);
        publishTelemetry();
      } else {
        Serial.printf("[MQTT] Zone 2 Connect failed, rc=%d\n", client.state());
      }
    }
    client.loop();
  }

  unsigned long now = millis();

  // 1. Fast Loop (Every 150ms): Evaluate Fan & Light Independently!
  if (now - lastFastCheck >= 150) {
    lastFastCheck = now;
    currentLdr = analogRead(PIN_LDR);
    bool stateChanged = false;

    // Evaluate Fan ONLY if Fan is in Auto mode
    if (autoFan) {
      bool newFan = (currentTemp > 28.0);
      if (newFan != fanState) {
        fanState = newFan;
        applyActuators();
        stateChanged = true;
      }
    }

    // Evaluate Light ONLY if Light is in Auto mode
    if (autoLight) {
      bool newLight = (currentLdr > 2000);
      if (newLight != lightState) {
        lightState = newLight;
        applyActuators();
        stateChanged = true;
      }
    }

    if (stateChanged || abs(currentLdr - lastPublishedLdr) > 100) {
      publishTelemetry();
    }
  }

  // 2. DHT22 Loop (Every 1500ms) with Closed-Loop Fan Cooling Simulation
  if (now - lastDhtRead >= 1500) {
    lastDhtRead = now;
    float t = 0, h = 0;
    if (readDHT22(PIN_DHT, t, h)) {
#if SIMULATE_COOLING
      if (lastRawTemp < -500.0 || fabs(t - lastRawTemp) >= 0.5) {
        lastRawTemp = t;
        coolingOffset = 0.0;
      } else if (fanState && (t - coolingOffset) > 24.0) {
        coolingOffset += 0.5;
      } else if (!fanState && coolingOffset > 0.0) {
        coolingOffset = max(0.0f, coolingOffset - 0.3f);
      }
      currentTemp = t - coolingOffset;
#else
      currentTemp = t;
#endif
      currentHum = h;
    }
    publishTelemetry();
  }

  delay(15);
}
