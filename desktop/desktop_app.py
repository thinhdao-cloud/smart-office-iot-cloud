import os
import tkinter as tk
from tkinter import messagebox
import urllib.request
import json
import threading
import webbrowser
import winsound

API_BASE = "https://smart-office-iot-cloud.onrender.com"
# Needed when the server sets API_KEY. Set it in the environment, not in code:
#   set SMART_OFFICE_API_KEY=your-key   (cmd)  then  python desktop/desktop_app.py
API_KEY = os.environ.get("SMART_OFFICE_API_KEY", "")

class SmartOfficeDesktopApp:
 def __init__(self, root):
     self.root = root
     self.root.title("Smart Office IoT - Reception & Security Desktop Client")
     self.root.geometry("740x640")
     self.root.configure(bg="#0f172a")
     self.root.resizable(False, False)
     self.last_alarm_count = 0

     # Header
     header_frame = tk.Frame(root, bg="#1e293b", padx=20, pady=12)
     header_frame.pack(fill="x")
     
     title_row = tk.Frame(header_frame, bg="#1e293b")
     title_row.pack(fill="x")
     tk.Label(title_row, text="🏢 SMART OFFICE DESKTOP CONTROL CENTER", font=("Segoe UI", 14, "bold"), fg="#38bdf8", bg="#1e293b").pack(side="left")
     tk.Button(title_row, text="📥 Export Attendance (.CSV)", bg="#059669", fg="white", font=("Segoe UI", 9, "bold"), relief="flat", padx=10, pady=3,
               command=lambda: webbrowser.open(f"{API_BASE}/api/export/csv")).pack(side="right")

     self.lbl_sync = tk.Label(header_frame, text="Connecting to local Mini-ThingsBoard server...", font=("Consolas", 9), fg="#94a3b8", bg="#1e293b")
     self.lbl_sync.pack(anchor="w", pady=(2, 0))

     # Dynamic Red Alarm Banner (Hidden when no alarms)
     self.alarm_frame = tk.Frame(root, bg="#881337", padx=15, pady=8, highlightbackground="#f43f5e", highlightthickness=2)
     self.lbl_alarm = tk.Label(self.alarm_frame, text="🚨 ACTIVE ALARM", font=("Segoe UI", 9, "bold"), fg="#fecdd3", bg="#881337", justify="left")
     self.lbl_alarm.pack(side="left", fill="x", expand=True)
     tk.Button(self.alarm_frame, text="✓ CLEAR ALARMS", bg="#e11d48", fg="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=8, pady=3,
               command=self.clear_alarms).pack(side="right")

     # Main Metric Cards Frame
     self.cards_frame = tk.Frame(root, bg="#0f172a", padx=20, pady=12)
     self.cards_frame.pack(fill="x")

     self.val_temp = self.create_card(self.cards_frame, "TEMPERATURE", "-- °C", "#fb7185", 0)
     self.val_hum  = self.create_card(self.cards_frame, "HUMIDITY", "-- %", "#38bdf8", 1)
     self.val_ldr  = self.create_card(self.cards_frame, "LIGHT (LDR)", "--", "#fbbf24", 2)
     self.val_pir  = self.create_card(self.cards_frame, "MEETING ROOM", "VACANT", "#34d399", 3)

     # Control Panel Frame (Decoupled Subsystem Controls)
     ctrl_frame = tk.LabelFrame(root, text=" ⚡ Remote RPC & Decoupled Edge Automation Controls ", font=("Segoe UI", 10, "bold"), fg="#e2e8f0", bg="#1e293b", bd=1, padx=15, pady=10)
     ctrl_frame.pack(fill="x", padx=20, pady=5)

     # Row 0: After-Hours PIR Security Alarm
     self.lbl_sec = tk.Label(ctrl_frame, text="🛡️ After-Hours PIR Alarm: DISARMED", font=("Segoe UI", 10, "bold"), fg="#94a3b8", bg="#1e293b")
     self.lbl_sec.grid(row=0, column=0, sticky="w", pady=6)
     tk.Button(ctrl_frame, text="ARM ALARM", bg="#e11d48", fg="white", font=("Segoe UI", 9, "bold"), width=11, relief="flat",
               command=lambda: self.send_rpc("setSecurityArmed", True)).grid(row=0, column=1, padx=4)
     tk.Button(ctrl_frame, text="DISARM", bg="#475569", fg="white", font=("Segoe UI", 9, "bold"), width=11, relief="flat",
               command=lambda: self.send_rpc("setSecurityArmed", False)).grid(row=0, column=2, padx=4)
     tk.Button(ctrl_frame, text="Restore ALL Auto", bg="#0891b2", fg="white", font=("Segoe UI", 9, "bold"), width=14, relief="flat",
               command=lambda: self.send_rpc("setAutoMode", True)).grid(row=0, column=3, padx=4)

     # Row 1: AC / Ventilation Fan (Independent Auto/Manual)
     self.lbl_fan = tk.Label(ctrl_frame, text="❄️ AC Fan: OFF [AUTO]", font=("Segoe UI", 10, "bold"), fg="#cbd5e1", bg="#1e293b")
     self.lbl_fan.grid(row=1, column=0, sticky="w", pady=6)
     tk.Button(ctrl_frame, text="FAN ON", bg="#2563eb", fg="white", font=("Segoe UI", 9, "bold"), width=11, relief="flat",
               command=lambda: self.send_rpc("setFan", True)).grid(row=1, column=1, padx=4)
     tk.Button(ctrl_frame, text="FAN OFF", bg="#475569", fg="white", font=("Segoe UI", 9, "bold"), width=11, relief="flat",
               command=lambda: self.send_rpc("setFan", False)).grid(row=1, column=2, padx=4)
     tk.Button(ctrl_frame, text="🤖 AUTO FAN", bg="#0d9488", fg="white", font=("Segoe UI", 9, "bold"), width=14, relief="flat",
               command=lambda: self.send_rpc("setAutoFan", True)).grid(row=1, column=3, padx=4)

     # Row 2: Workspace Lighting (Independent Auto/Manual)
     self.lbl_light = tk.Label(ctrl_frame, text="💡 Office Light: OFF [AUTO]", font=("Segoe UI", 10, "bold"), fg="#cbd5e1", bg="#1e293b")
     self.lbl_light.grid(row=2, column=0, sticky="w", pady=6)
     tk.Button(ctrl_frame, text="LIGHT ON", bg="#d97706", fg="white", font=("Segoe UI", 9, "bold"), width=11, relief="flat",
               command=lambda: self.send_rpc("setLight", True)).grid(row=2, column=1, padx=4)
     tk.Button(ctrl_frame, text="LIGHT OFF", bg="#475569", fg="white", font=("Segoe UI", 9, "bold"), width=11, relief="flat",
               command=lambda: self.send_rpc("setLight", False)).grid(row=2, column=2, padx=4)
     tk.Button(ctrl_frame, text="🤖 AUTO LIGHT", bg="#0d9488", fg="white", font=("Segoe UI", 9, "bold"), width=14, relief="flat",
               command=lambda: self.send_rpc("setAutoLight", True)).grid(row=2, column=3, padx=4)

     ctrl_frame.columnconfigure(0, weight=1)

     # Zone 1 RFID Access Log Frame
     rfid_frame = tk.LabelFrame(root, text=" 🔐 Zone 1: Live Employee RFID Attendance Feed ", font=("Segoe UI", 10, "bold"), fg="#e2e8f0", bg="#1e293b", bd=1, padx=15, pady=8)
     rfid_frame.pack(fill="both", expand=True, padx=20, pady=10)

     self.rfid_list = tk.Listbox(rfid_frame, bg="#0f172a", fg="#38bdf8", font=("Consolas", 9), bd=0, highlightthickness=0)
     self.rfid_list.pack(fill="both", expand=True)

     self.poll_server()

 def create_card(self, parent, title, initial, color, col):
     frame = tk.Frame(parent, bg="#1e293b", padx=12, pady=10, highlightbackground="#334155", highlightthickness=1)
     frame.grid(row=0, column=col, padx=5, sticky="ew")
     parent.columnconfigure(col, weight=1)
     tk.Label(frame, text=title, font=("Segoe UI", 8, "bold"), fg="#94a3b8", bg="#1e293b").pack(anchor="w")
     val_lbl = tk.Label(frame, text=initial, font=("Segoe UI", 15, "bold"), fg=color, bg="#1e293b")
     val_lbl.pack(anchor="w", pady=(4, 0))
     return val_lbl

 def send_rpc(self, method, params):
     def _worker():
         try:
             data = json.dumps({"method": method, "params": params}).encode("utf-8")
             req = urllib.request.Request(f"{API_BASE}/api/rpc", data=data, headers={"Content-Type": "application/json", "X-API-Key": API_KEY}, method="POST")
             urllib.request.urlopen(req, timeout=2)
         except Exception as e:
             print("RPC Error:", e)
     threading.Thread(target=_worker, daemon=True).start()

 def clear_alarms(self):
     def _worker():
         try:
             req = urllib.request.Request(f"{API_BASE}/api/alarms/clear", headers={"X-API-Key": API_KEY}, method="POST")
             urllib.request.urlopen(req, timeout=2)
         except Exception:
             pass
     threading.Thread(target=_worker, daemon=True).start()

 def poll_server(self):
     def _fetch():
         try:
             req = urllib.request.urlopen(f"{API_BASE}/api/telemetry/latest", timeout=1.5)
             payload = json.loads(req.read().decode("utf-8"))
             self.root.after(0, self.update_ui, payload)
         except Exception:
             self.root.after(0, lambda: self.lbl_sync.config(text="⚠️ Server Offline - Run 'python server.py' first", fg="#fb7185"))
         finally:
             self.root.after(500, self.poll_server)

     threading.Thread(target=_fetch, daemon=True).start()

 def update_ui(self, data):
     z2 = data["live"]["zone2"]
     z1 = data["live"]["zone1"]
     alarms = data.get("alarms", [])

     # Show/Hide Red Alarm Banner
     if alarms:
         self.alarm_frame.pack(fill="x", padx=20, pady=(10, 0), before=self.cards_frame)
         top_a = alarms[0]
         self.lbl_alarm.config(text=f"🚨 [{top_a['severity']}] {top_a['source']}: {top_a['message']}")
         if len(alarms) > self.last_alarm_count:
             winsound.MessageBeep(winsound.MB_ICONHAND)
         self.last_alarm_count = len(alarms)
     else:
         self.alarm_frame.pack_forget()
         self.last_alarm_count = 0

     self.lbl_sync.config(text=f"Connected to {API_BASE} | Last Sync: {z2['updated_at']}", fg="#34d399")
     self.val_temp.config(text=f"{z2['temperature']:.1f} °C")
     self.val_hum.config(text=f"{z2['humidity']:.1f} %")
     self.val_ldr.config(text=f"{z2['light_level']}")
     self.val_pir.config(text="OCCUPIED" if z1["occupied"] else "VACANT", fg="#fbbf24" if z1["occupied"] else "#34d399")

     self.lbl_sec.config(
         text=f"🛡️ After-Hours PIR Alarm: {'ARMED (Active)' if z1['security_armed'] else 'DISARMED'}",
         fg="#fb7185" if z1["security_armed"] else "#94a3b8"
     )

     auto_fan = z2.get("auto_fan", z2.get("auto_mode", True))
     auto_light = z2.get("auto_light", z2.get("auto_mode", True))

     fan_mode_tag = "🤖 AUTO (>28°C)" if auto_fan else "🖐️ MANUAL"
     light_mode_tag = "🤖 AUTO (>2000)" if auto_light else "🖐️ MANUAL"

     self.lbl_fan.config(
         text=f"❄️ AC Fan: {'🟢 ON' if z2['fan'] else '⚪ OFF'}  [{fan_mode_tag}]",
         fg="#38bdf8" if auto_fan else "#fbbf24"
     )
     self.lbl_light.config(
         text=f"💡 Office Light: {'🟡 ON' if z2['light'] else '⚪ OFF'}  [{light_mode_tag}]",
         fg="#38bdf8" if auto_light else "#fbbf24"
     )

     self.rfid_list.delete(0, tk.END)
     logs = data.get("access_logs", [])
     if not logs:
         self.rfid_list.insert(tk.END, "  Waiting for RFID card swipe in Wokwi Zone 1 (type 'tap' or 'hack')...")
     for log in logs:
         icon = "✅" if log["status"] == "GRANTED" else "❌"
         self.rfid_list.insert(tk.END, f" {log['time']} | UID: {log['badge']} | {log['name']} | {icon} {log['status']} | Door: {log['door']}")

if __name__ == "__main__":
 root = tk.Tk()
 app = SmartOfficeDesktopApp(root)
 root.mainloop()