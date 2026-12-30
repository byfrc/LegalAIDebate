import 'dart:ui' show PointerDeviceKind;
import 'package:flutter/rendering.dart'
    show RenderParagraph, RenderRepaintBoundary;
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import '../lib/desktop.dart';

void main() {
  testWidgets(
      'Selection fills a level band across numbers, quotes and bold text',
      (tester) async {
    const label = '案例“225号”案。';
    final key = GlobalKey();
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: RepaintBoundary(
      key: key,
      child: ColoredBox(color: Colors.white, child: response('案例**“225号”**案。')),
    ))));
    await tester.pumpAndSettle();
    final region = tester
        .state<SelectionAreaState>(find.byType(SelectionArea))
        .selectableRegion;
    region.selectAll(SelectionChangedCause.keyboard);
    await tester.pumpAndSettle();
    final paragraph = tester.renderObject<RenderParagraph>(
        find.byWidgetPredicate(
            (w) => w is RichText && w.text.toPlainText() == label));
    final boundary =
        key.currentContext!.findRenderObject()! as RenderRepaintBoundary;
    final width = paragraph
        .getOffsetForCaret(const TextPosition(offset: label.length), Rect.zero)
        .dx
        .floor();
    expect(width, greaterThan(20));
    await tester.runAsync(() async {
      final image = await boundary.toImage();
      try {
        final data = (await image.toByteData())!;
        final edges = <(int, int)>{};
        for (int x = 1; x < width - 1; x++) {
          final selected = [
            for (int y = 0; y < image.height; y++)
              if (data.getUint8(4 * (y * image.width + x)) < 245) y
          ];
          expect(selected, isNotEmpty);
          edges.add((selected.first, selected.last));
        }
        expect(edges, hasLength(1));
        expect(edges.single.$2 - edges.single.$1 + 1, greaterThanOrEqualTo(19));
      } finally {
        image.dispose();
      }
    });
    region.clearSelection();
    await tester.pumpAndSettle();
  });

  for (final platform in [TargetPlatform.macOS, TargetPlatform.windows]) {
    testWidgets('Drag and copy part of a formatted reply on $platform',
        (tester) async {
      String? copied;
      final messenger = tester.binding.defaultBinaryMessenger;
      messenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
        if (call.method == 'Clipboard.setData') copied = call.arguments['text'];
        return null;
      });
      addTearDown(() =>
          messenger.setMockMethodCallHandler(SystemChannels.platform, null));
      await tester.pumpWidget(MaterialApp(
          home: Scaffold(
              body: ListView(children: [
        response('开头**“重点内容”**\n\n第二段结尾'),
        const Text('复制正文'),
      ]))));
      await tester.pumpAndSettle();
      Offset caret(String text, int offset) {
        final paragraph = tester.renderObject<RenderParagraph>(
            find.byWidgetPredicate(
                (w) => w is RichText && w.text.toPlainText() == text));
        return paragraph.localToGlobal(paragraph.getOffsetForCaret(
                TextPosition(offset: offset), Rect.zero) +
            const Offset(0, 6));
      }

      final start = caret('开头“重点内容”', 2);
      final end = caret('第二段结尾', 3);
      final mouse =
          await tester.startGesture(start, kind: PointerDeviceKind.mouse);
      await mouse.moveTo(caret('开头“重点内容”', 5));
      await tester.pump();
      await mouse.moveTo(end);
      await mouse.up();
      await tester.pumpAndSettle();
      final mod = platform == TargetPlatform.macOS
          ? LogicalKeyboardKey.metaLeft
          : LogicalKeyboardKey.controlLeft;
      await tester.sendKeyDownEvent(mod);
      await tester.sendKeyEvent(LogicalKeyboardKey.keyC);
      await tester.sendKeyUpEvent(mod);
      await tester.pump();
      expect(copied?.replaceAll('\n', ''), '“重点内容”第二段');
    }, variant: TargetPlatformVariant.only(platform));
  }
}
