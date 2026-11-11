#include <WiFi.h>
#include <SPI.h>
#include <MFRC522.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>

// Match your MFRC522 SPI pins
#define PIN_SCK     4
#define PIN_MISO    5
#define PIN_MOSI    6
#define PIN_SS      7   // Wired to MFRC522 "SDA"
#define PIN_RST     8

#define PIN_PIR     1
#define PIN_BUZZER  2
#define PIN_SERVO   18

const char* ssid = "Wokwi-GUEST";
const char* password = "";
const char* mqtt_server = "broker.hivemq.com";
const char* topic_telemetry = "finn_smart_office/v1/devices/me/telemetry";

const String AUTHORIZED_UID = "01020304"; // Default Blue Card

MFRC522 mfrc522(PIN_SS, PIN_RST);
WiFiClient espClient;
PubSubClient client(espClient);

unsigned long unlockTimestamp = 0;
bool isDoorUnlocked = false;
int lastPirState = -1; // -1 forces an immediate sync on startup
unsigned long lastMqttRetry = 0;
unsigned long lastHeartbeat = 0;

void writeServo(int angle) {
  int pulseWidth = map(angle, 0, 180, 500, 2400);
  for (int i = 0; i < 15; i++) {
    digitalWrite(PIN_SERVO, HIGH);
    delayMicroseconds(pulseWidth);
    digitalWrite(PIN_SERVO, LOW);
    delay(20 - (pulseWidth / 1000));
  }
}

void publishPirState(int state) {
  if (client.connected()) {
    StaticJsonDocument<150> doc;
    doc["node"] = "zone1_entrance";
    doc["occupied"] = (state == HIGH);
    char buf[150];
    serializeJson(doc, buf);
    client.publish(topic_telemetry, buf);
  }
}

void handleCardSwipe(String uid) {
  uid.toUpperCase();
  bool authorized = (uid == AUTHORIZED_UID);
  
  Serial.printf("\n[CARD SCANNED] UID: %s -> %s\n", uid.c_str(), authorized ? "GRANTED" : "DENIED");

  if (authorized) {
    writeServo(90);
    tone(PIN_BUZZER, 1200, 250);
    isDoorUnlocked = true;
    unlockTimestamp = millis();
  } else {
    tone(PIN_BUZZER, 400, 150);
  }

  if (client.connected()) {
    StaticJsonDocument<200> doc;
    doc["node"] = "zone1_entrance";
    doc["badge_id"] = uid;
    doc["access"] = authorized ? "GRANTED" : "DENIED";
    doc["door"] = authorized ? "UNLOCKED" : "LOCKED";
    doc["occupied"] = (digitalRead(PIN_PIR) == HIGH);
    char buf[200];
    serializeJson(doc, buf);
    client.publish(topic_telemetry, buf);
  }
}

void setup() {
  Serial.begin(115200);
  delay(300); 

  pinMode(PIN_PIR, INPUT);
  pinMode(PIN_BUZZER, OUTPUT);
  pinMode(PIN_SERVO, OUTPUT);
  writeServo(0);

  pinMode(PIN_SS, OUTPUT);
  digitalWrite(PIN_SS, HIGH);
  pinMode(PIN_RST, OUTPUT);
  digitalWrite(PIN_RST, HIGH);

  SPI.begin(PIN_SCK, PIN_MISO, PIN_MOSI, PIN_SS);
  mfrc522.PCD_Init();

  WiFi.begin(ssid, password);
  client.setServer(mqtt_server, 1883);
  Serial.println(">>> ZONE 1 READY <<<");
}

void loop() {
  if (WiFi.status() == WL_CONNECTED) {
    if (!client.connected() && (millis() - lastMqttRetry > 3000)) {
      lastMqttRetry = millis();
      String id = "ESP32S3_Z1_" + String(random(0xffff), HEX);
      if (client.connect(id.c_str())) {
        Serial.println("[MQTT] Zone 1 Connected!");
        publishPirState(digitalRead(PIN_PIR)); // Sync immediately on connect
      }
    }
    client.loop();
  }

  // 1. RFID Check
  if (mfrc522.PICC_IsNewCardPresent() && mfrc522.PICC_ReadCardSerial()) {
    String cardUid = "";
    for (byte i = 0; i < mfrc522.uid.size; i++) {
      if (mfrc522.uid.uidByte[i] < 0x10) cardUid += "0";
      cardUid += String(mfrc522.uid.uidByte[i], HEX);
    }
    handleCardSwipe(cardUid);
    mfrc522.PICC_HaltA();
    mfrc522.PCD_StopCrypto1();
  }

  if (Serial.available()) {
    String cmd = Serial.readStringUntil('\n');
    cmd.trim();
    if (cmd.equalsIgnoreCase("tap")) handleCardSwipe("01020304");
  }

  // 2. Door Auto-Lock Timer (4s)
  if (isDoorUnlocked && (millis() - unlockTimestamp >= 4000)) {
    writeServo(0);
    isDoorUnlocked = false;
    Serial.println("[DOOR] Relocked.");
  }

  // 3. Instant PIR Motion Detection + MQTT Publish
  int pirState = digitalRead(PIN_PIR);
  if (pirState != lastPirState) {
    lastPirState = pirState;
    Serial.printf("[PIR] Room status: %s (Published to MQTT)\n", pirState == HIGH ? "OCCUPIED" : "VACANT");
    publishPirState(pirState);
  }

  // 4. Periodic 3-second heartbeat so Dashboard stays synced
  if (millis() - lastHeartbeat >= 3000) {
    lastHeartbeat = millis();
    publishPirState(pirState);
  }

  delay(20);
}
