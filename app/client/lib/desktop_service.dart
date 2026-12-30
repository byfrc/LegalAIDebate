import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';
import 'dart:typed_data';
import 'package:http/http.dart' as http;
import 'package:http/io_client.dart';

typedef Json = Map<String, dynamic>;

class Problem implements Exception {
  final String text;
  final Json? diagnostic;
  Problem(this.text, [this.diagnostic]);
  @override
  String toString() => text;
}

class DesktopService {
  final String root, data;
  final bool packaged;
  DesktopService(this.root, this.data, {this.packaged = false});
  Process? process;
  Api? api;
  Future<void> start(void Function(Json) update,
      {bool choose = false, bool skip = false}) async {
    await stop();
    final win = Platform.isWindows;
    final python = packaged
        ? (win
            ? '$root/runtime/python.exe'
            : '${File(Platform.resolvedExecutable).parent.path}/DebateBackend')
        : '$root/app/backend/.venv/${win ? "Scripts/python.exe" : "bin/python"}';
    final random = Random.secure();
    final token =
        base64UrlEncode(List.generate(32, (_) => random.nextInt(256)));
    final child = await Process.start(
        python,
        [
          if (packaged && win) '$root/service/win_server.py',
          if (!packaged)
            '$root/app/desktop/${win ? "windows/win_server.py" : "server.py"}',
          data,
          '$root/app/frontend'
        ],
        workingDirectory: root,
        environment: {
          if (!packaged)
            'PYTHONPATH': ['$root/app/backend', '$root/app/desktop']
                .join(win ? ';' : ':'),
          'PYTHONUTF8': '1',
          'PYTHON_DOTENV_DISABLED': '1',
          'LAD_ASSETS': packaged ? root : '$root/dist/release-assets'
        });
    process = child;
    child.stderr.drain<void>();
    var ended = false;
    child.stdout.transform(utf8.decoder).transform(const LineSplitter()).listen(
        (line) {
      if (child != process) return;
      final event = jsonDecode(line) as Json;
      if (event.remove('token') != token || event['protocol'] != 1) return;
      if (event['event'] == 'ready') api = Api(event['port'], token);
      if (['busy', 'error'].contains(event['event'])) ended = true;
      update(event);
    }, onDone: () {
      if (child == process && !ended) {
        api?.close();
        api = null;
        update({'event': 'error', 'message': '本机服务已停止，请重新启动。'});
      }
    });
    respond({'token': token, 'chooseModel': choose, 'skipModel': skip});
  }

  void respond(Json data) =>
      process!.stdin.add(utf8.encode(jsonEncode(data) + '\n'));
  Future<void> stop() async {
    api?.close();
    api = null;
    final old = process;
    process = null;
    if (old == null) return;
    try {
      await old.stdin.close();
    } catch (_) {}
    try {
      await old.exitCode.timeout(const Duration(seconds: 9));
    } on TimeoutException {
      old.kill();
      await old.exitCode;
    }
  }
}

IOClient directClient() {
  final client = HttpClient()..connectionTimeout = const Duration(seconds: 10);
  client.findProxy = (_) => 'DIRECT';
  return IOClient(client);
}

class Api {
  final int port;
  final String _cookie;
  final _http = directClient();
  String _bearer = '';
  int _generation = 0;
  void Function()? expired;
  Api(this.port, this._cookie);
  Uri uri(String path) => Uri.parse('http://127.0.0.1:$port/api/$path');
  void logout() {
    _generation++;
    _bearer = '';
  }

  void close() {
    logout();
    _http.close();
  }

  Future<Json> login(String name, String password) async {
    logout();
    final user = await call('auth/login',
            body: {'username': name, 'password': password, 'subject': 'law'})
        as Json;
    _bearer = user.remove('access_token');
    return user;
  }

  Future<http.StreamedResponse> _send(http.BaseRequest req,
      [http.Client? client]) async {
    final generation = _generation;
    req.followRedirects = false;
    req.headers['Cookie'] = 'desktop_session=$_cookie';
    if (_bearer.isNotEmpty) req.headers['Authorization'] = 'Bearer $_bearer';
    final res = await (client ?? _http).send(req);
    if (generation != _generation) {
      await res.stream.listen(null).cancel();
      throw Problem('登录状态已改变');
    }
    if (res.statusCode >= 200 && res.statusCode < 300) return res;
    final text = await res.stream.bytesToString();
    if (res.statusCode == 401 &&
        _bearer.isNotEmpty &&
        generation == _generation) {
      logout();
      expired?.call();
    }
    dynamic detail;
    try {
      detail = jsonDecode(text)['detail'];
    } catch (_) {}
    if (detail is Json && detail['message'] is String) {
      throw Problem(
          [
            detail['message'],
            detail['suggestion'],
            [
              detail['phase'],
              detail['file'],
              if (detail['line'] != null) '第 ${detail['line']} 行',
              if (detail['column'] != null) '第 ${detail['column']} 列',
              detail['code'],
              detail['diagnostic']
            ].nonNulls.join(' · ')
          ].nonNulls.join('\n'),
          detail);
    }
    if (detail is List && detail.isNotEmpty && detail.first is Json) {
      final first = detail.first;
      throw Problem('请检查 ${first["loc"].join(" / ")} · ${first["msg"]}');
    }
    throw Problem(detail is String ? detail : '请求失败，请检查输入（${res.statusCode}）');
  }

  http.Request request(String path, String method, Json? body) {
    final r = http.Request(method, uri(path));
    if (body != null) {
      r.headers['Content-Type'] = 'application/json';
      r.bodyBytes = utf8.encode(jsonEncode(body));
    }
    return r;
  }

  Future<Uint8List> bytes(String path,
      {String? method, Json? body, http.Client? client}) async {
    final g = _generation;
    final result = await (await _send(
            request(path, method ?? (body == null ? 'GET' : 'POST'), body),
            client))
        .stream
        .toBytes();
    if (g != _generation) throw Problem('会话已结束');
    return result;
  }

  Future<dynamic> call(String path,
      {String? method, Json? body, http.Client? client}) async {
    final b = await bytes(path, method: method, body: body, client: client);
    return b.isEmpty ? null : jsonDecode(utf8.decode(b));
  }

  Future<Json> upload(String path, String name, Uint8List data,
      {Map<String, String> fields = const {}}) async {
    final g = _generation;
    final r = http.MultipartRequest('POST', uri(path));
    r.fields.addAll(fields);
    r.files.add(http.MultipartFile.fromBytes('file', data, filename: name));
    final result = await (await _send(r)).stream.bytesToString();
    if (g != _generation) throw Problem('会话已结束');
    return jsonDecode(result);
  }

  Future<Json> chat(Json body, http.Client client, void Function(String) delta,
      {void Function(Json)? onProgress,
      void Function(String)? onPreview}) async {
    final g = _generation;
    final stream =
        await _send(request('chat?stream=true', 'POST', body), client);
    await for (final line in stream.stream
        .transform(utf8.decoder)
        .transform(const LineSplitter())) {
      if (g != _generation) break;
      if (line.trim().isEmpty) continue;
      final e = jsonDecode(line);
      switch (e['type']) {
        case 'progress':
          onProgress?.call(e);
        case 'preview':
          onPreview?.call(e['text']);
        case 'delta':
          delta(e['text']);
        case 'error':
          throw Problem(e['detail'] ?? '生成失败');
        case 'done':
          if (e['answer'] is String) return e;
      }
    }
    throw Problem('连接中断，未收到完整回答。');
  }
}
