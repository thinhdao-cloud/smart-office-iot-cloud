import 'dart:async';
import 'dart:convert';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:http/http.dart' as http;
import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'firebase_options.dart';

String _fcmBootError = '';

@pragma('vm:entry-point')
Future<void> _firebaseMessagingBackgroundHandler(RemoteMessage message) async {
  try {
    await Firebase.initializeApp(
      options: DefaultFirebaseOptions.currentPlatform,
    );
  } catch (_) {}
}

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  if (!kIsWeb) {
    try {
      await Firebase.initializeApp(
        options: DefaultFirebaseOptions.currentPlatform,
      );
      FirebaseMessaging.onBackgroundMessage(
        _firebaseMessagingBackgroundHandler,
      );
    } catch (e) {
      _fcmBootError = e.toString();
      debugPrint('Firebase init error: $e');
    }
  }

  runApp(const SmartOfficeMobileApp());
}

class ApplePalette {
  final Color bg;
  final Color surface;
  final Color surfaceRaised;
  final Color card;
  final Color ink;
  final Color body;
  final Color muted;
  final Color border;
  final Color primary;
  final Color warm;
  final Color ok;
  final Color danger;
  final Color alarmBg;
  final Color alarmBorder;

  const ApplePalette({
    required this.bg,
    required this.surface,
    required this.surfaceRaised,
    required this.card,
    required this.ink,
    required this.body,
    required this.muted,
    required this.border,
    required this.primary,
    required this.warm,
    required this.ok,
    required this.danger,
    required this.alarmBg,
    required this.alarmBorder,
  });

  static const light = ApplePalette(
    bg: Color(0xFFFFFFFF),
    surface: Color(0xFFF5F5F7),
    surfaceRaised: Color(0xFFEBEBED),
    card: Color(0xFFFFFFFF),
    ink: Color(0xFF000000),
    body: Color(0xFF1D1D1F),
    muted: Color(0xFF6E6E73),
    border: Color(0xFFD2D2D7),
    primary: Color(0xFF0071E3),
    warm: Color(0xFFB64400),
    ok: Color(0xFF1E7E34),
    danger: Color(0xFFC92A2A),
    alarmBg: Color(0xFFFFF2F0),
    alarmBorder: Color(0xFFF2B8B5),
  );

  static const dark = ApplePalette(
    bg: Color(0xFF090F16),
    surface: Color(0xFF181D24),
    surfaceRaised: Color(0xFF242930),
    card: Color(0xFF111720),
    ink: Color(0xFFF5F9FE),
    body: Color(0xFFE5EAF0),
    muted: Color(0xFF9BA0A6),
    border: Color(0xFF30353B),
    primary: Color(0xFF007BF7),
    warm: Color(0xFFFF8A4C),
    ok: Color(0xFF34C759),
    danger: Color(0xFFFF5C5C),
    alarmBg: Color(0xFF2A1618),
    alarmBorder: Color(0xFF6E2B30),
  );
}

class SmartOfficeMobileApp extends StatefulWidget {
  const SmartOfficeMobileApp({super.key});

  @override
  State<SmartOfficeMobileApp> createState() => _SmartOfficeMobileAppState();
}

class _SmartOfficeMobileAppState extends State<SmartOfficeMobileApp> {
  bool isDark = false;

  @override
  Widget build(BuildContext context) {
    final p = isDark ? ApplePalette.dark : ApplePalette.light;
    return MaterialApp(
      title: 'Smart Office — Nhân viên',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        useMaterial3: true,
        brightness: isDark ? Brightness.dark : Brightness.light,
        scaffoldBackgroundColor: p.bg,
        colorScheme: ColorScheme.fromSeed(
          seedColor: p.primary,
          brightness: isDark ? Brightness.dark : Brightness.light,
        ),
      ),
      home: MobileDashboardScreen(
        isDark: isDark,
        palette: p,
        onToggleTheme: () => setState(() => isDark = !isDark),
      ),
    );
  }
}

class MobileDashboardScreen extends StatefulWidget {
  final bool isDark;
  final ApplePalette palette;
  final VoidCallback onToggleTheme;

  const MobileDashboardScreen({
    super.key,
    required this.isDark,
    required this.palette,
    required this.onToggleTheme,
  });

  @override
  State<MobileDashboardScreen> createState() => _MobileDashboardScreenState();
}

class _MobileDashboardScreenState extends State<MobileDashboardScreen> {
  String serverUrl = 'https://smart-office-iot-cloud.onrender.com';
  String apiKey = '';

  double temp = 0.0, hum = 0.0;
  int ldr = 0;
  bool occupied = false, fan = false, light = false;
  bool autoFan = true, autoLight = true;
  String doorState = 'LOCKED';
  String lastEmployee = 'Chưa có';
  String lastSync = 'Đang kết nối...';
  bool connected = false;
  int _consecutiveFailures = 0;

  int comfortScore = 0;
  String comfortLabel = '--';
  int powerWatts = 0;
  bool ecoEnabled = true;
  int ecoSaved = 0;
  String forecastText = 'Đang đo';

  bool aiLoading = false;
  String? aiSource;
  String? aiSummary;
  List<String> aiExecuted = [];
  final TextEditingController _aiInputCtrl = TextEditingController();

  List<dynamic> activeAlarms = [];
  int? _lastAlarmId;
  String fcmStatus = 'Đang khởi tạo...';
  Timer? _timer;

  ApplePalette get p => widget.palette;

  @override
  void initState() {
    super.initState();
    _initFcm();
    _fetchTelemetry();
    _timer = Timer.periodic(
      const Duration(seconds: 3),
      (_) => _fetchTelemetry(),
    );
  }

  Future<void> _initFcm() async {
    if (kIsWeb) {
      setState(() => fcmStatus = 'Web preview (FCM tắt)');
      return;
    }
    if (_fcmBootError.isNotEmpty) {
      setState(() => fcmStatus = 'Lỗi init: $_fcmBootError');
      return;
    }
    try {
      final messaging = FirebaseMessaging.instance;
      final settings = await messaging.requestPermission(
        alert: true,
        badge: true,
        sound: true,
      );
      await messaging.subscribeToTopic('smart_office_alarms');
      if (!mounted) return;
      setState(() {
        fcmStatus =
            'OK (${settings.authorizationStatus.name}) · smart_office_alarms';
      });
    } catch (e) {
      if (!mounted) return;
      setState(() => fcmStatus = 'Lỗi FCM: $e');
    }
  }

  @override
  void dispose() {
    _timer?.cancel();
    _aiInputCtrl.dispose();
    super.dispose();
  }

  Map<String, String> _headers({bool jsonBody = false}) {
    final map = <String, String>{};
    if (jsonBody) map['Content-Type'] = 'application/json';
    if (apiKey.trim().isNotEmpty) map['X-API-Key'] = apiKey.trim();
    return map;
  }

  Future<void> _fetchTelemetry() async {
    try {
      final res = await http
          .get(Uri.parse('$serverUrl/api/telemetry/latest'))
          .timeout(const Duration(seconds: 8));
      if (res.statusCode == 200) {
        final data = jsonDecode(res.body) as Map<String, dynamic>;
        final z1 = (data['live']?['zone1'] ?? {}) as Map<String, dynamic>;
        final z2 = (data['live']?['zone2'] ?? {}) as Map<String, dynamic>;
        final analytics = (data['analytics'] ?? {}) as Map<String, dynamic>;
        final cross = (data['cross_zone'] ?? {}) as Map<String, dynamic>;
        final alarms = (data['alarms'] ?? []) as List<dynamic>;

        if (!mounted) return;
        setState(() {
          _consecutiveFailures = 0;
          connected = true;
          temp = (z2['temperature'] ?? 0).toDouble();
          hum = (z2['humidity'] ?? 0).toDouble();
          ldr = (z2['light_level'] ?? 0).toInt();
          fan = z2['fan'] == true;
          light = z2['light'] == true;
          autoFan = z2['auto_fan'] ?? z2['auto_mode'] ?? true;
          autoLight = z2['auto_light'] ?? z2['auto_mode'] ?? true;

          occupied = z1['occupied'] == true;
          doorState = (z1['door'] ?? 'LOCKED').toString();
          final emp = (z1['last_employee'] ?? 'None').toString();
          lastEmployee = (emp.isEmpty || emp == 'None') ? 'Chưa có' : emp;

          final syncRaw = (z2['updated_at'] ?? '--').toString();
          lastSync = syncRaw == 'Waiting...' ? 'Đang chờ' : syncRaw;

          if (analytics.isNotEmpty) {
            comfortScore = (analytics['comfort_score'] ?? 0).toInt();
            comfortLabel = (analytics['comfort_label'] ?? '--').toString();
            powerWatts = (analytics['power_watts'] ?? 0).toInt();
            final fc = (analytics['forecast'] ?? {}) as Map<String, dynamic>;
            if (fc['available'] == true) {
              final slope = (fc['slope_per_min'] ?? 0).toDouble();
              final arrow = slope >= 0.15 ? '↑' : (slope <= -0.15 ? '↓' : '→');
              forecastText = '${fc['predicted_5m']}°C $arrow';
            } else {
              forecastText = 'Đang đo';
            }
          }
          if (cross.isNotEmpty) {
            ecoEnabled = cross['eco_mode_enabled'] == true;
            ecoSaved = (cross['eco_saved_events'] ?? 0).toInt();
          }
          activeAlarms = alarms;
        });
        if (alarms.isNotEmpty) {
          final top = alarms.first as Map<String, dynamic>;
          final currentId = (top['id'] as num?)?.toInt();
          if (currentId != null && currentId != _lastAlarmId) {
            _lastAlarmId = currentId;
            HapticFeedback.heavyImpact();
            SystemSound.play(SystemSoundType.alert);
          }
        } else {
          _lastAlarmId = null;
        }
      } else {
        _consecutiveFailures++;
        if (_consecutiveFailures >= 3 && mounted) {
          setState(() {
            connected = false;
            lastSync = 'HTTP ${res.statusCode}';
          });
        }
      }
    } catch (_) {
      _consecutiveFailures++;
      if (_consecutiveFailures >= 3 && mounted) {
        setState(() {
          connected = false;
          lastSync = 'Mất kết nối';
        });
      }
    }
  }

  Future<void> _sendRpc(String method, bool params) async {
    HapticFeedback.selectionClick();
    if (mounted) {
      setState(() {
        if (method == 'unlockDoor') {
          doorState = 'UNLOCKED';
        } else if (method == 'lockDoor') {
          doorState = 'LOCKED';
        } else if (method == 'setFan') {
          fan = params;
          autoFan = false;
        } else if (method == 'setAutoFan') {
          autoFan = params;
        } else if (method == 'setLight') {
          light = params;
          autoLight = false;
        } else if (method == 'setAutoLight') {
          autoLight = params;
        } else if (method == 'setAutoMode') {
          autoFan = params;
          autoLight = params;
        }
      });
    }
    try {
      final res = await http.post(
        Uri.parse('$serverUrl/api/rpc'),
        headers: _headers(jsonBody: true),
        body: jsonEncode({'method': method, 'params': params}),
      );
      if (res.statusCode == 401 && mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Cần nhập API Key đúng trong mục Cài đặt.'),
          ),
        );
        return;
      }
      if (res.statusCode == 200 &&
          mounted &&
          (method == 'unlockDoor' || method == 'lockDoor')) {
        ScaffoldMessenger.of(context)
          ..hideCurrentSnackBar()
          ..showSnackBar(
            SnackBar(
              duration: const Duration(milliseconds: 1400),
              behavior: SnackBarBehavior.floating,
              content: Text(
                method == 'unlockDoor'
                    ? 'Đã mở khóa cửa (tự khóa sau 4 giây)'
                    : 'Đã khóa cửa Zone 1 ngay',
              ),
            ),
          );
      }
      await _fetchTelemetry();
    } catch (_) {}
  }

  Future<void> _clearAlarms() async {
    try {
      await http.post(
        Uri.parse('$serverUrl/api/alarms/clear'),
        headers: _headers(),
      );
      _lastAlarmId = null;
      await _fetchTelemetry();
    } catch (_) {}
  }

  Future<void> _sendAiChat([String? preset]) async {
    final msg = (preset ?? _aiInputCtrl.text).trim();
    if (msg.isEmpty) return;
    if (preset == null) _aiInputCtrl.clear();
    setState(() {
      aiLoading = true;
      aiExecuted = [];
      aiSummary = 'AI đang xử lý: "$msg"...';
    });
    try {
      final res = await http
          .post(
            Uri.parse('$serverUrl/api/ai/chat'),
            headers: _headers(jsonBody: true),
            body: jsonEncode({'message': msg}),
          )
          .timeout(const Duration(seconds: 12));
      if (!mounted) return;
      if (res.statusCode == 401) {
        setState(() {
          aiSource = 'Yêu cầu xác thực';
          aiSummary =
              'Cần nhập API Key đúng trong mục Cài đặt để AI điều khiển thiết bị.';
        });
        return;
      }
      if (res.statusCode == 200) {
        final data = jsonDecode(res.body) as Map<String, dynamic>;
        final acts = ((data['executed_actions'] ?? []) as List<dynamic>)
            .map((e) => e.toString())
            .toList();
        setState(() {
          aiSource = (data['source'] ?? 'Smart Office AI').toString();
          aiSummary = (data['reply'] ?? 'Đã xử lý xong.').toString();
          aiExecuted = acts;
        });
        if (acts.isNotEmpty) await _fetchTelemetry();
      } else {
        setState(() {
          aiSource = 'HTTP ${res.statusCode}';
          aiSummary = res.statusCode == 404
              ? 'Server hiện tại chưa có API /api/ai/chat (cần merge lên main cho Render hoặc đổi URL sang http://localhost:8000).'
              : 'Lỗi máy chủ (HTTP ${res.statusCode}).';
        });
      }
    } catch (e) {
      if (!mounted) return;
      setState(() {
        aiSource = 'Lỗi';
        aiSummary = 'Không thể kết nối AI Copilot: $e';
      });
    } finally {
      if (mounted) setState(() => aiLoading = false);
    }
  }

  void _showSettingsDialog() {
    final urlCtrl = TextEditingController(text: serverUrl);
    final keyCtrl = TextEditingController(text: apiKey);
    String healthResult = '';

    showDialog(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          backgroundColor: p.bg,
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(20),
            side: BorderSide(color: p.border),
          ),
          title: Text(
            'Cài đặt kết nối',
            style: TextStyle(color: p.ink, fontWeight: FontWeight.w600),
          ),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextField(
                controller: urlCtrl,
                style: TextStyle(color: p.ink, fontSize: 14),
                decoration: InputDecoration(
                  labelText: 'Server URL (Render / Local)',
                  labelStyle: TextStyle(color: p.muted),
                ),
              ),
              const SizedBox(height: 12),
              TextField(
                controller: keyCtrl,
                obscureText: true,
                style: TextStyle(color: p.ink, fontSize: 14),
                decoration: InputDecoration(
                  labelText: 'API Key (X-API-Key, tuỳ chọn)',
                  labelStyle: TextStyle(color: p.muted),
                ),
              ),
              const SizedBox(height: 10),
              Align(
                alignment: Alignment.centerLeft,
                child: Text(
                  'Push FCM: $fcmStatus',
                  style: TextStyle(fontSize: 11, color: p.muted),
                ),
              ),
              if (healthResult.isNotEmpty) ...[
                const SizedBox(height: 10),
                Align(
                  alignment: Alignment.centerLeft,
                  child: Text(
                    healthResult,
                    style: TextStyle(fontSize: 12, color: p.muted),
                  ),
                ),
              ],
            ],
          ),
          actions: [
            TextButton(
              onPressed: () async {
                final u = urlCtrl.text.trim().replaceAll(RegExp(r'/+$'), '');
                setDialogState(() => healthResult = 'Đang kiểm tra...');
                try {
                  final r = await http
                      .get(Uri.parse('$u/api/health'))
                      .timeout(const Duration(seconds: 5));
                  setDialogState(
                    () => healthResult = r.statusCode == 200
                        ? 'Kết nối OK (HTTP 200)'
                        : 'Lỗi HTTP ${r.statusCode}',
                  );
                } catch (e) {
                  setDialogState(() => healthResult = 'Lỗi: $e');
                }
              },
              child: Text('Kiểm tra', style: TextStyle(color: p.primary)),
            ),
            FilledButton(
              style: FilledButton.styleFrom(
                backgroundColor: p.primary,
                shape: const StadiumBorder(),
              ),
              onPressed: () {
                setState(() {
                  serverUrl =
                      urlCtrl.text.trim().replaceAll(RegExp(r'/+$'), '');
                  apiKey = keyCtrl.text.trim();
                });
                Navigator.pop(ctx);
                _fetchTelemetry();
              },
              child: const Text('Lưu', style: TextStyle(color: Colors.white)),
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: p.bg,
      appBar: AppBar(
        backgroundColor: p.bg,
        surfaceTintColor: Colors.transparent,
        elevation: 0,
        bottom: PreferredSize(
          preferredSize: const Size.fromHeight(1),
          child: Container(height: 1, color: p.border),
        ),
        title: Row(
          children: [
            Container(
              width: 8,
              height: 8,
              decoration: BoxDecoration(
                color: connected ? p.ok : p.danger,
                shape: BoxShape.circle,
              ),
            ),
            const SizedBox(width: 8),
            Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Smart Office',
                  style: TextStyle(
                    fontSize: 16,
                    fontWeight: FontWeight.w600,
                    color: p.ink,
                  ),
                ),
                Text(
                  'Trực tuyến · $lastSync',
                  style: TextStyle(fontSize: 11, color: p.muted),
                ),
              ],
            ),
          ],
        ),
        actions: [
          IconButton(
            tooltip: widget.isDark ? 'Chế độ sáng' : 'Chế độ tối',
            icon: Icon(
              widget.isDark
                  ? Icons.light_mode_outlined
                  : Icons.dark_mode_outlined,
              color: p.ink,
              size: 20,
            ),
            onPressed: widget.onToggleTheme,
          ),
          IconButton(
            tooltip: 'Cài đặt',
            icon: Icon(Icons.tune_rounded, color: p.ink, size: 20),
            onPressed: _showSettingsDialog,
          ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: _fetchTelemetry,
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 540),
            child: ListView(
              padding: const EdgeInsets.fromLTRB(16, 16, 16, 32),
              children: [
                if (activeAlarms.isNotEmpty) _buildAlarmCard(),
                _buildZone1Section(),
                const SizedBox(height: 20),
                _buildZone2Section(),
                const SizedBox(height: 20),
                _buildAiSmartCard(),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildAlarmCard() {
    final top = activeAlarms.first as Map<String, dynamic>;
    return Container(
      margin: const EdgeInsets.only(bottom: 16),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: p.alarmBg,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: p.alarmBorder),
      ),
      child: Row(
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Cảnh báo [${top['severity'] ?? 'ALARM'}]',
                  style: TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w600,
                    color: p.danger,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  (top['message'] ?? '').toString(),
                  style: TextStyle(fontSize: 13, color: p.body),
                ),
              ],
            ),
          ),
          const SizedBox(width: 8),
          FilledButton(
            style: FilledButton.styleFrom(
              backgroundColor: p.danger,
              shape: const StadiumBorder(),
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
            ),
            onPressed: _clearAlarms,
            child: const Text('Xóa',
                style: TextStyle(color: Colors.white, fontSize: 12)),
          ),
        ],
      ),
    );
  }

  Widget _buildZone1Section() {
    final unlocked = doorState == 'UNLOCKED';
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: p.surface,
        borderRadius: BorderRadius.circular(22),
        border: Border.all(color: p.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'ZONE 1 · ESP32-S3',
            style: TextStyle(
              fontSize: 11,
              fontWeight: FontWeight.w600,
              color: p.primary,
              letterSpacing: 0.4,
            ),
          ),
          const SizedBox(height: 2),
          Text(
            'Lối vào & Phòng họp',
            style: TextStyle(
              fontSize: 20,
              fontWeight: FontWeight.w600,
              color: p.ink,
            ),
          ),
          const SizedBox(height: 2),
          Text(
            'RFID MFRC522 · Servo · PIR · OLED · Buzzer',
            style: TextStyle(fontSize: 12, color: p.muted),
          ),
          const SizedBox(height: 12),
          Row(
            children: [
              Expanded(
                child: _infoTile(
                  label: 'PHÒNG HỌP (PIR)',
                  value: occupied ? 'Có người' : 'Phòng trống',
                  valueColor: occupied ? p.warm : p.ok,
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: _infoTile(
                  label: 'CỬA RA VÀO',
                  value: unlocked ? 'Đang mở' : 'Đã khóa',
                  valueColor: unlocked ? p.primary : p.ink,
                  footnote: lastEmployee,
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          Container(
            padding: const EdgeInsets.all(4),
            decoration: BoxDecoration(
              color: p.surfaceRaised,
              borderRadius: BorderRadius.circular(999),
            ),
            child: Row(
              children: [
                Expanded(
                  child: GestureDetector(
                    onTap: () => _sendRpc('unlockDoor', true),
                    child: AnimatedContainer(
                      duration: const Duration(milliseconds: 160),
                      height: 40,
                      alignment: Alignment.center,
                      decoration: BoxDecoration(
                        color: unlocked ? p.primary : Colors.transparent,
                        borderRadius: BorderRadius.circular(999),
                      ),
                      child: Text(
                        'Mở cửa (4s)',
                        style: TextStyle(
                          color: unlocked ? Colors.white : p.ink,
                          fontWeight: FontWeight.w600,
                          fontSize: 13,
                        ),
                      ),
                    ),
                  ),
                ),
                Expanded(
                  child: GestureDetector(
                    onTap: () => _sendRpc('lockDoor', true),
                    child: AnimatedContainer(
                      duration: const Duration(milliseconds: 160),
                      height: 40,
                      alignment: Alignment.center,
                      decoration: BoxDecoration(
                        color: !unlocked ? p.primary : Colors.transparent,
                        borderRadius: BorderRadius.circular(999),
                      ),
                      child: Text(
                        'Khóa cửa ngay',
                        style: TextStyle(
                          color: !unlocked ? Colors.white : p.ink,
                          fontWeight: FontWeight.w600,
                          fontSize: 13,
                        ),
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildZone2Section() {
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: p.surface,
        borderRadius: BorderRadius.circular(22),
        border: Border.all(color: p.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'ZONE 2 · ESP32-S3',
                    style: TextStyle(
                      fontSize: 11,
                      fontWeight: FontWeight.w600,
                      color: p.primary,
                      letterSpacing: 0.4,
                    ),
                  ),
                  const SizedBox(height: 2),
                  Text(
                    'Không gian Làm việc',
                    style: TextStyle(
                      fontSize: 20,
                      fontWeight: FontWeight.w600,
                      color: p.ink,
                    ),
                  ),
                ],
              ),
              OutlinedButton(
                style: OutlinedButton.styleFrom(
                  foregroundColor: p.primary,
                  side: BorderSide(color: p.primary),
                  shape: const StadiumBorder(),
                  padding:
                      const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                ),
                onPressed: () => _sendRpc('setAutoMode', true),
                child: const Text('Tự động tất cả',
                    style:
                        TextStyle(fontSize: 12, fontWeight: FontWeight.w600)),
              ),
            ],
          ),
          const SizedBox(height: 2),
          Text(
            'DHT22 · LDR · Relay Quạt · Relay Đèn',
            style: TextStyle(fontSize: 12, color: p.muted),
          ),
          const SizedBox(height: 12),
          Row(
            children: [
              Expanded(
                child: _infoTile(
                  label: 'NHIỆT ĐỘ',
                  value: '${temp.toStringAsFixed(1)}°C',
                  valueColor: p.warm,
                  centered: true,
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: _infoTile(
                  label: 'ĐỘ ẨM',
                  value: '${hum.toStringAsFixed(0)}%',
                  valueColor: p.primary,
                  centered: true,
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: _infoTile(
                  label: 'ÁNH SÁNG',
                  value: '$ldr',
                  valueColor: p.ink,
                  centered: true,
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          _actuatorCard(
            title: 'Quạt điều hòa (GPIO 7)',
            statusText:
                '${fan ? 'Đang bật' : 'Đang tắt'} · ${autoFan ? 'AUTO' : 'THỦ CÔNG'}',
            statusColor: fan ? p.primary : p.muted,
            activeIndex: autoFan ? 2 : (fan ? 0 : 1),
            onOn: () => _sendRpc('setFan', true),
            onOff: () => _sendRpc('setFan', false),
            onAuto: () => _sendRpc('setAutoFan', true),
          ),
          const SizedBox(height: 10),
          _actuatorCard(
            title: 'Đèn văn phòng (GPIO 6)',
            statusText:
                '${light ? 'Đang bật' : 'Đang tắt'} · ${autoLight ? 'AUTO' : 'THỦ CÔNG'}',
            statusColor: light ? p.warm : p.muted,
            activeIndex: autoLight ? 2 : (light ? 0 : 1),
            onOn: () => _sendRpc('setLight', true),
            onOff: () => _sendRpc('setLight', false),
            onAuto: () => _sendRpc('setAutoLight', true),
          ),
        ],
      ),
    );
  }

  Widget _buildAiSmartCard() {
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: p.surface,
        borderRadius: BorderRadius.circular(22),
        border: Border.all(color: p.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'AI COPILOT & DỰ BÁO NHIỆT ĐỘ',
            style: TextStyle(
              fontSize: 11,
              fontWeight: FontWeight.w600,
              color: p.primary,
            ),
          ),
          const SizedBox(height: 4),
          Text(
            'Tiện nghi: $comfortScore/100 ($comfortLabel) · Dự báo 5p: $forecastText',
            style: TextStyle(
                fontSize: 13, fontWeight: FontWeight.w600, color: p.ink),
          ),
          Text(
            'Công suất: ${powerWatts}W · Eco: ${ecoEnabled ? 'Bật ($ecoSaved lần)' : 'Đang tắt'}',
            style: TextStyle(fontSize: 12, color: p.muted),
          ),
          const SizedBox(height: 10),
          Row(
            children: [
              Expanded(
                child: TextField(
                  controller: _aiInputCtrl,
                  style: TextStyle(color: p.ink, fontSize: 13),
                  onSubmitted: (_) => _sendAiChat(),
                  decoration: InputDecoration(
                    hintText:
                        'Ra lệnh: "Bật quạt", "Mở cửa", "Chuẩn bị họp"...',
                    hintStyle: TextStyle(color: p.muted, fontSize: 12),
                    filled: true,
                    fillColor: p.card,
                    isDense: true,
                    contentPadding: const EdgeInsets.symmetric(
                        horizontal: 14, vertical: 10),
                    border: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(999),
                      borderSide: BorderSide(color: p.border),
                    ),
                    enabledBorder: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(999),
                      borderSide: BorderSide(color: p.border),
                    ),
                  ),
                ),
              ),
              const SizedBox(width: 8),
              FilledButton(
                style: FilledButton.styleFrom(
                  backgroundColor: p.primary,
                  shape: const StadiumBorder(),
                  padding:
                      const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                ),
                onPressed: aiLoading ? null : () => _sendAiChat(),
                child: Text(
                  aiLoading ? '...' : 'Gửi',
                  style: const TextStyle(
                      color: Colors.white,
                      fontSize: 12,
                      fontWeight: FontWeight.w600),
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          Wrap(
            spacing: 6,
            runSpacing: 6,
            children: [
              _aiChip('Chuẩn bị phòng họp', 'Chuẩn bị phòng họp'),
              _aiChip('Mở cửa đón khách', 'Có khách đến, mở cửa giúp tôi'),
              _aiChip('Rời phòng', 'Rời văn phòng, tiết kiệm điện'),
              _aiChip('Dự báo nhiệt', 'Dự báo nhiệt độ hiện tại thế nào?'),
            ],
          ),
          if (aiSummary != null) ...[
            const SizedBox(height: 12),
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                color: p.card,
                borderRadius: BorderRadius.circular(14),
                border: Border.all(color: p.border),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  if (aiSource != null)
                    Text(
                      aiSource!,
                      style: TextStyle(
                          fontSize: 11,
                          fontWeight: FontWeight.w600,
                          color: p.primary),
                    ),
                  if (aiExecuted.isNotEmpty) ...[
                    const SizedBox(height: 6),
                    Wrap(
                      spacing: 6,
                      runSpacing: 4,
                      children: aiExecuted
                          .map((a) => Container(
                                padding: const EdgeInsets.symmetric(
                                    horizontal: 8, vertical: 2),
                                decoration: BoxDecoration(
                                  color: p.ok.withValues(alpha: 0.14),
                                  borderRadius: BorderRadius.circular(999),
                                ),
                                child: Text(
                                  '✓ $a',
                                  style: TextStyle(
                                      fontSize: 11,
                                      fontWeight: FontWeight.w600,
                                      color: p.ok),
                                ),
                              ))
                          .toList(),
                    ),
                  ],
                  const SizedBox(height: 6),
                  Text(
                    aiSummary!,
                    style: TextStyle(fontSize: 13, height: 1.45, color: p.body),
                  ),
                ],
              ),
            ),
          ],
        ],
      ),
    );
  }

  Widget _aiChip(String label, String prompt) {
    return GestureDetector(
      onTap: aiLoading ? null : () => _sendAiChat(prompt),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
        decoration: BoxDecoration(
          color: p.card,
          borderRadius: BorderRadius.circular(999),
          border: Border.all(color: p.border),
        ),
        child: Text(label,
            style: TextStyle(
                fontSize: 11, fontWeight: FontWeight.w500, color: p.body)),
      ),
    );
  }

  Widget _infoTile({
    required String label,
    required String value,
    required Color valueColor,
    String? footnote,
    bool centered = false,
  }) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 12),
      decoration: BoxDecoration(
        color: p.card,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: p.border),
      ),
      child: Column(
        crossAxisAlignment:
            centered ? CrossAxisAlignment.center : CrossAxisAlignment.start,
        children: [
          Text(
            label,
            style: TextStyle(
                fontSize: 10, fontWeight: FontWeight.w600, color: p.muted),
          ),
          const SizedBox(height: 4),
          Text(
            value,
            style: TextStyle(
                fontSize: 18, fontWeight: FontWeight.w600, color: valueColor),
          ),
          if (footnote != null) ...[
            const SizedBox(height: 2),
            Text(
              footnote,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(fontSize: 11, color: p.muted),
            ),
          ],
        ],
      ),
    );
  }

  Widget _actuatorCard({
    required String title,
    required String statusText,
    required Color statusColor,
    required int activeIndex,
    required VoidCallback onOn,
    required VoidCallback onOff,
    required VoidCallback onAuto,
  }) {
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: p.card,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: p.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Text(title,
                  style: TextStyle(
                      fontSize: 12, fontWeight: FontWeight.w600, color: p.ink)),
              Text(statusText,
                  style: TextStyle(
                      fontSize: 11,
                      fontWeight: FontWeight.w600,
                      color: statusColor)),
            ],
          ),
          const SizedBox(height: 10),
          Container(
            padding: const EdgeInsets.all(3),
            decoration: BoxDecoration(
              color: p.surfaceRaised,
              borderRadius: BorderRadius.circular(999),
            ),
            child: Row(
              children: [
                _segPill('Bật', activeIndex == 0, onOn),
                _segPill('Tắt', activeIndex == 1, onOff),
                _segPill('Tự động', activeIndex == 2, onAuto),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _segPill(String label, bool active, VoidCallback onTap) {
    return Expanded(
      child: GestureDetector(
        onTap: onTap,
        child: Container(
          height: 36,
          alignment: Alignment.center,
          decoration: BoxDecoration(
            color: active ? p.primary : Colors.transparent,
            borderRadius: BorderRadius.circular(999),
          ),
          child: Text(
            label,
            style: TextStyle(
              fontSize: 12,
              fontWeight: FontWeight.w600,
              color: active ? Colors.white : p.body,
            ),
          ),
        ),
      ),
    );
  }
}
