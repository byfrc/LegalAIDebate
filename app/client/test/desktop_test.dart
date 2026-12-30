import 'dart:convert';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_math_fork/flutter_math.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import '../lib/desktop.dart';
import '../lib/desktop_service.dart';
import '../lib/workspace_bridge.dart';

void main() {
  test('UTF-8 and lines can split across network boundaries', () async {
    final api = Api(9631, 'test-cookie');
    addTearDown(api.close);
    final client = MockClient.streaming((request, body) async {
      expect(request.followRedirects, isFalse);
      expect(request.headers['Cookie'], 'desktop_session=test-cookie');
      expect(
          request.url.toString(), 'http://127.0.0.1:9631/api/chat?stream=true');
      expect(jsonDecode(utf8.decode(await body.toBytes()))['cloud'], isNull);
      final bytes = utf8.encode(
          '{"type":"progress","stage":"web","state":"running","label":"检索中"}\n{"type":"preview","text":"预览"}\n{"type":"delta","text":"合"}\n{"type":"delta","text":"同"}\r\n{"type":"done","answer":"合同"}');
      return http.StreamedResponse(
          Stream.fromIterable(bytes.map((i) => [i])), 200);
    });
    final result = StringBuffer();
    final steps = <Map>[];
    final previews = <String>[];
    final done = await api.chat({'cloud': null}, client, result.write,
        onProgress: steps.add, onPreview: previews.add);
    expect(previews.single, "预览");
    expect(steps.single['label'], '检索中');
    expect(done['answer'], result.toString());
    expect(result.toString(), '合同');
  });
  test('A failed or incomplete stream does not become a saved reply', () async {
    final api = Api(9631, 'mock');
    addTearDown(api.close);
    for (final response in [
      '{"type":"error","detail":"未完成"}\n',
      '{"type":"delta","text":"..."}\n'
    ]) {
      final client = MockClient(
          (req) async => http.Response.bytes(utf8.encode(response), 200));
      await expectLater(api.chat({}, client, (_) {}), throwsA(isA<Problem>()));
    }
  });
  test('Late events never reach the next login', () async {
    final api = Api(9631, 'mock');
    addTearDown(api.close);
    final client = MockClient((req) async {
      api.logout();
      return http.Response('{"type":"done","answer":"old"}', 200);
    });
    await expectLater(api.chat({}, client, (_) => fail('stale delta')),
        throwsA(isA<Problem>()));
  });
  test('Workspace request IDs belong to a single conversation instance', () {
    final page = {
      'capabilities': [
        {'id': 'ask', 'kind': 'generate_text'}
      ]
    };
    final one = WorkspaceBridge(1), two = WorkspaceBridge(2);
    final data = {
      ...one.identity,
      'request': 'a',
      'id': 'ask',
      'payload': {'prompt': 'test'}
    };
    one.verify(data);
    expect(one.accept(page, data), 'generate_text');
    expect(() => one.accept(page, data), throwsStateError);
    expect(() => two.verify(data), throwsStateError);
    expect(
        () => two.accept(page, {
              'request': 'b',
              'id': 'ask',
              'payload': {
                'image_ids': ['unauthorized']
              }
            }),
        throwsStateError);
  });
  testWidgets(
      'Inline formulas render in the native reply, image URLs stay inert',
      (tester) async {
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: response(
                r'**示例** $x^2$ ![外部图片](https://example.invalid/img.png)'))));
    await tester.pumpAndSettle();
    expect(find.byType(Math), findsOneWidget);
    expect(find.byType(Image), findsNothing);
    expect(find.text('外部图片'), findsOneWidget);
  });
  testWidgets('Narrow view and keyboard navigation of cloud confirmation',
      (tester) async {
    await tester.binding.setSurfaceSize(const Size(365, 540));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    bool? answer;
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: Builder(
                builder: (context) => TextButton(
                    onPressed: () async {
                      answer =
                          await confirm(context, '发送到个人 API？', '将发送历史消息和图片。');
                    },
                    child: const Text('请求'))))));
    await tester.tap(find.text('请求'));
    await tester.pumpAndSettle();
    await tester.sendKeyEvent(LogicalKeyboardKey.escape);
    await tester.pumpAndSettle();
    expect(answer, isFalse);
  });
}
