import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import '../lib/desktop.dart';

void main() {
  testWidgets('Case citation displays source and expandable paragraph',
      (tester) async {
    const title = '指导性案例225号 · 江某某正当防卫案';
    const source = '裁判要点 · 第1段 · Chinese Law Dataset · 缓存';
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: evidence([
      {
        'source_file': title,
        'location': '裁判要点 · 第1段',
        'source': 'Chinese Law Dataset · 缓存',
        'text': '测试裁判要点'
      }
    ]))));
    expect(find.text(source), findsOneWidget);
    await tester.tap(find.text(title));
    await tester.pumpAndSettle();
    expect(find.text('测试裁判要点'), findsOneWidget);
  });
}
