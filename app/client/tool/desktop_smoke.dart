// Separate Release test entry point. Never included in the interactive build.
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:ui' as ui;
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import '../lib/desktop.dart';
import '../lib/desktop_service.dart';

final panel = GlobalKey();
void report(String message) {
  File('dist/m3/interface.log')
      .writeAsStringSync('$message\n', mode: FileMode.append, flush: true);
  print(message);
}

Iterable<Element> elements(Element parent) sync* {
  yield parent;
  final children = <Element>[];
  parent.visitChildren(children.add);
  for (final child in children) {
    yield* elements(child);
  }
}

Iterable<T> widgets<T>() => elements(WidgetsBinding.instance.rootElement!)
    .map((e) => e.widget)
    .whereType<T>();
Future<void> wait(String step, bool Function() condition) async {
  for (var i = 0; i < 500; i++) {
    await Future<void>.delayed(const Duration(milliseconds: 60));
    if (condition()) {
      report('PASS $step');
      return;
    }
  }
  throw StateError(step);
}

bool text(String s) => widgets<Text>().any((t) => t.data == s);
IconButton? button(String s) => widgets<IconButton>()
    .where((w) => w.tooltip == s && w.onPressed != null)
    .firstOrNull;
TextEditingController get input =>
    widgets<TextField>().firstWhere((t) => t.maxLines == 5).controller!;
Future<void> capture(String name) async {
  await Future<void>.delayed(const Duration(milliseconds: 500));
  await WidgetsBinding.instance.endOfFrame;
  final render =
      panel.currentContext!.findRenderObject() as RenderRepaintBoundary;
  final image = await render.toImage();
  final png = await image.toByteData(format: ui.ImageByteFormat.png);
  await File('dist/m3/$name.png').writeAsBytes(png!.buffer.asUint8List());
  image.dispose();
}

Future<void> checkSidebarSearch() async {
  TextField? field() => widgets<TextField>()
      .where((w) => w.decoration?.hintText == '搜索对话')
      .firstOrNull;
  final trigger = button('搜索对话')!;
  final box = elements(WidgetsBinding.instance.rootElement!)
      .firstWhere((e) => e.widget == trigger)
      .findRenderObject() as RenderBox;
  final center = box.localToGlobal(box.size.center(Offset.zero));
  if (field() != null ||
      center.dy >= deskToolbarHeight ||
      center.dx < deskSidebarWidth - 45 ||
      !text('LegalAIDebate')) {
    throw StateError('search is not in the sidebar header');
  }
  trigger.onPressed!();
  await wait(
      'search receives focus', () => field()?.focusNode?.hasFocus == true);
  final search = field()!;
  search.controller!.text = '不存在的对话';
  search.onChanged!(search.controller!.text);
  await wait('filter conversations', () => text('没有匹配的对话'));
  search.controller!.text = '新对话';
  search.onChanged!(search.controller!.text);
  await wait('find conversation', () => text('今天') && !text('没有匹配的对话'));
  await capture('sidebar-search');
  button('关闭搜索')!.onPressed!();
  await wait(
      'close search without changing draft',
      () =>
          button('搜索对话') != null &&
          field() == null &&
          search.controller!.text.isEmpty &&
          input.text == '保留的草稿');
  button('搜索对话')!.onPressed!();
  await wait('reopen search', () => field()?.focusNode?.hasFocus == true);
  // Send through the engine callback so the focused widget receives the key.
  for (final type in [ui.KeyEventType.down, ui.KeyEventType.up]) {
    WidgetsBinding.instance.platformDispatcher.onKeyData!(ui.KeyData(
        timeStamp: Duration.zero,
        type: type,
        physical: PhysicalKeyboardKey.escape.usbHidUsage,
        logical: LogicalKeyboardKey.escape.keyId,
        character: null,
        synthesized: true));
  }
  await wait(
      'escape closes search', () => field() == null && button('搜索对话') != null);
}

Future<void> main() async {
  final root = Platform.environment['LAD_ROOT']!,
      data = Platform.environment['LAD_TEST_DATA']!;
  if (!Platform.environment['LOCAL_OLLAMA_BASE_URL']!
          .startsWith('http://127.0.0.1:') ||
      Directory(data).listSync().isNotEmpty)
    throw StateError('requires empty fixture');
  final service = DesktopService(root, data);
  var result = 1;
  try {
    File('dist/m3/interface.log').writeAsStringSync('');
    runApp(RepaintBoundary(key: panel, child: DesktopApp(service)));
    await wait('setup screen', () => text('设置管理员密码'));
    for (final t in widgets<TextField>().where((e) => e.obscureText)) {
      t.controller!.text = 'isolated-password';
    }
    widgets<FilledButton>().first.onPressed!();
    await wait('login screen', () => text('欢迎回来'));
    await capture('login');
    widgets<TextField>().last.controller!.text = 'isolated-password';
    widgets<FilledButton>().first.onPressed!();
    await wait('home', () => button('发送') != null && text('读懂法条'));
    await wait(
        'empty chat mascot',
        () =>
            widgets<EmptyChat>().isNotEmpty &&
            widgets<Image>().any((w) => w.semanticLabel == '计小白挥手说 Hi'));
    await capture('home');
    Future<void> inspectMenu(
        String trigger, String group, String option, String name) async {
      button(trigger)!.onPressed!();
      await wait('open $trigger', () => text(group));
      final label = elements(WidgetsBinding.instance.rootElement!).firstWhere(
          (e) => e.widget is Text && (e.widget as Text).data == group);
      MenuController.maybeOf(label)!.open();
      await wait('open $group', () => text(option));
      await capture(name);
      button(trigger)!.onPressed!();
      await wait('close $trigger', () => !text(group));
    }

    await inspectMenu('账号与语言', '界面语言', 'English', 'account-menu');
    await inspectMenu('对话操作', '导出对话', 'Markdown', 'export-menu');
    final dynamic desk = (elements(WidgetsBinding.instance.rootElement!)
            .firstWhere((e) => e.widget is Desk) as StatefulElement)
        .state;
    final original = desk.id;
    input.text = '保留的草稿';
    await checkSidebarSearch();
    final sample = base64Decode(
        'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=');
    final file = await File('$data/sample.png').writeAsBytes(sample);
    final pending = desk.attachPath(file.path);
    if (desk.locked != true) throw StateError('unlocked while reading image');
    await pending;
    await wait(
        'image attached', () => text('sample.png') && button('发送') != null);
    final newButton = button('新对话');
    if (newButton != null) {
      newButton.onPressed!();
    } else {
      widgets<TextButton>()
          .firstWhere((b) => b.key == const ValueKey('新对话'))
          .onPressed!();
    }
    await wait(
        'new conversation',
        () =>
            desk.id != original &&
            button('发送') != null &&
            input.text.isEmpty &&
            !text('sample.png'));
    final api = service.api!;
    final rows = await api.call('conversations');
    if (rows.length != 2) throw StateError('new conversation');
    await desk.navigate(original);
    // navigate() finishes before Flutter paints the enabled composer.
    await wait(
        'draft restored and send enabled',
        () =>
            input.text == '保留的草稿' &&
            text('sample.png') &&
            button('发送') != null);
    widgets<InputChip>().single.onDeleted!();
    await wait('attachment removed',
        () => !text('sample.png') && button('发送') != null);
    final note = await File('$data/合同摘要.txt').writeAsString('标的为一批教材，双方已签字。');
    await desk.attachPath(note.path);
    await wait(
        'document attached', () => text('合同摘要.txt') && button('发送') != null);
    widgets<InputChip>().single.onDeleted!();
    await wait(
        'document removed', () => !text('合同摘要.txt') && button('发送') != null);
    await desk.attachPath(note.path);
    await wait(
        'document reattached', () => text('合同摘要.txt') && button('发送') != null);
    input.text = '简述合同成立';
    button('发送')!.onPressed!();
    await wait('streaming', () => button('停止') != null);
    button('停止')!.onPressed!();
    await wait('cancel restored question',
        () => button('发送') != null && input.text == '简述合同成立');
    button('发送')!.onPressed!();
    await wait('retry', () => button('评价回答') != null && button('发送') != null);
    if (widgets<EmptyChat>().isNotEmpty)
      throw StateError('mascot in an active conversation');
    await wait('sent document',
        () => text('合同摘要.txt') && widgets<InputChip>().isEmpty);
    final detail = await api.call('conversations/$original');
    if (detail['messages'][0]['documents'][0]['name'] != '合同摘要.txt') {
      throw StateError('missing stored document');
    }
    await capture('answer');
    final reply = elements(WidgetsBinding.instance.rootElement!)
        .whereType<StatefulElement>()
        .firstWhere((e) => e.widget is SelectionArea);
    final region = (reply.state as SelectionAreaState).selectableRegion;
    region.selectAll(SelectionChangedCause.keyboard);
    await capture('selected-reply');
    region.clearSelection();
    button('通用设置')!.onPressed!();
    await wait('preferences', () => text('学习设置') && button('关闭') != null);
    if (!text('语言偏好') ||
        widgets<DropdownButtonFormField<String>>().isNotEmpty) {
      throw StateError('Unexpected study mode selector');
    }
    await capture('settings');
    void selectPage(int i) => widgets<TextButton>()
        .firstWhere((b) => b.key == ValueKey('settings-page-$i'))
        .onPressed!();
    selectPage(1);
    await wait('local model catalog', () => text('Gemma 4 12B'));
    await capture('models');
    selectPage(2);
    await wait('API settings', () => text('服务商与密钥'));
    await capture('api-keys');
    selectPage(3);
    await wait(
        'knowledge library', () => text('公共知识库') && button('关闭') != null);
    await capture('documents');
    button('关闭')!.onPressed!();
    await Future<void>.delayed(const Duration(milliseconds: 450));
    final agent = await api.call('agents', body: {
      'name': '合同手记',
      'publish': true,
      'workspace': {
        'entry_html':
            '<h2>合同手记</h2><input id="term" value="保留"><p id="result"></p>',
        'script_js':
            "window.agentAction('save',{data:{title:'首次'}}).then(()=>document.querySelector('#result').textContent='已保存');",
        'actions': [
          {'id': 'save', 'kind': 'save_record', 'label': '保存'},
          {'id': 'list', 'kind': 'list_records', 'label': '列表'}
        ],
        'data_fields': [
          {'key': 'title', 'label': '概念'}
        ]
      }
    });
    await desk.navigate(null, agent['agent_id']);
    await desk.layout(.5);
    await wait('native webview record',
        () => text('工作台操作已完成') && button('发送') != null);
    await wait(
        'empty tutor chat mascot', () => widgets<EmptyChat>().isNotEmpty);
    await capture('empty-tutor');
    input.text = '举例';
    button('发送')!.onPressed!();
    await wait(
        'parallel chat', () => button('评价回答') != null && button('发送') != null);
    desk.showPanel = false;
    await desk.panel();
    await Future<void>.delayed(const Duration(milliseconds: 350));
    desk.showPanel = true;
    await desk.panel();
    await capture('split');
    final list = await api.call(
        'conversations/' + desk.id + '/workspace/actions',
        body: {'action_id': 'list', 'payload': {}});
    if (list['result']['records'].length != 1)
      throw StateError('workspace reload');
    report('PASS one workspace write across chat, hide and restore');
    desk.widget.logout();
    await wait(
        'logout cleared conversation', () => text('欢迎回来') && !text('合同手记'));
    result = 0;
  } catch (e, trace) {
    report('FAIL $e $trace');
  } finally {
    await service.stop();
    if (!Platform.isWindows) await stdout.flush();
    exit(result);
  }
}
