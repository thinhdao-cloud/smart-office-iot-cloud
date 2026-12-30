import io
import json
import math
import os
import struct
import threading
import tkinter as tk
from tkinter import messagebox
import urllib.error
import urllib.request
import wave
import webbrowser
from pathlib import Path


def _build_siren_wav() -> bytes:
    sample_rate = 22050
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for freq in (1100, 750, 1100, 750):
            for i in range(int(sample_rate * 0.18)):
                sample = int(28000 * math.sin(2 * math.pi * freq * i / sample_rate))
                frames += struct.pack("<h", sample)
        wf.writeframes(frames)
    return buf.getvalue()


SIREN_WAV = _build_siren_wav()

try:
    import winsound
except ImportError:
    winsound = None

try:
    from winotify import Notification, audio
    HAS_WINOTIFY = True
except ImportError:
    HAS_WINOTIFY = False

DEFAULT_API_BASE = "https://smart-office-iot-cloud.onrender.com"
CONFIG_PATH = Path.home() / ".smartoffice_desktop.json"

THEMES = {
    "light": {
        "bg": "#FFFFFF",
        "surface": "#F5F5F7",
        "surface_raised": "#EBEBED",
        "card": "#FFFFFF",
        "ink": "#000000",
        "body": "#1D1D1F",
        "muted": "#6E6E73",
        "faint": "#86868B",
        "border": "#D2D2D7",
        "primary": "#0071E3",
        "on_primary": "#FFFFFF",
        "warm": "#B64400",
        "ok": "#1E7E34",
        "danger": "#C92A2A",
        "alarm_bg": "#FFF2F0",
        "alarm_border": "#F2B8B5",
    },
    "dark": {
        "bg": "#090F16",
        "surface": "#181D24",
        "surface_raised": "#242930",
        "card": "#111720",
        "ink": "#F5F9FE",
        "body": "#E5EAF0",
        "muted": "#9BA0A6",
        "faint": "#6E757D",
        "border": "#30353B",
        "primary": "#007BF7",
        "on_primary": "#FFFFFF",
        "warm": "#FF8A4C",
        "ok": "#34C759",
        "danger": "#FF5C5C",
        "alarm_bg": "#2A1618",
        "alarm_border": "#6E2B30",
    },
}


def normalize_url(url: str) -> str:
    return (url or "").strip().rstrip("/")


def load_config(config_path: Path = CONFIG_PATH) -> dict:
    """Load persisted desktop settings, falling back to environment variables."""
    api_base = normalize_url(os.environ.get("SMART_OFFICE_API_URL", DEFAULT_API_BASE))
    api_key = os.environ.get("SMART_OFFICE_API_KEY", "")
    theme = "light"
    if config_path.exists():
        try:
            saved = json.loads(config_path.read_text(encoding="utf-8"))
            if saved.get("api_base"):
                api_base = normalize_url(saved["api_base"])
            if saved.get("api_key"):
                api_key = saved["api_key"]
            if saved.get("theme") in THEMES:
                theme = saved["theme"]
        except Exception:
            pass
    return {"api_base": api_base or DEFAULT_API_BASE, "api_key": api_key, "theme": theme}


def save_config(api_base: str, api_key: str, config_path: Path = CONFIG_PATH, theme: str = "light") -> None:
    payload = {
        "api_base": normalize_url(api_base) or DEFAULT_API_BASE,
        "api_key": (api_key or "").strip(),
        "theme": theme if theme in THEMES else "light",
    }
    config_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


class SmartOfficeApiClient:
    """Lightweight stdlib HTTP client for Mini-ThingsBoard REST API."""

    def __init__(self, api_base: str, api_key: str = ""):
        self.api_base = normalize_url(api_base) or DEFAULT_API_BASE
        self.api_key = (api_key or "").strip()

    def _headers(self, json_body: bool = False) -> dict:
        headers = {}
        if json_body:
            headers["Content-Type"] = "application/json"
        if self.api_key:
            headers["X-API-Key"] = self.api_key
        return headers

    def get_latest_telemetry(self, timeout: float = 3.0) -> dict:
        req = urllib.request.Request(f"{self.api_base}/api/telemetry/latest", method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def check_health(self, timeout: float = 3.0) -> tuple[bool, str]:
        try:
            req = urllib.request.Request(f"{self.api_base}/api/health", method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8")
                return resp.status == 200, f"HTTP {resp.status}: {body}"
        except urllib.error.HTTPError as e:
            return False, f"HTTP {e.code}: {e.reason}"
        except Exception as e:
            return False, str(e)

    def send_rpc(self, method: str, params, timeout: float = 3.0) -> tuple[bool, int, str]:
        data = json.dumps({"method": method, "params": params}).encode("utf-8")
        req = urllib.request.Request(
            f"{self.api_base}/api/rpc",
            data=data,
            headers=self._headers(json_body=True),
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return True, resp.status, "OK"
        except urllib.error.HTTPError as e:
            return False, e.code, e.reason
        except Exception as e:
            return False, 0, str(e)

    def clear_alarms(self, timeout: float = 3.0) -> tuple[bool, int, str]:
        req = urllib.request.Request(
            f"{self.api_base}/api/alarms/clear",
            headers=self._headers(json_body=False),
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return True, resp.status, "OK"
        except urllib.error.HTTPError as e:
            return False, e.code, e.reason
        except Exception as e:
            return False, 0, str(e)

    def get_ai_insights(self, timeout: float = 12.0) -> tuple[bool, dict]:
        req = urllib.request.Request(f"{self.api_base}/api/ai/insights", method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return True, json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            return False, {"source": "Lỗi kết nối", "summary": str(e)}

    def send_ai_chat(self, message: str, history: list | None = None, timeout: float = 12.0) -> tuple[bool, int, dict]:
        data = json.dumps({"message": message, "history": history or []}).encode("utf-8")
        req = urllib.request.Request(
            f"{self.api_base}/api/ai/chat",
            data=data,
            headers=self._headers(json_body=True),
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return True, resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return False, e.code, {"source": f"HTTP {e.code}", "reply": e.reason, "executed_actions": []}
        except Exception as e:
            return False, 0, {"source": "Lỗi kết nối", "reply": str(e), "executed_actions": []}


class SmartOfficeDesktopApp:
    """User-focused Apple-style Desktop Companion for Smart Office IoT."""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Smart Office — Ứng dụng Nhân viên (Desktop)")
        self.root.geometry("980x610")
        self.root.minsize(920, 560)

        cfg = load_config()
        self.client = SmartOfficeApiClient(cfg["api_base"], cfg["api_key"])
        self.theme_name = cfg.get("theme", "light")
        self.last_alarm_id = None
        self._poll_in_flight = False
        self._latest_data = None
        self._ai_history = []

        self._build_ui()
        self._apply_theme()
        self.root.after(150, self._schedule_poll)

    @property
    def c(self) -> dict:
        return THEMES[self.theme_name]

    def _build_ui(self):
        # 1. Top Navigation Bar (44px Apple style)
        self.nav = tk.Frame(self.root, height=48, padx=16, pady=8)
        self.nav.pack(fill="x")

        self.nav_left = tk.Frame(self.nav)
        self.nav_left.pack(side="left")
        self.live_dot = tk.Label(self.nav_left, text="●", font=("Segoe UI", 10))
        self.live_dot.pack(side="left", padx=(0, 6))
        self.brand_lbl = tk.Label(self.nav_left, text="Smart Office", font=("Segoe UI", 13, "bold"))
        self.brand_lbl.pack(side="left")
        self.brand_sub = tk.Label(self.nav_left, text="  ·  Ứng dụng Điều khiển Nhân viên", font=("Segoe UI", 10))
        self.brand_sub.pack(side="left")

        self.nav_right = tk.Frame(self.nav)
        self.nav_right.pack(side="right")
        self.sync_lbl = tk.Label(self.nav_right, text="Đồng bộ: --", font=("Consolas", 9))
        self.sync_lbl.pack(side="left", padx=(0, 10))

        self.btn_web = tk.Button(
            self.nav_right, text="Web Admin", font=("Segoe UI", 9, "bold"),
            relief="flat", bd=0, padx=10, pady=4, cursor="hand2",
            command=lambda: webbrowser.open(self.client.api_base),
        )
        self.btn_web.pack(side="left", padx=(0, 6))

        self.btn_theme = tk.Button(
            self.nav_right, text="Chế độ tối", font=("Segoe UI", 9, "bold"),
            relief="flat", bd=0, padx=10, pady=4, cursor="hand2",
            command=self._toggle_theme,
        )
        self.btn_theme.pack(side="left", padx=(0, 6))

        self.btn_settings = tk.Button(
            self.nav_right, text="Cài đặt", font=("Segoe UI", 9, "bold"),
            relief="flat", bd=0, padx=12, pady=4, cursor="hand2",
            command=self._open_settings_dialog,
        )
        self.btn_settings.pack(side="left")

        self.nav_divider = tk.Frame(self.root, height=1)
        self.nav_divider.pack(fill="x")

        # Main workspace container
        self.main = tk.Frame(self.root, padx=16, pady=12)
        self.main.pack(fill="both", expand=True)

        # 2. Compact Alarm Banner (hidden by default)
        self.alarm_frame = tk.Frame(self.main, padx=12, pady=8, highlightthickness=1)
        self.alarm_row = tk.Frame(self.alarm_frame)
        self.alarm_row.pack(fill="x")
        self.alarm_lbl = tk.Label(self.alarm_row, text="", font=("Segoe UI", 9, "bold"), anchor="w", justify="left")
        self.alarm_lbl.pack(side="left", fill="x", expand=True)
        self.btn_clear_alarm = tk.Button(
            self.alarm_row, text="Xác nhận & Xóa", font=("Segoe UI", 9, "bold"),
            relief="flat", bd=0, padx=10, pady=3, cursor="hand2",
            command=self._clear_alarms,
        )
        self.btn_clear_alarm.pack(side="right", padx=(8, 0))

        # 3. Smart Bar (Comfort + Power + Eco Status + AI Assistant)
        self.smart_bar = tk.Frame(self.main, padx=14, pady=8, highlightthickness=1)
        self.smart_bar.pack(fill="x", pady=(0, 12))

        self.smart_left = tk.Frame(self.smart_bar)
        self.smart_left.pack(side="left", fill="x", expand=True)
        self.lbl_comfort = tk.Label(self.smart_left, text="Tiện nghi: --/100", font=("Segoe UI", 10, "bold"))
        self.lbl_comfort.pack(side="left", padx=(0, 12))
        self.lbl_forecast = tk.Label(self.smart_left, text="Dự báo 5p: --", font=("Segoe UI", 9, "bold"))
        self.lbl_forecast.pack(side="left", padx=(0, 12))
        self.lbl_power = tk.Label(self.smart_left, text="Công suất: -- W", font=("Segoe UI", 9))
        self.lbl_power.pack(side="left", padx=(0, 12))
        self.lbl_eco = tk.Label(self.smart_left, text="Eco: --", font=("Segoe UI", 9))
        self.lbl_eco.pack(side="left")

        self.btn_ai = tk.Button(
            self.smart_bar, text="AI Copilot", font=("Segoe UI", 9, "bold"),
            relief="flat", bd=0, padx=14, pady=5, cursor="hand2",
            command=self._toggle_ai_box,
        )
        self.btn_ai.pack(side="right")

        # Optional collapsible AI Copilot Chat drawer
        self.ai_box = tk.Frame(self.main, padx=14, pady=10, highlightthickness=1)
        self.ai_head = tk.Frame(self.ai_box)
        self.ai_head.pack(fill="x", pady=(0, 6))
        self.ai_src_lbl = tk.Label(self.ai_head, text="AI Copilot — Ra lệnh & Hỏi đáp tiếng Việt", font=("Segoe UI", 9, "bold"))
        self.ai_src_lbl.pack(side="left")
        self.btn_ai_close = tk.Button(
            self.ai_head, text="Đóng", font=("Segoe UI", 8, "bold"),
            relief="flat", bd=0, padx=8, pady=2, cursor="hand2",
            command=lambda: self.ai_box.pack_forget(),
        )
        self.btn_ai_close.pack(side="right")
        self.btn_ai_clear = tk.Button(
            self.ai_head, text="Xóa lịch sử", font=("Segoe UI", 8, "bold"),
            relief="flat", bd=0, padx=8, pady=2, cursor="hand2",
            command=self._clear_ai_history,
        )
        self.btn_ai_clear.pack(side="right", padx=(0, 6))

        self.ai_log = tk.Text(
            self.ai_box, height=6, wrap="word", font=("Segoe UI", 9),
            relief="flat", bd=0, padx=8, pady=6, state="disabled",
        )
        self.ai_log.pack(fill="x", pady=(0, 6))
        self._append_ai_log("AI Copilot", "Sẵn sàng! Bấm kịch bản nhanh hoặc nhập lệnh tiếng Việt bên dưới.", "bot")

        self.ai_chips_row = tk.Frame(self.ai_box)
        self.ai_chips_row.pack(fill="x", pady=(0, 6))
        self.ai_chip_btns = []
        for label, prompt in (
            ("Chuẩn bị phòng họp", "Chuẩn bị phòng họp"),
            ("Mở cửa đón khách", "Có khách đến, mở cửa giúp tôi"),
            ("Rời phòng · Tiết kiệm điện", "Rời văn phòng, tiết kiệm điện"),
            ("Dự báo nhiệt độ", "Dự báo nhiệt độ hiện tại thế nào?"),
        ):
            b = tk.Button(
                self.ai_chips_row, text=label, font=("Segoe UI", 8),
                relief="flat", bd=0, padx=8, pady=2, cursor="hand2",
                command=lambda p=prompt: self._send_ai_chat(p),
            )
            b.pack(side="left", padx=(0, 6))
            self.ai_chip_btns.append(b)

        self.ai_input_row = tk.Frame(self.ai_box)
        self.ai_input_row.pack(fill="x")
        self.ai_entry_var = tk.StringVar()
        self.ai_entry = tk.Entry(self.ai_input_row, textvariable=self.ai_entry_var, font=("Segoe UI", 9), relief="flat")
        self.ai_entry.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 6))
        self.ai_entry.bind("<Return>", lambda _e: self._send_ai_chat())
        self.btn_ai_send = tk.Button(
            self.ai_input_row, text="Gửi lệnh", font=("Segoe UI", 9, "bold"),
            relief="flat", bd=0, padx=12, pady=4, cursor="hand2",
            command=self._send_ai_chat,
        )
        self.btn_ai_send.pack(side="right")

        # 4. Two-Zone Side-by-Side Workspace (1 single frame!)
        self.zones = tk.Frame(self.main)
        self.zones.pack(fill="both", expand=True)
        self.zones.columnconfigure(0, weight=10, uniform="z")
        self.zones.columnconfigure(1, weight=12, uniform="z")
        self.zones.rowconfigure(0, weight=1)

        # --- LEFT: ZONE 1 (Meeting Room & Entrance) ---
        self.z1_panel = tk.Frame(self.zones, padx=14, pady=14, highlightthickness=1)
        self.z1_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        self.z1_eyebrow = tk.Label(self.z1_panel, text="ZONE 1 · ESP32-S3", font=("Segoe UI", 8, "bold"), anchor="w")
        self.z1_eyebrow.pack(fill="x")
        self.z1_title = tk.Label(self.z1_panel, text="Lối vào & Phòng họp", font=("Segoe UI", 14, "bold"), anchor="w")
        self.z1_title.pack(fill="x")
        self.z1_mods = tk.Label(
            self.z1_panel,
            text="RFID MFRC522 · Khóa Servo · PIR · OLED · Buzzer",
            font=("Segoe UI", 9), anchor="w",
        )
        self.z1_mods.pack(fill="x", pady=(2, 12))

        # Zone 1 Card: PIR Meeting Room
        self.card_pir = tk.Frame(self.z1_panel, padx=12, pady=10, highlightthickness=1)
        self.card_pir.pack(fill="x", pady=(0, 10))
        self.lbl_pir_k = tk.Label(self.card_pir, text="TRẠNG THÁI PHÒNG HỌP (PIR)", font=("Segoe UI", 8, "bold"), anchor="w")
        self.lbl_pir_k.pack(fill="x")
        self.lbl_pir_v = tk.Label(self.card_pir, text="Phòng trống", font=("Segoe UI", 16, "bold"), anchor="w")
        self.lbl_pir_v.pack(fill="x", pady=(2, 0))

        # Zone 1 Card: Door & Remote Unlock
        self.card_door = tk.Frame(self.z1_panel, padx=12, pady=10, highlightthickness=1)
        self.card_door.pack(fill="x", pady=(0, 10))
        self.lbl_door_k = tk.Label(self.card_door, text="CỬA RA VÀO (RFID · SERVO)", font=("Segoe UI", 8, "bold"), anchor="w")
        self.lbl_door_k.pack(fill="x")
        self.lbl_door_v = tk.Label(self.card_door, text="Đã khóa", font=("Segoe UI", 16, "bold"), anchor="w")
        self.lbl_door_v.pack(fill="x", pady=(2, 2))
        self.lbl_last_emp = tk.Label(self.card_door, text="Quẹt gần nhất: Chưa có", font=("Segoe UI", 9), anchor="w")
        self.lbl_last_emp.pack(fill="x", pady=(0, 10))

        self.door_btns = tk.Frame(self.card_door)
        self.door_btns.pack(fill="x")
        self.btn_unlock = tk.Button(
            self.door_btns, text="Mở cửa (4s)", font=("Segoe UI", 9, "bold"),
            relief="flat", bd=0, pady=8, cursor="hand2",
            command=lambda: self._send_rpc("unlockDoor", True),
        )
        self.btn_unlock.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.btn_lock = tk.Button(
            self.door_btns, text="Khóa cửa ngay", font=("Segoe UI", 9, "bold"),
            relief="flat", bd=0, pady=8, cursor="hand2",
            command=lambda: self._send_rpc("lockDoor", True),
        )
        self.btn_lock.pack(side="left", fill="x", expand=True, padx=(4, 0))

        # Zone 1 Card: After-hours Security status + quick toggle
        self.card_sec = tk.Frame(self.z1_panel, padx=12, pady=10, highlightthickness=1)
        self.card_sec.pack(fill="x")
        self.sec_top = tk.Frame(self.card_sec)
        self.sec_top.pack(fill="x", pady=(0, 8))
        self.lbl_sec_k = tk.Label(self.sec_top, text="AN NINH NGOÀI GIỜ (PIR)", font=("Segoe UI", 8, "bold"))
        self.lbl_sec_k.pack(side="left")
        self.lbl_sec_v = tk.Label(self.sec_top, text="Đang tắt", font=("Segoe UI", 10, "bold"))
        self.lbl_sec_v.pack(side="right")

        self.sec_btns = tk.Frame(self.card_sec)
        self.sec_btns.pack(fill="x")
        self.btn_arm = tk.Button(
            self.sec_btns, text="Bật báo động", font=("Segoe UI", 9, "bold"),
            relief="flat", bd=0, pady=6, cursor="hand2",
            command=lambda: self._send_rpc("setSecurityArmed", True),
        )
        self.btn_arm.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.btn_disarm = tk.Button(
            self.sec_btns, text="Tắt", font=("Segoe UI", 9, "bold"),
            relief="flat", bd=0, pady=6, cursor="hand2",
            command=lambda: self._send_rpc("setSecurityArmed", False),
        )
        self.btn_disarm.pack(side="left", fill="x", expand=True, padx=(4, 0))

        # --- RIGHT: ZONE 2 (Workspace Sensors & Actuators) ---
        self.z2_panel = tk.Frame(self.zones, padx=14, pady=14, highlightthickness=1)
        self.z2_panel.grid(row=0, column=1, sticky="nsew", padx=(8, 0))

        self.z2_head = tk.Frame(self.z2_panel)
        self.z2_head.pack(fill="x")
        self.z2_head_left = tk.Frame(self.z2_head)
        self.z2_head_left.pack(side="left", fill="x", expand=True)
        self.z2_eyebrow = tk.Label(self.z2_head_left, text="ZONE 2 · ESP32-S3", font=("Segoe UI", 8, "bold"), anchor="w")
        self.z2_eyebrow.pack(fill="x")
        self.z2_title = tk.Label(self.z2_head_left, text="Không gian Làm việc", font=("Segoe UI", 14, "bold"), anchor="w")
        self.z2_title.pack(fill="x")

        self.btn_auto_all = tk.Button(
            self.z2_head, text="Tự động tất cả", font=("Segoe UI", 9, "bold"),
            relief="flat", bd=0, padx=10, pady=5, cursor="hand2",
            command=lambda: self._send_rpc("setAutoMode", True),
        )
        self.btn_auto_all.pack(side="right", anchor="n")

        self.z2_mods = tk.Label(
            self.z2_panel,
            text="DHT22 (Nhiệt/Ẩm) · LDR Ánh sáng · Relay Quạt · Relay Đèn",
            font=("Segoe UI", 9), anchor="w",
        )
        self.z2_mods.pack(fill="x", pady=(2, 12))

        # 3 Sensor Cards Row
        self.sensors_row = tk.Frame(self.z2_panel)
        self.sensors_row.pack(fill="x", pady=(0, 12))
        for col in range(3):
            self.sensors_row.columnconfigure(col, weight=1, uniform="s")

        self.card_temp, self.lbl_temp_k, self.lbl_temp_v, self.lbl_temp_sub = self._make_sensor_card(
            self.sensors_row, 0, "NHIỆT ĐỘ · DHT22", "-- °C", ">28°C quạt · >35°C báo"
        )
        self.card_hum, self.lbl_hum_k, self.lbl_hum_v, self.lbl_hum_sub = self._make_sensor_card(
            self.sensors_row, 1, "ĐỘ ẨM · DHT22", "-- %", "Cảm biến GPIO 4"
        )
        self.card_ldr, self.lbl_ldr_k, self.lbl_ldr_v, self.lbl_ldr_sub = self._make_sensor_card(
            self.sensors_row, 2, "ÁNH SÁNG · LDR", "--", ">2000 tự bật đèn"
        )

        # Actuator Card: Fan
        self.card_fan = tk.Frame(self.z2_panel, padx=12, pady=12, highlightthickness=1)
        self.card_fan.pack(fill="x", pady=(0, 10))
        self.fan_top = tk.Frame(self.card_fan)
        self.fan_top.pack(fill="x", pady=(0, 8))
        self.lbl_fan_k = tk.Label(self.fan_top, text="QUẠT ĐIỀU HÒA (RELAY GPIO 7)", font=("Segoe UI", 8, "bold"))
        self.lbl_fan_k.pack(side="left")
        self.lbl_fan_v = tk.Label(self.fan_top, text="Đang tắt · AUTO", font=("Segoe UI", 10, "bold"))
        self.lbl_fan_v.pack(side="right")

        self.fan_btns = tk.Frame(self.card_fan)
        self.fan_btns.pack(fill="x")
        self.btn_fan_on = tk.Button(self.fan_btns, text="Bật", font=("Segoe UI", 9, "bold"), relief="flat", bd=0, pady=6, cursor="hand2", command=lambda: self._send_rpc("setFan", True))
        self.btn_fan_off = tk.Button(self.fan_btns, text="Tắt", font=("Segoe UI", 9, "bold"), relief="flat", bd=0, pady=6, cursor="hand2", command=lambda: self._send_rpc("setFan", False))
        self.btn_fan_auto = tk.Button(self.fan_btns, text="Tự động", font=("Segoe UI", 9, "bold"), relief="flat", bd=0, pady=6, cursor="hand2", command=lambda: self._send_rpc("setAutoFan", True))
        self.btn_fan_on.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.btn_fan_off.pack(side="left", fill="x", expand=True, padx=4)
        self.btn_fan_auto.pack(side="left", fill="x", expand=True, padx=(4, 0))

        # Actuator Card: Light
        self.card_light = tk.Frame(self.z2_panel, padx=12, pady=12, highlightthickness=1)
        self.card_light.pack(fill="x")
        self.light_top = tk.Frame(self.card_light)
        self.light_top.pack(fill="x", pady=(0, 8))
        self.lbl_light_k = tk.Label(self.light_top, text="ĐÈN VĂN PHÒNG (RELAY GPIO 6)", font=("Segoe UI", 8, "bold"))
        self.lbl_light_k.pack(side="left")
        self.lbl_light_v = tk.Label(self.light_top, text="Đang tắt · AUTO", font=("Segoe UI", 10, "bold"))
        self.lbl_light_v.pack(side="right")

        self.light_btns = tk.Frame(self.card_light)
        self.light_btns.pack(fill="x")
        self.btn_light_on = tk.Button(self.light_btns, text="Bật", font=("Segoe UI", 9, "bold"), relief="flat", bd=0, pady=6, cursor="hand2", command=lambda: self._send_rpc("setLight", True))
        self.btn_light_off = tk.Button(self.light_btns, text="Tắt", font=("Segoe UI", 9, "bold"), relief="flat", bd=0, pady=6, cursor="hand2", command=lambda: self._send_rpc("setLight", False))
        self.btn_light_auto = tk.Button(self.light_btns, text="Tự động", font=("Segoe UI", 9, "bold"), relief="flat", bd=0, pady=6, cursor="hand2", command=lambda: self._send_rpc("setAutoLight", True))
        self.btn_light_on.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.btn_light_off.pack(side="left", fill="x", expand=True, padx=4)
        self.btn_light_auto.pack(side="left", fill="x", expand=True, padx=(4, 0))

        # Footer status line
        self.status_bar = tk.Label(self.main, text="", font=("Segoe UI", 9), anchor="w")
        self.status_bar.pack(fill="x", pady=(10, 0))

    def _make_sensor_card(self, parent, col, title, val, sub):
        padx = (0, 6) if col == 0 else ((6, 0) if col == 2 else 3)
        card = tk.Frame(parent, padx=10, pady=10, highlightthickness=1)
        card.grid(row=0, column=col, sticky="nsew", padx=padx)
        lk = tk.Label(card, text=title, font=("Segoe UI", 8, "bold"), anchor="w")
        lk.pack(fill="x")
        lv = tk.Label(card, text=val, font=("Segoe UI", 18, "bold"), anchor="w")
        lv.pack(fill="x", pady=(4, 2))
        ls = tk.Label(card, text=sub, font=("Segoe UI", 8), anchor="w")
        ls.pack(fill="x")
        return card, lk, lv, ls

    def _apply_theme(self):
        c = self.c
        self.root.configure(bg=c["bg"])
        self.nav.configure(bg=c["bg"])
        self.nav_left.configure(bg=c["bg"])
        self.nav_right.configure(bg=c["bg"])
        self.nav_divider.configure(bg=c["border"])
        self.live_dot.configure(bg=c["bg"], fg=c["ok"])
        self.brand_lbl.configure(bg=c["bg"], fg=c["ink"])
        self.brand_sub.configure(bg=c["bg"], fg=c["muted"])
        self.sync_lbl.configure(bg=c["bg"], fg=c["muted"])
        self.btn_web.configure(bg=c["surface"], fg=c["ink"])
        self.btn_theme.configure(
            bg=c["surface"], fg=c["ink"],
            text="Chế độ sáng" if self.theme_name == "dark" else "Chế độ tối",
        )
        self.btn_settings.configure(bg=c["primary"], fg=c["on_primary"])

        self.main.configure(bg=c["bg"])
        self.alarm_frame.configure(bg=c["alarm_bg"], highlightbackground=c["alarm_border"], highlightcolor=c["alarm_border"])
        self.alarm_row.configure(bg=c["alarm_bg"])
        self.alarm_lbl.configure(bg=c["alarm_bg"], fg=c["danger"])
        self.btn_clear_alarm.configure(bg=c["danger"], fg="#FFFFFF")

        self.smart_bar.configure(bg=c["surface"], highlightbackground=c["border"], highlightcolor=c["border"])
        self.smart_left.configure(bg=c["surface"])
        self.lbl_comfort.configure(bg=c["surface"], fg=c["ink"])
        self.lbl_forecast.configure(bg=c["surface"], fg=c["primary"])
        self.lbl_power.configure(bg=c["surface"], fg=c["body"])
        self.lbl_eco.configure(bg=c["surface"], fg=c["muted"])
        self.btn_ai.configure(bg=c["primary"], fg=c["on_primary"])

        self.ai_box.configure(bg=c["surface"], highlightbackground=c["border"], highlightcolor=c["border"])
        self.ai_head.configure(bg=c["surface"])
        self.ai_input_row.configure(bg=c["surface"])
        self.ai_chips_row.configure(bg=c["surface"])
        self.ai_src_lbl.configure(bg=c["surface"], fg=c["primary"])
        self.btn_ai_close.configure(bg=c["surface_raised"], fg=c["ink"])
        self.btn_ai_clear.configure(bg=c["surface_raised"], fg=c["ink"])
        self.ai_log.configure(bg=c["card"], fg=c["body"])
        self.ai_log.tag_configure("user", foreground=c["primary"], font=("Segoe UI", 9, "bold"))
        self.ai_log.tag_configure("bot", foreground=c["ink"], font=("Segoe UI", 9, "bold"))
        self.ai_log.tag_configure("act", foreground=c["ok"], font=("Segoe UI", 9, "bold"))
        self.ai_entry.configure(bg=c["card"], fg=c["ink"], insertbackground=c["ink"])
        self.btn_ai_send.configure(bg=c["primary"], fg=c["on_primary"])
        for b in self.ai_chip_btns:
            b.configure(bg=c["card"], fg=c["body"])

        self.zones.configure(bg=c["bg"])
        for panel in (self.z1_panel, self.z2_panel):
            panel.configure(bg=c["surface"], highlightbackground=c["border"], highlightcolor=c["border"])

        self.z1_eyebrow.configure(bg=c["surface"], fg=c["primary"])
        self.z1_title.configure(bg=c["surface"], fg=c["ink"])
        self.z1_mods.configure(bg=c["surface"], fg=c["muted"])
        self.z2_head.configure(bg=c["surface"])
        self.z2_head_left.configure(bg=c["surface"])
        self.z2_eyebrow.configure(bg=c["surface"], fg=c["primary"])
        self.z2_title.configure(bg=c["surface"], fg=c["ink"])
        self.z2_mods.configure(bg=c["surface"], fg=c["muted"])
        self.btn_auto_all.configure(bg=c["card"], fg=c["primary"])
        self.sensors_row.configure(bg=c["surface"])

        for card in (self.card_pir, self.card_door, self.card_sec, self.card_temp, self.card_hum, self.card_ldr, self.card_fan, self.card_light):
            card.configure(bg=c["card"], highlightbackground=c["border"], highlightcolor=c["border"])

        for lbl in (self.lbl_pir_k, self.lbl_door_k, self.lbl_sec_k, self.lbl_temp_k, self.lbl_hum_k, self.lbl_ldr_k, self.lbl_fan_k, self.lbl_light_k):
            lbl.configure(bg=c["card"], fg=c["muted"])

        for lbl in (self.lbl_last_emp, self.lbl_temp_sub, self.lbl_hum_sub, self.lbl_ldr_sub):
            lbl.configure(bg=c["card"], fg=c["faint"])

        self.lbl_pir_v.configure(bg=c["card"])
        self.lbl_door_v.configure(bg=c["card"], fg=c["ink"])
        self.lbl_sec_v.configure(bg=c["card"], fg=c["ink"])
        self.lbl_temp_v.configure(bg=c["card"], fg=c["warm"])
        self.lbl_hum_v.configure(bg=c["card"], fg=c["primary"])
        self.lbl_ldr_v.configure(bg=c["card"], fg=c["ink"])
        self.lbl_fan_v.configure(bg=c["card"], fg=c["ink"])
        self.lbl_light_v.configure(bg=c["card"], fg=c["ink"])

        for frame in (self.door_btns, self.sec_top, self.sec_btns, self.fan_top, self.fan_btns, self.light_top, self.light_btns):
            frame.configure(bg=c["card"])

        for btn in (self.btn_unlock, self.btn_lock, self.btn_arm, self.btn_disarm, self.btn_fan_on, self.btn_fan_off, self.btn_fan_auto, self.btn_light_on, self.btn_light_off, self.btn_light_auto):
            btn.configure(bg=c["surface_raised"], fg=c["ink"])
        self.btn_lock.configure(bg=c["primary"], fg=c["on_primary"])

        self.status_bar.configure(bg=c["bg"], fg=c["muted"])
        if self._latest_data:
            self._render_data(self._latest_data)

    def _toggle_theme(self):
        self.theme_name = "dark" if self.theme_name == "light" else "light"
        try:
            save_config(self.client.api_base, self.client.api_key, theme=self.theme_name)
        except Exception:
            pass
        self._apply_theme()

    def _notify_alarm(self, alarm: dict):
        title = f"[{alarm.get('severity', 'ALARM')}] {alarm.get('source', 'Smart Office')}"
        msg = alarm.get("message", "Phát hiện cảnh báo mới!")
        if winsound is not None:
            try:
                winsound.PlaySound(SIREN_WAV, winsound.SND_MEMORY | winsound.SND_ASYNC)
            except Exception:
                pass
        if HAS_WINOTIFY:
            try:
                toast = Notification(app_id="Smart Office Desktop", title=title, msg=msg, duration="short")
                toast.set_audio(audio.Default, loop=False)
                toast.show()
            except Exception:
                pass

    def _send_rpc(self, method: str, params):
        c = self.c
        if method == "unlockDoor":
            self.lbl_door_v.configure(text="Đang mở khóa", fg=c["primary"])
            self.btn_unlock.configure(bg=c["primary"], fg=c["on_primary"])
            self.btn_lock.configure(bg=c["surface_raised"], fg=c["ink"])
            self.status_bar.configure(text="Đang gửi lệnh mở cửa (4 giây)...")
        elif method == "lockDoor":
            self.lbl_door_v.configure(text="Đã khóa", fg=c["ink"])
            self.btn_unlock.configure(bg=c["surface_raised"], fg=c["ink"])
            self.btn_lock.configure(bg=c["primary"], fg=c["on_primary"])
            self.status_bar.configure(text="Đang gửi lệnh khóa cửa ngay...")
        else:
            self.status_bar.configure(text=f"Đang gửi lệnh {method}...")

        def _worker():
            ok, code, msg = self.client.send_rpc(method, params)
            def _done():
                if ok:
                    done_msg = {
                        "unlockDoor": "Đã mở khóa cửa (tự khóa sau 4 giây).",
                        "lockDoor": "Đã khóa cửa Zone 1 ngay lập tức.",
                    }.get(method, f"Đã gửi lệnh thành công: {method}")
                    self.status_bar.configure(text=done_msg)
                    self._poll_once()
                elif code == 401:
                    self.status_bar.configure(text="Lỗi 401: Cần nhập API Key đúng trong Cài đặt.")
                else:
                    self.status_bar.configure(text=f"Không gửi được lệnh ({code}): {msg}")
            self.root.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    def _clear_alarms(self):
        def _worker():
            ok, code, msg = self.client.clear_alarms()
            def _done():
                if ok:
                    self.last_alarm_id = None
                    self.status_bar.configure(text="Đã xác nhận và xóa cảnh báo.")
                    self._poll_once()
                elif code == 401:
                    self.status_bar.configure(text="Lỗi 401: Cần nhập API Key đúng trong Cài đặt.")
                else:
                    self.status_bar.configure(text=f"Lỗi xóa cảnh báo: {msg}")
            self.root.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    def _toggle_ai_box(self):
        if self.ai_box.winfo_ismapped():
            self.ai_box.pack_forget()
        else:
            self.ai_box.pack(fill="x", before=self.zones, pady=(0, 12))
            self.ai_entry.focus_set()

    def _append_ai_log(self, sender: str, text: str, tag: str = "bot", actions: list | None = None):
        self.ai_log.configure(state="normal")
        if self.ai_log.index("end-1c") != "1.0":
            self.ai_log.insert("end", "\n")
        self.ai_log.insert("end", f"{sender}: ", tag)
        self.ai_log.insert("end", f"{text}\n")
        if actions:
            self.ai_log.insert("end", f"   ✓ Đã thực thi: {' · '.join(actions)}\n", "act")
        self.ai_log.see("end")
        self.ai_log.configure(state="disabled")

    def _clear_ai_history(self):
        self._ai_history = []
        self.ai_log.configure(state="normal")
        self.ai_log.delete("1.0", "end")
        self.ai_log.configure(state="disabled")
        self._append_ai_log("AI Copilot", "Đã xóa lịch sử trò chuyện.", "bot")

    def _send_ai_chat(self, preset: str | None = None):
        msg = (preset if preset is not None else self.ai_entry_var.get()).strip()
        if not msg:
            return
        if preset is None:
            self.ai_entry_var.set("")
        if not self.ai_box.winfo_ismapped():
            self.ai_box.pack(fill="x", before=self.zones, pady=(0, 12))
        self._append_ai_log("Bạn", msg, "user")
        self.btn_ai_send.configure(state="disabled", text="Đang xử lý...")
        hist_snapshot = self._ai_history[-6:]

        def _worker():
            ok, code, data = self.client.send_ai_chat(msg, history=hist_snapshot)
            def _done():
                self.btn_ai_send.configure(state="normal", text="Gửi lệnh")
                if not ok and code == 401:
                    self._append_ai_log("AI Copilot", "Lỗi 401: Cần nhập API Key đúng trong Cài đặt để AI điều khiển thiết bị.", "bot")
                    return
                src = data.get("source", "Smart Office AI")
                self.ai_src_lbl.configure(text=f"AI Copilot · {src}")
                reply = data.get("reply", "Đã xử lý xong.")
                acts = data.get("executed_actions") or []
                self._append_ai_log(src, reply, "bot", actions=acts)
                self._ai_history.append({"role": "user", "text": msg})
                self._ai_history.append({"role": "assistant", "text": reply})
                if acts:
                    self._poll_once()
            self.root.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    def _open_settings_dialog(self):
        c = self.c
        win = tk.Toplevel(self.root)
        win.title("Cài đặt kết nối — Smart Office")
        win.geometry("460x260")
        win.configure(bg=c["bg"])
        win.transient(self.root)
        win.grab_set()

        url_var = tk.StringVar(value=self.client.api_base)
        key_var = tk.StringVar(value=self.client.api_key)

        body = tk.Frame(win, bg=c["bg"], padx=20, pady=16)
        body.pack(fill="both", expand=True)

        tk.Label(body, text="Địa chỉ Server (Render / Local)", font=("Segoe UI", 9, "bold"), bg=c["bg"], fg=c["muted"]).pack(anchor="w")
        tk.Entry(body, textvariable=url_var, font=("Segoe UI", 10), bg=c["surface"], fg=c["ink"], insertbackground=c["ink"], relief="flat").pack(fill="x", ipady=6, pady=(4, 12))

        tk.Label(body, text="API Key (X-API-Key, để trống nếu server chưa bật)", font=("Segoe UI", 9, "bold"), bg=c["bg"], fg=c["muted"]).pack(anchor="w")
        tk.Entry(body, textvariable=key_var, show="*", font=("Segoe UI", 10), bg=c["surface"], fg=c["ink"], insertbackground=c["ink"], relief="flat").pack(fill="x", ipady=6, pady=(4, 12))

        test_lbl = tk.Label(body, text="", font=("Segoe UI", 9), bg=c["bg"], fg=c["muted"], anchor="w", wraplength=410)
        test_lbl.pack(fill="x", pady=(0, 10))

        btn_row = tk.Frame(body, bg=c["bg"])
        btn_row.pack(fill="x")

        def _test():
            tmp = SmartOfficeApiClient(url_var.get(), key_var.get())
            ok, msg = tmp.check_health()
            test_lbl.configure(text=("Kết nối OK: " if ok else "Lỗi: ") + msg[:120], fg=c["ok"] if ok else c["danger"])

        def _save():
            new_url = normalize_url(url_var.get()) or DEFAULT_API_BASE
            new_key = key_var.get().strip()
            save_config(new_url, new_key, theme=self.theme_name)
            self.client = SmartOfficeApiClient(new_url, new_key)
            self.status_bar.configure(text=f"Đã lưu cấu hình server: {new_url}")
            win.destroy()
            self._poll_once()

        tk.Button(btn_row, text="Kiểm tra /api/health", font=("Segoe UI", 9, "bold"), bg=c["surface_raised"], fg=c["ink"], relief="flat", padx=12, pady=6, cursor="hand2", command=_test).pack(side="left")
        tk.Button(btn_row, text="Lưu", font=("Segoe UI", 9, "bold"), bg=c["primary"], fg=c["on_primary"], relief="flat", padx=18, pady=6, cursor="hand2", command=_save).pack(side="right")

    def _schedule_poll(self):
        self._poll_once()
        self.root.after(2500, self._schedule_poll)

    def _poll_once(self):
        if self._poll_in_flight:
            return
        self._poll_in_flight = True

        def _worker():
            try:
                data = self.client.get_latest_telemetry()
                self.root.after(0, lambda: self._on_poll_success(data))
            except Exception as e:
                err_txt = str(e)
                self.root.after(0, lambda: self._on_poll_error(err_txt))
            finally:
                self._poll_in_flight = False

        threading.Thread(target=_worker, daemon=True).start()

    def _on_poll_error(self, err_txt: str):
        self.live_dot.configure(fg=self.c["danger"])
        self.sync_lbl.configure(text="Mất kết nối")
        self.status_bar.configure(text=f"Không kết nối được {self.client.api_base}: {err_txt[:90]}")

    def _on_poll_success(self, data: dict):
        self._latest_data = data
        self.live_dot.configure(fg=self.c["ok"])
        self._render_data(data)

    def _render_data(self, data: dict):
        c = self.c
        z1 = data.get("live", {}).get("zone1", {})
        z2 = data.get("live", {}).get("zone2", {})
        analytics = data.get("analytics") or {}
        cross = data.get("cross_zone") or {}
        alarms = data.get("alarms") or []

        updated = z2.get("updated_at", "--")
        self.sync_lbl.configure(text="Đồng bộ: " + ("Đang chờ" if updated == "Waiting..." else str(updated)))

        # Smart Strip
        if analytics:
            self.lbl_comfort.configure(text=f"Tiện nghi: {analytics.get('comfort_score', '--')}/100 ({analytics.get('comfort_label', '--')})")
            self.lbl_power.configure(text=f"Công suất: {analytics.get('power_watts', '--')} W")
            fc = analytics.get("forecast") or {}
            if fc.get("available"):
                arrow = "↑" if fc.get("slope_per_min", 0) >= 0.15 else ("↓" if fc.get("slope_per_min", 0) <= -0.15 else "→")
                self.lbl_forecast.configure(text=f"Dự báo 5p: {fc.get('predicted_5m')}°C {arrow}")
            else:
                self.lbl_forecast.configure(text="Dự báo 5p: Đang đo")
        if cross:
            eco_on = cross.get("eco_mode_enabled", False)
            self.lbl_eco.configure(text=f"Eco: {'Bật' if eco_on else 'Tắt'} ({cross.get('eco_saved_events', 0)})")

        # Zone 1
        occ = bool(z1.get("occupied", False))
        self.lbl_pir_v.configure(text="Có người" if occ else "Phòng trống", fg=c["warm"] if occ else c["ok"])

        door_unlocked = z1.get("door") == "UNLOCKED"
        self.lbl_door_v.configure(text="Đang mở khóa" if door_unlocked else "Đã khóa", fg=c["primary"] if door_unlocked else c["ink"])
        self.btn_unlock.configure(
            bg=c["primary"] if door_unlocked else c["surface_raised"],
            fg=c["on_primary"] if door_unlocked else c["ink"],
        )
        self.btn_lock.configure(
            bg=c["surface_raised"] if door_unlocked else c["primary"],
            fg=c["ink"] if door_unlocked else c["on_primary"],
        )
        emp = z1.get("last_employee", "None")
        self.lbl_last_emp.configure(text=f"Quẹt gần nhất: {emp}" if emp and emp != "None" else "Quẹt gần nhất: Chưa có")

        armed = bool(z1.get("security_armed", False))
        self.lbl_sec_v.configure(text="Đang bật" if armed else "Đang tắt", fg=c["danger"] if armed else c["muted"])
        self.btn_arm.configure(bg=c["danger"] if armed else c["surface_raised"], fg="#FFFFFF" if armed else c["ink"])
        self.btn_disarm.configure(bg=c["surface_raised"] if armed else c["primary"], fg=c["ink"] if armed else c["on_primary"])

        # Zone 2 Sensors
        self.lbl_temp_v.configure(text=f"{float(z2.get('temperature', 0.0)):.1f} °C")
        self.lbl_hum_v.configure(text=f"{float(z2.get('humidity', 0.0)):.1f} %")
        self.lbl_ldr_v.configure(text=f"{int(z2.get('light_level', 0))}")

        # Zone 2 Actuators
        fan = bool(z2.get("fan", False))
        af = bool(z2.get("auto_fan", z2.get("auto_mode", True)))
        self.lbl_fan_v.configure(
            text=f"{'Đang bật' if fan else 'Đang tắt'} · {'AUTO' if af else 'THỦ CÔNG'}",
            fg=c["primary"] if fan else c["muted"],
        )
        self._style_tri_buttons(self.btn_fan_on, self.btn_fan_off, self.btn_fan_auto, fan, af)

        light = bool(z2.get("light", False))
        al = bool(z2.get("auto_light", z2.get("auto_mode", True)))
        self.lbl_light_v.configure(
            text=f"{'Đang bật' if light else 'Đang tắt'} · {'AUTO' if al else 'THỦ CÔNG'}",
            fg=c["warm"] if light else c["muted"],
        )
        self._style_tri_buttons(self.btn_light_on, self.btn_light_off, self.btn_light_auto, light, al)

        # Alarms
        if alarms:
            top = alarms[0]
            self.alarm_lbl.configure(text=f"[{top.get('severity', 'ALARM')}] {top.get('source', '')}: {top.get('message', '')}")
            if not self.alarm_frame.winfo_ismapped():
                self.alarm_frame.pack(fill="x", before=self.smart_bar, pady=(0, 10))
            if top.get("id") != self.last_alarm_id:
                self.last_alarm_id = top.get("id")
                self._notify_alarm(top)
        else:
            if self.alarm_frame.winfo_ismapped():
                self.alarm_frame.pack_forget()
            self.last_alarm_id = None

    def _style_tri_buttons(self, btn_on, btn_off, btn_auto, state: bool, is_auto: bool):
        c = self.c
        active_key = "auto" if is_auto else ("on" if state else "off")
        for key, btn in (("on", btn_on), ("off", btn_off), ("auto", btn_auto)):
            if key == active_key:
                btn.configure(bg=c["primary"], fg=c["on_primary"])
            else:
                btn.configure(bg=c["surface_raised"], fg=c["ink"])


def _attach_system_tray(root):
    """Hide window to the Windows System Tray on Close (X) so alarms keep running."""
    try:
        import pystray
        from PIL import Image, ImageDraw
    except ImportError:
        return None  # Graceful fallback if pystray/Pillow aren't installed

    # Draw a crisp 64x64 blue badge icon in memory (no external .ico needed in .exe)
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((4, 4, 60, 60), fill=(0, 113, 227, 255))
    draw.ellipse((18, 18, 46, 46), outline=(255, 255, 255, 255), width=5)
    draw.ellipse((28, 28, 36, 36), fill=(255, 255, 255, 255))

    notified_once = [False]

    def show_window(icon=None, item=None):
        def _restore():
            root.deiconify()
            root.state("normal")
            root.lift()
            root.focus_force()
        root.after(0, _restore)

    def quit_app(icon, item=None):
        try:
            icon.stop()
        except Exception:
            pass
        root.after(0, root.destroy)

    menu = pystray.Menu(
        pystray.MenuItem("Mở Smart Office", show_window, default=True),
        pystray.MenuItem("Thoát hẳn", quit_app),
    )
    tray_icon = pystray.Icon("SmartOfficeIoT", img, "Smart Office IoT", menu)
    tray_icon.run_detached()

    def on_close_button():
        root.withdraw()
        if not notified_once[0]:
            notified_once[0] = True
            try:
                tray_icon.notify(
                    "Ứng dụng đang chạy ngầm để nhận cảnh báo. Nhấp đúp biểu tượng để mở lại.",
                    "Smart Office IoT",
                )
            except Exception:
                pass

    root.protocol("WM_DELETE_WINDOW", on_close_button)
    return tray_icon


if __name__ == "__main__":
    import sys

    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass

    root = tk.Tk()
    app = SmartOfficeDesktopApp(root)  
    _tray = _attach_system_tray(root)
    root.mainloop()
