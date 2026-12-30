import 'dart:async';
import 'dart:convert';
import 'dart:io';
import '../lib/desktop_service.dart';
import '../lib/live_workspace.dart';

void check(bool value, String detail) {
  if (!value) throw StateError(detail);
}

Future<void> main() async {
  final root = Platform.environment['LAD_ROOT']!,
      data = Platform.environment['LAD_TEST_DATA']!;
  check(
      Platform.environment['LOCAL_OLLAMA_BASE_URL']!
          .startsWith('http://127.0.0.1:'),
      'isolated model');
  final service = DesktopService(root, data);
  Future<Api> boot(bool setup) async {
    final ready = Completer<Api>();
    await service.start((event) {
      switch (event['event']) {
        case 'setup':
          check(setup, 'unexpected setup');
          service.respond({'password': 'local-test-password'});
        case 'ready':
          ready.complete(service.api!);
        case 'modelError':
        case 'modelChoose':
        case 'busy':
        case 'error':
          if (!ready.isCompleted)
            ready.completeError(StateError(event['message'] ?? event['event']));
      }
    });
    return ready.future.timeout(const Duration(seconds: 35));
  }

  LiveWorkspace? host;
  try {
    var api = await boot(true);
    check((await api.login('admin', 'local-test-password'))['role'] == 'admin',
        'admin');
    await api.call('auth/register', body: {
      'username': 'student',
      'password': 'sample-pass',
      'password_confirm': 'sample-pass'
    });
    final inv = await api.call('models');
    check(inv['models'].any((e) => e['tag'] == 'fixture:1b' && e['installed']),
        'models');
    await api
        .call('models/current', method: 'PUT', body: {'tag': 'fixture:1b'});
    check(
        (await api.call('personal/restore', method: 'POST'))['active'] == false,
        'unexpected cloud');
    print(
        'PASS setup, desktop session, admin, registration, model catalog, local selection, no cloud');
    await api.call('knowledge/library', method: 'PUT', body: {'online': false});
    await api.upload('knowledge/upload?subject=law', 'cases.txt',
        utf8.encode('合同成立的要件包括要约与承诺。'));
    check((await api.call('knowledge/status'))['file_count'] == 1, 'index');
    final chat = await api.call('conversations', body: {'subject': 'law'});
    final id = chat['conversation_id'];
    final path = 'conversations/$id';
    final pic = await api.upload(
        'images?purpose=chat',
        'image.png',
        base64Decode(
            'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='));
    final client = directClient();
    final chunks = <String>[];
    final result = await api.chat({
      'messages': [
        {
          'role': 'user',
          'content': '合同要件',
          'image_ids': [pic['image_id']]
        }
      ],
      'conversation_id': id,
      'use_rag': false,
      'use_law_library': false
    }, client, chunks.add);
    client.close();
    check(
        chunks.length >= 2 &&
            chunks.join() == result['answer'] &&
            result['model_used'].contains('fixture:1b'),
        'stream model');
    await api.call('messages/' + result['assistant_message_id'] + '/feedback',
        body: {'rating': 5, 'feedback': '测试'});
    await api.call(path, method: 'PATCH', body: {'title': '法学复习'});
    check(
        utf8
            .decode(await api.bytes('$path/export?format=markdown'))
            .contains('合同'),
        'markdown');
    check((await api.bytes('$path/export?format=json')).isNotEmpty, 'json');
    check((await api.bytes('$path/images/' + pic['image_id'])).isNotEmpty,
        'image');
    print(
        'PASS knowledge index, streaming, selected model, image, feedback, rename, Markdown and JSON export');
    final a = await api.call('agents', body: {
      'name': '记录练习',
      'publish': true,
      'workspace': {
        'entry_html': '<input id="title"><button>保存</button>',
        'actions': [
          {'id': 'save', 'kind': 'save_record', 'label': '保存'},
          {'id': 'list', 'kind': 'list_records', 'label': '读取'}
        ],
        'data_fields': [
          {'key': 'title', 'label': '概念'}
        ]
      }
    });
    final work =
        await api.call('conversations', body: {'agent_id': a['agent_id']});
    final page = work['agent_config']['workspace'];
    host = LiveWorkspace(root, api);
    await host.start();
    var calls = 0;
    Future<Json> execute(String kind, String action, Json payload,
        bool Function() current) async {
      calls++;
      return (await api.call(
          'conversations/' + work['conversation_id'] + '/workspace/actions',
          body: {'action_id': action, 'payload': payload}))['result'];
    }

    final url = Uri.parse(host.open(page, execute));
    final h = HttpClient()..findProxy = ((_) => 'DIRECT');
    Future<dynamic> post(String route, Json data, {int expect = 200}) async {
      final req = await h.postUrl(url.resolve('/$route'));
      req.headers.set('origin', url.origin);
      req.headers.set('x-lab', url.fragment);
      final b = utf8.encode(jsonEncode(data));
      req.contentLength = b.length;
      req.add(b);
      final res = await req.close();
      final raw = await res.transform(utf8.decoder).join();
      check(res.statusCode == expect,
          'host status $route ' + res.statusCode.toString());
      return expect == 200 ? jsonDecode(raw) : null;
    }

    final job = await post('job', {});
    final identity = {
      for (final k in ['instance', 'epoch', 'protocol']) k: job[k]
    };
    final request = {
      ...identity,
      'id': 'save',
      'request': 'one',
      'payload': {
        'data': {'title': '要约'}
      }
    };
    await post('action', request);
    await post('action', request, expect: 403);
    final list = await post(
        'action', {...identity, 'id': 'list', 'request': 'two', 'payload': {}});
    check(
        list['result']['records'].single['data']['title'] == '要约' && calls == 2,
        'record read');
    host.open(page, execute);
    await post('job', {}, expect: 403);
    h.close(force: true);
    await host.close();
    host = null;
    print(
        'PASS real conversation snapshot, workspace persistence, duplicate rejection and revoked proof');
    api.logout();
    check((await api.login('student', 'sample-pass'))['role'] == 'student',
        'student');
    check((await api.call('conversations')).isEmpty, 'account isolation');
    await service.stop();
    api = await boot(false);
    await api.login('admin', 'local-test-password');
    final restored = await api.call(path);
    check(
        restored['title'] == '法学复习' &&
            restored['messages'].length == 2 &&
            restored['messages'].last['quality_feedback']['rating'] == 5,
        'restore');
    await api.call(path, method: 'DELETE');
    check(
        !(await api.call('conversations') as List)
            .any((e) => e['conversation_id'] == id),
        'delete');
    print(
        'PASS account isolation, restart, persisted history and feedback, deletion');
  } finally {
    await host?.close();
    await service.stop();
  }
}
