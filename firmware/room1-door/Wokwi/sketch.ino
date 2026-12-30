#include <WiFi.h>
#include <SPI.h>
#include <Wire.h>
#include <MFRC522.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>

// MFRC522 SPI Pins
#define PIN_SCK       4
#define PIN_MISO      5
#define PIN_MOSI      6
#define PIN_SS        7
#define PIN_RST       8

// Sensor & Actuator Pins
#define PIN_PIR       1
#define PIN_BUZZER    2
#define PIN_SERVO     18

// SSD1306 I2C OLED Pins
#define PIN_OLED_SDA  15
#define PIN_OLED_SCL  16
#define SCREEN_WIDTH  128
#define SCREEN_HEIGHT 64

// MQTT Security (E10): Set MQTT_USE_TLS to 1 for HiveMQ Cloud (port 8883)
#define MQTT_USE_TLS      0
#define MQTT_TOPIC_PREFIX "finn_smart_office"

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
const char* topic_rpc       = MQTT_TOPIC_PREFIX "/v1/devices/me/rpc/request/+";

MFRC522 mfrc522(PIN_SS, PIN_RST);
Adafruit_SSD1306 display(SCREEN_WIDTH, SCREEN_HEIGHT, &Wire, -1);
#if MQTT_USE_TLS
WiFiClientSecure espClient;
#else
WiFiClient espClient;
#endif
PubSubClient client(espClient);

unsigned long unlockTimestamp = 0;
bool isDoorUnlocked = false;
int lastPirState = -1;
unsigned long lastMqttRetry = 0;
unsigned long lastHeartbeat = 0;
bool oledReady = false;

// Employee Name Lookup on the Edge Node
String getEmployeeName(String uid) {
  if (uid == "01020304") return "Member 1 (Lead Eng)";
  if (uid == "11223344") return "Member 2 (Cloud)";
  if (uid == "55667788") return "Member 3 (App)";
  return "";
}

// Draw Standby Screen on OLED
void showStandbyScreen() {
  if (!oledReady) return;
  display.clearDisplay();
  display.setTextColor(SSD1306_WHITE);

  // Top Header Bar
  display.setTextSize(1);
  display.setCursor(10, 0);
  display.println("SMART OFFICE - Z1");
  display.drawLine(0, 10, 128, 10, SSD1306_WHITE);

  // Door Status
  display.setCursor(0, 16);
  display.print("Door: ");
  display.println(isDoorUnlocked ? "UNLOCKED" : "LOCKED");

  // Meeting Room PIR Status
  display.setCursor(0, 28);
  display.print("Room: ");
  display.println(digitalRead(PIN_PIR) == HIGH ? "OCCUPIED" : "VACANT");

  // Bottom Prompt
  display.drawRect(0, 44, 128, 20, SSD1306_WHITE);
  display.setCursor(14, 50);
  display.println("TAP RFID BADGE...");
  display.display();
}

// Draw Card Swipe Result on OLED
void showSwipeScreen(String uid, String empName, bool authorized) {
  if (!oledReady) return;
  display.clearDisplay();
  display.setTextColor(SSD1306_WHITE);

  display.setTextSize(1);
  display.setCursor(0, 0);
  display.println(authorized ? ">> ACCESS GRANTED <<" : "!! ACCESS DENIED !!");
  display.drawLine(0, 10, 128, 10, SSD1306_WHITE);

  display.setCursor(0, 18);
  if (authorized) {
    display.println("Welcome:");
    display.setCursor(0, 30);
    display.println(empName);
    display.setCursor(0, 48);
    display.println("Door: UNLOCKED (4s)");
  } else {
    display.println("Unauthorized UID:");
    display.setCursor(0, 30);
    display.println(uid);
    display.setCursor(0, 48);
    display.println("SECURITY ALERT SENT!");
  }
  display.display();
}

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
  String empName = getEmployeeName(uid);
  bool authorized = (empName.length() > 0);
  
  Serial.printf("\n[CARD SCANNED] UID: %s -> %s\n", uid.c_str(), authorized ? "GRANTED" : "DENIED");

  // Update OLED Display Immediately
  showSwipeScreen(uid, empName, authorized);

  if (authorized) {
    writeServo(90);
    tone(PIN_BUZZER, 1200, 250);
    isDoorUnlocked = true;
    unlockTimestamp = millis();
  } else {
    tone(PIN_BUZZER, 350, 400);
    isDoorUnlocked = true; // Use 4s timer to return OLED to standby
    unlockTimestamp = millis();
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

void handleRemoteUnlock() {
  Serial.println("\n[RPC] Remote Unlock received from Cloud/App!");
  showSwipeScreen("REMOTE", "Remote Admin/App", true);
  writeServo(90);
  tone(PIN_BUZZER, 1500, 200);
  isDoorUnlocked = true;
  unlockTimestamp = millis();
}

void handleRemoteLock() {
  Serial.println("\n[RPC] Remote Lock received from Cloud/App!");
  writeServo(0);
  isDoorUnlocked = false;
  tone(PIN_BUZZER, 800, 120);
  showStandbyScreen();
  if (client.connected()) {
    StaticJsonDocument<150> doc;
    doc["node"] = "zone1_entrance";
    doc["door"] = "LOCKED";
    doc["occupied"] = (digitalRead(PIN_PIR) == HIGH);
    char buf[150];
    serializeJson(doc, buf);
    client.publish(topic_telemetry, buf);
  }
}

void mqttCallback(char* topic, byte* payload, unsigned int length) {
  StaticJsonDocument<200> doc;
  if (deserializeJson(doc, payload, length)) return;
  if (doc.containsKey("method")) {
    String method = doc["method"].as<String>();
    bool param = doc["params"].as<bool>();
    if (method == "unlockDoor" && param) {
      handleRemoteUnlock();
    } else if (method == "lockDoor" && param) {
      handleRemoteLock();
    }
  }
}

void setup() {
  Serial.begin(115200);
  delay(300); 

  pinMode(PIN_PIR, INPUT);
  pinMode(PIN_BUZZER, OUTPUT);
  pinMode(PIN_SERVO, OUTPUT);
  writeServo(0);

  // Initialize I2C OLED on GPIO 15 (SDA) and GPIO 16 (SCL)
  Wire.begin(PIN_OLED_SDA, PIN_OLED_SCL);
  if (display.begin(SSD1306_SWITCHCAPVCC, 0x3C)) {
    oledReady = true;
    showStandbyScreen();
    Serial.println("[OLED] SSD1306 Display Initialized on GPIO 15/16!");
  } else {
    Serial.println("[WARN] OLED not found - check SDA(15) & SCL(16) wires.");
  }

  pinMode(PIN_SS, OUTPUT);
  digitalWrite(PIN_SS, HIGH);
  pinMode(PIN_RST, OUTPUT);
  digitalWrite(PIN_RST, HIGH);

  SPI.begin(PIN_SCK, PIN_MISO, PIN_MOSI, PIN_SS);
  mfrc522.PCD_Init();

  WiFi.begin(ssid, password);
#if MQTT_USE_TLS
  // For Wokwi/demo TLS; for production hardware, pin the broker root CA with espClient.setCACert(...)
  espClient.setInsecure();
#endif
  client.setBufferSize(512);
  client.setServer(mqtt_server, mqtt_port);
  client.setCallback(mqttCallback);
  Serial.println(">>> ZONE 1 READY (Type 'tap', 'tap2', or 'hack' in Serial Monitor) <<<");
}

void loop() {
  if (WiFi.status() == WL_CONNECTED) {
    if (!client.connected() && (millis() - lastMqttRetry > 3000)) {
      lastMqttRetry = millis();
      String id = "ESP32S3_Z1_" + String(random(0xffff), HEX);
      bool connected = (mqtt_user[0] != '\0')
          ? client.connect(id.c_str(), mqtt_user, mqtt_pass)
          : client.connect(id.c_str());
      if (connected) {
        Serial.println("[MQTT] Zone 1 Connected!");
        client.subscribe(topic_rpc);
        publishPirState(digitalRead(PIN_PIR));
      } else {
        Serial.printf("[MQTT] Zone 1 Connect failed, rc=%d\n", client.state());
      }
    }
    client.loop();
  }

  // 1. Check Physical/Wokwi RFID Reader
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

  // Serial Test Commands for All Team Members + Hacker Card
  if (Serial.available()) {
    String cmd = Serial.readStringUntil('\n');
    cmd.trim();
    if (cmd.equalsIgnoreCase("tap"))  handleCardSwipe("01020304"); // Finn
    if (cmd.equalsIgnoreCase("tap2")) handleCardSwipe("11223344"); // Member 2
    if (cmd.equalsIgnoreCase("tap3")) handleCardSwipe("55667788"); // Member 3
    if (cmd.equalsIgnoreCase("hack")) handleCardSwipe("DEADBEEF"); // Intruder!
  }

  // 2. Door Auto-Lock & OLED Standby Reset Timer (4s)
  if (isDoorUnlocked && (millis() - unlockTimestamp >= 4000)) {
    writeServo(0);
    isDoorUnlocked = false;
    showStandbyScreen();
    if (client.connected()) {
      StaticJsonDocument<150> doc;
      doc["node"] = "zone1_entrance";
      doc["door"] = "LOCKED";
      doc["occupied"] = (digitalRead(PIN_PIR) == HIGH);
      char buf[150];
      serializeJson(doc, buf);
      client.publish(topic_telemetry, buf);
    }
    Serial.println("[DOOR] Relocked & OLED reset to standby.");
  }

  // 3. Instant PIR Motion Detection + OLED Update
  int pirState = digitalRead(PIN_PIR);
  if (pirState != lastPirState) {
    lastPirState = pirState;
    Serial.printf("[PIR] Room status: %s\n", pirState == HIGH ? "OCCUPIED" : "VACANT");
    if (!isDoorUnlocked) showStandbyScreen();
    publishPirState(pirState);
  }

  // 4. Periodic 3-second MQTT heartbeat
  if (millis() - lastHeartbeat >= 3000) {
    lastHeartbeat = millis();
    publishPirState(pirState);
  }

  delay(20);
}
