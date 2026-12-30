import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import '../lib/desktop.dart';

void main() {
  testWidgets('Progress returns after one second of silence', (tester) async {
    Future<void> show(int? last) async {
      await tester.pumpWidget(MaterialApp(
          home: Scaffold(
              body: SearchProgress(
                  seconds: 2,
                  flowing: inStreamBurst(2000, last),
                  steps: const [
            {'stage': 'selection', 'state': 'done', 'label': '已选用 2 条资料'},
            {'stage': 'generation', 'state': 'running', 'label': '正在生成回答'}
          ]))));
      await tester.pump(const Duration(milliseconds: 160));
    }

    final label = find.text('已选用 2 条资料 · 正在生成回答').hitTestable();
    await show(null);
    expect(label, findsOneWidget);
    await show(1001);
    expect(label, findsNothing);
    await show(1000);
    expect(label, findsOneWidget);
    await tester.tap(label);
    await tester.pump();
    await show(1999);
    expect(label, findsOneWidget);
  });
  testWidgets(
      'Markdown citations use the correct saved row without changing code',
      (tester) async {
    final rows = [
      {'source_file': '资料甲', 'knowledge_scope': 'agent', 'text': '第一份'},
      {
        'source_file': '资料乙',
        'knowledge_scope': 'web',
        'source': 'https://www.court.gov.cn/test',
        'text': '第二份'
      }
    ];
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: response('事实【证据2｜来源：资料乙】。结论[1]。无效[8]。 `[2]`', rows: rows))));
    await tester.pumpAndSettle();
    expect(find.widgetWithText(TextButton, '[1]'), findsOneWidget);
    expect(find.widgetWithText(TextButton, '[8]'), findsNothing);
    await tester.tap(find.widgetWithText(TextButton, '[2]'));
    await tester.pumpAndSettle();
    expect(find.text('第二份'), findsOneWidget);
    expect(find.text('第一份'), findsNothing);
    expect(find.text('打开网页'), findsOneWidget);
    await tester.tap(find.text('关闭'));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(TextButton, '[1]'));
    await tester.pumpAndSettle();
    expect(find.text('第一份'), findsOneWidget);
  });
  testWidgets('Progress starts collapsed and expands to the real steps',
      (tester) async {
    await tester.pumpWidget(const MaterialApp(
        home: Scaffold(
            body: SearchProgress(seconds: 3, steps: [
      {'label': '本地检索完成', 'state': 'done'},
      {'label': '正在搜索互联网', 'state': 'running'}
    ]))));
    expect(find.text('本地检索完成'), findsNothing);
    await tester.tap(find.text('正在搜索互联网'));
    await tester.pump();
    expect(find.text('本地检索完成'), findsOneWidget);
  });
}
