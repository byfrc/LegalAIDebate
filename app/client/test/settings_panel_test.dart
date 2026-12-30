import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import '../lib/desktop.dart';

void main() {
  Future<void> showPanel(WidgetTester tester, Size size, double scale) async {
    tester.view.physicalSize = size;
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    int page = 0;
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: MediaQuery(
                data: MediaQueryData(
                    size: size, textScaler: TextScaler.linear(scale)),
                child: StatefulBuilder(
                    builder: (context, setState) => SettingsPanel(
                          page: page,
                          select: (i) => setState(() => page = i),
                          ui: (s) => s,
                          busy: false,
                          message: '',
                          child: Text('内容 $page'),
                        ))))));
  }

  testWidgets('Desktop navigation switches among four panels', (tester) async {
    await showPanel(tester, const Size(1000, 750), 1);
    for (final i in [1, 2, 3, 0]) {
      await tester.tap(find.byKey(ValueKey('settings-page-$i')));
      await tester.pumpAndSettle();
      expect(find.text('内容 $i'), findsOneWidget);
    }
  });

  testWidgets('Narrow panel with enlarged text uses the header menu',
      (tester) async {
    await showPanel(tester, const Size(480, 560), 1.5);
    await tester.tap(find.byType(DropdownButton<int>));
    await tester.pumpAndSettle();
    await tester.tap(find.text('知识库').last);
    await tester.pumpAndSettle();
    expect(find.text('内容 3'), findsOneWidget);
  });
}
