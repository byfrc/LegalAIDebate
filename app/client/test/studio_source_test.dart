import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import '../lib/desktop.dart';

void main() {
  test('one-based diagnostic offsets preserve Unicode and mixed line endings',
      () {
    const text = '案📝例\r\n判决\r结果\n甲\u2028乙\u2029丙';
    expect(sourceOffset(text, 1, 3), text.indexOf('例'));
    expect(sourceOffset(text, 1, 999), text.indexOf('\r'));
    expect(sourceOffset(text, 2, 2), text.indexOf('决'));
    expect(sourceOffset(text, 3, 1), text.indexOf('结'));
    expect(sourceOffset(text, 4, 1), text.indexOf('甲'));
    expect(sourceOffset(text, 5, 1), text.indexOf('乙'));
    expect(sourceOffset(text, 6, 1), text.indexOf('丙'));
    expect(sourceOffset(text, 9, 1), text.length);
    expect(sourceOffset('', 1, 1), 0);
  });
  testWidgets(
      'literal search wraps, file changes invalidate matches without editing',
      (t) async {
    const source = '例.📝\n测试.📝';
    final key = GlobalKey<StudioSourceState>();
    final edits = <String>[];
    Future<void> open(String name, String value) async {
      await t.pumpWidget(MaterialApp(
          home: Scaffold(
              body: SingleChildScrollView(
                  child: StudioSource(
                      key: key,
                      path: name,
                      source: value,
                      onChanged: edits.add)))));
      await t.pumpAndSettle();
    }

    await open('script.js', source);
    await t.tap(find.byType(TextField));
    await t.sendKeyDownEvent(LogicalKeyboardKey.controlLeft);
    await t.sendKeyEvent(LogicalKeyboardKey.keyF);
    await t.sendKeyUpEvent(LogicalKeyboardKey.controlLeft);
    await t.pumpAndSettle();
    await t.enterText(find.byType(TextField).first, '.📝');
    await t.pumpAndSettle();
    expect(find.text('共 2 处'), findsOneWidget);
    await t.tap(find.byTooltip('上一处'));
    await t.pumpAndSettle();
    final c = key.currentState!.code;
    expect(c.selection.baseOffset, source.lastIndexOf('.'));
    await t.tap(find.byTooltip('下一处'));
    await t.pumpAndSettle();
    expect(c.selection.baseOffset, source.indexOf('.'));
    expect(c.selection.textInside(c.text), '.📝');
    await open('styles.css', 'body {}');
    expect(c.text, 'body {}');
    expect(find.text('没有匹配内容'), findsOneWidget);
    expect(edits, isEmpty);
  });
  testWidgets('jump scrolls long source and selects the reported column',
      (t) async {
    final key = GlobalKey<StudioSourceState>();
    final source = List.generate(180, (i) => '// 注释 $i').join('\r\n');
    await t.pumpWidget(MaterialApp(
        home: Scaffold(
            body: SingleChildScrollView(
                child: StudioSource(
                    key: key,
                    path: 'script.js',
                    source: source,
                    onChanged: (_) => fail('unexpected edit'))))));
    key.currentState!.jump(180, 4);
    await t.pumpAndSettle();
    final code = key.currentState!.code;
    expect(code.selection.baseOffset, source.lastIndexOf('注释'));
    final scroll = t.state<ScrollableState>(find
        .descendant(
            of: find.byType(TextField), matching: find.byType(Scrollable))
        .last);
    expect(scroll.position.pixels, greaterThan(0));
    expect(code.text, source);
  });
}
