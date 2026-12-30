import 'package:flutter/gestures.dart' show PointerScrollEvent;
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import '../lib/desktop.dart';

void main() {
  late ChatScrollController scroll;
  setUp(() => scroll = ChatScrollController());
  tearDown(() => scroll.dispose());

  Future<void> show(WidgetTester tester, double height) async {
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: ListView(
                controller: scroll, children: [SizedBox(height: height)]))));
    await tester.pump();
  }

  testWidgets(
      'Mouse wheel keeps moving between notches without a restart frame',
      (tester) async {
    await show(tester, 4800);
    final step = <double>[];
    for (int i = 0; i < 60; i++) {
      if (i % 6 == 0) {
        await tester.sendEventToBinding(PointerScrollEvent(
            position: const Offset(200, 200),
            scrollDelta: const Offset(0, 48)));
      }
      final before = scroll.offset;
      await tester.pump(const Duration(milliseconds: 16));
      step.add(scroll.offset - before);
    }
    await tester.pumpAndSettle();
    expect(scroll.offset, closeTo(480, .01));
    final moving = step.skip(6);
    expect(moving, everyElement(greaterThan(.1)));
  });

  testWidgets('Wheel movement is gradual and retains consecutive ticks',
      (tester) async {
    await show(tester, 2400);
    scroll.position.pointerScroll(100);
    expect(scroll.offset, 0);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 35));
    expect(scroll.offset, inExclusiveRange(0, 100));
    scroll.position.pointerScroll(100);
    await tester.pumpAndSettle();
    expect(scroll.offset, 200);
    scroll.position.pointerScroll(100);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 30));
    final reversal = scroll.offset;
    scroll.position.pointerScroll(-60);
    await tester.pumpAndSettle();
    expect(scroll.offset, closeTo(reversal - 60, .01));
  });

  testWidgets('Fast wheel bursts move before the last tick', (tester) async {
    await show(tester, 2400);
    for (var i = 0; i < 10; i++) {
      scroll.position.pointerScroll(30);
      await tester.pump(const Duration(milliseconds: 8));
    }
    expect(scroll.offset, greaterThan(0));
    await tester.pumpAndSettle();
    expect(scroll.offset, 300);
  });

  testWidgets('Wheel stops at both edges and releases on a conversation switch',
      (tester) async {
    await show(tester, 1200);
    final end = scroll.position.maxScrollExtent;
    scroll.position.pointerScroll(end + 500);
    await tester.pumpAndSettle();
    expect(scroll.offset, end);
    scroll.position.pointerScroll(-100);
    scroll.revealBottom(follow: false, previous: end);
    await tester.pumpAndSettle();
    expect(scroll.offset, end);
    scroll.position.pointerScroll(-end - 500);
    await tester.pumpAndSettle();
    expect(scroll.offset, 0);
    scroll.position.pointerScroll(120);
    await tester.pump();
    await tester.pumpWidget(const SizedBox());
    await tester.pumpAndSettle();
    expect(scroll.hasClients, isFalse);
  });

  testWidgets('Small deltas and reduced motion do not wait for animation',
      (tester) async {
    await show(tester, 2400);
    scroll.position.pointerScroll(3);
    expect(scroll.offset, 3);
    scroll.reduceMotion = true;
    scroll.position.pointerScroll(120);
    expect(scroll.offset, 123);
  });

  testWidgets('Streaming follows new lines but yields to manual reading',
      (tester) async {
    await show(tester, 2400);
    scroll.jumpTo(scroll.position.maxScrollExtent);
    expect(scroll.following, isTrue);
    final previous = scroll.offset;
    await show(tester, 2440);
    scroll.revealBottom(follow: true, previous: previous);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 30));
    expect(scroll.following, isTrue);
    expect(scroll.offset, inExclusiveRange(previous, previous + 40));
    final current = scroll.offset;
    scroll.position.pointerScroll(-30);
    scroll.revealBottom(follow: true, previous: current);
    await tester.pumpAndSettle();
    expect(scroll.offset, closeTo(current - 30, .01));
    expect(scroll.following, isFalse);
    scroll.jumpTo(scroll.position.maxScrollExtent);
    expect(scroll.following, isTrue);
  });
}
