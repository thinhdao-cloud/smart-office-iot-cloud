import 'dart:async';
import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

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
  static const String _defaultServerUrl = "https://smart-office-iot-cloud.onrender.com";
  static const String _prefUrlKey = "smart_office_server_url";
  static const String _prefApiKey = "smart_office_api_key";

  String serverUrl = _defaultServerUrl;
  String apiKey = "";

  double temp = 0.0, hum = 0.0;
  int ldr = 0;
  bool occupied = false, fan = false, light = false;
  bool autoFan = true, autoLight = true, securityArmed = false;
  String lastEmployee = "None";
  String syncStatus = "Connecting...";
  List<dynamic> alarms = [];
  List<dynamic> accessLogs = [];
  Timer? timer;

  String _normalizeUrl(String url) {
    var trimmed = url.trim();
    while (trimmed.endsWith('/')) {
      trimmed = trimmed.substring(0, trimmed.length - 1);
    }
    return trimmed.isEmpty ? _defaultServerUrl : trimmed;
  }

  @override
  void initState() {
    super.initState();
    _loadSettingsAndStart();
  }

  Future<void> _loadSettingsAndStart() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      if (!mounted) return;
      setState(() {
        serverUrl = _normalizeUrl(prefs.getString(_prefUrlKey) ?? _defaultServerUrl);
        apiKey = (prefs.getString(_prefApiKey) ?? "").trim();
      });
    } catch (_) {
      // Fallback to in-memory defaults if preferences are unavailable.
    }
    fetchTelemetry();
    timer = Timer.periodic(const Duration(milliseconds: 800), (_) => fetchTelemetry());
  }

  Future<void> _saveSettings(String newUrl, String newKey) async {
    final normalized = _normalizeUrl(newUrl);
    final cleanedKey = newKey.trim();
    setState(() {
      serverUrl = normalized;
      apiKey = cleanedKey;
      syncStatus = "Reconnecting...";
    });
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString(_prefUrlKey, normalized);
      await prefs.setString(_prefApiKey, cleanedKey);
    } catch (_) {}
    fetchTelemetry();
  }

  @override
  void dispose() {
    timer?.cancel();
    super.dispose();
  }

  Future<void> fetchTelemetry() async {
    try {
      final res = await http
          .get(Uri.parse('$serverUrl/api/telemetry/latest'))
          .timeout(const Duration(seconds: 3));
      if (!mounted) return;
      if (res.statusCode == 200) {
        final data = jsonDecode(res.body) as Map<String, dynamic>;
        final live = (data['live'] as Map<String, dynamic>?) ?? {};
        final z2 = (live['zone2'] as Map<String, dynamic>?) ?? {};
        final z1 = (live['zone1'] as Map<String, dynamic>?) ?? {};
        setState(() {
          temp = (z2['temperature'] as num?)?.toDouble() ?? 0.0;
          hum = (z2['humidity'] as num?)?.toDouble() ?? 0.0;
          ldr = (z2['light_level'] as num?)?.toInt() ?? 0;
          fan = (z2['fan'] as bool?) ?? false;
          light = (z2['light'] as bool?) ?? false;
          autoFan = (z2['auto_fan'] as bool?) ?? (z2['auto_mode'] as bool?) ?? true;
          autoLight = (z2['auto_light'] as bool?) ?? (z2['auto_mode'] as bool?) ?? true;
          occupied = (z1['occupied'] as bool?) ?? false;
          securityArmed = (z1['security_armed'] as bool?) ?? false;
          lastEmployee = (z1['last_employee'] ?? z1['last_badge'] ?? "None").toString();
          alarms = (data['alarms'] as List<dynamic>?) ?? [];
          accessLogs = (data['access_logs'] as List<dynamic>?) ?? [];
          syncStatus = "Live • ${z2['updated_at'] ?? '--'}";
        });
      } else {
        setState(() => syncStatus = "HTTP ${res.statusCode} - Tap ⚙️ to check URL");
      }
    } catch (_) {
      if (!mounted) return;
      setState(() => syncStatus = "Offline - Tap ⚙️ to set Server URL");
    }
  }

  Map<String, String> _authHeaders({bool jsonBody = false}) {
    final headers = <String, String>{};
    if (jsonBody) headers['Content-Type'] = 'application/json';
    if (apiKey.isNotEmpty) headers['X-API-Key'] = apiKey;
    return headers;
  }

  Future<void> sendRpc(String method, bool params) async {
    try {
      final res = await http
          .post(
            Uri.parse('$serverUrl/api/rpc'),
            headers: _authHeaders(jsonBody: true),
            body: jsonEncode({'method': method, 'params': params}),
          )
          .timeout(const Duration(seconds: 3));
      _handleActionStatus(res.statusCode);
      fetchTelemetry();
    } catch (_) {
      _showSnack("Không kết nối được server – kiểm tra URL trong ⚙️");
    }
  }

  Future<void> clearAlarms() async {
    try {
      final res = await http
          .post(
            Uri.parse('$serverUrl/api/alarms/clear'),
            headers: _authHeaders(),
          )
          .timeout(const Duration(seconds: 3));
      _handleActionStatus(res.statusCode);
      fetchTelemetry();
    } catch (_) {
      _showSnack("Không thể xóa cảnh báo – kiểm tra kết nối");
    }
  }

  void _handleActionStatus(int statusCode) {
    if (statusCode == 401) {
      _showSnack("API key sai hoặc chưa nhập – bấm ⚙️ để nhập");
    } else if (statusCode >= 400) {
      _showSnack("Lỗi server (HTTP $statusCode)");
    }
  }

  void _showSnack(String msg) {
    if (!mounted) return;
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(msg)));
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        backgroundColor: const Color(0xFF0F172A),
        title: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              "📱 SmartOffice Companion",
              style: TextStyle(fontSize: 17, fontWeight: FontWeight.bold, color: Colors.cyanAccent),
            ),
            Text(syncStatus, style: const TextStyle(fontSize: 11, color: Colors.grey)),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => sendRpc("setAutoMode", true),
            child: const Text(
              "AUTO ALL",
              style: TextStyle(color: Colors.tealAccent, fontWeight: FontWeight.bold, fontSize: 12),
            ),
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
                        const Text(
                          "🚨 ACTIVE SYSTEM ALARM",
                          style: TextStyle(fontWeight: FontWeight.bold, color: Colors.redAccent, fontSize: 13),
                        ),
                        ElevatedButton(
                          style: ElevatedButton.styleFrom(
                            backgroundColor: Colors.redAccent,
                            minimumSize: const Size(60, 28),
                          ),
                          onPressed: clearAlarms,
                          child: const Text("CLEAR", style: TextStyle(fontSize: 11, fontWeight: FontWeight.bold)),
                        ),
                      ],
                    ),
                    const SizedBox(height: 4),
                    Text(
                      "${alarms[0]['source']}: ${alarms[0]['message']}",
                      style: const TextStyle(fontSize: 12, color: Colors.white),
                    ),
                  ],
                ),
              ),

            // Zone 1 Status Card
            Container(
              padding: const EdgeInsets.all(16),
              decoration: BoxDecoration(
                color: const Color(0xFF1E293B),
                borderRadius: BorderRadius.circular(16),
              ),
              child: Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text("ZONE 1 MEETING ROOM", style: TextStyle(fontSize: 11, color: Colors.grey)),
                      const SizedBox(height: 4),
                      Text(
                        occupied ? "🚨 OCCUPIED" : "✅ VACANT",
                        style: TextStyle(
                          fontSize: 18,
                          fontWeight: FontWeight.bold,
                          color: occupied ? Colors.amber : Colors.greenAccent,
                        ),
                      ),
                    ],
                  ),
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.end,
                    children: [
                      const Text("LAST STAFF ENTRY", style: TextStyle(fontSize: 11, color: Colors.grey)),
                      const SizedBox(height: 4),
                      Text(
                        lastEmployee,
                        style: const TextStyle(fontSize: 13, fontWeight: FontWeight.bold, color: Colors.cyanAccent),
                      ),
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
                  securityArmed
                      ? "🛡️ After-Hours Alarm: ARMED (Tap to Disarm)"
                      : "🔓 After-Hours Alarm: DISARMED (Tap to Arm)",
                  style: const TextStyle(fontWeight: FontWeight.bold, color: Colors.white),
                ),
              ),
            ),
            const SizedBox(height: 14),

            // Recent RFID Access Logs
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(14),
              decoration: BoxDecoration(
                color: const Color(0xFF1E293B),
                borderRadius: BorderRadius.circular(16),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text(
                    "🔐 RECENT RFID ACCESS LOGS",
                    style: TextStyle(fontSize: 11, fontWeight: FontWeight.bold, color: Colors.grey),
                  ),
                  const SizedBox(height: 8),
                  if (accessLogs.isEmpty)
                    const Text(
                      "Waiting for RFID swipe...",
                      style: TextStyle(fontSize: 12, color: Colors.white54),
                    )
                  else
                    ...accessLogs.take(5).map((log) {
                      final granted = log['status'] == 'GRANTED';
                      return Padding(
                        padding: const EdgeInsets.symmetric(vertical: 3),
                        child: Row(
                          mainAxisAlignment: MainAxisAlignment.spaceBetween,
                          children: [
                            Expanded(
                              child: Text(
                                "${granted ? '✅' : '❌'} ${log['name'] ?? log['badge']} (${log['time'] ?? ''})",
                                style: const TextStyle(fontSize: 12, color: Colors.white),
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                            Text(
                              "${log['status'] ?? ''}",
                              style: TextStyle(
                                fontSize: 11,
                                fontWeight: FontWeight.bold,
                                color: granted ? Colors.greenAccent : Colors.redAccent,
                              ),
                            ),
                          ],
                        ),
                      );
                    }),
                ],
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

  Widget _controlCard({
    required String title,
    required String status,
    required VoidCallback onOn,
    required VoidCallback onOff,
    required VoidCallback onAuto,
  }) {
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
          ),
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
    String testResult = "";

    showDialog(
      context: context,
      builder: (dialogCtx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: const Text("Server & API Key Settings"),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              TextField(
                controller: ctrl,
                decoration: const InputDecoration(
                  labelText: "Server URL",
                  hintText: "https://your-app.onrender.com",
                ),
              ),
              const SizedBox(height: 8),
              TextField(
                controller: keyCtrl,
                obscureText: true,
                decoration: const InputDecoration(
                  labelText: "API Key",
                  hintText: "Để trống nếu server chưa bật API_KEY",
                ),
              ),
              if (testResult.isNotEmpty) ...[
                const SizedBox(height: 10),
                Text(testResult, style: const TextStyle(fontSize: 12, color: Colors.cyanAccent)),
              ],
            ],
          ),
          actions: [
            TextButton(
              onPressed: () async {
                setDialogState(() => testResult = "Testing /api/health...");
                try {
                  final u = _normalizeUrl(ctrl.text);
                  final res = await http.get(Uri.parse('$u/api/health')).timeout(const Duration(seconds: 4));
                  setDialogState(() => testResult = res.statusCode == 200 ? "✅ Connected (HTTP 200)" : "❌ HTTP ${res.statusCode}");
                } catch (e) {
                  setDialogState(() => testResult = "❌ Offline / Error");
                }
              },
              child: const Text("Test"),
            ),
            TextButton(
              onPressed: () {
                _saveSettings(ctrl.text, keyCtrl.text);
                Navigator.pop(dialogCtx);
              },
              child: const Text("Save"),
            ),
          ],
        ),
      ),
    ).then((_) {
      ctrl.dispose();
      keyCtrl.dispose();
    });
  }
}
