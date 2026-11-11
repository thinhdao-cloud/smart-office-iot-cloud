#include <WiFi.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>

#define PIN_DHT      4
#define PIN_LDR      1
#define PIN_FAN      7
#define PIN_LIGHT    6

const char* ssid = "Wokwi-GUEST";
const char* password = "";
const char* mqtt_server = "broker.hivemq.com";
const char* topic_telemetry = "finn_smart_office/v1/devices/me/telemetry";
const char* topic_rpc = "finn_smart_office/v1/devices/me/rpc/request/+";

WiFiClient espClient;
PubSubClient client(espClient);

unsigned long lastDhtRead = 0;
unsigned long lastFastCheck = 0;
unsigned long lastMqttRetry = 0;

float currentTemp = 24.0;
float currentHum = 50.0;
int currentLdr = 0;
int lastPublishedLdr = -1000;

bool autoMode = true;
bool fanState = false;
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

// Instant Telemetry Publisher
void publishTelemetry() {
  if (!client.connected()) return;
  StaticJsonDocument<256> doc;
  doc["node"] = "zone2_workspace";
  doc["temperature"] = serialized(String(currentTemp, 1));
  doc["humidity"] = serialized(String(currentHum, 1));
  doc["light_level"] = currentLdr;
  doc["fan"] = fanState;
  doc["light"] = lightState;
  doc["auto_mode"] = autoMode;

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

    if (method == "setFan")           { autoMode = false; fanState = param; }
    else if (method == "setLight")    { autoMode = false; lightState = param; }
    else if (method == "setAutoMode") { autoMode = param; }
    applyActuators();
    publishTelemetry(); // Confirm state change back to Web Dashboard immediately!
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
  client.setServer(mqtt_server, 1883);
  client.setCallback(mqttCallback);
  Serial.println(">>> ZONE 2 READY <<<");
}

void loop() {
  if (WiFi.status() == WL_CONNECTED) {
    if (!client.connected() && (millis() - lastMqttRetry > 3000)) {
      lastMqttRetry = millis();
      String id = "ESP32S3_Z2_" + String(random(0xffff), HEX);
      if (client.connect(id.c_str())) {
        client.subscribe(topic_rpc);
        publishTelemetry();
      }
    }
    client.loop();
  }

  unsigned long now = millis();

  // 1. Fast Loop (Every 150ms): Read LDR & Push Immediately if Changed
  if (now - lastFastCheck >= 150) {
    lastFastCheck = now;
    currentLdr = analogRead(PIN_LDR);
    bool stateChanged = false;

    if (autoMode) {
      bool newFan = (currentTemp > 28.0);
      bool newLight = (currentLdr > 2000);

      if (newFan != fanState || newLight != lightState) {
        fanState = newFan;
        lightState = newLight;
        applyActuators();
        stateChanged = true;
      }
    }

    // If actuator flipped OR LDR slider moved significantly (> 100 units), publish right now!
    if (stateChanged || abs(currentLdr - lastPublishedLdr) > 100) {
      publishTelemetry();
    }
  }

  // 2. DHT22 Loop (Every 1500ms)
  if (now - lastDhtRead >= 1500) {
    lastDhtRead = now;
    float t = 0, h = 0;
    if (readDHT22(PIN_DHT, t, h)) {
      currentTemp = t;
      currentHum = h;
    }
    publishTelemetry();
  }

  delay(15);
}
