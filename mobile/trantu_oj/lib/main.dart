import 'package:cookie_jar/cookie_jar.dart';
import 'package:dio/dio.dart';
import 'package:dio_cookie_manager/dio_cookie_manager.dart';
import 'package:flutter/material.dart';
import 'package:path_provider/path_provider.dart';

const apiBase = 'https://trantuantu-online-judge.onrender.com';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final dir = await getApplicationSupportDirectory();
  final jar = PersistCookieJar(
    ignoreExpires: false,
    storage: FileStorage('${dir.path}/oj_cookies/'),
  );
  final dio = Dio(BaseOptions(
    baseUrl: apiBase,
    connectTimeout: const Duration(seconds: 20),
    receiveTimeout: const Duration(seconds: 30),
    headers: {'Accept': 'application/json', 'Content-Type': 'application/json'},
  ));
  dio.interceptors.add(CookieManager(jar));
  runApp(TranTuApp(api: OjApi(dio), cookies: jar));
}

class OjApi {
  OjApi(this.dio);
  final Dio dio;

  String error(Object e) {
    if (e is DioException) {
      final data = e.response?.data;
      if (data is Map && data['error'] != null) return data['error'].toString();
      return e.message ?? 'Không thể kết nối máy chủ.';
    }
    return 'Đã xảy ra lỗi. Vui lòng thử lại.';
  }

  Future<Map<String, dynamic>> login(String username, String password) async =>
      Map<String, dynamic>.from((await dio.post('/api/login', data: {
        'username': username, 'password': password,
      })).data);

  Future<void> register(String username, String password) async {
    await dio.post('/api/register', data: {'username': username, 'password': password});
  }

  Future<Map<String, dynamic>?> me() async {
    final data = (await dio.get('/api/me')).data as Map;
    if (data['user'] == null) return null;
    return Map<String, dynamic>.from(data['user'] as Map);
  }

  Future<List<dynamic>> problems() async =>
      List<dynamic>.from((await dio.get('/api/problems')).data as List);

  Future<Map<String, dynamic>> problem(String id) async =>
      Map<String, dynamic>.from((await dio.get('/api/problems/$id')).data);

  Future<List<dynamic>> submissions() async =>
      List<dynamic>.from((await dio.get('/api/submissions', queryParameters: {
        'scope': 'history', 'limit': 50,
      })).data as List);

  Future<Map<String, dynamic>> submit(String id, String code) async =>
      Map<String, dynamic>.from((await dio.post('/api/submit', data: {
        'problem_id': id, 'source_code': code, 'language_id': 54,
      })).data);
}

class TranTuApp extends StatelessWidget {
  const TranTuApp({super.key, required this.api, required this.cookies});
  final OjApi api;
  final PersistCookieJar cookies;

  @override
  Widget build(BuildContext context) {
    const navy = Color(0xFF142B55);
    return MaterialApp(
      title: 'TranTu OJ',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        useMaterial3: true,
        colorScheme: ColorScheme.fromSeed(seedColor: navy, brightness: Brightness.light),
        scaffoldBackgroundColor: const Color(0xFFF5F7FB),
        appBarTheme: const AppBarTheme(backgroundColor: Color(0xFFF5F7FB), centerTitle: false),
        cardTheme: CardThemeData(
          color: Colors.white, elevation: 0,
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(18)),
        ),
        inputDecorationTheme: InputDecorationTheme(
          filled: true, fillColor: Colors.white,
          border: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: BorderSide.none),
        ),
      ),
      home: AppGate(api: api, cookies: cookies),
    );
  }
}

class AppGate extends StatefulWidget {
  const AppGate({super.key, required this.api, required this.cookies});
  final OjApi api;
  final PersistCookieJar cookies;
  @override
  State<AppGate> createState() => _AppGateState();
}

class _AppGateState extends State<AppGate> {
  Map<String, dynamic>? user;
  bool loading = true;
  @override
  void initState() { super.initState(); _restore(); }
  Future<void> _restore() async {
    try { user = await widget.api.me(); } catch (_) { user = null; }
    if (mounted) setState(() => loading = false);
  }
  void signedIn(Map<String, dynamic> value) => setState(() { user = value; });
  Future<void> signOut() async {
    try { await widget.api.dio.post('/api/logout'); } catch (_) {}
    await widget.cookies.deleteAll();
    if (mounted) setState(() => user = null);
  }
  @override
  Widget build(BuildContext context) {
    if (loading) return const Scaffold(body: Center(child: CircularProgressIndicator()));
    if (user == null) return LoginScreen(api: widget.api, onSignedIn: signedIn);
    return HomeScreen(api: widget.api, user: user!, onSignOut: signOut);
  }
}

class LoginScreen extends StatefulWidget {
  const LoginScreen({super.key, required this.api, required this.onSignedIn});
  final OjApi api;
  final ValueChanged<Map<String, dynamic>> onSignedIn;
  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final username = TextEditingController();
  final password = TextEditingController();
  bool registering = false, busy = false;
  String? message;
  Future<void> go() async {
    setState(() { busy = true; message = null; });
    try {
      if (registering) {
        await widget.api.register(username.text.trim(), password.text);
        if (mounted) setState(() { registering = false; message = 'Đăng ký thành công. Hãy đăng nhập.'; });
      } else {
        final u = await widget.api.login(username.text.trim(), password.text);
        widget.onSignedIn(u);
      }
    } catch (e) {
      if (mounted) setState(() => message = widget.api.error(e));
    } finally { if (mounted) setState(() => busy = false); }
  }
  @override
  void dispose() { username.dispose(); password.dispose(); super.dispose(); }
  @override
  Widget build(BuildContext context) => Scaffold(
    body: SafeArea(child: Center(child: SingleChildScrollView(padding: const EdgeInsets.all(24), child: ConstrainedBox(
      constraints: const BoxConstraints(maxWidth: 440), child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Container(height: 76, width: 76, alignment: Alignment.center, decoration: BoxDecoration(color: const Color(0xFF142B55), borderRadius: BorderRadius.circular(22)), child: const Text('TT', style: TextStyle(color: Colors.white, fontSize: 30, fontWeight: FontWeight.w800))),
        const SizedBox(height: 24),
        const Text('TranTu OJ', style: TextStyle(fontSize: 30, fontWeight: FontWeight.w800)),
        const Text('Luyện lập trình. Chinh phục thử thách.', style: TextStyle(color: Colors.black54)),
        const SizedBox(height: 30),
        TextField(controller: username, autocorrect: false, decoration: const InputDecoration(labelText: 'Tên đăng nhập', prefixIcon: Icon(Icons.person_outline))),
        const SizedBox(height: 12),
        TextField(controller: password, obscureText: true, decoration: const InputDecoration(labelText: 'Mật khẩu', prefixIcon: Icon(Icons.lock_outline))),
        if (message != null) Padding(padding: const EdgeInsets.only(top: 12), child: Text(message!, style: TextStyle(color: message!.contains('thành công') ? Colors.green : Colors.red))),
        const SizedBox(height: 18),
        FilledButton(onPressed: busy ? null : go, child: Padding(padding: const EdgeInsets.all(12), child: busy ? const SizedBox(height: 20, width: 20, child: CircularProgressIndicator(strokeWidth: 2)) : Text(registering ? 'Tạo tài khoản' : 'Đăng nhập'))),
        TextButton(onPressed: busy ? null : () => setState(() { registering = !registering; message = null; }), child: Text(registering ? 'Đã có tài khoản? Đăng nhập' : 'Chưa có tài khoản? Đăng ký')),
        if (registering) const Text('Mật khẩu cần tối thiểu 8 ký tự. Tên đăng nhập gồm 3–24 chữ, số hoặc dấu gạch dưới.', textAlign: TextAlign.center, style: TextStyle(color: Colors.black54, fontSize: 12)),
      ]),
    )))),
  );
}

class HomeScreen extends StatefulWidget {
  const HomeScreen({super.key, required this.api, required this.user, required this.onSignOut});
  final OjApi api;
  final Map<String, dynamic> user;
  final Future<void> Function() onSignOut;
  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> {
  int tab = 0;
  @override
  Widget build(BuildContext context) {
    final pages = [
      ProblemsScreen(api: widget.api),
      SubmissionsScreen(api: widget.api),
      ProfileScreen(user: widget.user, onSignOut: widget.onSignOut),
    ];
    return Scaffold(
      appBar: AppBar(title: const Text('TranTu OJ', style: TextStyle(fontWeight: FontWeight.w800)), actions: [
        Padding(padding: const EdgeInsets.only(right: 16), child: CircleAvatar(backgroundColor: const Color(0xFFE5ECF8), child: Text((widget.user['username'] ?? 'T').toString().substring(0, 1).toUpperCase()))),
      ]),
      body: IndexedStack(index: tab, children: pages),
      bottomNavigationBar: NavigationBar(selectedIndex: tab, onDestinationSelected: (v) => setState(() => tab = v), destinations: const [
        NavigationDestination(icon: Icon(Icons.code), label: 'Bài tập'),
        NavigationDestination(icon: Icon(Icons.history), label: 'Bài nộp'),
        NavigationDestination(icon: Icon(Icons.person_outline), label: 'Tài khoản'),
      ]),
    );
  }
}

class ProblemsScreen extends StatefulWidget {
  const ProblemsScreen({super.key, required this.api});
  final OjApi api;
  @override
  State<ProblemsScreen> createState() => _ProblemsScreenState();
}
class _ProblemsScreenState extends State<ProblemsScreen> {
  late Future<List<dynamic>> future = widget.api.problems();
  String query = '';
  Future<void> refresh() async { setState(() => future = widget.api.problems()); await future; }
  @override
  Widget build(BuildContext context) => FutureBuilder<List<dynamic>>(
    future: future,
    builder: (context, snap) {
      if (snap.connectionState == ConnectionState.waiting) return const Center(child: CircularProgressIndicator());
      if (snap.hasError) return ErrorPanel(message: widget.api.error(snap.error!), retry: refresh);
      final all = snap.data ?? [];
      final items = all.where((e) => ('${e['id']} ${e['title']} ${e['category']}').toLowerCase().contains(query.toLowerCase())).toList();
      return RefreshIndicator(onRefresh: refresh, child: ListView(padding: const EdgeInsets.fromLTRB(16, 4, 16, 24), children: [
        Container(padding: const EdgeInsets.all(20), decoration: BoxDecoration(gradient: const LinearGradient(colors: [Color(0xFF142B55), Color(0xFF315B9B)]), borderRadius: BorderRadius.circular(20)), child: const Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('LUYỆN TẬP MỖI NGÀY', style: TextStyle(color: Colors.white70, fontSize: 11, letterSpacing: 1.2)),
          SizedBox(height: 8), Text('Sẵn sàng chinh phục\nthử thách mới?', style: TextStyle(color: Colors.white, fontSize: 23, fontWeight: FontWeight.bold)),
        ])),
        const SizedBox(height: 18),
        TextField(onChanged: (v) => setState(() => query = v), decoration: const InputDecoration(prefixIcon: Icon(Icons.search), hintText: 'Tìm bài theo mã hoặc tên')),
        const SizedBox(height: 12),
        Text('${items.length} bài tập', style: const TextStyle(fontWeight: FontWeight.w700)),
        const SizedBox(height: 8),
        ...items.map((p) => Card(child: ListTile(
          contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
          title: Text(p['title']?.toString() ?? 'Bài tập', style: const TextStyle(fontWeight: FontWeight.w700)),
          subtitle: Padding(padding: const EdgeInsets.only(top: 5), child: Text('${p['id']}  •  ${p['category'] ?? 'Chưa phân loại'}\n${p['subtasks_count'] ?? 0} subtasks  •  ${p['total_score'] ?? 0} điểm')),
          trailing: const Icon(Icons.chevron_right),
          onTap: () => Navigator.push(context, MaterialPageRoute(builder: (_) => ProblemScreen(api: widget.api, id: p['id'].toString()))),
        ))),
      ]));
    },
  );
}

class ProblemScreen extends StatefulWidget {
  const ProblemScreen({super.key, required this.api, required this.id});
  final OjApi api; final String id;
  @override
  State<ProblemScreen> createState() => _ProblemScreenState();
}
class _ProblemScreenState extends State<ProblemScreen> {
  late Future<Map<String, dynamic>> future = widget.api.problem(widget.id);
  final code = TextEditingController(text: '#include <bits/stdc++.h>\nusing namespace std;\n\nint main() {\n    ios::sync_with_stdio(false);\n    cin.tie(nullptr);\n\n    return 0;\n}\n');
  bool sending = false;
  @override
  void dispose() { code.dispose(); super.dispose(); }
  Future<void> send() async {
    setState(() => sending = true);
    try {
      final result = await widget.api.submit(widget.id, code.text);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(result['message']?.toString() ?? 'Đã nhận bài nộp.')));
    } catch (e) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(widget.api.error(e))));
    } finally { if (mounted) setState(() => sending = false); }
  }
  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(widget.id)),
    body: FutureBuilder<Map<String, dynamic>>(future: future, builder: (context, snap) {
      if (snap.connectionState == ConnectionState.waiting) return const Center(child: CircularProgressIndicator());
      if (snap.hasError) return ErrorPanel(message: widget.api.error(snap.error!), retry: () => setState(() => future = widget.api.problem(widget.id)));
      final p = snap.data!;
      return ListView(padding: const EdgeInsets.all(16), children: [
        Text(p['title']?.toString() ?? '', style: const TextStyle(fontSize: 22, fontWeight: FontWeight.bold)),
        const SizedBox(height: 8),
        Text('Điểm: ${p['total_score'] ?? 0}  •  Giới hạn: ${p['time_limit'] ?? 1}s', style: const TextStyle(color: Colors.black54)),
        const Divider(height: 28),
        const Text('Đề bài', style: TextStyle(fontSize: 17, fontWeight: FontWeight.bold)),
        const SizedBox(height: 8),
        SelectableText(p['statement']?.toString() ?? 'Chưa có nội dung.'),
        if (p['input_format'] != null) ...[const SizedBox(height: 16), const Text('Dữ liệu vào', style: TextStyle(fontWeight: FontWeight.bold)), SelectableText(p['input_format'].toString())],
        if (p['output_format'] != null) ...[const SizedBox(height: 16), const Text('Dữ liệu ra', style: TextStyle(fontWeight: FontWeight.bold)), SelectableText(p['output_format'].toString())],
        const SizedBox(height: 22),
        const Text('Mã nguồn C++', style: TextStyle(fontSize: 17, fontWeight: FontWeight.bold)),
        const SizedBox(height: 8),
        Container(height: 300, decoration: BoxDecoration(color: const Color(0xFF111827), borderRadius: BorderRadius.circular(14)), padding: const EdgeInsets.all(12), child: TextField(controller: code, maxLines: null, expands: true, style: const TextStyle(fontFamily: 'monospace', color: Color(0xFFE5E7EB), fontSize: 13), decoration: const InputDecoration(border: InputBorder.none, filled: false, hintText: 'Nhập mã C++...', hintStyle: TextStyle(color: Colors.white38)))),
        const SizedBox(height: 12),
        FilledButton.icon(onPressed: sending ? null : send, icon: const Icon(Icons.cloud_upload_outlined), label: Text(sending ? 'Đang gửi...' : 'Nộp bài')),
        const SizedBox(height: 12),
        const Text('Bản đầu tiên hỗ trợ nộp C++17 (Judge0 language ID 54). Kết quả chấm xem trong mục Bài nộp.', style: TextStyle(color: Colors.black54, fontSize: 12)),
      ]);
    }),
  );
}

class SubmissionsScreen extends StatefulWidget {
  const SubmissionsScreen({super.key, required this.api});
  final OjApi api;
  @override
  State<SubmissionsScreen> createState() => _SubmissionsScreenState();
}
class _SubmissionsScreenState extends State<SubmissionsScreen> {
  late Future<List<dynamic>> future = widget.api.submissions();
  Future<void> refresh() async { setState(() => future = widget.api.submissions()); await future; }
  @override
  Widget build(BuildContext context) => FutureBuilder<List<dynamic>>(future: future, builder: (context, snap) {
    if (snap.connectionState == ConnectionState.waiting) return const Center(child: CircularProgressIndicator());
    if (snap.hasError) return ErrorPanel(message: widget.api.error(snap.error!), retry: refresh);
    final rows = snap.data ?? [];
    return RefreshIndicator(onRefresh: refresh, child: rows.isEmpty
      ? ListView(children: const [SizedBox(height: 130), Center(child: Icon(Icons.inbox_outlined, size: 48, color: Colors.black38)), SizedBox(height: 12), Center(child: Text('Chưa có bài nộp nào'))])
      : ListView.builder(padding: const EdgeInsets.all(16), itemCount: rows.length, itemBuilder: (context, i) {
        final s = rows[i] as Map;
        final verdict = s['verdict']?.toString() ?? 'Queued';
        final score = s['score'] ?? 0, max = s['max_score'] ?? 0;
        return Card(child: ListTile(
          title: Text('${s['problem_id']}  ·  #${s['id']}', style: const TextStyle(fontWeight: FontWeight.bold)),
          subtitle: Text('${s['created_at'] ?? ''}\n$verdict'),
          trailing: Text('$score / $max', style: const TextStyle(fontWeight: FontWeight.bold)),
        ));
      }),
    );
  });
}

class ProfileScreen extends StatelessWidget {
  const ProfileScreen({super.key, required this.user, required this.onSignOut});
  final Map<String, dynamic> user; final Future<void> Function() onSignOut;
  @override
  Widget build(BuildContext context) => ListView(padding: const EdgeInsets.all(16), children: [
    Card(child: Padding(padding: const EdgeInsets.all(20), child: Column(children: [
      const CircleAvatar(radius: 34, child: Icon(Icons.person, size: 34)),
      const SizedBox(height: 12),
      Text(user['username']?.toString() ?? 'Tài khoản', style: const TextStyle(fontSize: 20, fontWeight: FontWeight.bold)),
      Text(user['is_admin'] == true ? 'Quản trị viên' : 'Thành viên', style: const TextStyle(color: Colors.black54)),
    ]))),
    const SizedBox(height: 12),
    Card(child: ListTile(leading: const Icon(Icons.info_outline), title: const Text('Về TranTu OJ'), subtitle: const Text('Ứng dụng luyện tập và chấm bài lập trình.'))),
    const SizedBox(height: 12),
    OutlinedButton.icon(onPressed: onSignOut, icon: const Icon(Icons.logout), label: const Text('Đăng xuất')),
  ]);
}

class ErrorPanel extends StatelessWidget {
  const ErrorPanel({super.key, required this.message, required this.retry});
  final String message; final VoidCallback retry;
  @override
  Widget build(BuildContext context) => Center(child: Padding(padding: const EdgeInsets.all(24), child: Column(mainAxisSize: MainAxisSize.min, children: [
    const Icon(Icons.cloud_off_outlined, size: 42, color: Colors.black45),
    const SizedBox(height: 12), Text(message, textAlign: TextAlign.center),
    const SizedBox(height: 12), OutlinedButton(onPressed: retry, child: const Text('Thử lại')),
  ])));
}
