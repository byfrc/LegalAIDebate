// Opt-in test. Uses only a pre-installed local model and a throwaway data root.
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import '../lib/desktop_service.dart';

Future<void> main() async {
  if (Platform.environment['LOCAL_OLLAMA_BASE_URL'] !=
          'http://127.0.0.1:11434' ||
      Platform.environment['LOCAL_OLLAMA_MODEL'] != 'gemma4:12b')
    throw StateError('explicit loopback model required');
  final home = await Directory.systemTemp.createTemp('m3-local-');
  final service = DesktopService(Directory.current.path, home.path);
  final ready = Completer<void>();
  final client = directClient();
  try {
    await service.start((e) {
      switch (e['event']) {
        case 'setup':
          service.respond({'password': 'synthetic-admin'});
        case 'ready':
          ready.complete();
        case 'modelChoose':
        case 'modelError':
        case 'modelDownload':
        case 'modelUpgrade':
        case 'error':
          if (!ready.isCompleted)
            ready.completeError(StateError('local model unavailable'));
      }
    });
    await ready.future.timeout(const Duration(minutes: 4));
    final api = service.api!;
    await api.login('admin', 'synthetic-admin');
    await api.call('knowledge/library', method: 'PUT', body: {'online': false});
    final cache = Directory(home.path + '/cache/law-library')
        .listSync()
        .whereType<Directory>()
        .single;
    final title = jsonDecode(await File('app/backend/app/law_titles.json')
        .readAsString())['entries']['laws/civil-code'][0];
    await File(cache.path + '/civil-code.json').writeAsString(jsonEncode({
      'title': title,
      'status': 'effective',
      'id': 'civil-code',
      'effectiveDate': '2021-01-01',
      'articles': [
        {'id': 'test', 'displayNumber': '第五百七十七条', 'text': '合同违约责任的测试条文。'}
      ]
    }));
    final found =
        await api.call('knowledge/library/search', body: {'query': '民法典第577条'});
    if (found['evidence'].first['location'] != '第五百七十七条')
      throw StateError('cache lookup');
    print('PASS offline library catalog and synthetic article text');
    final chat = await api.call('conversations', body: {});
    var count = 0;
    final answer = await api.chat({
      'conversation_id': chat['conversation_id'],
      'messages': [
        {'role': 'user', 'content': '请仅用一句话说明学习计划的作用。'}
      ],
      'use_rag': false,
      'use_law_library': false,
      'max_tokens': 128
    }, client, (s) => count++);
    if (count == 0 ||
        !answer['model_used'].contains('gemma4:12b') ||
        answer['answer'].trim().isEmpty) throw StateError('model');
    print('PASS local gemma4:12b, $count deltas');
    for (final provider in ['deepseek', 'glm', 'qwen']) {
      final temp = await api.call('personal/$provider/temporary',
          body: {'key': 'synthetic-test-only'});
      final use = await api.call('personal/$provider/activate', body: {
        'handle': temp['handle'],
        'model': 'test-model',
        'remember': false
      });
      if (use['provider'] != provider) throw StateError('provider');
      for (final handle in [temp['handle'], use['handle']]) {
        await api
            .call('personal/$provider/disconnect', body: {'handle': handle});
      }
    }
    if ((await api.call('personal/restore', method: 'POST'))['active'] != false)
      throw StateError('remember');
    print(
        'PASS three temporary connections, activation and disconnection, no provider request');
    var expired = 0;
    api.expired = () => expired++;
    for (var i = 0; i < 2; i++) {
      final simulated = MockClient((request) async {
        if (request.headers.containsKey('Authorization') != (i == 0))
          throw StateError('expired token reused');
        return http.Response('{"detail":"expired"}', 401);
      });
      try {
        await api
            .chat({}, simulated, (_) => throw StateError('unexpected delta'));
        throw StateError('unexpected response');
      } on Problem catch (e) {
        if (e.text != 'expired') rethrow;
      } finally {
        simulated.close();
      }
    }
    if (expired != 1) throw StateError('session expiry callback');
    await api.login('admin', 'synthetic-admin');
    if ((await api.call('auth/me'))['username'] != 'admin')
      throw StateError('login after expiry');
    print('PASS synthetic 401 clears authorization once, re-login confirmed');
  } finally {
    client.close();
    await service.stop();
    await home.delete(recursive: true);
  }
}
