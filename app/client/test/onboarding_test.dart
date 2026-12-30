import 'dart:io';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import '../lib/desktop.dart';
import '../lib/desktop_service.dart';

class Wizard extends DesktopService {
  Wizard() : super('fixture', 'fixture');
  late final void Function(Json) stage;
  final answers = <Json>[];
  @override
  Future<void> start(void Function(Json) update,
      {bool choose = false, bool skip = false}) async {
    stage = update;
  }

  @override
  void respond(Json data) => answers.add(data);
}

void main() {
  testWidgets(
      'Model choice, disk estimate, progress, retry and skip are explicit',
      (t) async {
    final service = Wizard();
    await t.pumpWidget(DesktopApp(service));
    service.stage({
      'event': 'modelChoose',
      'options': [
        {'label': '本机已有模型', 'tag': 'example:latest', 'installed': true},
        {'label': '待下载模型', 'tag': 'example:7b', 'installed': false, 'gb': 5}
      ]
    });
    await t.pump();
    expect(find.text('已安装'), findsOneWidget);
    await t.tap(find.text('待下载模型'));
    expect(service.answers.single, {'model': 'example:7b'});
    service.stage({
      'event': 'modelDownload',
      'label': '待下载模型',
      'gb': 5,
      'freeGB': 10,
      'install': true
    });
    await t.pump();
    expect(find.textContaining('磁盘剩余 10 GB'), findsOneWidget);
    expect(find.textContaining('随包 Ollama'), findsOneWidget);
    await t.tap(find.text('下载模型'));
    expect(service.answers.last, {'action': 'download'});
    service.stage({'event': 'modelProgress', 'total': 100, 'completed': 65});
    await t.pump();
    expect(
        t
            .widget<LinearProgressIndicator>(
                find.byType(LinearProgressIndicator))
            .value,
        .65);
    service.stage({'event': 'modelError', 'message': '网络断开'});
    await t.pump();
    await t.tap(find.text('重试'));
    expect(service.answers.last, {'action': 'retry'});
    service.stage({'event': 'modelChoose', 'options': []});
    await t.pump();
    await t.tap(find.text('暂不配置，先进入工作台'));
    expect(service.answers.last, {'action': 'skip'});
  });
  testWidgets(
      'Changing model directory and cancelling invoke the correct native action',
      (t) async {
    final service = Wizard();
    String? folder;
    t.binding.defaultBinaryMessenger.setMockMethodCallHandler(native,
        (call) async {
      expect(call.method, 'folder');
      return folder;
    });
    await t.pumpWidget(DesktopApp(service));
    service.stage({'event': 'modelError', 'local': true, 'message': '磁盘空间不足'});
    await t.pump();
    await t.tap(find.text('选择模型目录'));
    await t.pump();
    expect(service.answers, isEmpty);
    folder = '/fixture/models';
    await t.tap(find.text('选择模型目录'));
    await t.pump();
    expect(service.answers.single, {'action': 'folder', 'directory': folder});
  }, skip: !Platform.isMacOS);
  testWidgets('A mismatched setup password never reaches the backend',
      (t) async {
    final service = Wizard();
    await t.pumpWidget(DesktopApp(service));
    service.stage({'event': 'setup', 'username': 'admin'});
    await t.pump();
    await t.enterText(find.byType(TextField).at(1), 'synthetic-password');
    await t.enterText(find.byType(TextField).at(2), 'mismatch');
    await t.tap(find.text('完成初始设置'));
    await t.pump();
    expect(find.text('两次密码不一致'), findsOneWidget);
    expect(service.answers, isEmpty);
  });
}
