// Separate Release entry, run only via the isolated model fixture.
import 'dart:async';
import 'dart:convert';
import 'package:desktop_drop/desktop_drop.dart';
import 'dart:io';
import 'dart:typed_data';
import 'dart:ui' as ui;
import 'package:flutter/gestures.dart';
import 'package:flutter/rendering.dart' show RenderRepaintBoundary;
import 'package:material_ui/material_ui.dart';
import '../lib/desktop.dart';
import '../lib/agent_store.dart';
import '../lib/desktop_service.dart';
import 'desktop_smoke.dart'
    show button, capture, elements, panel, text, widgets;

final consentOnly = Platform.environment['M4_IMPORT_EXERCISE'] == '1';
final formsOnly = Platform.environment['M4_FORMS_EXERCISE'] == '1';
final parity = Platform.environment['M45_EXERCISE'] == '1';
final log = File(parity
    ? 'dist/m45/interface.log'
    : formsOnly
        ? 'dist/m4/forms.log'
        : consentOnly
            ? 'dist/m4/consent.log'
            : Platform.environment['M4_STUDIO_EXERCISE'] == '1'
                ? 'dist/m4/repairs.log'
                : 'dist/m4/interface.log');
void report(String s) {
  log.writeAsStringSync('$s\n', mode: FileMode.append, flush: true);
  print(s);
}

Future<void> wait(String label, bool Function() condition) async {
  for (int i = 0; i < 280; i++) {
    await Future<void>.delayed(const Duration(milliseconds: 80));
    if (condition()) {
      report('PASS $label');
      return;
    }
  }
  throw StateError(label);
}

dynamic state<T>() => (elements(WidgetsBinding.instance.rootElement!)
        .firstWhere((e) => e.widget is T) as StatefulElement)
    .state;
void click(String name) {
  // Windows shows a preview panel whose heading matches the action label.
  // A text match alone must never count as clicking a control.
  final matches = elements(WidgetsBinding.instance.rootElement!)
      .where((e) => e.widget is Text && (e.widget as Text).data == name);
  for (final t in matches.toList().reversed) {
    VoidCallback? invoke;
    t.visitAncestorElements((e) {
      final control = e.widget;
      if (control is ButtonStyleButton) {
        invoke = control.onPressed;
        return false;
      }
      if (control is ChoiceChip && control.onSelected != null) {
        invoke = () => control.onSelected!(true);
        return false;
      }
      return true;
    });
    if (invoke != null) {
      invoke!();
      return;
    }
  }
  throw StateError('No enabled control for $name');
}

void chooseAction(String tooltip, String value) {
  final e = elements(WidgetsBinding.instance.rootElement!).lastWhere((e) =>
      e.widget is PopupMenuButton<String> &&
      (e.widget as PopupMenuButton<String>).tooltip == tooltip);
  final menu = e.widget as PopupMenuButton<String>;
  if (!menu.enabled ||
      !menu
          .itemBuilder(e)
          .whereType<PopupMenuItem<String>>()
          .any((item) => item.enabled && item.value == value))
    throw StateError('missing menu action $value');
  menu.onSelected!(value);
}

Future<void> waitForButton(String label) async {
  for (int i = 0; i < 220; i++) {
    await Future<void>.delayed(const Duration(milliseconds: 80));
    if (widgets<TextButton>().any((b) =>
        b.child is Text &&
        (b.child as Text).data == label &&
        b.onPressed != null)) return;
  }
  throw StateError('missing control $label');
}

Future<void> main() async {
  final env = Platform.environment;
  if (!Directory(env['LAD_TEST_DATA']!).listSync().isEmpty ||
      !env['LOCAL_OLLAMA_BASE_URL']!.startsWith('http://127.0.0.1:'))
    throw StateError('fixtures only');
  final service = DesktopService(env['LAD_ROOT']!, env['LAD_TEST_DATA']!);
  int status = 1;
  final errors = <FlutterErrorDetails>[];
  FlutterError.onError = (e) {
    errors.add(e);
    FlutterError.presentError(e);
  };
  try {
    log.writeAsStringSync('');
    runApp(RepaintBoundary(key: panel, child: DesktopApp(service)));
    await wait('setup', () => text('设置管理员密码'));
    for (final f in widgets<TextField>().where((w) => w.obscureText)) {
      f.controller!.text = 'synthetic-password';
    }
    widgets<FilledButton>().first.onPressed!();
    await wait('login', () => text('欢迎回来'));
    widgets<TextField>().last.controller!.text = 'synthetic-password';
    widgets<FilledButton>().first.onPressed!();
    await wait('desk', () => button('发送') != null);
    if (parity) {
      await exerciseParity(service.api!);
      if (errors.isNotEmpty) throw StateError('framework error');
      status = 0;
      return;
    }
    if (consentOnly) {
      await exerciseConsent(service.api!);
      if (errors.isNotEmpty) throw StateError('framework error');
      status = 0;
      return;
    }
    click('我的助教');
    await wait('agent library',
        () => widgets<AgentLibrary>().isNotEmpty && button('关闭助教库') != null);
    click('制作助教');
    await waitForButton('高级编辑');
    click('高级编辑');
    await wait('manual plan',
        () => text('自定义工作台') && text('按方案生成') && button('退出制作') != null);
    final dynamic studio = state<AgentStudio>();
    Future<void> completed(String step) async {
      await wait(step, () => studio.busy == false && button('退出制作') != null);
      if (studio.failed == true) throw StateError(studio.message);
    }

    if (formsOnly) {
      await exerciseForms(service.api!, studio);
      if (errors.isNotEmpty) throw StateError('framework error');
      status = 0;
      return;
    }
    if (env['M4_STUDIO_EXERCISE'] == '1') {
      click('自定义工作台');
      studio.prompt.text = '自定义案件时间轴，按日期排序，支持编辑和删除事件';
      click('根据要求整理方案');
      await completed('guided plan');
      if (studio.plan['mode'] != 'custom')
        throw StateError('custom silently changed');
      click('按方案生成');
      await completed('missing file and runtime repair');
      if (studio.calls != 4 || studio.page == null)
        throw StateError('repair count ${studio.calls}');
      final script = sourceOf(studio.page, 'script.js');
      final markup = sourceOf(studio.page, 'index.html');
      if (!script.contains('function render()') ||
          script.contains('throw new Error')) throw StateError('broken script');
      studio.protected.addAll(['script.js', 'index.html']);
      studio.scope = 'style';
      studio.prompt.text = '标题文字改为蓝色';
      click('继续修改');
      await wait('selective review', () => text('采用所选修改'));
      click('采用所选修改');
      await completed('style patch');
      if (sourceOf(studio.page, 'script.js') != script ||
          sourceOf(studio.page, 'index.html') != markup ||
          !sourceOf(studio.page, 'styles.css').contains('#315bd7'))
        throw StateError('incorrect patch');
      report('PASS protected markup and script byte equality');
      studio.protected.clear();
      final previous = sourceOf(studio.page, 'styles.css');
      click('方案');
      await wait('back to plan', () => text('按方案重新设计'));
      click('按方案重新设计');
      await wait('redesign confirmation', () => text('重新设计工作台？'));
      click('继续');
      await wait('repeated error stopped',
          () => studio.busy == false && studio.failed == true);
      if (studio.calls > 8 ||
          studio.calls < 7 ||
          sourceOf(studio.page, 'styles.css') != previous)
        throw StateError(
            'failed attempt changed known good page or exceeded call budget: ${studio.calls}');
      report('PASS preserved last valid page, total requests ${studio.calls}');
      click('检查与试聊');
      await wait('partial trial available', () => text('发送试聊'));
      studio.question.text = 'M4_SLOW_TRIAL';
      click('发送试聊');
      await wait('stop control', () => text('停止等待'));
      click('停止等待');
      await wait(
          'stopped waiting with input intact',
          () =>
              studio.busy == false &&
              studio.message.contains('已停止等待') &&
              studio.question.text == 'M4_SLOW_TRIAL');
      await Future<void>.delayed(const Duration(seconds: 5));
      if (studio.trial.isNotEmpty ||
          sourceOf(studio.page, 'styles.css') != previous) {
        throw StateError('late response replaced trial or source');
      }
      report('PASS late response ignored');
      if (errors.isNotEmpty) throw StateError('framework error');
      status = 0;
      return;
    }
    click('案例分析');
    await capture('../m4/plan');
    click('按方案生成');
    await completed('built-in page probe');
    if (studio.page == null) throw StateError('missing case page');
    click('检查与试聊');
    await wait('trial tab', () => text('发送试聊'));
    studio.question.text = '试聊问题';
    click('发送试聊');
    await completed('trial');
    if (studio.trial.length != 1) throw StateError('trial');
    final api = service.api!;
    if ((await api.call('agents')).isNotEmpty ||
        (await api.call('conversations')).length != 1)
      throw StateError('preview wrote live data');
    report('PASS trial and preview created no agent or conversation');
    final Json custom = {
      'entry_html':
          '<h2>合同手记</h2><input id="note" required><p id="result"></p>',
      'styles_css': 'h2 {color: #315bd7; background: #d6f4ef; padding: 8px;}',
      'script_js': "const heading=document.querySelector('h2');"
          "if(getComputedStyle(heading).backgroundColor==='rgb(214, 244, 239)')"
          "document.querySelector('#note').value='保留';"
          "window.agentAction('save',{data:{title:'首次'}}).then(r=>document.querySelector('#result').textContent=r.preview?'仅模拟':'正式记录');",
      'actions': [
        {'id': 'save', 'kind': 'save_record', 'label': '保存'},
        {'id': 'list', 'kind': 'list_records', 'label': '列表'}
      ],
      'data_fields': [
        {'key': 'title', 'label': '概念'}
      ]
    };
    studio.spec['name'] = '合同手记';
    studio.spec['workspace'] = custom;
    studio.spec['schema_version'] = 2;
    studio.plan['mode'] = 'custom';
    click('源码');
    await wait('native source editor', () => text('index.html'));
    Future<void> preview(String step, String screenshot) async {
      click('模拟预览');
      if (studio.busy != true) throw StateError('Preview did not start');
      await completed(step);
      final Json? shown = studio.previewPage;
      if (shown == null ||
          sourceOf(shown, 'index.html') != custom['entry_html'] ||
          sourceOf(shown, 'styles.css') != custom['styles_css'] ||
          !studio.message.contains('隔离检查通过')) {
        throw StateError('Wrong document after $step');
      }
      await capture('../m4/$screenshot');
      if (Platform.isMacOS) {
        final image = await native.invokeMethod<Uint8List>('fixtureSnapshot');
        await File('dist/m4/preview-$screenshot.png').writeAsBytes(image!);
      }
    }

    await preview('custom isolated preview', 'source');
    custom['styles_css'] =
        'h2 {color: #315bd7; padding: 8px;} h2:has(+ input:valid) {background: #d6e8ff;} input {padding: 4px;}';
    await preview('style preview', 'style');
    click('制作记录');
    await wait('timeline', () => text('保存制作记录'));
    click('保存制作记录');
    await completed('progress saved');
    click('保存草稿');
    await completed('draft');
    click('发布');
    await wait('publish confirmation',
        () => text('发布“合同手记”？') || studio.failed == true);
    if (studio.failed == true) throw StateError(studio.message);
    click('继续');
    await completed('published');
    if (studio.agent['published_version_id'] == null ||
        studio.agent['published_version_number'] != 1)
      throw StateError('unpublished');
    button('退出制作')!.onPressed!();
    await wait(
        'published entry', () => text('开始对话') && button('关闭助教库') != null);
    await capture('../m4/library');
    click('开始对话');
    await wait('live action', () => text('工作台操作已完成') && text('返回对话'));
    final dynamic desk = state<Desk>();
    final list = await api.call('conversations/${desk.id}/workspace/actions',
        body: {'action_id': 'list', 'payload': {}});
    if (list['result']['records'].length != 1)
      throw StateError('unexpected live records');
    report('PASS one live write and no duplicated preview effect');
    if (errors.isNotEmpty) throw StateError('${errors.length} Flutter errors');
    status = 0;
  } catch (e, trace) {
    report('FAIL $e $trace');
  } finally {
    await service.stop();
    if (!Platform.isWindows) await stdout.flush();
    exit(status);
  }
}

// The imported script has no privileged channel. It can signal completion only
// by using a declared record action after receiving the expected responses.
Future<void> exerciseConsent(Api api) async {
  final store = AgentStore(api);
  final source = await store.publish(await store.draft(null, {
    'name': '权限示例',
    'role': '老师',
    'instructions': '测试工作台',
    'use_public_knowledge_default': false,
    'workspace': {
      'entry_html': '<h2>确认使用范围</h2>',
      'script_js': r"""
(async function() {
  if (window.agentSDK.preview) return;
  async function refused(id, data, reason) {
    try { await window.agentAction(id, data); }
    catch (e) { if (e.message.includes(reason)) return; throw e; }
    throw new Error('unexpected permission');
  }
  const payload = {prompt:'M4_CONSENT', use_rag:true};
  await refused('gen', payload, '取消');
  await refused('gen', payload, '稍后重试');
  const found = await window.agentAction('find', {query:'合同'});
  if (!Array.isArray(found.evidence)) return;
  await refused('find', {query:'合同'}, '稍后重试');
  await refused('write', {content:'示例'}, '取消');
  await new Promise(resolve => setTimeout(resolve, 5200));
  const answer = await window.agentAction('gen', payload);
  if (answer.text === 'OK') await window.agentAction('save', {data:{title:'成功'}});
})();
""",
      'actions': [
        {'id': 'gen', 'label': '生成', 'kind': 'generate_text'},
        {'id': 'find', 'label': '检索', 'kind': 'retrieve_knowledge'},
        {'id': 'write', 'label': '保存文本', 'kind': 'export_text'},
        {'id': 'save', 'label': '记录', 'kind': 'save_record'},
        {'id': 'list', 'label': '读取', 'kind': 'list_records'}
      ],
      'data_fields': [
        {'key': 'title', 'label': '结果'}
      ]
    }
  }));
  final archive =
      await store.export(source, await store.manifest(source), {}, false);
  final imported = await store.accept(archive, await store.inspect(archive));
  await store.remove(source);
  click('我的助教');
  await wait('import visible', () => text('编辑') && button('关闭助教库') != null);
  click('编辑');
  await wait(
      'edit imported version', () => text('制作记录') && button('退出制作') != null);
  final dynamic editor = state<AgentStudio>();
  if (editor.agent['agent_id'] != imported['agent_id']) {
    throw StateError('wrong imported version');
  }
  click('制作记录');
  await wait('history controls', () => text('保存制作记录'));
  click('保存制作记录');
  await wait('saved imported history',
      () => editor.busy == false && editor.timeline.key != null);
  await store.remove(editor.agent);
  button('退出制作')!.onPressed!();
  await wait('deleted original, history retained',
      () => text('制作记录 · 1') && button('关闭助教库') != null && !text('编辑'));
  final dynamic library = state<AgentLibrary>();
  library.run(() async {
    await library.studio(saved: library.progress.single);
  });
  await wait(
      'reopened saved history', () => text('制作记录') && button('退出制作') != null);
  final dynamic restored = state<AgentStudio>();
  if (!restored.timeline.imported ||
      restored.agent != null ||
      sourceOf(restored.page, 'script.js') !=
          sourceOf(editor.page, 'script.js')) {
    throw StateError('lost import flag or script');
  }
  click('发布');
  await wait(
      'confirm restored copy', () => text('继续') || restored.failed == true);
  if (restored.failed == true) throw StateError(restored.message);
  click('继续');
  await wait(
      'republished with import marker',
      () =>
          restored.busy == false &&
          restored.agent?['imported_version'] != null &&
          restored.agent?['published_version_id'] != null);
  button('退出制作')!.onPressed!();
  await wait(
      'start restored copy', () => text('开始对话') && button('关闭助教库') != null);
  click('开始对话');
  final dynamic desk = state<Desk>();
  const gen = '允许导入的工作台生成内容？';
  await wait('imported generation confirmation', () => text(gen));
  if (!widgets<Text>().any((w) =>
      w.data?.contains('使用本机模型') == true &&
      w.data!.contains('检索专属资料') &&
      w.data!.contains('附图 0 张'))) {
    throw StateError('incomplete disclosure');
  }
  await capture('../m4/consent');
  click('取消');
  await wait('generation refused and throttled', () => text('允许导入的工作台检索资料？'));
  click('允许本次');
  await wait('retrieval allowed and throttled', () => text('允许导入的工作台导出文本？'));
  click('取消');
  await wait('export declined, generation asks again', () => text(gen));
  click('允许本次');
  await wait('one-time generation and record', () => text('工作台操作已完成'));
  final rows = await api.call('conversations/${desk.id}/workspace/actions',
      body: {'action_id': 'list', 'payload': {}});
  if (rows['result']['records'].length != 1)
    throw StateError('missing completion');
  report('PASS imported page respected host decisions');
}

Future<void> exerciseForms(Api api, dynamic studio) async {
  final store = AgentStore(api);
  const script = "document.querySelector('h2').textContent='案件手记';\n";
  const extra = "/* 自定义附加文件 */\r\n";
  studio.spec['name'] = '案件手记';
  studio.spec['schema_version'] = 3;
  studio.spec['workspace'] = cloneMap({
    'files': [
      {'path': 'index.html', 'content': '<h2>案情</h2>'},
      {'path': 'script.js', 'content': script},
      {'path': 'notes.css', 'content': extra}
    ],
    'capabilities': [
      {
        'id': 'ask',
        'kind': 'generate_text',
        'label': '生成',
        'input_schema': {
          'prompt': {'type': 'string', 'required': true}
        }
      }
    ]
  });
  void fill(String title, String value) {
    final field =
        widgets<TextField>().lastWhere((w) => w.decoration?.labelText == title);
    field.controller!.text = value;
    field.onChanged!(value);
  }

  Future<void> apply(String label) async {
    click('应用');
    await wait(label, () => !studio.busy && widgets<StudioOptions>().isEmpty);
    if (studio.failed == true) throw StateError(studio.message);
  }

  click('配置');
  await wait('configuration', () => text('编辑工作流程'));
  click('编辑工作流程');
  await wait('workflow dialog', () => text('添加步骤'));
  click('添加步骤');
  await wait('stage form', () => text('指导语'));
  fill('阶段名称', '梳理事实');
  fill('阶段目标', '定位双方的主要分歧');
  fill('指导语', '先请学生列出已知事实，区分事实和推断。');
  await capture('../m4/workflow');
  await apply('workflow applied');
  click('源码');
  await wait('workspace settings', () => text('数据字段'));
  click('数据字段');
  await wait('fields dialog', () => text('添加字段'));
  click('添加字段');
  await wait('field form', () => text('字段标识'));
  fill('字段标识', 'case_title');
  fill('显示名称', '案件名称');
  await apply('field applied');
  click('能力与操作 ID');
  await wait('capability form', () => text('操作 ID'));
  fill('显示名称', '提示争议焦点');
  await capture('../m4/operations');
  click('调用示例');
  await wait(
      'SDK sample matches the selected operation',
      () =>
          text('复制代码') &&
          widgets<SelectableText>().any((w) =>
              w.data?.contains('window.agentSDK.generate_text(') == true &&
              w.data!.contains('"ask"')));
  await capture('../m4/example');
  click('关闭');
  await wait('SDK sample dismissed', () => !text('复制代码'));
  await apply('capability applied');
  click('待接通能力');
  await wait('pending list', () => text('添加能力'));
  click('添加能力');
  await wait('pending form', () => text('能力名称'));
  fill('能力名称', '测试用未接通能力');
  await apply('pending applied');
  click('发布');
  await wait('incomplete capability blocks publishing',
      () => !studio.busy && studio.failed == true && studio.blocked == true);
  if ((await store.list()).isNotEmpty)
    throw StateError('published incomplete page');
  click('待接通能力');
  await wait('pending item editable', () => button('移除能力 1') != null);
  button('移除能力 1')!.onPressed!();
  await wait('confirm pending removal', () => text('移除'));
  click('移除');
  await wait('pending cleared', () => text('还没有能力'));
  await apply('pending list saved');
  click('script.js');
  await wait(
      'script tab',
      () =>
          studio.path == 'script.js' &&
          widgets<TextField>()
              .any((w) => w.decoration?.labelText == 'script.js'));
  const broken = '// 第一行 📝\r\nconst text = "案例";\r\nfunction broken( { )';
  fill('script.js', broken);
  click('配置');
  await wait('away from source', () => text('编辑工作流程'));
  click('模拟预览');
  await wait(
      'static error with line reference', () => !studio.busy && text('定位源码'));
  if (studio.sourceIssue['line'] != 3 ||
      studio.sourceIssue['file'] != 'script.js') {
    throw StateError('wrong source diagnostic');
  }
  click('定位源码');
  await wait(
      'focus on failing line',
      () =>
          studio.tab == 2 &&
          studio.sourceKey.currentState?.code.selection.baseOffset >=
              broken.indexOf('function'));
  await capture('../m4/diagnostic');
  fill('script.js', script);
  await wait('stale issue cleared', () => !text('定位源码'));
  button('查找源码')!.onPressed!();
  await wait('search current file', () => text('在当前文件中查找'));
  fill('在当前文件中查找', '案件手记');
  await wait('literal match', () => button('下一处') != null);
  button('下一处')!.onPressed!();
  final code = studio.sourceKey.currentState.code;
  if (code.selection.textInside(code.text) != '案件手记')
    throw StateError('wrong selection');
  await capture('../m4/search');
  click('保存草稿');
  await wait('saved draft', () => !studio.busy);
  if (studio.failed == true) throw StateError(studio.message);
  final draft = await store.read(studio.agent);
  final Json page = draft['workspace'];
  final capability = page['capabilities'].single;
  if (draft['workflow'].single['title'] != '梳理事实' ||
      page['data_fields'].single['key'] != 'case_title' ||
      capability['label'] != '提示争议焦点' ||
      capability['id'] != 'ask' ||
      capability['input_schema']['prompt']['required'] != true ||
      sourceOf(page, 'script.js') != script ||
      sourceOf(page, 'notes.css') != extra ||
      page['required_capabilities'].isNotEmpty ||
      studio.calls != 0) {
    throw StateError('configuration changed unexpectedly');
  }
  report(
      'PASS readback retained script, extra file, nested schema and all form edits without model requests');
  final operations = <Json>[
    for (final kind in [
      'generate_text',
      'retrieve_knowledge',
      'export_text',
      'save_record',
      'list_records',
      'delete_record'
    ])
      {'kind': kind, 'id': 'my_$kind', 'label': '示例'}
  ];
  final fields = [
    for (final kind in ['text', 'number', 'boolean', 'date', 'list'])
      {'key': 'my_$kind', 'label': kind, 'kind': kind}
  ];
  final codeExamples =
      operations.map((op) => sdkExample(op, fields)).join('\n');
  final legacy = cloneMap({
    'name': '旧版工作台',
    'role': '教练',
    'instructions': '复盘案件',
    'workspace': {
      'entry_html': '<h2>示例</h2>',
      'styles_css': '',
      'script_js': codeExamples,
      'actions': operations,
      'data_fields': fields
    }
  });
  await api.call('agents/teaching/check', body: {'spec': legacy});
  report('PASS six SDK examples compiled in legacy format');
  final old = await store.publish(await store.draft(null, legacy));
  button('退出制作')!.onPressed!();
  await wait(
      'library with v2 page', () => text('旧版工作台') && button('关闭助教库') != null);
  final dynamic library = state<AgentLibrary>();
  library.run(() async {
    await library.studio(agent: old);
  });
  await wait('existing editor', () => text('编辑助教') && button('退出制作') != null);
  final dynamic existing = state<AgentStudio>();
  click('源码');
  await wait('legacy source', () => text('能力与操作 ID'));
  click('能力与操作 ID');
  await wait('legacy operations',
      () => widgets<StudioOptions>().isNotEmpty && text('添加操作'));
  fill('显示名称', '新显示名称');
  click('应用');
  await wait('legacy option applied',
      () => !existing.busy && widgets<StudioOptions>().isEmpty);
  click('保存草稿');
  await wait('legacy draft saved', () => !existing.busy);
  if (existing.failed == true) throw StateError(existing.message);
  final snapshot = await store.read(existing.agent);
  final Json saved = snapshot['workspace'];
  if (saved.containsKey('files') ||
      saved.containsKey('capabilities') ||
      saved['actions'].last['label'] != '新显示名称' ||
      saved['actions'].last['id'] != 'my_delete_record' ||
      saved['script_js'] != codeExamples ||
      (await store.manifest(old))['spec']['workspace']['actions']
              .last['label'] !=
          '示例') {
    throw StateError('v2 draft changed format, script or original publication');
  }
  report(
      'PASS v2 draft retains action IDs and script without changing published version');
}

Future<void> exerciseParity(Api api) async {
  final dynamic desk = state<Desk>();
  desk.input.text = '中英文 draft';
  void language(String label, String code) {
    widgets<SidebarMenu>()
        .firstWhere((e) => e.account && e.label('账号与语言') == label)
        .onSelected(code);
  }

  language('账号与语言', 'en');
  await wait(
      'English controls',
      () =>
          text('New Chat') &&
          text('Library') &&
          text('My Tutors') &&
          button('Send') != null &&
          desk.english == true);
  await capture('../m45/english');
  button('General settings')!.onPressed!();
  await wait(
      'English settings',
      () =>
          text('Study settings') &&
          text('General settings') &&
          text('Local models'));
  button('Close')!.onPressed!();
  await wait('settings closed', () => !text('Study settings'));
  language('Account and language', 'zh');
  await wait(
      'Chinese restored, unsent text intact',
      () =>
          button('发送') != null &&
          desk.english == false &&
          desk.input.text == '中英文 draft');
  desk.input.clear();
  final store = AgentStore(api);
  final parent = await store.publish(await store
      .draft(null, {'name': '原名', 'role': '老师', 'instructions': '原来的指令'}));
  click('我的助教');
  await wait('library ready', () => button('关闭助教库') != null && text('原名'));
  final dynamic library = state<AgentLibrary>();
  Future<void> back() async {
    await wait('returned to library',
        () => widgets<AgentStudio>().isEmpty && library.busy == false);
  }

  Future<void> finish(String label, dynamic editor) async {
    await wait(label, () => editor.busy == false);
    // The editor clears busy before its updated dialogue is painted.
    await WidgetsBinding.instance.endOfFrame;
    if (editor.failed == true) throw StateError(editor.message);
  }

  click('制作助教');
  await waitForButton('高级编辑');
  final dynamic direct = state<AgentStudio>();
  await wait(
      'dialogue and starters',
      () =>
          text('我想给学生批改案例题') &&
          text('示例') &&
          text('生成助教') &&
          !text('配置') &&
          !text('保存草稿'));
  await capture('../m45/dialogue');
  widgets<ActionChip>()
      .firstWhere(
          (e) => e.label is Text && (e.label as Text).data == '我在准备辩论赛，想做个助手')
      .onPressed!();
  await finish('guided first question', direct);
  if (!widgets<SelectableText>().any((w) => w.data == '这场辩论里，你最想让助手帮你做什么？') ||
      !text('梳理辩题和双方论据') ||
      direct.page != null) throw StateError('question skipped');
  await capture('../m45/guidance');
  direct.prompt.text = '选第一项和第三项';
  chooseAction('更多制作选项', 'direct');
  await finish('numbered answers', direct);
  if (!direct.dialogue.any((e) => e.text == '梳理辩题和双方论据，分析双方训练时的辩词'))
    throw StateError('choice expansion');
  button('退出制作')!.onPressed!();
  await wait('guided exit', () => text('退出制作？'));
  click('继续');
  await back();
  click('制作助教');
  await waitForButton('高级编辑');
  final dynamic fresh = state<AgentStudio>();
  final file = File("${Platform.environment['LAD_TEST_DATA']}/reference.png");
  await file.writeAsBytes(base64Decode(
      'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='));
  final details = DropDoneDetails(
      files: [DropItemFile(file.path)],
      localPosition: Offset.zero,
      globalPosition: Offset.zero);
  for (final target in widgets<DropTarget>().toList()) {
    target.onDragDone!(details);
  }
  await finish('reference drop', fresh);
  if (fresh.images.length != 1 || desk.images.isNotEmpty)
    throw StateError('reference crossed dialogs');
  widgets<InputChip>().last.onDeleted!();
  await wait('reference removed', () => fresh.images.isEmpty);
  fresh.prompt.text = '做个案例分析助教，用案例分析页';
  chooseAction('更多制作选项', 'direct');
  await finish('direct generation', fresh);
  if (fresh.page == null || fresh.dialogue.length < 2)
    throw StateError('missing page ${fresh.message}');
  click('高级编辑');
  await wait('manual and dialogue share the same result',
      () => text('查看完整配置') && fresh.page != null);
  button('退出制作')!.onPressed!();
  await wait('exit guard', () => text('退出制作？'));
  click('继续');
  await back();
  click('制作助教');
  await waitForButton('高级编辑');
  const request = '为我制作一个辩论赛法官，工作台左侧输入正方辩词，右侧输入反方辩词，中间输入辩题，下方输出哪方辩词更好并解释原因';
  final dynamic blank = state<AgentStudio>();
  blank.prompt.text = request;
  click('生成助教');
  await finish('judge from an empty studio', blank);
  if (blank.calls != 0 ||
      blank.previewPage == null ||
      blank.spec['name'] != '辩论赛裁判') throw StateError('fresh generation');
  await capture('../m45/fresh-judge');
  button('退出制作')!.onPressed!();
  await wait('fresh judge exit', () => text('退出制作？'));
  click('继续');
  await back();
  click('制作助教');
  await waitForButton('高级编辑');
  chooseAction('更多示例', 'sample');
  final dynamic sample = state<AgentStudio>();
  await finish('local example', sample);
  if (sample.calls != 0 ||
      sample.page == null ||
      sample.spec['name'] != '辩词对比分析工作台') throw StateError('sample');
  sample.prompt.text = request;
  click('发送修改');
  await finish('convert example to a debate judge', sample);
  if (sample.spec['name'] != '辩论赛裁判' ||
      sample.calls != 0 ||
      sample.previewPage == null ||
      sample.page['capabilities'].length != 5 ||
      !sourceOf(sample.page, 'script.js').contains('解释决定胜负的关键原因'))
    throw StateError('judge not ready');
  await capture('../m45/judge');
  if (Platform.isMacOS) {
    final png = await native.invokeMethod<Uint8List>('fixtureSnapshot');
    await File('dist/m45/judge-preview.png').writeAsBytes(png!);
  }
  const other = '把页面改成案例分析助手，先让学生分析案情，再给反馈';
  sample.prompt.text = other;
  click('发送修改');
  await wait('failed patch keeps user input', () => sample.busy == false);
  if (!sample.failed ||
      sample.prompt.text != other ||
      sample.spec['name'] != '辩论赛裁判' ||
      !text('按需求重新生成')) throw StateError('expected recovery ${sample.message}');
  await capture('../m45/failed');
  click('按需求重新生成');
  await wait('rebuild consent', () => text('按需求重新生成？'));
  click('继续');
  await wait(
      'rebuild candidate', () => text('采用所选修改') || sample.failed == true);
  if (sample.failed) throw StateError(sample.message);
  click('取消修改');
  await finish('cancelled rebuild retains judge', sample);
  if (sample.spec['name'] != '辩论赛裁判' || sample.prompt.text != other)
    throw StateError('cancel lost edits');
  sample.prompt.clear();
  await waitForButton('保存草稿');
  click('保存草稿');
  await finish('saved example draft', sample);
  final entry = sample.agent;
  button('退出制作')!.onPressed!();
  await back();
  void versions() {
    library.run(() async {
      await library.versions(entry);
    });
  }

  versions();
  await wait('version options', () => text('预览此版本页面') && text('恢复并发布'));
  click('预览此版本页面');
  await wait('preview opened', () => text('关闭预览'));
  final dynamic preview = state<AgentStudio>();
  await wait('isolated version preview',
      () => preview.previewPage != null || preview.failed == true);
  if (preview.failed == true) throw StateError(preview.message);
  click('关闭预览');
  await back();
  versions();
  await wait('edit from version', () => text('以此版本编辑'));
  click('以此版本编辑');
  await wait('edit opened', () => button('退出制作') != null);
  button('退出制作')!.onPressed!();
  await back();
  if ((await store.versions(entry)).length != 1)
    throw StateError('unexpected revision');
  versions();
  await wait('publish from version', () => text('恢复并发布'));
  click('恢复并发布');
  await wait('restore confirmation', () => text('恢复版本 1？'));
  click('恢复并发布');
  await wait(
      'published as new version',
      () =>
          library.busy == false &&
          library.rows.any((v) =>
              v['agent_id'] == entry['agent_id'] &&
              v['published_version_id'] != null));
  await wait('both library entries', () => text('原名') && text('辩论赛裁判'));
  final filter = widgets<TextField>()
      .singleWhere((field) => field.decoration?.hintText == '搜索助教');
  final searchBox = elements(WidgetsBinding.instance.rootElement!)
      .firstWhere((e) => e.widget == filter)
      .findRenderObject() as RenderBox;
  final origin = searchBox.localToGlobal(Offset.zero);
  filter.controller!.text = '裁判';
  filter.onChanged!(filter.controller!.text);
  await wait('filter tutor list', () => !text('原名') && text('辩论赛裁判'));
  if (origin != searchBox.localToGlobal(Offset.zero)) {
    throw StateError('filter moved during search');
  }
  button('清空')!.onPressed!();
  await wait('clear tutor search',
      () => filter.controller!.text.isEmpty && text('原名') && text('辩论赛裁判'));
  library.run(() async {
    await library.studio(agent: parent);
  });
  await wait('saved tutor', () => button('退出制作') != null);
  final dynamic editor = state<AgentStudio>();
  editor.prompt.text = '请直接修改当前对话助教';
  click('继续修改');
  await wait(
      'unsaved chat tutor review', () => text('取消修改') || editor.failed == true);
  if (editor.failed == true) throw StateError(editor.message);
  click('取消修改');
  await finish('cancel kept original', editor);
  if (editor.prompt.text != '请直接修改当前对话助教' ||
      editor.spec['name'] != '原名' ||
      editor.spec['instructions'] != '原来的指令') throw StateError('cancel');
  click('基于已保存版本修改');
  await wait('version selection', () => text('生成修改预览'));
  editor.prompt.text = '修改名称和指令';
  click('生成修改预览');
  await wait('review available', () => text('采用所选修改') || editor.failed == true);
  if (editor.failed == true) throw StateError(editor.message);
  widgets<Checkbox>()
      .firstWhere((e) => e.key == const ValueKey('accept-name'))
      .onChanged!(false);
  await capture('../m45/selection');
  click('采用所选修改');
  await finish('accepted selected fields', editor);
  if (editor.spec['name'] != '原名' ||
      editor.spec['instructions'] != '按顺序追问' ||
      (await store.read(parent))['instructions'] != '原来的指令')
    throw StateError('selection leaked');
  click('保存草稿');
  await finish('saved independently', editor);
  if (editor.agent['published_version_id'] != parent['published_version_id'])
    throw StateError('publication affected');
  button('退出制作')!.onPressed!();
  await back();

  button('关闭助教库')!.onPressed!();
  await wait('return to desktop', () => widgets<AgentLibrary>().isEmpty);
  await desk.navigate(null, entry['agent_id']);
  await wait(
      'live workspace opened', () => desk.workspace != null && text('返回对话'));
  String? first;
  Future<void> checkLayout(double ratio) async {
    await wait(
        'layout $ratio',
        () =>
            desk.showPanel == (ratio != 0) &&
            (ratio == 0 || desk.split == ratio) &&
            (ratio == 1 ? text('返回对话') : button('发送') != null));
    if (Platform.isMacOS) {
      await Future<void>.delayed(const Duration(milliseconds: 350));
      final view =
          await native.invokeMapMethod<String, dynamic>('fixtureLayout');
      final url = view!['page'];
      first ??= url;
      final inset = ratio == 1 && desk.drawer == true ? deskSidebarWidth : 0.0;
      if ((view['width'] - (ratio - inset / view['total'])).abs() > .001 ||
          (ratio == 1 && (view['leading'] - inset).abs() > .5) ||
          view['top'] != (ratio == 1 ? deskToolbarHeight : 0) ||
          view['hidden'] != (ratio == 0) ||
          first!.isEmpty ||
          first != url) throw StateError('native pane mismatch $ratio');
    }
  }

  await checkLayout(1);
  if (Platform.isMacOS) {
    // Send pointer events through Flutter's hit test, including the inline hint.
    Offset centerOf(Widget target) {
      final box = elements(WidgetsBinding.instance.rootElement!)
          .firstWhere((e) => e.widget == target)
          .findRenderObject() as RenderBox;
      final point = box.localToGlobal(box.size.center(Offset.zero));
      if (point.dy >= deskToolbarHeight)
        throw StateError('covered by workspace');
      return point;
    }

    final mouse = GestureBinding.instance.handlePointerEvent;
    const kind = ui.PointerDeviceKind.mouse;
    final position = centerOf(button('历史与导航')!);
    mouse(PointerAddedEvent(kind: kind, device: 912, position: position));
    mouse(PointerHoverEvent(kind: kind, device: 912, position: position));
    await wait('inline navigation hint', () => text('历史与导航'));
    await captureWorkspace();
    final wasOpen = desk.drawer;
    for (final expected in [!wasOpen, wasOpen]) {
      button('历史与导航')!.onPressed!();
      await wait('sidebar $expected', () => desk.drawer == expected);
      await checkLayout(1);
    }
    final back = centerOf(widgets<Text>().firstWhere((w) => w.data == '返回对话'));
    mouse(PointerHoverEvent(kind: kind, device: 912, position: back));
    mouse(PointerDownEvent(
        kind: kind, device: 912, pointer: 912, position: back));
    mouse(
        PointerUpEvent(kind: kind, device: 912, pointer: 912, position: back));
    mouse(PointerRemovedEvent(kind: kind, device: 912, position: back));
  } else {
    click('返回对话');
  }
  await checkLayout(0);
  for (final ratio in [.4, .6, .5]) {
    widgets<PopupMenuButton<double>>()
        .firstWhere((w) => w.tooltip == '工作台分栏')
        .onSelected!(ratio);
    await checkLayout(ratio);
  }
  click('显示工作台');
  await checkLayout(1);
  button('退出当前助教')!.onPressed!();
  await wait('exit confirmation', () => text('离开当前工作台？'));
  click('取消');
  await wait('cancel exit', () => !text('离开当前工作台？'));
  await checkLayout(1);
  button('退出当前助教')!.onPressed!();
  await wait('confirm leaving workspace', () => text('离开当前工作台？'));
  click('继续');
  await wait(
      'leave tutor', () => desk.workspace == null && button('发送') != null);
}

// The native workspace is a sibling of Flutter, outside its repaint boundary.
Future<void> captureWorkspace() async {
  await WidgetsBinding.instance.endOfFrame;
  final layout =
      (await native.invokeMapMethod<String, dynamic>('fixtureLayout'))!;
  final bytes = (await native.invokeMethod<Uint8List>('fixtureLiveSnapshot'))!;
  final codec = await ui.instantiateImageCodec(bytes);
  final page = (await codec.getNextFrame()).image;
  final panelBox =
      panel.currentContext!.findRenderObject() as RenderRepaintBoundary;
  final desktop = await panelBox.toImage();
  final recorder = ui.PictureRecorder();
  final canvas = ui.Canvas(recorder);
  canvas.drawImage(desktop, Offset.zero, ui.Paint());
  canvas.drawImageRect(
      page,
      Rect.fromLTWH(0, 0, page.width.toDouble(), page.height.toDouble()),
      Rect.fromLTRB(layout['leading'], layout['top'], desktop.width.toDouble(),
          desktop.height.toDouble()),
      ui.Paint());
  final picture = recorder.endRecording();
  final image = await picture.toImage(desktop.width, desktop.height);
  final png = await image.toByteData(format: ui.ImageByteFormat.png);
  await File('dist/m45/live-workspace.png')
      .writeAsBytes(png!.buffer.asUint8List());
  image.dispose();
  picture.dispose();
  page.dispose();
  codec.dispose();
  desktop.dispose();
}
