import tkinter as tk
from tkinter import ttk
import urllib.request
import json
import threading

API_BASE = "https://smart-office-iot-cloud.onrender.com"

class SmartOfficeDesktopApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Smart Office IoT - Reception & Admin Desktop Client")
        self.root.geometry("680x560")
        self.root.configure(bg="#0f172a")
        self.root.resizable(False, False)

        # Header
        header_frame = tk.Frame(root, bg="#1e293b", padx=20, pady=12)
        header_frame.pack(fill="x")
        tk.Label(header_frame, text="🏢 SMART OFFICE DESKTOP CONTROL CENTER", font=("Segoe UI", 14, "bold"), fg="#38bdf8", bg="#1e293b").pack(anchor="w")
        self.lbl_sync = tk.Label(header_frame, text="Connecting to local Mini-ThingsBoard server...", font=("Consolas", 9), fg="#94a3b8", bg="#1e293b")
        self.lbl_sync.pack(anchor="w")

        # Main Metric Cards Frame
        cards_frame = tk.Frame(root, bg="#0f172a", padx=20, pady=15)
        cards_frame.pack(fill="x")

        self.val_temp = self.create_card(cards_frame, "TEMPERATURE", "-- °C", "#fb7185", 0)
        self.val_hum  = self.create_card(cards_frame, "HUMIDITY", "-- %", "#38bdf8", 1)
        self.val_ldr  = self.create_card(cards_frame, "LIGHT (LDR)", "--", "#fbbf24", 2)
        self.val_pir  = self.create_card(cards_frame, "MEETING ROOM", "VACANT", "#34d399", 3)

        # Control Panel Frame (Zone 2 Actuators)
        ctrl_frame = tk.LabelFrame(root, text=" ⚡ Zone 2: Remote Actuator Override (RPC) ", font=("Segoe UI", 10, "bold"), fg="#e2e8f0", bg="#1e293b", bd=1, padx=15, pady=12)
        ctrl_frame.pack(fill="x", padx=20, pady=5)

        self.lbl_mode = tk.Label(ctrl_frame, text="Current Mode: AUTO (Edge Logic)", font=("Segoe UI", 10, "bold"), fg="#22d3ee", bg="#1e293b")
        self.lbl_mode.grid(row=0, column=0, sticky="w", pady=5)
        tk.Button(ctrl_frame, text="Restore AUTO Mode", bg="#0891b2", fg="white", font=("Segoe UI", 9, "bold"), relief="flat", padx=10, pady=4,
                  command=lambda: self.send_rpc("setAutoMode", True)).grid(row=0, column=1, columnspan=2, sticky="e", padx=5)

        # Fan Row
        self.lbl_fan = tk.Label(ctrl_frame, text="AC / Ventilation Fan: OFF", font=("Segoe UI", 10), fg="#cbd5e1", bg="#1e293b")
        self.lbl_fan.grid(row=1, column=0, sticky="w", pady=6)
        tk.Button(ctrl_frame, text="FAN ON", bg="#2563eb", fg="white", font=("Segoe UI", 9, "bold"), width=10, relief="flat",
                  command=lambda: self.send_rpc("setFan", True)).grid(row=1, column=1, padx=5)
        tk.Button(ctrl_frame, text="FAN OFF", bg="#475569", fg="white", font=("Segoe UI", 9, "bold"), width=10, relief="flat",
                  command=lambda: self.send_rpc("setFan", False)).grid(row=1, column=2, padx=5)

        # Light Row
        self.lbl_light = tk.Label(ctrl_frame, text="Workspace Lighting: OFF", font=("Segoe UI", 10), fg="#cbd5e1", bg="#1e293b")
        self.lbl_light.grid(row=2, column=0, sticky="w", pady=6)
        tk.Button(ctrl_frame, text="LIGHT ON", bg="#d97706", fg="white", font=("Segoe UI", 9, "bold"), width=10, relief="flat",
                  command=lambda: self.send_rpc("setLight", True)).grid(row=2, column=1, padx=5)
        tk.Button(ctrl_frame, text="LIGHT OFF", bg="#475569", fg="white", font=("Segoe UI", 9, "bold"), width=10, relief="flat",
                  command=lambda: self.send_rpc("setLight", False)).grid(row=2, column=2, padx=5)

        # Emergency Master Off Button
        tk.Button(ctrl_frame, text="🚨 EMERGENCY ALL RELAYS OFF", bg="#e11d48", fg="white", font=("Segoe UI", 9, "bold"), relief="flat", pady=5,
                  command=self.emergency_shutdown).grid(row=3, column=0, columnspan=3, sticky="ew", pady=(10, 2))

        ctrl_frame.columnconfigure(0, weight=1)

        # Zone 1 RFID Access Log Frame
        rfid_frame = tk.LabelFrame(root, text=" 🔐 Zone 1: Live RFID Badge Entry Feed ", font=("Segoe UI", 10, "bold"), fg="#e2e8f0", bg="#1e293b", bd=1, padx=15, pady=10)
        rfid_frame.pack(fill="both", expand=True, padx=20, pady=10)

        self.rfid_list = tk.Listbox(rfid_frame, bg="#0f172a", fg="#38bdf8", font=("Consolas", 10), bd=0, highlightthickness=0)
        self.rfid_list.pack(fill="both", expand=True)

        # Start periodic polling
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
                req = urllib.request.Request(f"{API_BASE}/api/rpc", data=data, headers={"Content-Type": "application/json"}, method="POST")
                urllib.request.urlopen(req, timeout=2)
            except Exception as e:
                print("RPC Error:", e)
        threading.Thread(target=_worker, daemon=True).start()

    def emergency_shutdown(self):
        self.send_rpc("setFan", False)
        self.send_rpc("setLight", False)

    def poll_server(self):
        def _fetch():
            try:
                req = urllib.request.urlopen(f"{API_BASE}/api/telemetry/latest", timeout=1.5)
                payload = json.loads(req.read().decode("utf-8"))
                self.root.after(0, self.update_ui, payload)
            except Exception:
                self.root.after(0, lambda: self.lbl_sync.config(text="⚠️ Server Offline - Run 'python server.py' first", fg="#fb7185"))
            finally:
                self.root.after(600, self.poll_server)

        threading.Thread(target=_fetch, daemon=True).start()

    def update_ui(self, data):
        z2 = data["live"]["zone2"]
        z1 = data["live"]["zone1"]

        self.lbl_sync.config(text=f"Connected to localhost:8000 | Last Sync: {z2['updated_at']}", fg="#34d399")
        self.val_temp.config(text=f"{z2['temperature']:.1f} °C")
        self.val_hum.config(text=f"{z2['humidity']:.1f} %")
        self.val_ldr.config(text=f"{z2['light_level']}")

        if z1["occupied"]:
            self.val_pir.config(text="OCCUPIED", fg="#fbbf24")
        else:
            self.val_pir.config(text="VACANT", fg="#34d399")

        self.lbl_mode.config(text=f"Current Mode: {'AUTO (Edge Logic)' if z2['auto_mode'] else 'MANUAL OVERRIDE'}")
        self.lbl_fan.config(text=f"AC / Ventilation Fan: {'🟢 ON' if z2['fan'] else '⚪ OFF'}")
        self.lbl_light.config(text=f"Workspace Lighting: {'🟡 ON' if z2['light'] else '⚪ OFF'}")

        self.rfid_list.delete(0, tk.END)
        logs = data.get("access_logs", [])
        if not logs:
            self.rfid_list.insert(tk.END, "  Waiting for RFID card swipe in Wokwi Zone 1...")
        for log in logs:
            icon = "✅" if log["status"] == "GRANTED" else "❌"
            self.rfid_list.insert(tk.END, f" {log['time']} | UID: {log['badge']} | {icon} {log['status']} | Door: {log['door']}")

if __name__ == "__main__":
    root = tk.Tk()
    app = SmartOfficeDesktopApp(root)
    root.mainloop()