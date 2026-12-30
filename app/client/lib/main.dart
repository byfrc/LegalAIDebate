import 'dart:async';
import 'dart:io';
import 'dart:ui' as ui;
import 'package:flutter/rendering.dart';
import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:webview_windows/webview_windows.dart';
import 'session.dart';

void main() => runApp(MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
          colorSchemeSeed: const Color(0xff126453), useMaterial3: true),
      home: const Lab(),
    ));

class Lab extends StatefulWidget {
  const Lab({super.key});
  @override
  State<Lab> createState() => LabState();
}

class LabState extends State<Lab> {
  static const mac = MethodChannel('legalai/lab');
  static const cases = [
    ('quiz', 'live', '青简 · 证据手记'),
    ('civil', 'preview', '民法概念讲解'),
    ('actions', 'preview', '六项操作 · 模拟预览'),
    ('actions', 'live', '六项操作 · 隔离会话'),
    ('edited', 'live', '青简 · 修订版'),
    ('civil', 'live', '导入助教 · 授权测试'),
  ];
  final automatic = Platform.environment['LAD_AUTO'] == '1';
  late final session = Session(confirm);
  final panel = GlobalKey();
  final local = Platform.environment['LAD_LOCAL'] == '1';
  Future<void> capture(int index) async {
    if (Platform.isMacOS) {
      await mac.invokeMethod('capture', index);
      return;
    }
    await WidgetsBinding.instance.endOfFrame;
    final boundary =
        panel.currentContext!.findRenderObject() as RenderRepaintBoundary;
    final image = await boundary.toImage();
    try {
      final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
      if (bytes == null) throw StateError('capture');
      await File('dist/m1/windows-$index.png')
          .writeAsBytes(bytes.buffer.asUint8List());
    } finally {
      image.dispose();
    }
  }

  final windows = Platform.isWindows ? WebviewController() : null;
  int selected = -1;
  String message = '正在登录临时账号', answer = '';
  bool busy = false;
  final evidence = <String>[];

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => start());
  }

  Future<bool> confirm(String kind) async {
    if (automatic) {
      // Exercise the same Flutter dialog. Only disposable fixtures can run here.
      Future<void>.delayed(const Duration(milliseconds: 350), () {
        if (mounted && Navigator.canPop(context)) Navigator.pop(context, true);
      });
      evidence.add('fixture approval: $kind');
    }
    return await showDialog<bool>(
            context: context,
            builder: (ctx) => AlertDialog(
                    title: Text(kind == 'delete_record'
                        ? '删除这条练习记录？'
                        : '允许导入助教调用隔离模型？'),
                    actions: [
                      TextButton(
                          onPressed: () => Navigator.pop(ctx, false),
                          child: const Text('取消')),
                      FilledButton(
                          onPressed: () => Navigator.pop(ctx, true),
                          child: Text(kind == 'delete_record' ? '删除' : '允许'))
                    ])) ??
        false;
  }

  Future<void> stream() async {
    if (busy) return;
    setState(() {
      busy = true;
      answer = '';
    });
    try {
      await for (final chunk in session.chat()) {
        if (mounted) setState(() => answer += chunk);
      }
      if (!answer.contains('合同订立')) throw StateError('incomplete stream');
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> open(int i) async {
    setState(() {
      selected = i;
      message = local ? '隔离数据 · 本机 Gemma 4' : '隔离环境 · 仅固定测试数据';
    });
    final item = cases[i];
    final url = session.open(item.$1, item.$2);
    if (Platform.isMacOS) {
      await mac.invokeMethod('open', url);
    } else {
      await windows!.loadUrl(url);
    }
  }

  Future<void> stress() async {
    final watch = Stopwatch()..start();
    final log = File('dist/m12/soak.csv');
    await log.writeAsString(
        'step,elapsed_ms,load_ms,rss_bytes,retired_alive,operations,stream\n');
    for (int i = 0; i <= 100; i++) {
      final delay = i * 18000 - watch.elapsedMilliseconds;
      if (delay > 0) await Future<void>.delayed(Duration(milliseconds: delay));
      final old = await mac.invokeMethod<int>('cycle', i);
      final begin = watch.elapsedMilliseconds;
      final parallel = i < 100 && i % 5 == 0;
      final pending = parallel ? stream() : Future<void>.value();
      final done = session.reports.stream
          .firstWhere((e) => e != 'repair-ok')
          .timeout(Duration(seconds: local ? 170 : 15));
      final index = parallel ? 3 : (i.isEven ? 1 : 2);
      await open(index);
      final result = await done;
      if (result != (index == 1 ? 'civil-ok' : 'actions-ok'))
        throw StateError('step $i: $result');
      final elapsed = watch.elapsedMilliseconds - begin;
      await pending;
      await log.writeAsString(
          '$i,${watch.elapsedMilliseconds},$elapsed,${ProcessInfo.currentRss},$old,${session.calls.length},$parallel\n',
          mode: FileMode.append,
          flush: true);
    }
    if (session.calls.length != 140) throw StateError('operations');
    evidence.add(
        'PASS 100 switches, 100 replacements, 50 resizes, 20 streams, 10 stopped navigations');
    await session.close();
    await finish(0);
  }

  Future<void> recover(int count) async {
    final result =
        session.reports.stream.first.timeout(const Duration(seconds: 12));
    await open(3);
    if (await result != 'actions-ok')
      throw StateError('recovery record mismatch');
    final folder = File(Platform.environment['LAD_LAB']!).parent;
    await File('${folder.path}/session.ready')
        .writeAsString('$count', flush: true);
    if (count == 10) {
      await session.close();
      exit(0);
    }
    // The controller terminates this disposable child after the commit.
    await Future<void>.delayed(const Duration(seconds: 20));
    throw StateError('recovery supervisor did not stop this instance');
  }

  Future<void> audit() async {
    final folder = Platform.environment['LAD_REPLAY'] == '1' ? 'm13' : 'm12';
    final file = File('dist/$folder/preview-${Platform.operatingSystem}.txt');
    await file.writeAsString('');
    for (final key in (session.config['pages'] as Map)
        .keys
        .whereType<String>()
        .where((k) => k.startsWith('audit_'))) {
      final done =
          session.reports.stream.first.timeout(const Duration(seconds: 20));
      final url = session.open(key, 'preview');
      setState(() {
        selected = 0;
        message = key;
      });
      if (Platform.isMacOS) {
        await mac.invokeMethod('open', url);
      } else {
        await windows!.loadUrl(url);
      }
      final value = await done;
      await file.writeAsString('${key.substring(6)} $value\n',
          mode: FileMode.append, flush: true);
      if (!value.startsWith('audit-') || session.calls.isNotEmpty)
        throw StateError('audit failed');
    }
    await session.close();
    exit(0);
  }

  Future<void> start() async {
    try {
      await session.start();
      await windows?.initialize();
      await windows?.setPopupWindowPolicy(WebviewPopupWindowPolicy.deny);
      session.auto = automatic;
      session.reports.stream.listen((s) {
        evidence.add('${cases[selected].$3} $s');
        if (mounted) setState(() => message = s);
      });
      if (!automatic) {
        await open(0);
        return;
      }
      if (Platform.environment['LAD_RECOVER'] == '1') {
        await recover(session.config['recovery']);
        return;
      }
      if (Platform.environment['LAD_AUDIT'] == '1') {
        await audit();
        return;
      }
      if (Platform.isMacOS && Platform.environment['LAD_STRESS'] == '1') {
        await stress();
        return;
      }
      final chat = stream();
      for (var i = 0; i < cases.length; i++) {
        final result = session.reports.stream
            .firstWhere((s) => s != 'repair-ok')
            .timeout(Duration(seconds: local ? 170 : 15));
        await open(i);
        final value = await result;
        if (value !=
            [
              'quiz-ok',
              'civil-ok',
              'actions-ok',
              'actions-ok',
              'quiz-ok',
              'civil-ok'
            ][i]) throw StateError('case $i $value');
        if (i < 3 && session.calls.isNotEmpty)
          throw StateError('preview side effect');
        await Future<void>.delayed(const Duration(milliseconds: 850));
        await capture(i);
      }
      await chat;
      if (!evidence.any((s) => s.endsWith('repair-ok')) ||
          session.calls.join(',') !=
              'save_record,list_records,delete_record,list_records,generate_text,retrieve_knowledge,export_text,generate_text' ||
          await File('dist/m1/export.txt').readAsString() != '意思表示')
        throw StateError('trace mismatch');
      evidence.add(
          'PASS stream, preview isolation and live actions: ${session.calls.join(",")}');
      await session.close();
      await finish(0);
    } catch (e) {
      setState(() => message = '运行失败 · ${e.runtimeType}');
      if (automatic) {
        evidence
            .add('FAILED ${e.runtimeType} ${e is StateError ? e.message : ""}');
        await finish(1);
      }
    }
  }

  Future<void> finish(int code) async {
    await File(Platform.environment['LAD_STRESS'] == '1'
            ? 'dist/m12/soak.log'
            : 'dist/m1/${Platform.operatingSystem}.log')
        .writeAsString(evidence.join('\n') + '\n');
    exit(code);
  }

  @override
  Widget build(BuildContext context) {
    final controls = ListView(padding: const EdgeInsets.all(20), children: [
      const SizedBox(height: 18),
      const Text('LegalAIDebate',
          style: TextStyle(fontSize: 25, fontWeight: FontWeight.w700)),
      const Text('M1  /  工作台验证', style: TextStyle(color: Color(0xff21695d))),
      const SizedBox(height: 24),
      for (var i = 0; i < cases.length; i++)
        ListTile(
            title: Text(cases[i].$3),
            selected: selected == i,
            shape:
                RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
            selectedTileColor: const Color(0xffdcefe8),
            onTap: selected < 0 || automatic ? null : () => open(i)),
      const Divider(height: 38),
      Text(message),
      const SizedBox(height: 18),
      FilledButton.tonal(
          onPressed: selected < 0 || busy || automatic ? null : stream,
          child: const Text('并行测试流式对话')),
      const SizedBox(height: 12),
      Text(answer),
      const SizedBox(height: 12),
      Text(
          local
              ? '使用本地 Gemma 4 验证工作台，聊天流使用模拟响应。'
              : '使用临时数据库和模拟模型。退出后清除账号与练习记录。',
          style: TextStyle(fontSize: 12))
    ]);
    return Scaffold(
        body: Platform.isMacOS
            ? controls
            : Row(children: [
                SizedBox(width: 320, child: controls),
                if (selected >= 0)
                  Expanded(
                      child:
                          RepaintBoundary(key: panel, child: Webview(windows!)))
              ]));
  }
}
