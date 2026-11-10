#pragma once

// MFRC522 SPI pins (same as Wokwi)
#define PIN_SCK  4
#define PIN_MISO 5
#define PIN_MOSI 6
#define PIN_SS   7   // wired to MFRC522 "SDA"
#define PIN_RST  8

#define PIN_PIR    1
#define PIN_BUZZER 2
#define PIN_SERVO  18

// ThingsBoard MQTT topics (standard, do not prefix)
#define TOPIC_TELEMETRY  "v1/devices/me/telemetry"
#define TOPIC_ATTRIBUTES "v1/devices/me/attributes"
#define TOPIC_RPC_REQ    "v1/devices/me/rpc/request/+"
#define TOPIC_RPC_RESP   "v1/devices/me/rpc/response/"

#define DOOR_OPEN_MS 5000
