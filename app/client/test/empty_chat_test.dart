import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import '../lib/desktop.dart';

void main() {
  testWidgets('Study chat shows the original mascot and four shortcuts',
      (tester) async {
    int? choice;
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: EmptyChat(
                english: false,
                study: true,
                onSelect: (value) => choice = value))));
    await tester.pumpAndSettle();
    final image = tester.widget<Image>(find.byType(Image));
    expect(image.semanticLabel, '计小白挥手说 Hi');
    expect(image.image, const AssetImage(mascotAsset));
    expect(find.text('今天想研究什么法律问题？'), findsOneWidget);
    expect(find.text('练习答题'), findsOneWidget);
    expect(find.text('整理证据'), findsNothing);
    await tester.tap(find.text('读懂法条'));
    expect(choice, 0);
  });
  testWidgets('Empty tutor chat keeps the mascot in a narrow split',
      (tester) async {
    await tester.binding.setSurfaceSize(const Size(350, 350));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: EmptyChat(english: true, study: false, onSelect: (_) {}))));
    await tester.pumpAndSettle();
    expect(tester.widget<Image>(find.byType(Image)).semanticLabel,
        'Ji Xiaobai waving hello');
    expect(find.byType(StudyShortcuts), findsNothing);
    expect(tester.takeException(), isNull);
  });
  testWidgets('More tasks keeps all eight prompts available at narrow widths',
      (tester) async {
    int? choice;
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: SizedBox(
                width: 320,
                child: SingleChildScrollView(
                    child: StudyShortcuts(
                        english: false,
                        all: true,
                        onSelect: (i) => choice = i))))));
    for (final task in studyTasks) {
      expect(find.text(task[0][0]), findsOneWidget);
    }
    await tester.ensureVisible(find.text('整理证据'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('整理证据'));
    expect(choice, 7);
    expect(tester.takeException(), isNull);
  });
}
