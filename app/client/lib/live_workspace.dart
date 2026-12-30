import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';
import 'workspace_bridge.dart';
import 'desktop_service.dart';

typedef ExecuteAction = Future<Json> Function(
    String kind, String id, Json payload, bool Function() current);

/// Only the trusted wrapper sees the per-view proof. No lab endpoints or fixtures.
class LiveWorkspace {
  final String root;
  final Api api;
  LiveWorkspace(this.root, this.api);
  HttpServer? _server;
  WorkspaceBridge? _instance;
  int _epoch = 0;
  Json? _page;
  ExecuteAction? _execute;
  Json? _preview;
  Completer<Json>? _result;
  static const assets = {
    '/workspace/sdk.js',
    '/workspace/runtime.js',
    '/workspace/studio-check.js',
    '/workspace_markdown_runtime.js',
    '/vendor/marked.umd.js',
    '/vendor/purify.min.js'
  };
  void revoke() {
    if (_result?.isCompleted == false) _result!.complete({'message': '预览已关闭'});
    _result = null;
    _preview = null;
    _instance = null;
    _execute = null;
    _page = null;
    _epoch++;
  }

  Future<void> start() async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    _server = server;
    server.listen((r) => _serve(server, r));
  }

  String open(Json page, ExecuteAction execute) {
    revoke();
    final bridge = WorkspaceBridge(++_epoch);
    _instance = bridge;
    _page = page;
    _execute = execute;
    return 'http://127.0.0.1:${_server!.port}/view/$_epoch#${bridge.proof}';
  }

  String preview(Json page, Json checks) {
    revoke();
    final bridge = WorkspaceBridge(++_epoch);
    _instance = bridge;
    _page = page;
    _preview = checks;
    _result = Completer<Json>();
    return 'http://127.0.0.1:${_server!.port}/view/$_epoch#${bridge.proof}';
  }

  Future<Json> get outcome =>
      _result!.future.timeout(const Duration(seconds: 15),
          onTimeout: () => {'message': '预览加载超时，请重新检查。', 'probe': 'timeout'});
  void resetProbe() {
    _result = Completer<Json>();
  }

  Future<void> close() async {
    revoke();
    await _server?.close(force: true);
  }

  Future<void> _serve(HttpServer server, HttpRequest req) async {
    final out = req.response,
        path = req.uri.path,
        instance = _instance,
        page = _page;
    final host = '127.0.0.1:${server.port}';
    final preview = _preview;
    final entry = preview == null ? 'live.js' : 'preview.js';
    bool current() => instance != null && instance == _instance;
    out.headers.set('Cache-Control', 'no-store');
    out.headers.set('X-Frame-Options', 'DENY');
    out.headers.set('Referrer-Policy', 'no-referrer');
    try {
      if (!current() ||
          instance == null ||
          page == null ||
          req.headers.value('host') != host) throw StateError('invalid');
      if (req.method == 'GET') {
        if (path == '/view/$_epoch') {
          out.headers.contentType = ContentType.html;
          final html = await File('$root/app/workspace_runtime/host.html')
              .readAsString();
          out.write(html.replaceFirst(
              '<!-- host-entry -->', '<script src="/$entry"></script>'));
        } else if (assets.contains(path) ||
            path == '/desktop.js' ||
            path == '/$entry') {
          final dir = assets.contains(path) ? 'frontend' : 'workspace_runtime';
          out.headers.contentType =
              ContentType('application', 'javascript', charset: 'utf-8');
          out.add(await File('$root/app/$dir$path').readAsBytes());
        } else {
          out.statusCode = 404;
        }
        return;
      }
      if (req.method != 'POST' ||
          req.headers.value('origin') != 'http://$host' ||
          req.headers.value('x-lab') != instance.proof ||
          req.contentLength < 0 ||
          req.contentLength > 150000) throw StateError('origin');
      final data = jsonDecode(await utf8.decoder.bind(req).join()) as Json;
      if (!current()) throw StateError('stale');
      if (path != '/job') instance.verify(data);
      out.headers.contentType = ContentType.json;
      switch (path) {
        case '/job':
          out.write(jsonEncode({
            ...instance.identity,
            'page': page,
            'mode': preview == null ? 'live' : 'preview',
            if (preview != null) 'checks': preview
          }));
        case '/report':
          if (preview == null ||
              _result == null ||
              _result!.isCompleted ||
              data['value'] is! Json) throw StateError('report');
          _result!.complete(data['value']);
          out.write('{}');
        case '/background':
          final id = page['background_image_id'];
          if (id is! String || id.isEmpty || data['id'] != id)
            throw StateError('id');
          final Uint8List b =
              await api.bytes('agent-backgrounds/${Uri.encodeComponent(id)}');
          if (!current()) throw StateError('stale');
          out.headers.contentType = ContentType(
              'image',
              b.first == 137
                  ? 'png'
                  : b.first == 82
                      ? 'webp'
                      : 'jpeg');
          out.add(b);
        case '/action':
          if (preview != null || _execute == null) throw StateError('preview');
          final kind = instance.accept(page, data);
          try {
            final result = await _execute!(kind, data['id'],
                data['payload'] ?? <String, dynamic>{}, current);
            if (current()) out.write(jsonEncode({'result': result}));
          } on Problem catch (e) {
            if (current()) out.write(jsonEncode({'error': e.text}));
          }
        default:
          throw StateError('route');
      }
    } catch (_) {
      out.statusCode = 403;
    } finally {
      try {
        await out.close();
      } catch (_) {}
    }
  }
}
