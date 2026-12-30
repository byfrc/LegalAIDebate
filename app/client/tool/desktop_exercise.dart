// Extra Mac Release checks. The interactive binary does not import this file.
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:ui' show FrameTiming;
import 'package:desktop_drop/desktop_drop.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import '../lib/desktop.dart';
import '../lib/desktop_service.dart';
import 'desktop_smoke.dart' show button, elements, input, text, widgets;

Future<void> until(String name, bool Function() ready) async {
  for (int i = 0; i < 300; i++) {
    await Future<void>.delayed(const Duration(milliseconds: 70));
    if (ready()) {
      print('PASS $name');
      return;
    }
  }
  throw StateError(name);
}

Future<void> measureScroll(ScrollController scroll, String label) async {
  final binding = WidgetsBinding.instance;
  await Future<void>.delayed(const Duration(milliseconds: 300));
  final samples = <FrameTiming>[];
  binding.addTimingsCallback(samples.addAll);
  try {
    final distance = scroll.position.maxScrollExtent.clamp(0.0, 5600.0);
    for (final target in [distance, 0.0, distance, 0.0]) {
      await scroll.animateTo(target,
          duration: const Duration(milliseconds: 1250), curve: Curves.linear);
    }
    await Future<void>.delayed(const Duration(milliseconds: 250));
    if (samples.isEmpty) throw StateError('missing timings');
    final costs = samples
        .map((t) => [
              t.buildDuration.inMicroseconds,
              t.rasterDuration.inMicroseconds
            ].reduce((a, b) => a > b ? a : b))
        .toList()
      ..sort();
    print(
        'SCROLL $label distance=$distance frames=${costs.length} p95_us=${costs[(costs.length * .95).floor()]} max_us=${costs.last} over16ms=${costs.where((v) => v > 16667).length}');
  } finally {
    binding.removeTimingsCallback(samples.addAll);
  }
}

Future<void> main() async {
  final env = Platform.environment;
  final home = Directory(env['LAD_TEST_DATA']!);
  if (!home.listSync().isEmpty ||
      !env['LOCAL_OLLAMA_BASE_URL']!.startsWith('http://127.0.0.1:'))
    throw StateError('fixtures only');
  final service = DesktopService(env['LAD_ROOT']!, home.path);
  var result = 1;
  final errors = <FlutterErrorDetails>[];
  FlutterError.onError = (details) {
    errors.add(details);
    FlutterError.presentError(details);
  };
  try {
    runApp(DesktopApp(service));
    await until('setup', () => text('设置管理员密码'));
    for (final field in widgets<TextField>().where((w) => w.obscureText)) {
      field.controller!.text = 'isolated-password';
    }
    widgets<FilledButton>().first.onPressed!();
    Future<void> login() async {
      await until(
          'login form',
          () =>
              text('欢迎回来') && widgets<FilledButton>().first.onPressed != null);
      widgets<TextField>().last.controller!.text = 'isolated-password';
      widgets<FilledButton>().first.onPressed!();
      await until('session ready', () => button('发送') != null);
    }

    await login();
    final api = service.api!;
    final dynamic desk = (elements(WidgetsBinding.instance.rootElement!)
            .firstWhere((e) => e.widget is Desk) as StatefulElement)
        .state;
    final file = File('${home.path}/drop.png');
    await file.writeAsBytes(base64Decode(
        'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='));
    widgets<DropTarget>().single.onDragDone!(DropDoneDetails(
        files: [for (var n = 0; n < 4; n++) DropItemFile(file.path)],
        localPosition: Offset.zero,
        globalPosition: Offset.zero));
    await until('four drop attachments',
        () => widgets<InputChip>().length == 4 && button('发送') != null);
    try {
      await desk.attachPath(file.path);
      throw StateError('fifth attachment accepted');
    } on Problem catch (e) {
      if (!e.text.contains('4')) rethrow;
    }
    print('PASS fifth image rejected');
    final dynamic app = (elements(WidgetsBinding.instance.rootElement!)
            .firstWhere((e) => e.widget is DesktopApp) as StatefulElement)
        .state;
    desk.widget.zoom(.5);
    await until('zoom to 150%',
        () => app.zoom == 1.5 && widgets<InputChip>().length == 4);
    desk.widget.zoom(0.0);
    input.text = '仅测试取消，不发送';
    button('通用设置')!.onPressed!();
    await until('preferences', () => text('学习设置') && button('关闭') != null);
    widgets<SettingsPanel>().first.select(2);
    await until(
        'API settings loaded', () => text('服务商与密钥') && button('关闭') != null);
    final element = elements(WidgetsBinding.instance.rootElement!).firstWhere(
        (e) =>
            e.widget is PopScope &&
            (e.widget as PopScope).child is SettingsPanel);
    final dynamic settings = element.findAncestorStateOfType<State>();
    if (settings == null) throw StateError('missing options');
    settings.secret.text = 'synthetic-test-only';
    await settings.run(() async {
      await settings.personal('temporary');
    });
    for (final name in ['fixture-first', 'fixture-second']) {
      settings.model.text = name;
      await settings.run(() async {
        await settings.personal('activate');
      });
      if (desk.cloud['model'] != name)
        throw StateError('temporary model change failed');
    }
    await until(
        'model selected', () => text(desk.model) && button('关闭') != null);
    button('关闭')!.onPressed!();
    await until('temporary model changed twice',
        () => !text('学习设置') && text(desk.model));
    // Ask for the confirmation only. Never submit a provider request.
    button('发送')!.onPressed!();
    await until(
        'disclosure includes four images',
        () =>
            text('发送到个人 API？') &&
            widgets<Text>().any((t) => t.data?.contains('4 张图片') == true));
    widgets<TextButton>()
        .firstWhere((b) => b.child is Text && (b.child as Text).data == '取消')
        .onPressed!();
    await until(
        'decline preserves draft and images',
        () =>
            !text('发送到个人 API？') &&
            button('发送') != null &&
            input.text == '仅测试取消，不发送' &&
            widgets<InputChip>().length == 4);
    button('通用设置')!.onPressed!();
    await until(
        'settings before expiry', () => text('学习设置') && button('关闭') != null);
    final simulated =
        MockClient((_) async => http.Response('{"detail":"expired"}', 401));
    try {
      await api
          .chat({}, simulated, (_) => throw StateError('unexpected delta'));
      throw StateError('expected expiry');
    } on Problem catch (e) {
      if (e.text != 'expired') rethrow;
    } finally {
      simulated.close();
    }
    await until('expiry closes dialog and clears desk',
        () => text('登录已过期，请重新登录。') && !text('学习设置') && widgets<Desk>().isEmpty);
    await login();
    await until(
        'fresh session, no temporary credentials or attachments',
        () =>
            input.text.isEmpty &&
            widgets<InputChip>().isEmpty &&
            widgets<Desk>().length == 1 &&
            text('gemma4:12b'));
    final dynamic fresh = (elements(WidgetsBinding.instance.rootElement!)
            .firstWhere((e) => e.widget is Desk) as StatefulElement)
        .state;
    if (fresh.cloud != null) throw StateError('stale model handle');
    final ScrollController scroll = fresh.scroll;
    input.text = 'M3_LONG_REPLY';
    button('发送')!.onPressed!();
    await until('long stream follows the latest text',
        () => button('停止') != null && scroll.hasClients && scroll.offset > 600);
    scroll.jumpTo(0);
    await until(
        'long stream complete',
        () =>
            button('发送') != null &&
            fresh.messages.length == 2 &&
            fresh.messages.last['content'].contains('合成章节 20'));
    await Future<void>.delayed(const Duration(milliseconds: 450));
    if (scroll.offset > 5 || scroll.position.extentAfter < 600) {
      throw StateError('answer moved the reader');
    }
    print('PASS long reply preserves manual scroll position');
    // Exercise discrete wheel input rather than relying on animateTo timings.
    for (final direction in [1.0, -1.0]) {
      for (int tick = 0; tick < 10; tick++) {
        scroll.position.pointerScroll(direction * 48);
        await Future<void>.delayed(const Duration(milliseconds: 96));
      }
      await until(
          'wheel settles at expected offset ($direction)',
          () =>
              !scroll.position.isScrollingNotifier.value &&
              (scroll.offset - (direction > 0 ? 480 : 0)).abs() < .1);
    }
    await measureScroll(scroll, 'long');
    fresh.refresh(() {
      fresh.messages.clear();
      for (int i = 0; i < 60; i++) {
        fresh.messages.add({'role': 'user', 'content': '问题 $i'});
        fresh.messages.add({
          'role': 'assistant',
          'content': '### 第 $i 轮回答\n\n' +
              List.filled(4, '- **示例**：这段文字用于测试长对话滚动时的列表渲染和排版。').join('\n')
        });
      }
    });
    await WidgetsBinding.instance.endOfFrame;
    await measureScroll(scroll, 'history');
    if (errors.isNotEmpty) throw StateError('Flutter errors: ${errors.length}');
    print('PASS no framework errors');
    result = 0;
  } catch (e, trace) {
    print('FAIL $e $trace');
  } finally {
    await service.stop();
    await stdout.flush();
    exit(result);
  }
}
