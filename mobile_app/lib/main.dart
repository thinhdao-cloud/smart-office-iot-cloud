import 'dart:async';
import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

void main() => runApp(const SmartOfficeMobileApp());

class SmartOfficeMobileApp extends StatelessWidget {
  const SmartOfficeMobileApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Smart Office IoT',
      debugShowCheckedModeBanner: false,
      theme: ThemeData.dark().copyWith(
        scaffoldBackgroundColor: const Color(0xFF090D16),
        cardColor: const Color(0xFF1E293B),
      ),
      home: const MobileDashboardScreen(),
    );
  }
}

class MobileDashboardScreen extends StatefulWidget {
  const MobileDashboardScreen({super.key});

  @override
  State<MobileDashboardScreen> createState() => _MobileDashboardScreenState();
}

class _MobileDashboardScreenState extends State<MobileDashboardScreen> {
  // Put your Render URL or Local Wi-Fi IP here (or change it anytime via the top-right Gear icon)
  String serverUrl = "https://smart-office-iot-cloud.onrender.com";
  // Needed when the server sets API_KEY; entered via the Gear icon, never hardcoded.
  String apiKey = "";

  double temp = 0.0, hum = 0.0;
  int ldr = 0;
  bool occupied = false, fan = false, light = false;
  bool autoFan = true, autoLight = true, securityArmed = false;
  String lastEmployee = "None";
  String syncStatus = "Connecting...";
  List<dynamic> alarms = [];
  Timer? timer;

  @override
  void initState() {
    super.initState();
    timer = Timer.periodic(const Duration(milliseconds: 600), (_) => fetchTelemetry());
  }

  @override
  void dispose() {
    timer?.cancel();
    super.dispose();
  }

  Future<void> fetchTelemetry() async {
    try {
      final res = await http.get(Uri.parse('$serverUrl/api/telemetry/latest'))
          .timeout(const Duration(seconds: 2));
      if (res.statusCode == 200) {
        final data = jsonDecode(res.body);
        final z2 = data['live']['zone2'];
        final z1 = data['live']['zone1'];
        setState(() {
          temp = (z2['temperature'] as num).toDouble();
          hum = (z2['humidity'] as num).toDouble();
          ldr = (z2['light_level'] as num).toInt();
          fan = z2['fan'] ?? false;
          light = z2['light'] ?? false;
          autoFan = z2['auto_fan'] ?? z2['auto_mode'] ?? true;
          autoLight = z2['auto_light'] ?? z2['auto_mode'] ?? true;
          occupied = z1['occupied'] ?? false;
          securityArmed = z1['security_armed'] ?? false;
          lastEmployee = z1['last_employee'] ?? z1['last_badge'] ?? "None";
          alarms = data['alarms'] ?? [];
          syncStatus = "Live • ${z2['updated_at']}";
        });
      }
    } catch (_) {
      setState(() => syncStatus = "Offline - Tap ⚙️ to set Server URL");
    }
  }

  Future<void> sendRpc(String method, bool params) async {
    try {
      final res = await http.post(
        Uri.parse('$serverUrl/api/rpc'),
        headers: {'Content-Type': 'application/json', 'X-API-Key': apiKey},
        body: jsonEncode({'method': method, 'params': params}),
      );
      _warnIfUnauthorized(res.statusCode);
      fetchTelemetry();
    } catch (_) {}
  }

  Future<void> clearAlarms() async {
    try {
      final res = await http.post(Uri.parse('$serverUrl/api/alarms/clear'), headers: {'X-API-Key': apiKey});
      _warnIfUnauthorized(res.statusCode);
      fetchTelemetry();
    } catch (_) {}
  }

  void _warnIfUnauthorized(int statusCode) {
    if (statusCode == 401 && mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text("API key sai hoặc chưa nhập – bấm ⚙️ để nhập")),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        backgroundColor: const Color(0xFF0F172A),
        title: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text("📱 SmartOffice Companion",
                style: TextStyle(fontSize: 17, fontWeight: FontWeight.bold, color: Colors.cyanAccent)),
            Text(syncStatus, style: const TextStyle(fontSize: 11, color: Colors.grey)),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => sendRpc("setAutoMode", true),
            child: const Text("AUTO ALL", style: TextStyle(color: Colors.tealAccent, fontWeight: FontWeight.bold, fontSize: 12)),
          ),
          IconButton(icon: const Icon(Icons.settings), onPressed: _showUrlDialog),
        ],
      ),
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(16),
        child: Column(
          children: [
            if (alarms.isNotEmpty)
              Container(
                margin: const EdgeInsets.only(bottom: 14),
                padding: const EdgeInsets.all(14),
                decoration: BoxDecoration(
                  color: const Color(0xFF4C0519),
                  border: Border.all(color: Colors.redAccent, width: 2),
                  borderRadius: BorderRadius.circular(16),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        const Text("🚨 ACTIVE SYSTEM ALARM",
                            style: TextStyle(fontWeight: FontWeight.bold, color: Colors.redAccent, fontSize: 13)),
                        ElevatedButton(
                          style: ElevatedButton.styleFrom(backgroundColor: Colors.redAccent, minimumSize: const Size(60, 28)),
                          onPressed: clearAlarms,
                          child: const Text("CLEAR", style: TextStyle(fontSize: 11, fontWeight: FontWeight.bold)),
                        )
                      ],
                    ),
                    const SizedBox(height: 4),
                    Text("${alarms[0]['source']}: ${alarms[0]['message']}",
                        style: const TextStyle(fontSize: 12, color: Colors.white)),
                  ],
                ),
              ),

            // Zone 1 Status Card
            Container(
              padding: const EdgeInsets.all(16),
              decoration: BoxDecoration(color: const Color(0xFF1E293B), borderRadius: BorderRadius.circular(16)),
              child: Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text("ZONE 1 MEETING ROOM", style: TextStyle(fontSize: 11, color: Colors.grey)),
                      const SizedBox(height: 4),
                      Text(occupied ? "🚨 OCCUPIED" : "✅ VACANT",
                          style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold, color: occupied ? Colors.amber : Colors.greenAccent)),
                    ],
                  ),
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.end,
                    children: [
                      const Text("LAST STAFF ENTRY", style: TextStyle(fontSize: 11, color: Colors.grey)),
                      const SizedBox(height: 4),
                      Text(lastEmployee, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.bold, color: Colors.cyanAccent)),
                    ],
                  ),
                ],
              ),
            ),
            const SizedBox(height: 14),

            // Climate Row
            Row(
              children: [
                _metricTile("TEMP", "${temp.toStringAsFixed(1)}°C", Colors.pinkAccent),
                const SizedBox(width: 10),
                _metricTile("HUMIDITY", "${hum.toStringAsFixed(0)}%", Colors.lightBlueAccent),
                const SizedBox(width: 10),
                _metricTile("LIGHT", "$ldr", Colors.amberAccent),
              ],
            ),
            const SizedBox(height: 14),

            // Zone 2 Independent Controls
            _controlCard(
              title: "❄️ AC Ventilation Fan",
              status: "${fan ? '🟢 ON' : '⚪ OFF'}  •  ${autoFan ? '🤖 AUTO' : '🖐️ MANUAL'}",
              onOn: () => sendRpc("setFan", true),
              onOff: () => sendRpc("setFan", false),
              onAuto: () => sendRpc("setAutoFan", true),
            ),
            const SizedBox(height: 10),
            _controlCard(
              title: "💡 Workspace Lighting",
              status: "${light ? '🟡 ON' : '⚪ OFF'}  •  ${autoLight ? '🤖 AUTO' : '🖐️ MANUAL'}",
              onOn: () => sendRpc("setLight", true),
              onOff: () => sendRpc("setLight", false),
              onAuto: () => sendRpc("setAutoLight", true),
            ),
            const SizedBox(height: 14),

            // Security Arm Button
            SizedBox(
              width: double.infinity,
              child: ElevatedButton(
                style: ElevatedButton.styleFrom(
                  backgroundColor: securityArmed ? const Color(0xFF881337) : const Color(0xFF1E293B),
                  padding: const EdgeInsets.symmetric(vertical: 16),
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
                ),
                onPressed: () => sendRpc("setSecurityArmed", !securityArmed),
                child: Text(
                  securityArmed ? "🛡️ After-Hours Alarm: ARMED (Tap to Disarm)" : "🔓 After-Hours Alarm: DISARMED (Tap to Arm)",
                  style: const TextStyle(fontWeight: FontWeight.bold, color: Colors.white),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _metricTile(String label, String value, Color color) {
    return Expanded(
      child: Container(
        padding: const EdgeInsets.symmetric(vertical: 14),
        decoration: BoxDecoration(color: const Color(0xFF1E293B), borderRadius: BorderRadius.circular(16)),
        child: Column(
          children: [
            Text(label, style: const TextStyle(fontSize: 10, color: Colors.grey)),
            const SizedBox(height: 4),
            Text(value, style: TextStyle(fontSize: 19, fontWeight: FontWeight.bold, color: color)),
          ],
        ),
      ),
    );
  }

  Widget _controlCard({required String title, required String status, required VoidCallback onOn, required VoidCallback onOff, required VoidCallback onAuto}) {
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(color: const Color(0xFF1E293B), borderRadius: BorderRadius.circular(16)),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(title, style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 14)),
              const SizedBox(height: 4),
              Text(status, style: const TextStyle(fontSize: 12, color: Colors.cyanAccent)),
            ],
          ),
          Row(
            children: [
              _miniBtn("ON", Colors.blueAccent, onOn),
              const SizedBox(width: 6),
              _miniBtn("OFF", Colors.blueGrey, onOff),
              const SizedBox(width: 6),
              _miniBtn("AUTO", Colors.teal, onAuto),
            ],
          )
        ],
      ),
    );
  }

  Widget _miniBtn(String label, Color color, VoidCallback onTap) {
    return InkWell(
      onTap: onTap,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
        decoration: BoxDecoration(color: color, borderRadius: BorderRadius.circular(8)),
        child: Text(label, style: const TextStyle(fontSize: 11, fontWeight: FontWeight.bold)),
      ),
    );
  }

  void _showUrlDialog() {
    final ctrl = TextEditingController(text: serverUrl);
    final keyCtrl = TextEditingController(text: apiKey);
    showDialog(
      context: context,
      builder: (_) => AlertDialog(
        title: const Text("Set Cloud / Local Server URL"),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(controller: ctrl, decoration: const InputDecoration(hintText: "https://your-app.onrender.com")),
            TextField(
              controller: keyCtrl,
              obscureText: true,
              decoration: const InputDecoration(hintText: "API key (nếu server yêu cầu)"),
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () {
              setState(() {
                serverUrl = ctrl.text.trim();
                apiKey = keyCtrl.text.trim();
              });
              Navigator.pop(context);
            },
            child: const Text("Save"),
          )
        ],
      ),
    );
  }
}
