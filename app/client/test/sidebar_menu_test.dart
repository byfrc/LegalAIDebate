import 'dart:ui' show PointerDeviceKind;
import 'package:flutter/rendering.dart' show RenderRepaintBoundary;
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import '../lib/desktop.dart';

void main() {
  const hover = Color(0xfff0f2f5);
  const danger = Color(0xffffeeee);
  for (final (account, title, expected) in const [
    (true, '模型与密钥', hover),
    (true, '界面语言', hover),
    (true, '退出登录', danger),
    (false, '重命名', hover),
    (false, '导出对话', hover),
    (false, '删除', danger),
  ]) {
    testWidgets('$title loses its highlight on mouse exit', (tester) async {
      final previous = FocusManager.instance.highlightStrategy;
      FocusManager.instance.highlightStrategy =
          FocusHighlightStrategy.alwaysTraditional;
      addTearDown(() => FocusManager.instance.highlightStrategy = previous);
      await tester.pumpWidget(RepaintBoundary(
          child: MaterialApp(
              home: Scaffold(
                  body: SidebarMenu(
                      account: account, english: false, onSelected: (_) {})))));
      await tester.tap(find.byTooltip(account ? '账号与语言' : '对话操作'));
      await tester.pumpAndSettle();
      final item = find.text(title);
      Future<Color?> background() async {
        final boundary = tester.renderObject<RenderRepaintBoundary>(
            find.byType(RepaintBoundary).first);
        final row = tester.getRect(
            find.ancestor(of: item, matching: find.byType(InkWell)).first);
        final point =
            boundary.globalToLocal(row.centerRight - const Offset(9, 0));
        return tester.runAsync(() async {
          final image = await boundary.toImage();
          try {
            final data = (await image.toByteData())!;
            final i = (point.dy.floor() * image.width + point.dx.floor()) * 4;
            return Color.fromARGB(data.getUint8(i + 3), data.getUint8(i),
                data.getUint8(i + 1), data.getUint8(i + 2));
          } finally {
            image.dispose();
          }
        });
      }

      final mouse = await tester.createGesture(kind: PointerDeviceKind.mouse);
      await mouse.addPointer(location: const Offset(700, 500));
      addTearDown(mouse.removePointer);
      await mouse.moveTo(tester.getCenter(item));
      await tester.pumpAndSettle();
      expect(await background(), expected);
      await mouse.moveTo(const Offset(700, 500));
      await tester.pumpAndSettle();
      expect(item, findsOneWidget);
      expect(await background(), Colors.white);
    });
  }

  testWidgets('Account menu offers language, directories and inline zoom',
      (tester) async {
    final actions = <String>[];
    final visible = <bool>[];
    double zoom = 1;
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: Align(
                alignment: Alignment.bottomLeft,
                child: StatefulBuilder(
                    builder: (context, set) => MediaQuery(
                        data: MediaQuery.of(context)
                            .copyWith(textScaler: TextScaler.linear(zoom)),
                        child: SidebarMenu(
                            account: true,
                            english: false,
                            onVisibility: visible.add,
                            onSelected: actions.add,
                            zoom: (d) =>
                                set(() => zoom = d == 0 ? 1 : zoom + d))))))));
    Future<void> tap(Finder finder) async {
      await tester.tap(finder);
      await tester.pumpAndSettle();
    }

    await tap(find.byTooltip('账号与语言'));
    await tap(find.byTooltip('放大'));
    expect(find.text('110%'), findsOneWidget);
    await tap(find.text('110%'));
    expect(zoom, 1);
    await tap(find.text('界面语言'));
    expect(find.byIcon(Icons.check_rounded), findsOneWidget);
    await tap(find.text('English'));
    expect(actions, ['en']);
    expect(visible, [true, false]);
    await tap(find.byTooltip('账号与语言'));
    await tap(find.text('本地目录'));
    await tap(find.text('打开数据目录'));
    expect(actions.last, 'data');
  });

  testWidgets('Chat action submenus stay on screen and export both formats',
      (tester) async {
    final actions = <String>[];
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: Align(
                alignment: Alignment.bottomRight,
                child: SidebarMenu(
                    account: false, english: true, onSelected: actions.add)))));
    for (final text in ['Markdown', 'JSON']) {
      await tester.tap(find.byTooltip('Chat actions'));
      await tester.pumpAndSettle();
      expect(find.text('Delete'), findsOneWidget);
      await tester.tap(find.text('Export chat'));
      await tester.pumpAndSettle();
      await tester.tap(find.text(text).hitTestable());
      await tester.pumpAndSettle();
      expect(actions.last, text.toLowerCase());
    }
  });
  testWidgets(
      'Zoom remains usable at maximum scale and the menu closes outside',
      (tester) async {
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: Align(
                alignment: Alignment.bottomLeft,
                child: MediaQuery(
                    data: const MediaQueryData(
                        size: Size(800, 600),
                        textScaler: TextScaler.linear(1.5)),
                    child: SidebarMenu(
                        account: true,
                        english: true,
                        zoom: (_) {},
                        onSelected: (_) {}))))));
    await tester.tap(find.byTooltip('Account and language'));
    await tester.pumpAndSettle();
    expect(find.text('150%').hitTestable(), findsOneWidget);
    await tester.tap(find.text('Local folders'));
    await tester.pumpAndSettle();
    expect(find.text('Choose model folder…').hitTestable(), findsOneWidget);
    await tester.tapAt(const Offset(790, 10));
    await tester.pumpAndSettle();
    expect(find.text('Local folders'), findsNothing);
  });
}
