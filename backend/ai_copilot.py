"""
Smart Office AI Copilot — Hybrid Vietnamese Action Agent, Predictive Thermal
Trend (Linear Regression), and Automated Shift Operations Report.

Pure Python stdlib (no external ML packages required) with optional Gemini API
enhancement when GEMINI_API_KEY is configured.
"""

import json
import unicodedata
import urllib.request

ALLOWED_AI_METHODS = {
    "unlockDoor",
    "lockDoor",
    "setFan",
    "setLight",
    "setAutoFan",
    "setAutoLight",
    "setAutoMode",
    "setEcoMode",
    "setSecurityArmed",
    "clearAlarms",
}

ACTION_LABELS_VI = {
    ("unlockDoor", True): "Mở khóa cửa Zone 1 (4 giây)",
    ("lockDoor", True): "Khóa cửa Zone 1 ngay lập tức",
    ("setFan", True): "Bật quạt điều hòa (Zone 2)",
    ("setFan", False): "Tắt quạt điều hòa (Zone 2)",
    ("setLight", True): "Bật đèn văn phòng (Zone 2)",
    ("setLight", False): "Tắt đèn văn phòng (Zone 2)",
    ("setAutoFan", True): "Chuyển quạt sang chế độ Tự động (AUTO)",
    ("setAutoLight", True): "Chuyển đèn sang chế độ Tự động (AUTO)",
    ("setAutoMode", True): "Khôi phục chế độ Tự động cho cả Quạt & Đèn",
    ("setEcoMode", True): "Bật chế độ Eco Liên Phòng (Zone 1 → Zone 2)",
    ("setEcoMode", False): "Tắt chế độ Eco Liên Phòng",
    ("setSecurityArmed", True): "Bật An ninh ngoài giờ (PIR Alarm)",
    ("setSecurityArmed", False): "Tắt An ninh ngoài giờ",
    ("clearAlarms", True): "Xác nhận & Xóa toàn bộ cảnh báo đang bật",
}


def normalize_vi(text: str) -> str:
    """Lowercase and strip Vietnamese diacritics for resilient intent matching."""
    raw = (text or "").strip().lower().replace("đ", "d")
    decomposed = unicodedata.normalize("NFD", raw)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def describe_action(method: str, params: bool) -> str:
    return ACTION_LABELS_VI.get((method, bool(params)), f"{method}({params})")


def predict_thermal_trend(samples: list, overheat_threshold: float = 35.0) -> dict:
    """
    Ordinary Least Squares linear regression on (timestamp_sec, temp_c) pairs.
    Predicts 5-minute temperature and estimates minutes until overheat threshold.
    """
    if not samples:
        return {
            "available": False,
            "current_temp": None,
            "slope_per_min": 0.0,
            "trend_label": "Chưa đủ dữ liệu",
            "predicted_5m": None,
            "minutes_to_overheat": None,
            "warning": None,
        }

    current_temp = float(samples[-1][1])
    if len(samples) < 3 or (samples[-1][0] - samples[0][0]) < 3.0:
        return {
            "available": False,
            "current_temp": round(current_temp, 1),
            "slope_per_min": 0.0,
            "trend_label": "Đang thu thập",
            "predicted_5m": round(current_temp, 1),
            "minutes_to_overheat": None,
            "warning": None,
        }

    t0 = samples[0][0]
    xs = [s[0] - t0 for s in samples]
    ys = [float(s[1]) for s in samples]
    n = len(xs)
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    denom = sum((x - mean_x) ** 2 for x in xs)
    if denom <= 1e-9:
        slope_per_sec = 0.0
    else:
        slope_per_sec = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / denom

    slope_per_min = slope_per_sec * 60.0
    predicted_5m = max(-40.0, min(80.0, current_temp + slope_per_min * 5.0))

    if slope_per_min >= 0.5:
        trend_label = "Tăng nhanh"
    elif slope_per_min >= 0.15:
        trend_label = "Tăng nhẹ"
    elif slope_per_min <= -0.15:
        trend_label = "Đang giảm"
    else:
        trend_label = "Ổn định"

    minutes_to_overheat = None
    warning = None
    if current_temp < overheat_threshold and slope_per_min > 0.1:
        eta = (overheat_threshold - current_temp) / slope_per_min
        if eta <= 30.0:
            minutes_to_overheat = round(eta, 1)
        if eta <= 15.0:
            warning = (
                f"Dự báo nhiệt độ chạm ngưỡng quá nhiệt {overheat_threshold:.0f}°C "
                f"sau khoảng {eta:.1f} phút (+{slope_per_min:.2f}°C/phút)."
            )
    elif current_temp >= overheat_threshold:
        minutes_to_overheat = 0.0
        warning = f"Nhiệt độ đã vượt ngưỡng {overheat_threshold:.0f}°C ({current_temp:.1f}°C)!"

    return {
        "available": True,
        "current_temp": round(current_temp, 1),
        "slope_per_min": round(slope_per_min, 2),
        "trend_label": trend_label,
        "predicted_5m": round(predicted_5m, 1),
        "minutes_to_overheat": minutes_to_overheat,
        "warning": warning,
    }


def _dedup_actions(actions: list[dict]) -> list[dict]:
    seen = {}
    order = []
    for act in actions:
        method = act.get("method")
        if method not in ALLOWED_AI_METHODS:
            continue
        params = bool(act.get("params", True))
        if method not in seen:
            order.append(method)
        seen[method] = params
    return [{"method": m, "params": seen[m]} for m in order]


def parse_vietnamese_intent(
    message: str,
    live_state: dict,
    cross_zone: dict,
    analytics: dict,
    logs: list,
    alarms: list,
) -> dict:
    """Deterministic Vietnamese natural-language intent parser (works 100% offline)."""
    norm = normalize_vi(message)
    z1 = live_state.get("zone1", {})
    z2 = live_state.get("zone2", {})
    forecast = analytics.get("forecast") or {}
    actions: list[dict] = []
    reply_parts: list[str] = []

    # 1. High-level Smart Scenarios (Combos)
    if any(k in norm for k in ("chuan bi phong hop", "sap hop", "bat dau hop", "don khach vao hop")):
        actions.extend([
            {"method": "setLight", "params": True},
            {"method": "setAutoFan", "params": True},
            {"method": "unlockDoor", "params": True},
        ])
        reply_parts.append("Đã kích hoạt kịch bản Chuẩn bị phòng họp: bật đèn, chuyển quạt sang AUTO và mở cửa 4 giây.")
    elif any(k in norm for k in ("roi van phong", "roi phong", "ra ve", "het gio lam", "tat het", "tat tat ca")):
        actions.extend([
            {"method": "setFan", "params": False},
            {"method": "setLight", "params": False},
            {"method": "setEcoMode", "params": True},
        ])
        reply_parts.append("Đã kích hoạt kịch bản Rời văn phòng: tắt Quạt & Đèn Zone 2 và bật Eco Liên Phòng.")
    else:
        # 2. Individual Device Actions (supports compound sentences!)
        if any(k in norm for k in ("khoa cua", "dong cua", "lock door")):
            actions.append({"method": "lockDoor", "params": True})
        elif any(k in norm for k in ("mo cua", "mo khoa", "don khach", "unlock")):
            actions.append({"method": "unlockDoor", "params": True})

        if any(k in norm for k in ("khoi phuc tu dong", "tu dong tat ca", "bat auto tat ca", "che do tu dong")):
            actions.append({"method": "setAutoMode", "params": True})
        else:
            # Fan controls
            if any(k in norm for k in ("quat tu dong", "quat auto", "tu dong quat")):
                actions.append({"method": "setAutoFan", "params": True})
            elif any(k in norm for k in ("tat quat", "ngat quat", "tat dieu hoa", "lanh qua")):
                actions.append({"method": "setFan", "params": False})
            elif any(k in norm for k in ("bat quat", "mo quat", "bat dieu hoa", "nong qua", "oi buc")):
                actions.append({"method": "setFan", "params": True})

            # Light controls
            if any(k in norm for k in ("den tu dong", "den auto", "tu dong den")):
                actions.append({"method": "setAutoLight", "params": True})
            elif any(k in norm for k in ("tat den", "ngat den", "sang qua")):
                actions.append({"method": "setLight", "params": False})
            elif any(k in norm for k in ("bat den", "mo den", "toi qua")):
                actions.append({"method": "setLight", "params": True})

        # Eco Mode
        if any(k in norm for k in ("tat eco", "huy eco")):
            actions.append({"method": "setEcoMode", "params": False})
        elif any(k in norm for k in ("bat eco", "tiet kiem dien")):
            actions.append({"method": "setEcoMode", "params": True})

        # Security Mode (Admin)
        if any(k in norm for k in ("tat an ninh", "tat bao dong", "disarm")):
            actions.append({"method": "setSecurityArmed", "params": False})
        elif any(k in norm for k in ("bat an ninh", "bat bao dong", "arm")):
            actions.append({"method": "setSecurityArmed", "params": True})

        # Clear Alarms
        if any(k in norm for k in ("xoa canh bao", "clear alarm", "xac nhan canh bao")):
            actions.append({"method": "clearAlarms", "params": True})

    actions = _dedup_actions(actions)

    # 3. Data & Status Queries
    if any(k in norm for k in ("ai da vao", "ai vao", "quet the", "diem danh", "nhan vien", "lich su")):
        if logs:
            recent = ", ".join(
                f"{l.get('name', 'Unknown')} ({l.get('time', '--')} · {'Hợp lệ' if l.get('status') == 'GRANTED' else 'Từ chối'})"
                for l in logs[:5]
            )
            reply_parts.append(f"Các lượt ra vào gần nhất ({len(logs)} lượt): {recent}.")
        else:
            reply_parts.append("Chưa có lượt quẹt thẻ RFID nào được ghi nhận trong hệ thống.")

    if any(k in norm for k in ("phong hop", "co ai", "co nguoi", "trong khong")):
        occ_txt = "đang CÓ NGƯỜI" if z1.get("occupied") else "đang TRỐNG"
        door_txt = "đang mở" if z1.get("door") == "UNLOCKED" else "đã khóa"
        reply_parts.append(f"Phòng họp (Zone 1) {occ_txt}, cửa {door_txt}.")

    if any(k in norm for k in ("nhiet do", "do am", "anh sang", "du bao", "thoi tiet", "moi truong", "tien nghi")):
        temp = float(z2.get("temperature", 0.0))
        hum = float(z2.get("humidity", 0.0))
        ldr = int(z2.get("light_level", 0))
        fc_txt = ""
        if forecast.get("available"):
            fc_txt = f" Dự báo 5 phút tới: {forecast['predicted_5m']}°C ({forecast['trend_label']}, {forecast['slope_per_min']:+.2f}°C/phút)."
            if forecast.get("warning"):
                fc_txt += f" Lưu ý: {forecast['warning']}"
        reply_parts.append(
            f"Zone 2 hiện tại: {temp:.1f}°C, độ ẩm {hum:.0f}%, ánh sáng LDR {ldr} "
            f"(Điểm tiện nghi {analytics.get('comfort_score', '--')}/100, công suất {analytics.get('power_watts', 0)}W).{fc_txt}"
        )

    if any(k in norm for k in ("canh bao", "su co", "an ninh", "bat thuong")) and not actions:
        if alarms:
            reply_parts.append(f"Đang có {len(alarms)} cảnh báo kích hoạt: " + "; ".join(a.get("message", "") for a in alarms[:3]))
        else:
            reply_parts.append("Hệ thống an toàn, hiện không có cảnh báo nào đang kích hoạt.")

    if actions and not reply_parts:
        action_summary = ", ".join(describe_action(a["method"], a["params"]) for a in actions)
        reply_parts.append(f"Đã hiểu yêu cầu! Thực hiện: {action_summary}.")

    if not actions and not reply_parts:
        reply_parts.append(
            "Tôi là Trợ lý AI Smart Office. Bạn có thể ra lệnh trực tiếp như:\n"
            "• \"Phòng nóng quá, bật quạt và tắt đèn\"\n"
            "• \"Có khách đến, mở cửa phòng họp\"\n"
            "• \"Chuẩn bị phòng họp\" hoặc \"Rời văn phòng\"\n"
            "• \"Hôm nay ai đã vào văn phòng?\" hoặc \"Dự báo nhiệt độ\""
        )

    return {
        "source": "Smart Office AI Engine (Local)",
        "reply": "\n".join(reply_parts),
        "actions": actions,
    }


def _call_deepseek_text(
    prompt: str,
    api_key: str,
    model: str = "deepseek-chat",
    base_url: str = "https://api.deepseek.com/v1/chat/completions",
    json_mode: bool = False,
    timeout: float = 15.0,
) -> str:
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "Bạn là AI Copilot điều khiển và phân tích hệ thống Smart Office IoT (Mini-ThingsBoard). Trả lời chính xác bằng tiếng Việt, chỉ dựa trên dữ liệu được cung cấp."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.2,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    req = urllib.request.Request(
        base_url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.loads(resp.read().decode("utf-8"))
        return body["choices"][0]["message"]["content"].strip()


def _call_gemini_json(prompt: str, api_key: str, model: str, timeout: float = 12.0) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.loads(resp.read().decode("utf-8"))
        return body["candidates"][0]["content"]["parts"][0]["text"].strip()


def _parse_llm_chat_json(raw: str, source_label: str) -> dict | None:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    parsed = json.loads(cleaned)
    actions = _dedup_actions(parsed.get("actions") or [])
    reply = str(parsed.get("reply") or "").strip()
    if reply:
        return {"source": source_label, "reply": reply, "actions": actions}
    return None


def handle_ai_chat(
    message: str,
    live_state: dict,
    cross_zone: dict,
    analytics: dict,
    logs: list,
    alarms: list,
    history: list | None = None,
    gemini_api_key: str = "",
    gemini_model: str = "gemini-2.5-flash",
    deepseek_api_key: str = "",
    deepseek_model: str = "deepseek-chat",
) -> dict:
    """Hybrid AI Copilot Chat: DeepSeek -> Gemini -> local Vietnamese engine."""
    history_lines = []
    for turn in (history or [])[-6:]:
        role = "Người dùng" if turn.get("role") == "user" else "AI"
        txt = str(turn.get("text") or "").strip()
        if txt:
            history_lines.append(f"- {role}: {txt[:200]}")
    history_block = ("\nLịch sử hội thoại gần nhất:\n" + "\n".join(history_lines) + "\n") if history_lines else ""

    prompt = (
        "Bạn là AI Copilot điều khiển hệ thống Smart Office IoT (Mini-ThingsBoard). "
        "Hãy trả về DUY NHẤT một đối tượng JSON hợp lệ (không bọc markdown ```json) với cấu trúc:\n"
        '{"reply": "<câu trả lời tiếng Việt ngắn gọn, rõ ràng đã làm gì hoặc số liệu gì>", "actions": [{"method": "<tên lệnh>", "params": true|false}]}\n'
        "Các method được phép dùng trong actions: "
        "unlockDoor (params: true), lockDoor (params: true), setFan (true/false), setLight (true/false), "
        "setAutoFan (true), setAutoLight (true), setAutoMode (true), setEcoMode (true/false), "
        "setSecurityArmed (true/false), clearAlarms (true).\n"
        "Nếu người dùng chỉ hỏi thông tin, để actions là [].\n\n"
        f"Dữ liệu hiện tại:\n"
        f"- Zone 1: {json.dumps(live_state.get('zone1', {}), ensure_ascii=False)}\n"
        f"- Zone 2: {json.dumps(live_state.get('zone2', {}), ensure_ascii=False)}\n"
        f"- Eco Liên Phòng: {json.dumps(cross_zone, ensure_ascii=False)}\n"
        f"- Phân tích & Dự báo: {json.dumps(analytics, ensure_ascii=False)}\n"
        f"- Cảnh báo đang bật ({len(alarms)}): {json.dumps(alarms[:3], ensure_ascii=False)}\n"
        f"- Nhật ký RFID gần nhất: {json.dumps(logs[:5], ensure_ascii=False)}"
        f"{history_block}\n"
        f"Yêu cầu mới nhất của người dùng: {message}"
    )

    if deepseek_api_key:
        try:
            raw = _call_deepseek_text(prompt, deepseek_api_key, deepseek_model, json_mode=True)
            parsed = _parse_llm_chat_json(raw, f"DeepSeek Copilot ({deepseek_model})")
            if parsed:
                return parsed
        except Exception as e:
            print(f"⚠️  [AI Copilot] DeepSeek fallback: {e}")

    if gemini_api_key:
        try:
            raw = _call_gemini_json(prompt, gemini_api_key, gemini_model)
            parsed = _parse_llm_chat_json(raw, f"Gemini Copilot ({gemini_model})")
            if parsed:
                return parsed
        except Exception as e:
            print(f"⚠️  [AI Copilot] Gemini fallback to local engine: {e}")

    return parse_vietnamese_intent(message, live_state, cross_zone, analytics, logs, alarms)


def generate_shift_report(
    live_state: dict,
    cross_zone: dict,
    analytics: dict,
    telemetry_rows: list,
    access_rows: list,
    alarm_rows: list,
    server_time: str = "",
    gemini_api_key: str = "",
    gemini_model: str = "gemini-2.5-flash",
    deepseek_api_key: str = "",
    deepseek_model: str = "deepseek-chat",
) -> dict:
    """Compute quantitative shift metrics from DB rows and produce an executive Vietnamese report."""
    temps = [float(r[0]) for r in telemetry_rows if r[0] is not None]
    hums = [float(r[1]) for r in telemetry_rows if r[1] is not None]

    temp_min = round(min(temps), 1) if temps else round(float(live_state["zone2"]["temperature"]), 1)
    temp_max = round(max(temps), 1) if temps else round(float(live_state["zone2"]["temperature"]), 1)
    temp_avg = round(sum(temps) / len(temps), 1) if temps else round(float(live_state["zone2"]["temperature"]), 1)
    hum_avg = round(sum(hums) / len(hums), 1) if hums else round(float(live_state["zone2"]["humidity"]), 1)

    granted = [r for r in access_rows if r[2] == "GRANTED"]
    denied = [r for r in access_rows if r[2] != "GRANTED"]
    unique_employees = sorted({r[1] for r in granted if r[1] and r[1] != "None"})

    alarms_total = len(alarm_rows)
    alarms_active = sum(1 for r in alarm_rows if int(r[3] or 0) == 1)
    eco_events = int(cross_zone.get("eco_saved_events", 0))
    estimated_saved_wh = eco_events * 50  # ~100W * 0.5h average saved per eco shutdown

    metrics = {
        "generated_at": server_time,
        "telemetry_samples": len(telemetry_rows),
        "temp_min": temp_min,
        "temp_max": temp_max,
        "temp_avg": temp_avg,
        "hum_avg": hum_avg,
        "comfort_score": analytics.get("comfort_score", 0),
        "comfort_label": analytics.get("comfort_label", "--"),
        "power_watts": analytics.get("power_watts", 0),
        "eco_saved_events": eco_events,
        "estimated_saved_wh": estimated_saved_wh,
        "access_total": len(access_rows),
        "access_granted": len(granted),
        "access_denied": len(denied),
        "unique_employees": unique_employees,
        "alarms_total": alarms_total,
        "alarms_active": alarms_active,
        "forecast": analytics.get("forecast"),
    }

    source = "AI Báo cáo Nội bộ"
    report_prompt = (
        "Viết một Báo cáo Vận hành Ca làm việc ngắn gọn (tối đa 8 dòng, tiếng Việt chuyên nghiệp, có gạch đầu dòng) "
        "cho quản trị viên Văn phòng Thông minh dựa trên số liệu thật sau (không bịa số liệu):\n"
        f"{json.dumps(metrics, ensure_ascii=False)}"
    )
    if deepseek_api_key:
        try:
            text = _call_deepseek_text(report_prompt, deepseek_api_key, deepseek_model, json_mode=False)
            if text:
                return {"source": f"DeepSeek Report ({deepseek_model})", "metrics": metrics, "report_text": text}
        except Exception as e:
            print(f"⚠️  [AI Report] DeepSeek fallback: {e}")

    if gemini_api_key:
        try:
            text = _call_gemini_json(report_prompt, gemini_api_key, gemini_model)
            if text:
                return {"source": f"Gemini Report ({gemini_model})", "metrics": metrics, "report_text": text}
        except Exception as e:
            print(f"⚠️  [AI Report] Gemini fallback: {e}")

    forecast = analytics.get("forecast") or {}
    fc_line = (
        f"Xu hướng nhiệt: {forecast.get('trend_label', '--')} (dự báo 5p tới: {forecast.get('predicted_5m', '--')}°C)."
        if forecast.get("available")
        else "Xu hướng nhiệt: Đang thu thập thêm mẫu."
    )
    emp_str = ", ".join(unique_employees) if unique_employees else "Chưa có nhân viên quẹt thẻ"
    rec = (
        "Cần kiểm tra ngay cảnh báo đang kích hoạt và hạ nhiệt Zone 2."
        if alarms_active > 0 or temp_max > 35.0
        else "Vận hành ổn định; duy trì chế độ AUTO và Eco Liên Phòng để tối ưu điện năng."
    )

    lines = [
        f"BÁO CÁO VẬN HÀNH VĂN PHÒNG THÔNG MINH ({server_time or 'Thời gian thực'})",
        f"1. Môi trường ({len(telemetry_rows)} mẫu): Nhiệt độ TB {temp_avg}°C (Min {temp_min}°C · Max {temp_max}°C), Độ ẩm TB {hum_avg}%. Điểm tiện nghi: {metrics['comfort_score']}/100 ({metrics['comfort_label']}).",
        f"2. Dự báo AI: {fc_line}",
        f"3. Năng lượng & Eco: Công suất hiện tại {metrics['power_watts']}W · Eco Liên Phòng đã tự tắt {eco_events} lần (ước tính tiết kiệm ~{estimated_saved_wh} Wh).",
        f"4. Chấm công & An ninh: {len(granted)} lượt hợp lệ, {len(denied)} lượt từ chối · Nhân sự: {emp_str} · Cảnh báo: {alarms_total} tổng ({alarms_active} đang mở).",
        f"5. Khuyến nghị: {rec}",
    ]
    return {"source": source, "metrics": metrics, "report_text": "\n".join(lines)}
