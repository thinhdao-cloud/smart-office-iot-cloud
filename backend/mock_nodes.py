import json
import os
import ssl
import time
import random
import threading
import paho.mqtt.client as mqtt

# =====================================================================
# MOCK HARDWARE SIMULATOR (SDLC Phase 4: Automated Verification)
# Replaces Wokwi Zone 1 & Zone 2 when testing Backend, Web, Desktop & Mobile
# =====================================================================
MQTT_BROKER = os.environ.get("MQTT_BROKER", "broker.hivemq.com")
MQTT_USE_TLS = os.environ.get("MQTT_USE_TLS", "").strip().lower() in ("1", "true", "yes")
MQTT_PORT = int(os.environ.get("MQTT_PORT", 8883 if MQTT_USE_TLS else 1883))
MQTT_USERNAME = os.environ.get("MQTT_USERNAME", "")
MQTT_PASSWORD = os.environ.get("MQTT_PASSWORD", "")
MQTT_TOPIC_PREFIX = os.environ.get("MQTT_TOPIC_PREFIX", "finn_smart_office").strip("/") or "finn_smart_office"
TOPIC_TELEMETRY = f"{MQTT_TOPIC_PREFIX}/v1/devices/me/telemetry"
TOPIC_RPC_SUB = f"{MQTT_TOPIC_PREFIX}/v1/devices/me/rpc/request/+"

# Simulated Edge State (Mirrors ESP32-S3 Firmware)
sim_state = {
    "temp": 26.5,
    "hum": 55.0,
    "ldr": 1200,
    "fan": False,
    "light": False,
    "auto_fan": True,
    "auto_light": True,
    "occupied": False
}

def evaluate_edge_logic():
    """Mirrors Zone 2 ESP32-S3 decoupled edge automation"""
    if sim_state["auto_fan"]:
        sim_state["fan"] = (sim_state["temp"] > 28.0)
    if sim_state["auto_light"]:
        sim_state["light"] = (sim_state["ldr"] > 2000)

def publish_zone2(client):
    evaluate_edge_logic()
    payload = {
        "node": "zone2_workspace",
        "temperature": round(sim_state["temp"], 1),
        "humidity": round(sim_state["hum"], 1),
        "light_level": sim_state["ldr"],
        "fan": sim_state["fan"],
        "light": sim_state["light"],
        "auto_fan": sim_state["auto_fan"],
        "auto_light": sim_state["auto_light"],
        "auto_mode": (sim_state["auto_fan"] and sim_state["auto_light"])
    }
    client.publish(TOPIC_TELEMETRY, json.dumps(payload))
    print(f"[MOCK Z2 -> CLOUD] Temp: {payload['temperature']}°C | LDR: {payload['light_level']} | Fan: {payload['fan']} | Light: {payload['light']}")

def publish_zone1_pir(client):
    payload = {
        "node": "zone1_entrance",
        "occupied": sim_state["occupied"]
    }
    client.publish(TOPIC_TELEMETRY, json.dumps(payload))
    print(f"[MOCK Z1 -> CLOUD] Meeting Room Occupied: {sim_state['occupied']}")

def publish_rfid_swipe(client, uid, authorized=True):
    payload = {
        "node": "zone1_entrance",
        "badge_id": uid,
        "access": "GRANTED" if authorized else "DENIED",
        "door": "UNLOCKED" if authorized else "LOCKED",
        "occupied": sim_state["occupied"]
    }
    client.publish(TOPIC_TELEMETRY, json.dumps(payload))
    print(f"\n💳 [MOCK Z1 RFID SWIPE] UID: {uid} -> {payload['access']} (Door: {payload['door']})\n")

def on_connect(client, userdata, flags, rc, properties=None):
    print(f"[MQTT MOCK] Connected to {MQTT_BROKER} (rc={rc})")
    client.subscribe(TOPIC_RPC_SUB)

def on_message(client, userdata, msg):
    try:
        data = json.loads(msg.payload.decode("utf-8"))
        method = data.get("method")
        params = bool(data.get("params"))
        print(f"\n⚡ [RPC RECEIVED FROM SERVER] {method} = {params}")

        if method == "setFan":
            sim_state["auto_fan"] = False
            sim_state["fan"] = params
        elif method == "setLight":
            sim_state["auto_light"] = False
            sim_state["light"] = params
        elif method == "setAutoFan":
            sim_state["auto_fan"] = params
        elif method == "setAutoLight":
            sim_state["auto_light"] = params
        elif method == "setAutoMode":
            sim_state["auto_fan"] = params
            sim_state["auto_light"] = params

        publish_zone2(client)
    except Exception as e:
        print(f"[RPC Error] {e}")

def background_telemetry_loop(client):
    """Publishes realistic fluctuating climate telemetry every 3 seconds"""
    while True:
        # Gently fluctuate temperature and humidity unless in overheat test
        if sim_state["temp"] < 34.0:
            sim_state["temp"] = max(20.0, min(32.0, sim_state["temp"] + random.uniform(-0.6, 0.7)))
        sim_state["hum"] = max(40.0, min(75.0, sim_state["hum"] + random.uniform(-1.5, 1.5)))
        publish_zone2(client)
        time.sleep(3)

if __name__ == "__main__":
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    if MQTT_USERNAME:
        client.username_pw_set(MQTT_USERNAME, MQTT_PASSWORD)
    if MQTT_USE_TLS:
        client.tls_set(cert_reqs=ssl.CERT_REQUIRED, tls_version=ssl.PROTOCOL_TLS_CLIENT)
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(MQTT_BROKER, MQTT_PORT, 60)
    client.loop_start()

    threading.Thread(target=background_telemetry_loop, args=(client,), daemon=True).start()

    print("\n" + "="*65)
    print("🤖 SMART OFFICE MOCK HARDWARE SIMULATOR RUNNING")
    print("Type a command below and press Enter to test alarms & events:")
    print("  tap    -> Swipe Authorized Card 01020304 (Member 1)")
    print("  tap2   -> Swipe Authorized Card 11223344 (Member 2)")
    print("  hack   -> Swipe Unauthorized Card DEADBEEF (Triggers Alarm!)")
    print("  fire   -> Spike Zone 2 Temp to 38.5°C (Triggers Overheat Alarm!)")
    print("  cool   -> Reset Zone 2 Temp back to 25.0°C")
    print("  dark   -> Set LDR to 3000 (Dark Room -> Auto Light ON)")
    print("  bright -> Set LDR to 500  (Bright Room -> Auto Light OFF)")
    print("  pir    -> Toggle Zone 1 Meeting Room Motion (Occupied/Vacant)")
    print("="*65 + "\n")

    try:
        while True:
            cmd = input().strip().lower()
            if cmd == "tap":
                publish_rfid_swipe(client, "01020304", True)
            elif cmd == "tap2":
                publish_rfid_swipe(client, "11223344", True)
            elif cmd == "hack":
                publish_rfid_swipe(client, "DEADBEEF", False)
            elif cmd == "fire":
                sim_state["temp"] = 38.5
                publish_zone2(client)
            elif cmd == "cool":
                sim_state["temp"] = 25.0
                publish_zone2(client)
            elif cmd == "dark":
                sim_state["ldr"] = 3000
                publish_zone2(client)
            elif cmd == "bright":
                sim_state["ldr"] = 500
                publish_zone2(client)
            elif cmd == "pir":
                sim_state["occupied"] = not sim_state["occupied"]
                publish_zone1_pir(client)
    except KeyboardInterrupt:
        print("\nSimulator stopped.")
