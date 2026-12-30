import 'dart:convert';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import '../lib/desktop.dart';

void main() {
  const first = {'title': '理解题目', 'objective': '明确任务', 'guidance': '引导阅读'};
  const second = {'title': '复核答案', 'objective': '检查遗漏', 'guidance': '找反例'};
  const action = {'id': 'ask', 'kind': 'generate_text', 'label': '提示'};
  const capability = {
    ...action,
    'input_schema': {
      'prompt': {
        'required': true,
        'nested': [
          1,
          '📝',
          {'k': 'v'}
        ]
      }
    }
  };

  test('accepts both operation formats without normalizing input schemas', () {
    for (final kind in [
      'generate_text',
      'retrieve_knowledge',
      'save_record',
      'list_records',
      'delete_record',
      'export_text'
    ]) {
      expect(
          StudioSection.actions.validate([
            {...action, 'kind': kind}
          ]),
          isNull);
    }
    for (final kind in ['text', 'date', 'list', 'boolean', 'number']) {
      expect(
          StudioSection.fields.validate([
            {'key': 'my_key', 'label': '类型', 'kind': kind}
          ]),
          isNull);
    }
    expect(StudioSection.actions.validate([capability]), isNotNull);
    expect(StudioSection.capabilities.validate([capability]), isNull);
    expect(
        StudioSection.capabilities.validate([
          {...action, 'input_schema': []}
        ]),
        isNotNull);
    expect(
        StudioSection.capabilities.validate([
          {
            ...action,
            'input_schema': {for (int i = 0; i < 33; i++) 'k$i': i}
          }
        ]),
        isNotNull);
    expect(
        StudioSection.actions.validate([
          {...action, 'id': 'bad-id'}
        ]),
        isNotNull);
    expect(
        StudioSection.actions.validate([
          {...action, 'kind': 'unknown'}
        ]),
        isNotNull);
    expect(StudioSection.workflow.validate(List.filled(7, first)), isNotNull);
    expect(
        StudioSection.workflow.validate([
          {...first, 'title': '  '}
        ]),
        isNotNull);
    expect(StudioSection.pending.validate([' 待办', '待办']), isNotNull);
    expect(StudioSection.fields.validate([1]), isNotNull);
  });
  Future<List?>? result;
  Future<void> open(WidgetTester t, StudioSection section, List initial) async {
    await t.pumpWidget(MaterialApp(
        home: Scaffold(
            body: Builder(
                builder: (context) => TextButton(
                    onPressed: () {
                      result = showDialog<List>(
                          context: context,
                          builder: (_) => StudioOptions(
                              section: section, initial: initial));
                    },
                    child: const Text('打开'))))));
    await t.tap(find.text('打开'));
    await t.pumpAndSettle();
  }

  Future<void> press(WidgetTester t, String label) async {
    await t.tap(find.text(label));
    await t.pumpAndSettle();
  }

  testWidgets('changing a label preserves nested schema through JSON and back',
      (t) async {
    final original = jsonDecode(jsonEncode([capability])) as List;
    await open(t, StudioSection.capabilities, original);
    await t.enterText(find.byType(TextFormField).last, '新提示');
    await press(t, '高级 JSON');
    await press(t, '返回表单');
    await press(t, '应用');
    expect(await result, [
      {...capability, 'label': '新提示'}
    ]);
    expect(original, [capability]);
  });
  testWidgets('cancel discards edits, movement and removal', (t) async {
    final original = [first, second];
    await open(t, StudioSection.workflow, original);
    await t.enterText(find.byType(TextFormField).first, '修改');
    await t.tap(find.byTooltip('下移第 1 步'));
    await t.pumpAndSettle();
    await t.tap(find.byTooltip('移除第 2 步'));
    await t.pumpAndSettle();
    await press(t, '移除');
    await press(t, '取消');
    expect(await result, isNull);
    expect(original, [first, second]);
  });
  testWidgets('reordered workflow retains changes on correct row', (t) async {
    await open(t, StudioSection.workflow, [first, second]);
    await t.enterText(find.byType(TextFormField).first, '调整');
    await t.tap(find.byTooltip('下移第 1 步'));
    await t.pumpAndSettle();
    expect(t.widget<TextField>(find.byType(TextField).first).controller!.text,
        second['title']);
    await press(t, '应用');
    expect(await result, [
      second,
      {...first, 'title': '调整'}
    ]);
  });
  testWidgets('invalid JSON and duplicate keys do not close the dialog',
      (t) async {
    await open(t, StudioSection.actions, [action]);
    await press(t, '高级 JSON');
    await t.enterText(find.byType(TextField), '[');
    await press(t, '应用');
    expect(find.textContaining('JSON 格式错误'), findsOneWidget);
    await t.enterText(find.byType(TextField), jsonEncode([action, action]));
    await press(t, '返回表单');
    expect(find.textContaining('重复'), findsOneWidget);
    await t.enterText(find.byType(TextField), jsonEncode([action]));
    await press(t, '应用');
    expect(await result, [action]);
  });
  testWidgets(
      'pending capabilities remain strings and a missing name blocks apply',
      (t) async {
    await open(t, StudioSection.pending, []);
    await press(t, '添加能力');
    await press(t, '应用');
    expect(find.textContaining('请填写'), findsOneWidget);
    await t.enterText(find.byType(TextFormField), '待接通媒体');
    await press(t, '应用');
    expect(await result, ['待接通媒体']);
  });
  testWidgets('field form adapts to a narrow window with enlarged text',
      (t) async {
    t.view.physicalSize = const Size(370, 620);
    t.view.devicePixelRatio = 1;
    addTearDown(t.view.resetPhysicalSize);
    addTearDown(t.view.resetDevicePixelRatio);
    t.platformDispatcher.textScaleFactorTestValue = 1.5;
    addTearDown(t.platformDispatcher.clearTextScaleFactorTestValue);
    await open(t, StudioSection.fields, []);
    await press(t, '添加字段');
    await t.enterText(find.byType(TextFormField).first, 'case_title');
    await t.enterText(find.byType(TextFormField).last, '案名');
    await press(t, '应用');
    expect(await result, [
      {'key': 'case_title', 'kind': 'text', 'label': '案名'}
    ]);
    expect(t.takeException(), isNull);
  });
}
