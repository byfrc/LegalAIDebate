import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:flutter/services.dart';
import 'package:flutter/scheduler.dart' show Ticker;
import 'package:material_ui/material_ui.dart';
import 'package:desktop_drop/desktop_drop.dart';
import 'package:file_selector_windows/file_selector_windows.dart';
import 'package:file_selector_platform_interface/file_selector_platform_interface.dart'
    show SaveDialogOptions, XTypeGroup;
import 'package:pasteboard/pasteboard.dart';
import 'package:webview_windows/webview_windows.dart';
import 'package:flutter_markdown_plus/flutter_markdown_plus.dart';
import 'package:flutter_math_fork/flutter_math.dart';
import 'package:markdown/markdown.dart' as md;
import 'desktop_service.dart';
import 'live_workspace.dart';
import 'agent_store.dart';
part 'conversation.dart';
part 'chat_view.dart';
part 'chat_scroll.dart';
part 'reply_selection.dart';
part 'sidebar_menu.dart';
part 'chat_sources.dart';
part 'panel.dart';
part 'preferences.dart';
part 'study_tasks.dart';
part 'agent_library.dart';
part 'studio.dart';
part 'studio_dialogue.dart';
part 'studio_versions.dart';
part 'language.dart';
part 'studio_options.dart';
part 'studio_source.dart';

const native = MethodChannel('legalai/desktop');
const deskToolbarHeight = 58.0, deskSidebarWidth = 252.0, wideThreshold = 850.0;
const ink = Color(0xff202b40),
    brandBlue = Color(0xff315bd7),
    sidebarColor = Color(0xfffafafb),
    muted = Color(0xff65728a),
    lineColor = Color(0xffe2e7ef),
    blueTint = Color(0xffedf2ff);

const mascotAsset = 'assets/ji-xiaobai-hi.png';
const logoAsset = 'assets/ji-xiaobai-icon.png';

Future<String?> pick(String type, [String? name]) async {
  if (Platform.isMacOS) return native.invokeMethod<String>(type, name);
  final win = FileSelectorWindows();
  if (type == 'save')
    return (await win.getSaveLocation(
            options: SaveDialogOptions(suggestedName: name)))
        ?.path;
  if (type == 'folder') return win.getDirectoryPath();
  return (await win.openFile())?.path;
}

const chatDocumentExtensions = [
  'pdf',
  'docx',
  'xlsx',
  'pptx',
  'txt',
  'md',
  'csv'
];

Future<List<String>> pickImages({bool includeDocuments = false}) async {
  if (Platform.isMacOS)
    return await native.invokeListMethod<String>(
            includeDocuments ? 'attachments' : 'images') ??
        [];
  final files = await FileSelectorWindows().openFiles(acceptedTypeGroups: [
    XTypeGroup(
        label: includeDocuments ? 'Images & documents' : 'Images',
        extensions: [
          'png',
          'webp',
          'jpg',
          'jpeg',
          if (includeDocuments) ...chatDocumentExtensions
        ])
  ]);
  return files.map((f) => f.path).toList();
}

Future<void> save(String name, List<int> bytes,
    [bool Function()? current]) async {
  final target =
      await pick('save', name.replaceAll(RegExp(r'[\\/:*?"<>|]'), '_'));
  if (target == null || current?.call() == false) throw Problem('已取消导出');
  await File(target).writeAsBytes(bytes, flush: true);
}

String friendly(Object error) => error is Problem
    ? error.text
    : error is FileSystemException
        ? '无法读写文件，请检查路径与权限。'
        : '操作未完成，请检查本机服务后重试。';
String _dialogLabel(BuildContext context, String label) =>
    context
        .findAncestorStateOfType<_DesktopAppState>()
        ?.work
        .currentState
        ?.ui(label) ??
    label;

Future<bool> confirm(BuildContext context, String title, String text,
        {String yes = '继续'}) async =>
    await showDialog<bool>(
        context: context,
        builder: (c) => AlertDialog(
                title: Text(title),
                content: SingleChildScrollView(child: Text(text)),
                actions: [
                  TextButton(
                      onPressed: () => Navigator.pop(c, false),
                      child: Text(_dialogLabel(c, '取消'))),
                  FilledButton(
                      onPressed: () => Navigator.pop(c, true),
                      child: Text(_dialogLabel(c, yes)))
                ])) ??
    false;
Future<String?> edit(BuildContext context, String title, String initial) async {
  var value = initial;
  return showDialog<String>(
      context: context,
      builder: (c) => AlertDialog(
              title: Text(title),
              content: TextFormField(
                  initialValue: initial,
                  autofocus: true,
                  maxLength: 120,
                  onChanged: (s) => value = s),
              actions: [
                TextButton(
                    onPressed: () => Navigator.pop(c),
                    child: Text(_dialogLabel(c, '取消'))),
                FilledButton(
                    onPressed: () {
                      if (value.trim().isNotEmpty)
                        Navigator.pop(c, value.trim());
                    },
                    child: Text(_dialogLabel(c, '保存')))
              ]));
}

IconButton icon(IconData icon, String label, VoidCallback? tap) =>
    IconButton(icon: Icon(icon, size: 20), tooltip: label, onPressed: tap);
const gap = SizedBox(height: 14);
void main() {
  final bin = File(Platform.resolvedExecutable).parent;
  final mac = Platform.isMacOS;
  final packaged =
      File(mac ? '${bin.path}/DebateBackend' : '${bin.path}/runtime/python.exe')
          .existsSync();
  final root = packaged
      ? (mac ? '${bin.parent.path}/Resources' : bin.path)
      : Platform.environment['LAD_ROOT'] ??
          (mac
              ? bin.parent.parent.parent.parent.parent.path
              : Directory.current.path);
  final home = mac
      ? '${Platform.environment['HOME']}/Library/Application Support'
      : Platform.environment['LOCALAPPDATA']!;
  final data = packaged
      ? Platform.environment['GEMMA4_DESKTOP_DATA_DIR'] ?? '$home/LegalAIDebate'
      : '$home/LegalAIDebate-Flutter-Preview';
  runApp(DesktopApp(DesktopService(root, data, packaged: packaged)));
}

// A native WKWebView is a sibling of Flutter, so it must yield its entire
// area while a modal or popup route is above the desktop.
class _WindowRoutes extends NavigatorObserver {
  final GlobalKey<_DeskState> desk;
  _WindowRoutes(this.desk);
  @override
  void didChangeTop(Route<dynamic> topRoute, Route<dynamic>? previousTopRoute) {
    final current = desk.currentState;
    if (current == null || !Platform.isMacOS) return;
    current.covered = !topRoute.isFirst;
    current.syncPane();
  }
}

class DesktopApp extends StatefulWidget {
  final DesktopService service;
  const DesktopApp(this.service, {super.key});
  @override
  State<DesktopApp> createState() => _DesktopAppState();
}

class _DesktopAppState extends State<DesktopApp> {
  final nav = GlobalKey<NavigatorState>();
  final work = GlobalKey<_DeskState>();
  late final _routes = _WindowRoutes(work);
  DesktopService get service => widget.service;
  Json stage = {'event': 'loading'};
  Json? account;
  String error = '';
  bool busy = false, register = false;
  double zoom = 1;
  final name = TextEditingController(),
      pass = TextEditingController(),
      again = TextEditingController();
  @override
  void initState() {
    super.initState();
    native.setMethodCallHandler((call) async {
      if (call.method == 'data') {
        await openData();
        return null;
      }
      if (call.method == 'pasteImage') {
        final studio = FocusManager.instance.primaryFocus?.context
            ?.findAncestorStateOfType<_StudioState>();
        if (studio != null &&
            studio.promptFocus.hasFocus &&
            ModalRoute.of(studio.context)?.isCurrent == true) {
          await studio.run(() => studio.pasteReference(allowText: true));
          return true;
        }
      }
      if (nav.currentState?.canPop() == true) return null;
      if (call.method == 'pasteFiles' &&
          work.currentState?.focus.hasFocus == true) {
        final desk = work.currentState!;
        await desk.guard(
            () => desk.attachPaths((call.arguments as List).cast<String>()));
        return true;
      }
      if (call.method == 'pasteImage' &&
          work.currentState?.focus.hasFocus == true) {
        final desk = work.currentState!;
        await desk.guard(desk.paste);
        return true;
      }
      if (call.method == 'new') work.currentState?.newChat();
      if (call.method == 'models') await restart();
      return null;
    });
    start();
  }

  Future<void> openData() async {
    await Process.start(
        Platform.isMacOS ? '/usr/bin/open' : 'explorer.exe', [service.data]);
  }

  Future<void> restart() async {
    if (work.currentState?.locked == true) {
      work.currentState?.notice('请先结束当前请求');
      return;
    }
    if (await confirm(nav.currentState!.overlay!.context, '重新选择模型目录',
        '本机服务将重启，需要重新登录。未发送的草稿和工作台临时输入会清空。')) {
      logout();
      await start(choose: true);
    }
  }

  Future<void> start({bool choose = false, bool skip = false}) async {
    setState(() {
      stage = {'event': 'loading'};
      error = '';
    });
    try {
      await service.start((e) {
        if (!mounted) return;
        if (e['event'] == 'error') logout();
        setState(() {
          stage = e;
          busy = false;
          if (e['event'] == 'setup') name.text = e['username'];
        });
      }, choose: choose, skip: skip);
    } catch (e) {
      if (mounted)
        setState(() => stage = {
              'event': 'error',
              'message': '无法启动本机服务，请检查 Python 环境和项目目录。'
            });
    }
  }

  void logout([String reason = '']) {
    nav.currentState?.popUntil((r) => r.isFirst);
    work.currentState?.endSession();
    service.api?.logout();
    pass.clear();
    again.clear();
    if (mounted)
      setState(() {
        account = null;
        busy = false;
        register = false;
        error = reason;
      });
  }

  Future<void> submit() async {
    if (busy) return;
    final setup = stage['event'] == 'setup';
    setState(() {
      busy = true;
      error = '';
    });
    try {
      if ((setup || register) && pass.text != again.text)
        throw Problem('两次密码不一致');
      if (setup) {
        if (pass.text.runes.length < 12 || pass.text.runes.length > 256)
          throw Problem('管理员密码应为 12 至 256 个字符');
        respond({'password': pass.text});
        pass.clear();
        again.clear();
        return;
      }
      final api = service.api!;
      if (register) {
        await api.call('auth/register', body: {
          'username': name.text.trim(),
          'password': pass.text,
          'password_confirm': again.text
        });
        register = false;
      }
      final info = await api.login(name.text.trim(), pass.text);
      pass.clear();
      again.clear();
      if (!mounted || api != service.api) return;
      api.expired = () => logout('登录已过期，请重新登录。');
      setState(() => account = info);
    } catch (e) {
      error = friendly(e);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  void respond(Json answer) {
    service.respond(answer);
    setState(() {
      stage = {'event': 'loading'};
      error = '';
    });
  }

  @override
  void dispose() {
    native.setMethodCallHandler(null);
    service.stop();
    for (final c in [name, pass, again]) {
      c.dispose();
    }
    super.dispose();
  }

  Widget onboarding() {
    final event = stage['event'],
        setup = event == 'setup',
        ready = event == 'ready';
    final total = stage['total'] ?? 0;
    return Scaffold(
        backgroundColor: sidebarColor,
        body: Center(
            child: SingleChildScrollView(
                padding: const EdgeInsets.all(24),
                child: Container(
                    width: 464,
                    padding: const EdgeInsets.all(34),
                    decoration: BoxDecoration(
                        color: Colors.white,
                        borderRadius: BorderRadius.circular(22)),
                    child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          Row(children: [
                            Image.asset(logoAsset,
                                width: 46, height: 46, semanticLabel: '计小白'),
                            const SizedBox(width: 12),
                            const Flexible(
                                child: Text('LegalAIDebate',
                                    style: TextStyle(
                                        fontWeight: FontWeight.w700,
                                        fontSize: 19)))
                          ]),
                          const SizedBox(height: 28),
                          Text(
                              setup
                                  ? '设置管理员密码'
                                  : ready
                                      ? (register ? '注册学习账号' : '欢迎回来')
                                      : ({
                                            'modelChoose': '选择本机模型',
                                            'modelDownload': '确认下载',
                                            'modelError': '模型准备失败',
                                            'modelUpgrade': '更新 Ollama',
                                            'busy': '客户端已在运行',
                                            'error': '服务未启动'
                                          }[event] ??
                                          '正在准备学习空间'),
                              style: const TextStyle(
                                  fontSize: 25,
                                  fontWeight: FontWeight.w600,
                                  color: ink)),
                          gap,
                          if (stage['message']?.isNotEmpty == true)
                            Text(stage['message']),
                          if (setup || ready) ...[
                            TextField(
                                controller: name,
                                enabled: ready && !busy,
                                decoration:
                                    const InputDecoration(labelText: '账号')),
                            gap,
                            TextField(
                                controller: pass,
                                obscureText: true,
                                enableSuggestions: false,
                                decoration: InputDecoration(
                                    labelText: setup ? '密码 · 至少 12 位' : '密码'),
                                onSubmitted: (_) => submit()),
                            gap,
                            if (setup || register) ...[
                              TextField(
                                  controller: again,
                                  obscureText: true,
                                  decoration: const InputDecoration(
                                      labelText: '再次输入密码'),
                                  onSubmitted: (_) => submit()),
                              gap
                            ],
                            FilledButton(
                                onPressed: busy ? null : submit,
                                child: Text(setup
                                    ? '完成初始设置'
                                    : register
                                        ? '注册并登录'
                                        : '登录')),
                            if (ready)
                              TextButton(
                                  onPressed: busy
                                      ? null
                                      : () => setState(() {
                                            register = !register;
                                            error = '';
                                            pass.clear();
                                            again.clear();
                                          }),
                                  child:
                                      Text(register ? '已有账号，返回登录' : '注册学习账号'))
                          ] else ...[
                            if (event == 'loading' ||
                                event == 'modelProgress') ...[
                              gap,
                              LinearProgressIndicator(
                                  value: total > 0
                                      ? (stage['completed'] / total)
                                          .clamp(0.0, 1.0)
                                      : null)
                            ],
                            if (stage['directory'] != null)
                              SelectableText('模型目录  ${stage['directory']}'),
                            if (event == 'modelChoose')
                              for (final item in stage['options'])
                                Material(
                                    color: Colors.white,
                                    child: ListTile(
                                        title: Text(item['label']),
                                        subtitle: Text(item['installed']
                                            ? '已安装'
                                            : '约 ${item['gb']} GB'),
                                        trailing:
                                            const Icon(Icons.chevron_right),
                                        onTap: () =>
                                            respond({'model': item['tag']}))),
                            if (event == 'modelDownload') ...[
                              Text(
                                  "${stage['label']} · 约 ${stage['gb']} GB，磁盘剩余 ${stage['freeGB']} GB"),
                              if (stage['install'] == true)
                                const Text('将使用经校验的随包 Ollama 安装文件。'),
                              FilledButton(
                                  onPressed: () =>
                                      respond({'action': 'download'}),
                                  child: const Text('下载模型'))
                            ],
                            if (event == 'modelUpgrade')
                              FilledButton(
                                  onPressed: () =>
                                      respond({'action': 'upgrade'}),
                                  child: const Text('使用随包版本')),
                            if (stage['local'] == true ||
                                event == 'modelDownload')
                              TextButton(
                                  onPressed: () async {
                                    final folder = await pick('folder');
                                    if (folder != null)
                                      respond({
                                        'action': 'folder',
                                        'directory': folder
                                      });
                                  },
                                  child: const Text('选择模型目录')),
                            if (event == 'modelError')
                              FilledButton(
                                  onPressed: () => respond({'action': 'retry'}),
                                  child: const Text('重试')),
                            if ([
                              'modelChoose',
                              'modelError',
                              'modelDownload',
                              'modelUpgrade'
                            ].contains(event))
                              TextButton(
                                  onPressed: () => respond({'action': 'skip'}),
                                  child: const Text('暂不配置，先进入工作台')),
                            if (Platform.isWindows && stage['canSkip'] == true)
                              TextButton(
                                  onPressed: () => start(skip: true),
                                  child: const Text('先进入工作台')),
                            if (['busy', 'error'].contains(event))
                              TextButton(
                                  onPressed: start, child: const Text('重新连接'))
                          ],
                          if (error.isNotEmpty)
                            Text(error,
                                style: const TextStyle(color: Colors.red)),
                          gap,
                          const Text('开发预览 · 数据独立存储',
                              style: TextStyle(color: muted),
                              textAlign: TextAlign.center),
                          TextButton(
                              onPressed: openData, child: const Text('打开数据目录'))
                        ])))));
  }

  @override
  Widget build(BuildContext context) => MaterialApp(
      navigatorKey: nav,
      navigatorObservers: [_routes],
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
          useMaterial3: true,
          colorScheme: ColorScheme.fromSeed(
              seedColor: brandBlue,
              primary: brandBlue,
              surface: Colors.white,
              onSurface: ink,
              onSurfaceVariant: muted,
              outline: const Color(0xffc8d4e9),
              outlineVariant: lineColor,
              primaryContainer: blueTint,
              onPrimaryContainer: brandBlue,
              secondaryContainer: blueTint,
              onSecondaryContainer: brandBlue,
              surfaceContainerHigh: Colors.white,
              surfaceContainerLow: sidebarColor,
              surfaceTint: Colors.transparent),
          popupMenuTheme: const PopupMenuThemeData(
            color: Colors.white,
            surfaceTintColor: Colors.transparent,
            shadowColor: Color(0x33141b2b),
            elevation: 8,
            menuPadding: EdgeInsets.symmetric(vertical: 5),
            labelTextStyle: WidgetStatePropertyAll(TextStyle(
                fontSize: 13.5, fontWeight: FontWeight.w400, color: ink)),
            shape: RoundedRectangleBorder(
                side: BorderSide(color: Color(0xffe4e6ea), width: .8),
                borderRadius: BorderRadius.all(Radius.circular(13))),
          ),
          dividerColor: lineColor,
          hoverColor: const Color(0x0d263b60),
          splashFactory: NoSplash.splashFactory,
          iconButtonTheme: IconButtonThemeData(
              style: IconButton.styleFrom(
                  foregroundColor: ink,
                  hoverColor: const Color(0x10263b60),
                  shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(8)))),
          textButtonTheme: TextButtonThemeData(
              style: TextButton.styleFrom(
                  shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(8)))),
          dialogTheme: _panelDialogTheme,
          drawerTheme: const DrawerThemeData(backgroundColor: sidebarColor),
          scaffoldBackgroundColor: Colors.white,
          inputDecorationTheme: const InputDecorationTheme(
              border: OutlineInputBorder(
                  borderRadius: BorderRadius.all(Radius.circular(12))))),
      builder: (context, child) => MediaQuery(
          data: MediaQuery.of(context)
              .copyWith(textScaler: TextScaler.linear(zoom)),
          child: child!),
      home: account == null
          ? onboarding()
          : Desk(
              key: work,
              api: service.api!,
              user: account!,
              root: service.root,
              logout: logout,
              restart: restart,
              openData: openData,
              zoom: (d) => setState(
                  () => zoom = d == 0 ? 1 : (zoom + d).clamp(.8, 1.5))));
}
