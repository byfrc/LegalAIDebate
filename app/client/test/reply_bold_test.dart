import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import '../lib/desktop.dart';

void main() {
  testWidgets('Chinese punctuation does not break adjacent strong spans',
      (tester) async {
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: response('反应是出于**“不甘示弱”和“自我保护”**的本能。\n\n'
                '- **特殊考虑因素**：必须结合**“同年龄段未成年人的一般认识”**。\n'
                '- 引入了**“情境因素”和“主体特征（年龄/认知）”**作为变量。\n'
                '- **结论：**属于**正当防卫**。'))));
    final bold = StringBuffer();
    final plain = StringBuffer();
    for (final widget in tester.widgetList<RichText>(find.byType(RichText))) {
      plain.write(widget.text.toPlainText());
      widget.text.visitChildren((span) {
        if (span is TextSpan &&
            (span.style?.fontWeight?.value ?? 0) >= FontWeight.w600.value) {
          bold.write(span.text);
        }
        return true;
      });
    }
    expect(plain.toString(), isNot(contains('**')));
    expect(bold.toString(),
        '“不甘示弱”和“自我保护”特殊考虑因素“同年龄段未成年人的一般认识”“情境因素”和“主体特征（年龄/认知）”结论：正当防卫');
  });

  testWidgets(
      'Escapes, inline code, fenced code and unfinished markers remain literal',
      (tester) async {
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: response(r'示例：`写成**“代码”**即可`，保留\*\*原样\*\*。'
                '\n\n'
                '```\n写成**“代码块”**即可\n```\n\n'
                '输出到**“这里'))));
    final text = tester
        .widgetList<RichText>(find.byType(RichText))
        .map((w) => w.text.toPlainText())
        .join();
    expect(text, contains('写成**“代码”**即可'));
    expect(text, contains('写成**“代码块”**即可'));
    expect(text, contains('**原样**'));
    expect(text, contains('输出到**“这里'));
  });
}
