import io
import math
import struct
import wave
import json
import os
import threading
import tkinter as tk
from tkinter import messagebox
import urllib.error
import urllib.request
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


def normalize_url(url: str) -> str:
    return (url or "").strip().rstrip("/")


def load_config(config_path: Path = CONFIG_PATH) -> dict:
    """Load persisted desktop settings, falling back to environment variables."""
    api_base = normalize_url(os.environ.get("SMART_OFFICE_API_URL", DEFAULT_API_BASE))
    api_key = os.environ.get("SMART_OFFICE_API_KEY", "")
    if config_path.exists():
        try:
            saved = json.loads(config_path.read_text(encoding="utf-8"))
            if saved.get("api_base"):
                api_base = normalize_url(saved["api_base"])
            if saved.get("api_key"):
                api_key = saved["api_key"]
        except Exception:
            pass
    return {"api_base": api_base or DEFAULT_API_BASE, "api_key": api_key}


def save_config(api_base: str, api_key: str, config_path: Path = CONFIG_PATH) -> None:
    payload = {
        "api_base": normalize_url(api_base) or DEFAULT_API_BASE,
        "api_key": (api_key or "").strip(),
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

    def get_latest_telemetry(self, timeout: float = 2.0) -> dict:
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

    def trigger_desktop_alert(self, alarm: dict):
        """Play an unmistakable WAV siren and show a native Windows 10/11 toast."""
        print(f"🔔 [DESKTOP ALERT FIRED] ID={alarm.get('id')} | {alarm.get('message')}")

        def _alert():
            if HAS_WINOTIFY:
                try:
                    toast = Notification(
                        app_id="Smart Office IoT",
                        title=f"[{alarm['severity']}] {alarm['source']}",
                        msg=alarm["message"],
                        duration="long",
                    )
                    toast.set_audio(audio.Reminder, loop=False)
                    toast.add_actions(label="Open Web Dashboard", launch=self.client.api_base)
                    toast.show()
                except Exception as e:
                    print("Toast error:", e)

            if winsound is not None:
                try:
                    winsound.PlaySound(SIREN_WAV, winsound.SND_MEMORY)
                except Exception as e:
                    print("Sound error:", e)

        threading.Thread(target=_alert, daemon=True).start()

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


class SmartOfficeDesktopApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Smart Office IoT - Reception & Security Desktop Client")
        self.root.geometry("760x660")
        self.root.configure(bg="#0f172a")
        self.root.resizable(False, False)
        self.last_alarm_id = None

        cfg = load_config()
        self.client = SmartOfficeApiClient(cfg["api_base"], cfg["api_key"])

        # Header
        header_frame = tk.Frame(root, bg="#1e293b", padx=20, pady=12)
        header_frame.pack(fill="x")

        title_row = tk.Frame(header_frame, bg="#1e293b")
        title_row.pack(fill="x")
        tk.Label(
            title_row,
            text="🏢 SMART OFFICE DESKTOP CONTROL CENTER",
            font=("Segoe UI", 14, "bold"),
            fg="#38bdf8",
            bg="#1e293b",
        ).pack(side="left")

        btn_group = tk.Frame(title_row, bg="#1e293b")
        btn_group.pack(side="right")

        tk.Button(
            btn_group,
            text="⚙️ Settings",
            bg="#334155",
            fg="white",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=10,
            pady=3,
            command=self.open_settings_dialog,
        ).pack(side="right", padx=(6, 0))

        tk.Button(
            btn_group,
            text="📥 Export Attendance (.CSV)",
            bg="#059669",
            fg="white",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=10,
            pady=3,
            command=lambda: webbrowser.open(f"{self.client.api_base}/api/export/csv"),
        ).pack(side="right")

        self.lbl_sync = tk.Label(
            header_frame,
            text=f"Connecting to {self.client.api_base}...",
            font=("Consolas", 9),
            fg="#94a3b8",
            bg="#1e293b",
        )
        self.lbl_sync.pack(anchor="w", pady=(4, 0))

        self.lbl_feedback = tk.Label(
            header_frame,
            text="",
            font=("Segoe UI", 9, "bold"),
            fg="#fbbf24",
            bg="#1e293b",
        )
        self.lbl_feedback.pack(anchor="w")

        # Dynamic Red Alarm Banner (Hidden when no alarms)
        self.alarm_frame = tk.Frame(
            root,
            bg="#881337",
            padx=15,
            pady=8,
            highlightbackground="#f43f5e",
            highlightthickness=2,
        )
        self.lbl_alarm = tk.Label(
            self.alarm_frame,
            text="🚨 ACTIVE ALARM",
            font=("Segoe UI", 9, "bold"),
            fg="#fecdd3",
            bg="#881337",
            justify="left",
        )
        self.lbl_alarm.pack(side="left", fill="x", expand=True)
        tk.Button(
            self.alarm_frame,
            text="✓ CLEAR ALARMS",
            bg="#e11d48",
            fg="white",
            font=("Segoe UI", 8, "bold"),
            relief="flat",
            padx=8,
            pady=3,
            command=self.clear_alarms,
        ).pack(side="right")

        # Main Metric Cards Frame
        self.cards_frame = tk.Frame(root, bg="#0f172a", padx=20, pady=12)
        self.cards_frame.pack(fill="x")

        self.val_temp = self.create_card(self.cards_frame, "TEMPERATURE", "-- °C", "#fb7185", 0)
        self.val_hum = self.create_card(self.cards_frame, "HUMIDITY", "-- %", "#38bdf8", 1)
        self.val_ldr = self.create_card(self.cards_frame, "LIGHT (LDR)", "--", "#fbbf24", 2)
        self.val_pir = self.create_card(self.cards_frame, "MEETING ROOM", "VACANT", "#34d399", 3)

        # Control Panel Frame (Decoupled Subsystem Controls)
        ctrl_frame = tk.LabelFrame(
            root,
            text=" ⚡ Remote RPC & Decoupled Edge Automation Controls ",
            font=("Segoe UI", 10, "bold"),
            fg="#e2e8f0",
            bg="#1e293b",
            bd=1,
            padx=15,
            pady=10,
        )
        ctrl_frame.pack(fill="x", padx=20, pady=5)

        # Row 0: After-Hours PIR Security Alarm
        self.lbl_sec = tk.Label(
            ctrl_frame,
            text="🛡️ After-Hours PIR Alarm: DISARMED",
            font=("Segoe UI", 10, "bold"),
            fg="#94a3b8",
            bg="#1e293b",
        )
        self.lbl_sec.grid(row=0, column=0, sticky="w", pady=6)
        tk.Button(
            ctrl_frame,
            text="ARM ALARM",
            bg="#e11d48",
            fg="white",
            font=("Segoe UI", 9, "bold"),
            width=11,
            relief="flat",
            command=lambda: self.send_rpc("setSecurityArmed", True),
        ).grid(row=0, column=1, padx=4)
        tk.Button(
            ctrl_frame,
            text="DISARM",
            bg="#475569",
            fg="white",
            font=("Segoe UI", 9, "bold"),
            width=11,
            relief="flat",
            command=lambda: self.send_rpc("setSecurityArmed", False),
        ).grid(row=0, column=2, padx=4)
        tk.Button(
            ctrl_frame,
            text="Restore ALL Auto",
            bg="#0891b2",
            fg="white",
            font=("Segoe UI", 9, "bold"),
            width=14,
            relief="flat",
            command=lambda: self.send_rpc("setAutoMode", True),
        ).grid(row=0, column=3, padx=4)

        # Row 1: AC / Ventilation Fan (Independent Auto/Manual)
        self.lbl_fan = tk.Label(
            ctrl_frame,
            text="❄️ AC Fan: OFF [AUTO]",
            font=("Segoe UI", 10, "bold"),
            fg="#cbd5e1",
            bg="#1e293b",
        )
        self.lbl_fan.grid(row=1, column=0, sticky="w", pady=6)
        tk.Button(
            ctrl_frame,
            text="FAN ON",
            bg="#2563eb",
            fg="white",
            font=("Segoe UI", 9, "bold"),
            width=11,
            relief="flat",
            command=lambda: self.send_rpc("setFan", True),
        ).grid(row=1, column=1, padx=4)
        tk.Button(
            ctrl_frame,
            text="FAN OFF",
            bg="#475569",
            fg="white",
            font=("Segoe UI", 9, "bold"),
            width=11,
            relief="flat",
            command=lambda: self.send_rpc("setFan", False),
        ).grid(row=1, column=2, padx=4)
        tk.Button(
            ctrl_frame,
            text="🤖 AUTO FAN",
            bg="#0d9488",
            fg="white",
            font=("Segoe UI", 9, "bold"),
            width=14,
            relief="flat",
            command=lambda: self.send_rpc("setAutoFan", True),
        ).grid(row=1, column=3, padx=4)

        # Row 2: Workspace Lighting (Independent Auto/Manual)
        self.lbl_light = tk.Label(
            ctrl_frame,
            text="💡 Office Light: OFF [AUTO]",
            font=("Segoe UI", 10, "bold"),
            fg="#cbd5e1",
            bg="#1e293b",
        )
        self.lbl_light.grid(row=2, column=0, sticky="w", pady=6)
        tk.Button(
            ctrl_frame,
            text="LIGHT ON",
            bg="#d97706",
            fg="white",
            font=("Segoe UI", 9, "bold"),
            width=11,
            relief="flat",
            command=lambda: self.send_rpc("setLight", True),
        ).grid(row=2, column=1, padx=4)
        tk.Button(
            ctrl_frame,
            text="LIGHT OFF",
            bg="#475569",
            fg="white",
            font=("Segoe UI", 9, "bold"),
            width=11,
            relief="flat",
            command=lambda: self.send_rpc("setLight", False),
        ).grid(row=2, column=2, padx=4)
        tk.Button(
            ctrl_frame,
            text="🤖 AUTO LIGHT",
            bg="#0d9488",
            fg="white",
            font=("Segoe UI", 9, "bold"),
            width=14,
            relief="flat",
            command=lambda: self.send_rpc("setAutoLight", True),
        ).grid(row=2, column=3, padx=4)

        ctrl_frame.columnconfigure(0, weight=1)

        # Zone 1 RFID Access Log Frame
        rfid_frame = tk.LabelFrame(
            root,
            text=" 🔐 Zone 1: Live Employee RFID Attendance Feed ",
            font=("Segoe UI", 10, "bold"),
            fg="#e2e8f0",
            bg="#1e293b",
            bd=1,
            padx=15,
            pady=8,
        )
        rfid_frame.pack(fill="both", expand=True, padx=20, pady=10)

        self.rfid_list = tk.Listbox(
            rfid_frame,
            bg="#0f172a",
            fg="#38bdf8",
            font=("Consolas", 9),
            bd=0,
            highlightthickness=0,
        )
        self.rfid_list.pack(fill="both", expand=True)

        self.poll_server()

    def create_card(self, parent, title, initial, color, col):
        frame = tk.Frame(
            parent,
            bg="#1e293b",
            padx=12,
            pady=10,
            highlightbackground="#334155",
            highlightthickness=1,
        )
        frame.grid(row=0, column=col, padx=5, sticky="ew")
        parent.columnconfigure(col, weight=1)
        tk.Label(frame, text=title, font=("Segoe UI", 8, "bold"), fg="#94a3b8", bg="#1e293b").pack(anchor="w")
        val_lbl = tk.Label(frame, text=initial, font=("Segoe UI", 15, "bold"), fg=color, bg="#1e293b")
        val_lbl.pack(anchor="w", pady=(4, 0))
        return val_lbl

    def _set_feedback(self, message: str, color: str = "#fbbf24"):
        self.lbl_feedback.config(text=message, fg=color)

    def _handle_action_result(self, action_name: str, ok: bool, status_code: int, detail: str):
        if ok:
            self._set_feedback(f"✓ {action_name} sent", "#34d399")
        elif status_code == 401:
            self._set_feedback("🔒 401 Unauthorized – bấm ⚙️ Settings để nhập API Key", "#fb7185")
        else:
            self._set_feedback(f"⚠️ {action_name} failed ({status_code or 'network'}): {detail}", "#fb7185")

    def open_settings_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("Server & API Key Settings")
        win.geometry("440x230")
        win.configure(bg="#1e293b")
        win.resizable(False, False)
        win.transient(self.root)
        win.grab_set()

        tk.Label(win, text="Server URL:", font=("Segoe UI", 9, "bold"), fg="#e2e8f0", bg="#1e293b").pack(
            anchor="w", padx=18, pady=(14, 2)
        )
        url_var = tk.StringVar(value=self.client.api_base)
        tk.Entry(win, textvariable=url_var, font=("Consolas", 10), bg="#0f172a", fg="white", insertbackground="white").pack(
            fill="x", padx=18
        )

        tk.Label(
            win,
            text="API Key (X-API-Key, để trống nếu server chưa bật):",
            font=("Segoe UI", 9, "bold"),
            fg="#e2e8f0",
            bg="#1e293b",
        ).pack(anchor="w", padx=18, pady=(12, 2))
        key_var = tk.StringVar(value=self.client.api_key)
        tk.Entry(
            win,
            textvariable=key_var,
            show="*",
            font=("Consolas", 10),
            bg="#0f172a",
            fg="white",
            insertbackground="white",
        ).pack(fill="x", padx=18)

        status_lbl = tk.Label(win, text="", font=("Consolas", 8), fg="#94a3b8", bg="#1e293b")
        status_lbl.pack(anchor="w", padx=18, pady=(8, 0))

        def test_health():
            status_lbl.config(text="Testing /api/health...", fg="#94a3b8")

            def _run():
                temp_client = SmartOfficeApiClient(url_var.get(), key_var.get())
                ok, msg = temp_client.check_health()
                self.root.after(
                    0,
                    lambda: status_lbl.config(
                        text=f"{'✅' if ok else '❌'} {msg[:60]}",
                        fg="#34d399" if ok else "#fb7185",
                    ),
                )

            threading.Thread(target=_run, daemon=True).start()

        def save_and_close():
            new_url = normalize_url(url_var.get()) or DEFAULT_API_BASE
            new_key = key_var.get().strip()
            self.client.api_base = new_url
            self.client.api_key = new_key
            try:
                save_config(new_url, new_key)
            except Exception as e:
                messagebox.showwarning("Config Save Warning", f"Could not save config file: {e}")
            self._set_feedback(f"⚙️ Updated server: {new_url}", "#38bdf8")
            win.destroy()

        btn_row = tk.Frame(win, bg="#1e293b")
        btn_row.pack(fill="x", padx=18, pady=(14, 0))
        tk.Button(
            btn_row,
            text="Test /api/health",
            bg="#334155",
            fg="white",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=10,
            pady=4,
            command=test_health,
        ).pack(side="left")
        tk.Button(
            btn_row,
            text="Save",
            bg="#0284c7",
            fg="white",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=14,
            pady=4,
            command=save_and_close,
        ).pack(side="right")

    def send_rpc(self, method, params):
        def _worker():
            ok, code, detail = self.client.send_rpc(method, params)
            self.root.after(0, self._handle_action_result, f"RPC {method}", ok, code, detail)

        threading.Thread(target=_worker, daemon=True).start()

    def clear_alarms(self):
        def _worker():
            ok, code, detail = self.client.clear_alarms()
            self.root.after(0, self._handle_action_result, "Clear alarms", ok, code, detail)

        threading.Thread(target=_worker, daemon=True).start()

    def poll_server(self):
        def _fetch():
            try:
                payload = self.client.get_latest_telemetry(timeout=5.0)
                self.root.after(0, self.update_ui, payload)
            except Exception:
                self.root.after(
                    0,
                    lambda: self.lbl_sync.config(
                        text=f"⚠️ Server Offline ({self.client.api_base}) – bấm ⚙️ Settings để đổi URL",
                        fg="#fb7185",
                    ),
                )
            finally:
                self.root.after(1000, self.poll_server)

        threading.Thread(target=_fetch, daemon=True).start()

    def update_ui(self, data):
        z2 = data["live"]["zone2"]
        z1 = data["live"]["zone1"]
        alarms = data.get("alarms", [])

        # Show/Hide Red Alarm Banner & trigger Sound + Windows Toast on NEW alarm ID
        if alarms:
            self.alarm_frame.pack(fill="x", padx=20, pady=(10, 0), before=self.cards_frame)
            top_a = alarms[0]
            self.lbl_alarm.config(text=f"🚨 [{top_a['severity']}] {top_a['source']}: {top_a['message']}")
            alarm_id = top_a.get("id")
            if alarm_id != self.last_alarm_id:
                self.last_alarm_id = alarm_id
                self.trigger_desktop_alert(top_a)
        else:
            self.alarm_frame.pack_forget()
            self.last_alarm_id = None

        self.lbl_sync.config(
            text=f"Connected to {self.client.api_base} | Last Sync: {z2['updated_at']}",
            fg="#34d399",
        )
        self.val_temp.config(text=f"{z2['temperature']:.1f} °C")
        self.val_hum.config(text=f"{z2['humidity']:.1f} %")
        self.val_ldr.config(text=f"{z2['light_level']}")
        self.val_pir.config(
            text="OCCUPIED" if z1["occupied"] else "VACANT",
            fg="#fbbf24" if z1["occupied"] else "#34d399",
        )

        self.lbl_sec.config(
            text=f"🛡️ After-Hours PIR Alarm: {'ARMED (Active)' if z1['security_armed'] else 'DISARMED'}",
            fg="#fb7185" if z1["security_armed"] else "#94a3b8",
        )

        auto_fan = z2.get("auto_fan", z2.get("auto_mode", True))
        auto_light = z2.get("auto_light", z2.get("auto_mode", True))

        fan_mode_tag = "🤖 AUTO (>28°C)" if auto_fan else "🖐️ MANUAL"
        light_mode_tag = "🤖 AUTO (>2000)" if auto_light else "🖐️ MANUAL"

        self.lbl_fan.config(
            text=f"❄️ AC Fan: {'🟢 ON' if z2['fan'] else '⚪ OFF'}  [{fan_mode_tag}]",
            fg="#38bdf8" if auto_fan else "#fbbf24",
        )
        self.lbl_light.config(
            text=f"💡 Office Light: {'🟡 ON' if z2['light'] else '⚪ OFF'}  [{light_mode_tag}]",
            fg="#38bdf8" if auto_light else "#fbbf24",
        )

        self.rfid_list.delete(0, tk.END)
        logs = data.get("access_logs", [])
        if not logs:
            self.rfid_list.insert(tk.END, "  Waiting for RFID card swipe in Wokwi Zone 1 (type 'tap' or 'hack')...")
        for log in logs:
            icon = "✅" if log["status"] == "GRANTED" else "❌"
            self.rfid_list.insert(
                tk.END,
                f" {log['time']} | UID: {log['badge']} | {log['name']} | {icon} {log['status']} | Door: {log['door']}",
            )


if __name__ == "__main__":
    root = tk.Tk()
    app = SmartOfficeDesktopApp(root)
    root.mainloop()
