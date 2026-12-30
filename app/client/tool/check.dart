// Run through tests/frontend_parity/lab.py. Only talks to its temporary runtime.
import 'dart:convert';
import 'dart:io';
import '../lib/session.dart';

Future<void> main() async {
  final s = Session((_) async => false);
  final client = HttpClient()..findProxy = (_) => 'DIRECT';
  await s.start();
  try {
    Future<int> post(String token, String origin,
        [String route = 'job', Json? body]) async {
      final r = await client.postUrl(Uri.parse('${s.origin}/$route'));
      r.headers.set('X-Lab', token);
      r.headers.set('Origin', origin);
      final b = utf8.encode(jsonEncode(body ?? {}));
      r.contentLength = b.length;
      r.add(b);
      final response = await r.close();
      await response.drain();
      return response.statusCode;
    }

    s.open('actions', 'preview');
    final old = s.proof;
    final preview = s.bridge!.identity;
    final image = s.active['page']['background_image_id'];
    final bg = {...preview, 'id': image};
    if (image == null ||
        await post(old, s.origin, 'background', bg) != 200 ||
        await post(old, s.origin, 'background', {...bg, 'id': 'other'}) !=
            403 ||
        await post(old, s.origin, 'action',
                {...preview, 'id': 'op1', 'request': 'preview'}) !=
            403) {
      throw StateError('background or preview isolation');
    }
    final status = [
      await post(old, s.origin),
      await post(old, 'null'),
      await post('wrong', s.origin),
      await post(old, s.origin, 'action')
    ];
    s.open('actions', 'live');
    status.add(await post(old, s.origin));
    final live = s.bridge!.identity;
    for (final wrong in [
      preview,
      {...live, 'epoch': preview['epoch']},
      {...live, 'instance': preview['instance']},
      {...live, 'protocol': 0},
    ]) {
      if (await post(s.proof, s.origin, 'action',
              {...wrong, 'id': 'op1', 'request': 'invalid'}) !=
          403) {
        throw StateError('wrong identity accepted');
      }
    }
    for (final id in ['', 'not_declared']) {
      if (await post(s.proof, s.origin, 'action',
              {...live, 'id': id, 'request': 'unknown-$id'}) !=
          403) {
        throw StateError('undeclared action accepted');
      }
    }
    final cancel = await s.action(
        {'request': 'delete', 'id': 'op2', 'payload': <String, dynamic>{}},
        s.proof);
    if (cancel['error'] != '已取消删除' ||
        s.calls.isNotEmpty ||
        status.join(',') != '200,403,403,403,403') throw StateError('guard');
    Future<void> reject(String id, Json data) async {
      try {
        await s.action({'request': id, 'id': 'op3', 'payload': data}, s.proof);
      } on StateError {
        return;
      }
      throw StateError('unexpected action accepted');
    }

    await reject('delete', {'prompt': 'duplicate'});
    await reject('large', {'prompt': 'x' * 34001});
    await reject('picture', {
      'image_ids': ['from-page']
    });
    if (s.calls.isNotEmpty) throw StateError('invalid payload reached API');

    final first = s.action({
      'request': 'slow',
      'id': 'op3',
      'payload': <String, dynamic>{'prompt': 'fixture', 'use_rag': false}
    }, s.proof);
    s.open('civil', 'preview');
    try {
      await first;
      throw StateError('stale action delivered');
    } on StateError catch (e) {
      if (e.message != 'expired') rethrow;
    }
    if (s.calls.length != 1) throw StateError('duplicate generation');
    final chunk = await s.chat().first;
    if (chunk != '要约') throw StateError('unexpected first delta');
    await Future<void>.delayed(const Duration(milliseconds: 200));
    final events = await s.chat().toList();
    if (events.length != 5) throw StateError('stream incomplete');
    print(
        'PASS desktop login, protocol, instance, epoch, background, origin, token, preview, stale page, denied delete, duplicate, oversized, image IDs, stale response, cancel and 5 new deltas');
  } finally {
    client.close(force: true);
    await s.close();
  }
}
