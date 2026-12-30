// Replay the release backend against a synthetic database, then exercise
// the Flutter client against a copy. Keep the original fixture untouched.
import 'dart:async';
import 'dart:typed_data';
import '../lib/agent_store.dart';
import 'dart:convert';
import 'dart:io';
import '../lib/desktop_service.dart';

void check(bool ok, String label) {
  if (!ok) throw StateError(label);
}

Future<void> main(List<String> args) async {
  final env = Platform.environment;
  final data = Directory(env['LAD_TEST_DATA']!);
  check(
      data.listSync().isEmpty &&
          env['LOCAL_OLLAMA_BASE_URL']!.startsWith('http://127.0.0.1:'),
      'fixture only');
  final release = args.single, current = env['LAD_ROOT']!;
  final original = Directory('${data.path}/original')..createSync();
  final copy = Directory('${data.path}/copy');
  String? path;
  final sharing = env['M4_INTEROP'] == '1';
  late Uint8List archive;
  const script = 'document.querySelector("#note").value="旧版课堂";';
  late final String private;
  final samples =
      Directory('$release/samples').listSync().whereType<File>().toList();
  final names = samples.map((f) => f.uri.pathSegments.last).toSet();
  check(names.length >= 5, 'missing samples');
  const password = 'isolated-upgrade-fixture';
  Future<void> run(String root, Directory home, String label,
      {bool first = false}) async {
    final service = DesktopService(root, home.path);
    final ready = Completer<Api>();
    try {
      await service.start((event) {
        if (ready.isCompleted) return;
        final kind = event['event'];
        if (kind == 'setup' && first) {
          service.respond({'password': password});
        } else if (kind == 'ready') {
          ready.complete(service.api!);
        } else if ([
          'error',
          'busy',
          'modelError',
          'modelChoose',
          'modelDownload',
          'setup'
        ].contains(kind)) {
          ready.completeError(StateError('Unexpected stage $kind'));
        }
      });
      final api = await ready.future.timeout(const Duration(seconds: 30));
      check((await api.login('admin', password))['role'] == 'admin', 'admin');
      if (first) {
        await api.call('auth/register', body: {
          'username': 'student',
          'password': password,
          'password_confirm': password
        });
        final chat = await api.call('conversations', body: {'subject': 'law'});
        path = 'conversations/${chat["conversation_id"]}';
        final client = directClient();
        try {
          final answer = await api.chat({
            'conversation_id': chat['conversation_id'],
            'messages': [
              {'role': 'user', 'content': '旧版复习'}
            ],
            'use_rag': false,
            'use_law_library': false
          }, client, (_) {});
          await api.call('messages/${answer["assistant_message_id"]}/feedback',
              body: {'rating': 4, 'feedback': '旧版评价'});
        } finally {
          client.close();
        }
        await api.call(path!, method: 'PATCH', body: {'title': '旧版历史'});
        final agent = await api.call('agents', body: {
          'name': '专属资料测试',
          'publish': true,
          if (sharing)
            'workspace': {
              'entry_html': '<input id="note">',
              'styles_css': 'input { color: blue; }',
              'script_js': script
            }
        });
        private = 'agents/${agent["agent_id"]}/knowledge';
        await api.upload(private, '专属.md', utf8.encode('专属资料中的合同练习'));
        for (final f in samples) {
          await api.upload('knowledge/upload?subject=law',
              f.uri.pathSegments.last, await f.readAsBytes());
        }
      }
      if (sharing && label != 'original unchanged') {
        final store = AgentStore(api);
        if (first) {
          final source = (await store.list()).single;
          archive = await store.export(
              source, await store.manifest(source), {'专属.md'}, false);
        } else {
          final details = await store.inspect(archive);
          final accepted = await store.accept(archive, details);
          final imported = (await store.list())
              .singleWhere((a) => a['agent_id'] == accepted['agent_id']);
          check(
              imported['file_count'] == 1 &&
                  imported['imported_version'] != null,
              'missing imported metadata');
          final spec = await store.read(imported);
          check(sourceOf(spec['workspace'], 'script.js') == script,
              'script changed');
          if (label == 'upgrade') {
            spec['name'] = '新版发布的手记';
            final published =
                await store.publish(await store.draft(imported, spec));
            archive = await store.export(
                published, await store.manifest(published), {'专属.md'}, false);
          } else {
            check(spec['name'] == '新版发布的手记', 'rollback import');
          }
          print(
              'PASS $label ZIP import, published source, script equality, private document, import marker');
        }
      }
      final row = await api.call(path!);
      check(row['title'] == (label == 'rollback' ? '新版改名' : '旧版历史'),
          'history title');
      check(
          row['messages'].length == 2 &&
              row['messages'].first['content'] == '旧版复习' &&
              row['messages'].last['quality_feedback']['rating'] == 4,
          'history and feedback');
      if (label == 'upgrade') {
        await api.call(path!, method: 'PATCH', body: {'title': '新版改名'});
        await api.upload(private, '临时.txt', utf8.encode('用于删除的资料'));
        check((await api.call(private))['file_count'] == 2, 'private upload');
        await api.call(
            '$private?filename=${Uri.encodeQueryComponent("临时.txt")}',
            method: 'DELETE');
      }
      final own = await api.call(private);
      check(own['sources'].single == '专属.md' && own['chunk_count'] > 0,
          'private index');
      final shared = await api.call('knowledge/status?subject=law');
      check(
          shared['file_count'] == names.length &&
              shared['chunk_count'] >= names.length &&
              (shared['sources'] as List).toSet().containsAll(names),
          'public index');
      print(
          'PASS $label, private document and public formats ${names.toList()..sort()}');
      api.logout();
      check((await api.login('student', password))['role'] == 'student',
          'student');
      check((await api.call('conversations')).isEmpty, 'isolation');
      print(
          'PASS $label, two accounts, role separation, title, messages and feedback');
    } finally {
      await service.stop();
    }
  }

  await run(release, original, 'release', first: true);
  final cp = await Process.run('/bin/cp', ['-R', original.path, copy.path]);
  check(cp.exitCode == 0, 'copy failed');
  await run(current, copy, 'upgrade');
  await run(release, copy, 'rollback');
  await run(release, original, 'original unchanged');
}
