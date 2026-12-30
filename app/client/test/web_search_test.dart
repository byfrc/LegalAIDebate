import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import '../lib/desktop.dart';

void main() {
  testWidgets('Inline toggle disables web search without a second input',
      (tester) async {
    bool enabled = true;
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: StatefulBuilder(
                builder: (context, update) => WebSearchSwitch(
                    enabled: enabled,
                    available: true,
                    onToggle: () => update(() => enabled = !enabled))))));
    await tester.tap(find.text('联网搜索开'));
    await tester.pumpAndSettle();
    expect(enabled, isFalse);
    expect(find.byType(TextField), findsNothing);
    await tester.tap(find.text('联网搜索关'));
    await tester.pumpAndSettle();
    expect(enabled, isTrue);
  });

  testWidgets('Web evidence retains the visible URL and excerpt',
      (tester) async {
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: evidence([
      {
        'knowledge_scope': 'web',
        'source_file': '网页标题',
        'location': 'Exa 网页摘录',
        'text': '测试摘要',
        'source': 'https://example.org/legal'
      }
    ]))));
    await tester.tap(find.text('网页标题'));
    await tester.pumpAndSettle();
    for (final text in ['测试摘要', 'https://example.org/legal', '打开网页', '复制网址']) {
      expect(find.text(text), findsOneWidget);
    }
  });
}
