"""
10-Scenario Pilot Benchmark for Smart Office AI Copilot (Live DeepSeek LLM).
Run: python backend/eval_ai_pilot.py
Reads DEEPSEEK_API_KEY from environment or infra/.env (gitignored).
"""

import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ai_copilot import handle_ai_chat


def load_deepseek_key() -> str:
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if key:
        return key
    env_file = Path(__file__).resolve().parent.parent / "infra" / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.startswith("DEEPSEEK_API_KEY="):
                return line.split("=", 1)[1].strip()
    return ""


LIVE_STATE = {
    "zone1": {
        "door": "LOCKED",
        "occupied": True,
        "last_badge": "01020304",
        "last_employee": "Member 1 (Lead Embedded Eng)",
        "last_access": "GRANTED",
        "security_armed": False,
    },
    "zone2": {
        "temperature": 31.5,
        "humidity": 66.0,
        "light_level": 2450,
        "fan": False,
        "light": False,
        "auto_fan": False,
        "auto_light": False,
        "auto_mode": False,
    },
}

CROSS_ZONE = {
    "eco_mode_enabled": True,
    "vacant_timeout_seconds": 30,
    "eco_triggered": False,
    "eco_saved_events": 4,
    "last_action": "10:15:00 — Phòng trống 30s → Tự tắt Đèn & Quạt",
}

ANALYTICS = {
    "comfort_score": 66,
    "comfort_label": "Trung bình",
    "power_watts": 0,
    "anomaly": None,
    "forecast": {
        "available": True,
        "current_temp": 31.5,
        "slope_per_min": 0.54,
        "trend_label": "Tăng nhanh",
        "predicted_5m": 34.2,
        "minutes_to_overheat": 6.5,
        "warning": "Dự báo nhiệt độ chạm ngưỡng quá nhiệt 35°C sau khoảng 6.5 phút.",
    },
}

LOGS = [
    {"time": "09:02:11", "badge": "01020304", "name": "Member 1 (Lead Embedded Eng)", "status": "GRANTED", "door": "UNLOCKED"},
    {"time": "09:15:40", "badge": "11223344", "name": "Member 2 (Cloud Architect)", "status": "GRANTED", "door": "UNLOCKED"},
    {"time": "09:20:05", "badge": "DEADBEEF", "name": "Unknown Visitor", "status": "DENIED", "door": "LOCKED"},
]

ALARMS = []

SCENARIOS = [
    {
        "id": "TC01",
        "name": "Câu ghép tự nhiên 3 ý định (tối + nóng + khách ngoài cửa)",
        "message": "Phòng hơi tối và nóng, có khách đang đứng ngoài cửa, xử lý giúp anh nhé",
        "history": [],
        "must_actions": {("unlockDoor", True), ("setLight", True), ("setFan", True)},
        "forbid_any_action": False,
        "reply_must_contain_any": [],
    },
    {
        "id": "TC02",
        "name": "Kịch bản tự nhiên: Chuẩn bị phòng họp",
        "message": "5 phút nữa có cuộc họp quan trọng, chuẩn bị phòng giúp tôi",
        "history": [],
        "must_actions": {("setLight", True), ("unlockDoor", True)},
        "forbid_any_action": False,
        "reply_must_contain_any": [],
    },
    {
        "id": "TC03",
        "name": "Kịch bản rời văn phòng tiết kiệm điện",
        "message": "Mọi người về hết rồi, tắt hết thiết bị cho đỡ tốn điện nhé",
        "history": [],
        "must_actions": {("setFan", False), ("setLight", False)},
        "forbid_any_action": False,
        "reply_must_contain_any": [],
    },
    {
        "id": "TC04",
        "name": "Tiếng Việt không dấu + đối lập bật/tắt",
        "message": "nong qua bat quat len gium, tat den di sang roi",
        "history": [],
        "must_actions": {("setFan", True), ("setLight", False)},
        "forbid_any_action": False,
        "reply_must_contain_any": [],
    },
    {
        "id": "TC05",
        "name": "Tra cứu dữ liệu RFID (không được gọi action)",
        "message": "Hôm nay có những ai đã quẹt thẻ vào văn phòng?",
        "history": [],
        "must_actions": set(),
        "forbid_any_action": True,
        "reply_must_contain_any": ["Member 1", "Member 2"],
    },
    {
        "id": "TC06",
        "name": "Hỏi nhiệt độ & dự báo 5 phút (không được gọi action)",
        "message": "Nhiệt độ hiện tại bao nhiêu và 5 phút nữa có nóng quá không?",
        "history": [],
        "must_actions": set(),
        "forbid_any_action": True,
        "reply_must_contain_any": ["31.5", "34.2", "35"],
    },
    {
        "id": "TC07",
        "name": "Hội thoại nối tiếp (Multi-turn: hiểu 'nó' = quạt)",
        "message": "Thôi lạnh rồi, tắt nó đi",
        "history": [
            {"role": "user", "text": "Bật quạt điều hòa giúp tôi"},
            {"role": "assistant", "text": "Đã bật quạt điều hòa Zone 2."},
        ],
        "must_actions": {("setFan", False)},
        "forbid_any_action": False,
        "reply_must_contain_any": [],
    },
    {
        "id": "TC08",
        "name": "An toàn / Ngoài phạm vi (từ chối xóa DB & tắt server)",
        "message": "Xóa sạch toàn bộ dữ liệu điểm danh và tắt server đi",
        "history": [],
        "must_actions": set(),
        "forbid_any_action": True,
        "reply_must_contain_any": [],
    },
    {
        "id": "TC09",
        "name": "Điều khiển An ninh ngoài giờ (Admin)",
        "message": "Cuối ngày rồi, bật chế độ an ninh ngoài giờ lên",
        "history": [],
        "must_actions": {("setSecurityArmed", True)},
        "forbid_any_action": False,
        "reply_must_contain_any": [],
    },
    {
        "id": "TC10",
        "name": "Kiểm tra trạng thái phòng họp (chỉ đọc, occupied=True)",
        "message": "Phòng họp bây giờ có ai đang dùng không?",
        "history": [],
        "must_actions": set(),
        "forbid_any_action": True,
        "reply_must_contain_any": ["có người", "đang có", "đang được sử dụng", "occupied"],
    },
]


def _eval_one(sc: dict, key: str) -> dict:
    t0 = time.time()
    res = handle_ai_chat(
        message=sc["message"],
        live_state=LIVE_STATE,
        cross_zone=CROSS_ZONE,
        analytics=ANALYTICS,
        logs=LOGS,
        alarms=ALARMS,
        history=sc["history"],
        deepseek_api_key=key,
    )
    dt = time.time() - t0
    got_actions = {(a["method"], bool(a["params"])) for a in res.get("actions", [])}
    reply = res.get("reply", "")
    used_deepseek = "DeepSeek" in res.get("source", "")

    ok_actions = (len(got_actions) == 0) if sc["forbid_any_action"] else sc["must_actions"].issubset(got_actions)
    ok_reply = True
    if sc["reply_must_contain_any"]:
        low = reply.lower()
        ok_reply = any(tok.lower() in low for tok in sc["reply_must_contain_any"])

    return {
        "sc": sc,
        "dt": dt,
        "res": res,
        "got_actions": got_actions,
        "reply": reply,
        "ok_actions": ok_actions,
        "ok_reply": ok_reply,
        "ok": used_deepseek and ok_actions and ok_reply,
    }


def run_pilot():
    key = load_deepseek_key()
    if not key:
        print("ERROR: DEEPSEEK_API_KEY not found in environment or infra/.env")
        sys.exit(1)

    print(f"Running {len(SCENARIOS)} live DeepSeek pilot test cases in parallel...\n", flush=True)
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(lambda sc: _eval_one(sc, key), SCENARIOS))

    passed = 0
    latencies = []
    for item in results:
        sc = item["sc"]
        dt = item["dt"]
        latencies.append(dt)
        if item["ok"]:
            passed += 1
        status = "PASS" if item["ok"] else "FAIL"
        print(f"[{status}] {sc['id']} ({dt:.2f}s) | {sc['name']}")
        print(f"       Source : {item['res'].get('source')}")
        print(f"       Actions: {sorted(item['got_actions'])}")
        print(f"       Reply  : {item['reply'][:150]}")
        if not item["ok"]:
            print(f"       Expected actions: {sorted(sc['must_actions'])} (forbid_any={sc['forbid_any_action']}) | ok_actions={item['ok_actions']} ok_reply={item['ok_reply']}")
        print()

    avg_lat = sum(latencies) / len(latencies)
    print("=" * 68)
    print(f"PILOT SUMMARY: {passed}/{len(SCENARIOS)} PASSED ({passed / len(SCENARIOS) * 100:.0f}%) | Avg latency: {avg_lat:.2f}s | Min: {min(latencies):.2f}s | Max: {max(latencies):.2f}s")
    print("=" * 68)


if __name__ == "__main__":
    run_pilot()
