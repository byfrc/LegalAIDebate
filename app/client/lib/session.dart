import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'workspace_bridge.dart';

typedef Json = Map<String, dynamic>;

/// Only the test driver creates this temporary descriptor. No production login.
class Session {
  final Json config;
  final http = HttpClient()..findProxy = (_) => 'DIRECT';
  final calls = <String>[];
  WorkspaceBridge? bridge;
  int _epoch = 0;
  String get proof => bridge?.proof ?? '';
  final reports = StreamController<String>.broadcast();
  final Future<bool> Function(String kind) confirm;
  late HttpServer server;
  String bearer = '', key = '', mode = '';
  bool auto = false;

  Session(this.confirm)
      : config = jsonDecode(
            File(Platform.environment['LAD_LAB']!).readAsStringSync());

  Json get active => config['pages'][key];
  String get origin => 'http://127.0.0.1:${server.port}';

  Future<HttpClientResponse> api(String path, [Json? body]) async {
    final request = await http.openUrl(body == null ? 'GET' : 'POST',
        Uri.parse('http://127.0.0.1:${config["port"]}/api/$path'));
    request.followRedirects = false;
    request.cookies.add(Cookie('desktop_session', config['cookie']));
    if (bearer.isNotEmpty)
      request.headers.set('Authorization', 'Bearer $bearer');
    if (body != null) {
      request.headers.contentType = ContentType.json;
      request.add(utf8.encode(jsonEncode(body)));
    }
    final response = await request.close();
    if (response.statusCode != 200) {
      await response.drain();
      throw StateError('API ${response.statusCode}');
    }
    return response;
  }

  Future<Json> send(String path, Json body) async =>
      jsonDecode(await utf8.decoder.bind(await api(path, body)).join());

  Future<void> start() async {
    bearer = (await send('auth/login', {
      'username': 'workbench',
      'password': 'student-password',
      'subject': 'law'
    }))['access_token'];
    server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    server.listen(serve);
  }

  Stream<String> chat() async* {
    final response = await api('chat?stream=true', {
      'conversation_id': config['pages']['stream'],
      'use_rag': false,
      'messages': [
        {'role': 'user', 'content': '合同如何订立？'}
      ]
    });
    await for (final line
        in response.transform(utf8.decoder).transform(const LineSplitter())) {
      final e = jsonDecode(line);
      if (e['type'] == 'delta') yield e['text'];
      if (e['type'] == 'error') throw StateError('stream');
    }
  }

  String open(String name, String runtime) {
    key = name;
    mode = runtime;
    bridge = WorkspaceBridge(++_epoch);
    // Unique path forces a new document even when only the fragment changes.
    return '$origin/view/$_epoch#$proof';
  }

  Future<Json> action(Json data, String epoch) async {
    if (epoch.isEmpty ||
        epoch != proof ||
        mode != 'live' ||
        !['actions', 'civil'].contains(key)) throw StateError('stale');
    final kind = bridge!.accept(active['page'], data);
    final Json payload = data['payload'] ?? {};
    if (key == 'civil' && (kind != 'generate_text' || !await confirm(kind))) {
      return {'error': '未授权本次操作'};
    }
    if (kind == 'delete_record' && !await confirm(kind))
      return {'error': '已取消删除'};
    if (proof != epoch) throw StateError('expired');
    calls.add(kind);
    final result = await send(
        'conversations/${active["id"]}/workspace/actions', {
      'action_id': data['id'],
      'payload': payload,
      'image_ids': [],
      'cloud': null
    });
    if (epoch != proof) throw StateError('expired');
    if (kind == 'export_text') {
      await File('dist/m1/export.txt')
          .writeAsString(result['result']['content']);
    }
    return result;
  }

  // Exact allowlist. The validation runner adds fixture scripts, never app.js.
  static const assets = {
    '/workspace/sdk.js': 'app/frontend/workspace/sdk.js',
    '/workspace/runtime.js': 'app/frontend/workspace/runtime.js',
    '/workspace/studio-check.js': 'app/frontend/workspace/studio-check.js',
    '/vendor/marked.umd.js': 'app/frontend/vendor/marked.umd.js',
    '/vendor/purify.min.js': 'app/frontend/vendor/purify.min.js',
    '/workspace_markdown_runtime.js':
        'app/frontend/workspace_markdown_runtime.js',
    '/desktop.js': 'app/workspace_runtime/desktop.js',
    '/fixture.js': 'tests/frontend_parity/host.js',
    '/audit.js': 'tests/frontend_parity/audit.js',
  };

  Future<void> serve(HttpRequest req) async {
    final res = req.response, path = req.uri.path, epoch = proof;
    res.headers.set('Cache-Control', 'no-store');
    res.headers.set('X-Frame-Options', 'DENY');
    res.headers.set('Referrer-Policy', 'no-referrer');
    try {
      if (req.headers.value('host') != '127.0.0.1:${server.port}')
        throw StateError('host');
      if (req.method == 'GET' && path.startsWith('/view/')) {
        res.headers.contentType = ContentType.html;
        final shell =
            await File('app/workspace_runtime/host.html').readAsString();
        res.write(shell.replaceFirst('<!-- host-entry -->',
            '<script src="/audit.js"></script><script src="/fixture.js"></script>'));
      } else if (req.method == 'GET' && assets.containsKey(path)) {
        res.headers.contentType =
            ContentType('application', 'javascript', charset: 'utf-8');
        res.write(await File(assets[path]!).readAsString());
      } else {
        if (req.method != 'POST' ||
            epoch.isEmpty ||
            req.headers.value('origin') != origin ||
            req.headers.value('x-lab') != epoch ||
            req.contentLength < 0 ||
            req.contentLength > 150000) throw StateError('origin');
        final Json data = jsonDecode(await utf8.decoder.bind(req).join());
        if (proof != epoch) throw StateError('expired');
        if (path != '/job') bridge!.verify(data);
        Json result;
        switch (path) {
          case '/job':
            result = {
              ...bridge!.identity,
              'page': active['page'],
              'mode': mode,
              'key': key,
              'local': config['local'] == true,
              'recovery': config['recovery'],
              'auto': auto
            };
          case '/background':
            final id = active['page']['background_image_id'];
            if (id is! String || id.isEmpty || data['id'] != id)
              throw StateError('background');
            final image =
                await api('agent-backgrounds/${Uri.encodeComponent(id)}');
            final bytes = await image
                .fold<List<int>>(<int>[], (out, chunk) => out..addAll(chunk));
            if (proof != epoch ||
                image.headers.contentType?.primaryType != 'image') {
              throw StateError('background');
            }
            res.headers.contentType = image.headers.contentType;
            res.add(bytes);
            return;
          case '/action':
            result = await action(data, epoch);
          case '/report':
            final value = data['value'];
            if (key.startsWith('audit_') &&
                mode == 'preview' &&
                value is String &&
                RegExp(r'^audit-[a-z]{1,16}-[a-z]{1,16}$').hasMatch(value)) {
              reports.add(value);
              result = {'ok': true};
            } else {
              if (!['quiz-ok', 'actions-ok', 'civil-ok', 'repair-ok', 'failed']
                  .contains(value)) throw StateError('report');
              reports.add(value);
              result = {'ok': true};
            }
          default:
            throw StateError('route');
        }
        res.headers.contentType = ContentType.json;
        res.write(jsonEncode(result));
      }
    } catch (_) {
      res.statusCode = 403;
    } finally {
      await res.close();
    }
  }

  Future<void> close() async {
    bridge = null;
    http.close(force: true);
    await server.close(force: true);
    await reports.close();
  }
}
