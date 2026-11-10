// SmartOffice door node – ESP32-C3 -> ThingsBoard (MQTT)
// TODO: port the remaining Wokwi logic (RFID read, PIR sync, servo/buzzer) here.
#include <WiFi.h>
#include <SPI.h>
#include <MFRC522.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <ESP32Servo.h>
#include "config.h"
#include "secrets.h"

MFRC522 mfrc522(PIN_SS, PIN_RST);
WiFiClient espClient;
PubSubClient client(espClient);
Servo doorServo;

bool isDoorUnlocked = false;
unsigned long unlockTimestamp = 0;
int lastPirState = -1;  // -1 forces an immediate sync on startup
unsigned long lastMqttRetry = 0;

void publishJson(const char* topic, JsonDocument& doc) {
  char buf[256];
  serializeJson(doc, buf);
  client.publish(topic, buf);
}

void setDoor(bool unlock) {
  isDoorUnlocked = unlock;
  doorServo.write(unlock ? 90 : 0);
  if (unlock) unlockTimestamp = millis();
  JsonDocument d;
  d["door"] = unlock ? "unlocked" : "locked";
  publishJson(TOPIC_ATTRIBUTES, d);
}

// RPC from ThingsBoard: {"method":"unlock"|"lock"|"buzz"}
void onMessage(char* topic, byte* payload, unsigned int len) {
  JsonDocument doc;
  if (deserializeJson(doc, payload, len)) return;
  const char* method = doc["method"] | "";
  if (!strcmp(method, "unlock")) setDoor(true);
  else if (!strcmp(method, "lock")) setDoor(false);
  else if (!strcmp(method, "buzz")) { digitalWrite(PIN_BUZZER, HIGH); delay(200); digitalWrite(PIN_BUZZER, LOW); }
}

void connectMqtt() {
  if (client.connected() || millis() - lastMqttRetry < 5000) return;
  lastMqttRetry = millis();
  if (client.connect("smartoffice-door", TB_TOKEN, nullptr)) {
    client.subscribe(TOPIC_RPC_REQ);
    lastPirState = -1;  // resync
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_PIR, INPUT);
  pinMode(PIN_BUZZER, OUTPUT);
  doorServo.attach(PIN_SERVO);
  doorServo.write(0);
  SPI.begin(PIN_SCK, PIN_MISO, PIN_MOSI, PIN_SS);
  mfrc522.PCD_Init();

  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  while (WiFi.status() != WL_CONNECTED) delay(300);
  client.setServer(MQTT_HOST, MQTT_PORT);
  client.setCallback(onMessage);
}

void loop() {
  connectMqtt();
  client.loop();

  int pir = digitalRead(PIN_PIR);
  if (pir != lastPirState && client.connected()) {
    lastPirState = pir;
    JsonDocument d;
    d["pir"] = pir;
    publishJson(TOPIC_TELEMETRY, d);
  }

  if (mfrc522.PICC_IsNewCardPresent() && mfrc522.PICC_ReadCardSerial()) {
    String uid;
    for (byte i = 0; i < mfrc522.uid.size; i++) {
      if (mfrc522.uid.uidByte[i] < 0x10) uid += "0";
      uid += String(mfrc522.uid.uidByte[i], HEX);
    }
    uid.toUpperCase();
    bool ok = uid == AUTHORIZED_UID;
    JsonDocument d;
    d["uid"] = uid;
    d["access"] = ok ? "granted" : "denied";
    if (client.connected()) publishJson(TOPIC_TELEMETRY, d);
    if (ok) setDoor(true);
    else { digitalWrite(PIN_BUZZER, HIGH); delay(300); digitalWrite(PIN_BUZZER, LOW); }
    mfrc522.PICC_HaltA();
  }

  if (isDoorUnlocked && millis() - unlockTimestamp > DOOR_OPEN_MS) setDoor(false);
}
