import 'dart:async';
import 'dart:convert';
import 'dart:io';
import '../lib/agent_store.dart';
import '../lib/desktop_service.dart';
import 'desktop_check.dart' show check;

Future<void> rejected(Future<dynamic> request, String label) async {
  try {
    await request;
  } on Problem {
    return;
  }
  throw StateError('Expected refusal: $label');
}

Future<void> main() async {
  final env = Platform.environment;
  final home = env['LAD_TEST_DATA']!;
  check(
      Directory(home).listSync().isEmpty &&
          env['LOCAL_OLLAMA_BASE_URL']!.startsWith('http://127.0.0.1:'),
      'fixture only');
  final service = DesktopService(env['LAD_ROOT']!, home);
  Future<Api> start(bool first) async {
    final ready = Completer<Api>();
    await service.start((e) {
      if (ready.isCompleted) return;
      switch (e['event']) {
        case 'setup':
          check(first, 'unexpected setup');
          service.respond({'password': 'fixture-password'});
        case 'ready':
          ready.complete(service.api!);
        case 'error':
        case 'modelError':
        case 'busy':
          ready.completeError(StateError('startup'));
      }
    });
    final api = await ready.future.timeout(const Duration(seconds: 35));
    await api.login('admin', 'fixture-password');
    return api;
  }

  try {
    var api = await start(true);
    var store = AgentStore(api);
    final Json plan = (await api.call('agents/teaching/plan',
        body: {'manual': true, 'prompt': ''}))['plan'];
    for (final mode in [
      'chat',
      'case',
      'grading',
      'debate',
      'compare',
      'explain'
    ]) {
      plan['mode'] = mode;
      final r = await api.call(
          'agents/teaching/${mode == "chat" ? "base" : "page"}',
          body: {'plan': plan, 'prompt': ''});
      check((r['spec']['workspace'] == null) == (mode == 'chat'), mode);
      await api.call('agents/teaching/check', body: {'spec': r['spec']});
    }
    print('PASS chat and five built-in modes, static checks');
    final spec = <String, dynamic>{
      'name': '复习手记',
      'role': '老师',
      'instructions': '第一版',
      'workspace': <String, dynamic>{
        'files': [
          {'path': 'index.html', 'content': '<h2>手记</h2><input id="note">'},
          {
            'path': 'script.js',
            'content': 'document.querySelector("#note").value="测试";'
          }
        ],
        'capabilities': []
      }
    };
    final bad = cloneMap(spec);
    setSource(bad['workspace'], 'script.js', 'function broken( {');
    try {
      await api.call('agents/teaching/check', body: {'spec': bad});
      throw StateError('invalid script');
    } on Problem catch (e) {
      check(
          e.diagnostic?['file'] == 'script.js' &&
              e.diagnostic?['diagnostic'] != null,
          'missing diagnostic');
    }
    print('PASS invalid script returns file and diagnostic');
    final img = await api.upload(
        'images?purpose=agent',
        'photo.png',
        base64Decode(
            'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='));
    spec['workspace']['background_image_id'] = img['image_id'];
    final draft = await store.draft(null, spec);
    await rejected(store.manifest(draft), 'draft export');
    final a = await store.publish(draft);
    final old =
        await api.call('conversations', body: {'agent_id': a['agent_id']});
    final v1 = (await store.versions(a)).single;
    final next = cloneMap(spec)..['instructions'] = '第二版';
    final d = await store.draft(a, next);
    await rejected(store.draft(a, spec), 'stale edit');
    check((await store.read(d))['instructions'] == '第二版', 'read draft');
    check((await store.manifest(d))['spec']['instructions'] == '第一版',
        'draft leaked');
    final v2 = await store.publish(d);
    final current =
        await api.call('conversations', body: {'agent_id': a['agent_id']});
    final original = await api.call('conversations/${old["conversation_id"]}');
    check(
        original['agent_config']['instructions'] == '第一版' &&
            current['agent_config']['instructions'] == '第二版',
        'snapshots');
    final delta =
        await store.diff(a, v1['version_id'], v2['published_version_id']);
    check(
        delta['changed'] &&
            delta['changes'].any((e) => e['field'] == 'instructions'),
        'diff');
    final restored = await store.restore(v2, v1);
    check(
        (await store.read(restored))['instructions'] == '第一版' &&
            restored['published_version_id'] == v2['published_version_id'],
        'restore');
    print(
        'PASS draft isolation, stale edit rejection, publish, diff, old snapshot, restore as draft');
    final knowledge = '${store.path(a)}/knowledge';
    await api.upload(knowledge, '笔记.md', utf8.encode('合同成立的测试资料'));
    final copy = await store.copy(restored, '副本');
    check(
        copy['file_count'] == 1 &&
            (await store.read(copy))['instructions'] == '第二版',
        'copy');
    await store.remove(copy);
    final manifest = await store.manifest(restored);
    final plain = await store.export(restored, manifest, {}, false);
    final lean = await store.inspect(plain);
    check(lean['documents'].isEmpty && lean['background'] == null,
        'default assets');
    final archive = await store.export(restored, manifest, {'笔记.md'}, true);
    final preview = await store.inspect(archive);
    check(
        preview['documents'].length == 1 &&
            preview['background'] != null &&
            (await store.list()).length == 1,
        'inspect only');
    await rejected(store.accept(plain, preview), 'changed content');
    final accepted = await store.accept(archive, preview);
    final imported = (await store.list())
        .singleWhere((e) => e['agent_id'] == accepted['agent_id']);
    check(imported['file_count'] == 1 && imported['imported_version'] != null,
        'import');
    final edited = await store.draft(imported, {...next, 'name': '保留我的修改'});
    final duplicate = await store.accept(archive, preview);
    check(
        duplicate['existing'] == true &&
            (await store.read(edited))['name'] == '保留我的修改',
        'duplicate');
    final reissued = await store.publish(edited);
    check(reissued['imported_version'] != null, 'trust lost after publish');
    final protectedHistory = StudioHistory()
      ..push({
        'request': '保存外部版本',
        'plan': null,
        'result': {
          'spec': await store.read(reissued),
          'summary': '导入后修改',
          'model_used': 'manual',
          'assumptions': [],
          'limitations': [],
          'changed_files': []
        }
      });
    await protectedHistory.save(api, origin: reissued);
    await store.remove(reissued);
    final loaded = StudioHistory()
      ..load(protectedHistory.key!,
          await api.call('agents/teaching/progress/${protectedHistory.key}'));
    check(loaded.imported, 'missing origin on restore');
    await loaded.save(api, copy: true);
    final safeCopy = await store.draft(null, loaded.selected['result']['spec'],
        sourceProgress: loaded.key);
    check(safeCopy['imported_version'] == imported['imported_version'],
        'restored draft lost trust marker');
    await store.remove(safeCopy);
    print(
        'PASS imported origin retained through progress, delete, restore and save as copy');
    check((await store.accept(archive, preview))['existing'] == false,
        'reimport');
    print(
        'PASS copy, private docs, opt-in image and document, ticket, inspect, duplicate, republish, delete and reimport');
    final history = StudioHistory();
    for (int i = 0; i < 21; i++) {
      history.push({
        'request': 'step $i',
        'plan': null,
        'result': {
          'spec': {...spec, 'instructions': 'step $i'},
          'summary': '手工修改',
          'model_used': 'manual',
          'assumptions': [],
          'limitations': [],
          'changed_files': []
        }
      });
    }
    history.cursor = 8;
    await history.save(api);
    final path = 'agents/teaching/progress/${history.key}';
    final stale = StudioHistory()..load(history.key!, await api.call(path));
    await history.save(api);
    await rejected(stale.save(api), 'progress conflict');
    await service.stop();
    api = await start(false);
    final saved = await api.call(path);
    check(
        saved['entries'].length == 20 &&
            saved['cursor'] == 8 &&
            saved['entries'][8]['result']['spec']['instructions'] == 'step 9',
        'progress');
    await rejected(
        api.call('$path?revision=1', method: 'DELETE'), 'stale delete');
    await api.call('$path?revision=${saved["revision"]}', method: 'DELETE');
    await rejected(api.call(path), 'deleted progress');
    print(
        'PASS 21 edits, 20 retained, cursor and configuration after restart, stale write and delete rejected');
  } finally {
    await service.stop();
  }
}
