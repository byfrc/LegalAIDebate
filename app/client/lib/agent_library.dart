part of 'desktop.dart';

const _pretty = JsonEncoder.withIndent('  ');
const _heading = _panelTitle;
Widget _section(String title) => Padding(
    padding: const EdgeInsets.only(top: 16, bottom: 8),
    child: Text(title,
        style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 14)));
Widget _code(Object? value) => SelectableText(
    value is String ? value : _pretty.convert(value),
    style: const TextStyle(fontFamily: 'monospace', fontSize: 13, height: 1.5));
Future<void> _inspect(BuildContext context, String title, Widget child) =>
    showDialog(
        context: context,
        builder: (c) => AlertDialog(
                title: Text(title),
                content: SizedBox(
                    width: 680, child: SingleChildScrollView(child: child)),
                actions: [
                  TextButton(
                      onPressed: () => Navigator.pop(c),
                      child: const Text('关闭'))
                ]));

class AgentLibrary extends StatefulWidget {
  final _DeskState desk;
  const AgentLibrary(this.desk, {super.key});
  @override
  State<AgentLibrary> createState() => _LibraryState();
}

class _LibraryState extends State<AgentLibrary> {
  String ui(String label) => widget.desk.ui(label);
  late final store = AgentStore(widget.desk.api);
  Api get api => store.api;
  List<Json> rows = [], progress = [];
  final search = TextEditingController();
  String message = '';
  bool busy = false, failed = false;

  @override
  void dispose() {
    search.dispose();
    super.dispose();
  }

  @override
  void initState() {
    super.initState();
    run(refresh);
  }

  Future<void> run(Future<void> Function() task) async {
    if (busy || !mounted) return;
    setState(() {
      busy = true;
      message = '';
      failed = false;
    });
    try {
      await task();
    } catch (e) {
      failed = true;
      message = friendly(e);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> refresh() async {
    rows = await store.list();
    if (!mounted) return;
    widget.desk.agents = rows;
    setState(() {});
    progress =
        (await api.call('agents/teaching/progress') as List).cast<Json>();
  }

  Future<void> studio(
      {Json? agent, Json? saved, Json? version, bool preview = false}) async {
    final data = saved == null
        ? null
        : await api.call('agents/teaching/progress/${saved['id']}');
    if (!mounted) return;
    final spec =
        version?['spec'] ?? (agent == null ? null : await store.read(agent));
    if (!mounted) return;
    final changed = await showDialog<bool>(
        context: context,
        barrierDismissible: false,
        builder: (_) => AgentStudio(
            desk: widget.desk,
            agent: agent,
            spec: spec,
            baseVersion: version,
            previewOnly: preview,
            progressId: saved?['id'],
            progress: data));
    if (!mounted) return;
    if (changed == true) message = '已更新助教库';
    await refresh();
  }

  Future<void> versions(Json a) async {
    final list = await store.versions(a);
    if (!mounted) return;
    String against = a['published_version_id'] ?? a['current_draft_version_id'];
    final target = await showDialog<Json>(
        context: context,
        builder: (c) => StatefulBuilder(
            builder: (c, update) => AlertDialog(
                    title: Text('${a["name"]} · 版本'),
                    content: SizedBox(
                        width: 620,
                        child: SingleChildScrollView(
                            child: Column(children: [
                          DropdownButtonFormField<String>(
                              initialValue: against,
                              decoration:
                                  InputDecoration(labelText: ui('比较基准')),
                              items: [
                                for (final v in list)
                                  DropdownMenuItem(
                                      value: v['version_id'] as String,
                                      child: Text('版本 ${v["version_number"]}'))
                              ],
                              onChanged: (s) => update(() => against = s!)),
                          gap,
                          for (final v in list)
                            ListTile(
                                contentPadding: EdgeInsets.zero,
                                title: Text(
                                    '版本 ${v["version_number"]} · ${v["version_id"] == a["published_version_id"] ? "当前发布" : v["status"] == "draft" ? "草稿" : "已发布"}'),
                                subtitle: Wrap(children: [
                                  TextButton(
                                      onPressed: () => _inspect(
                                          c, ui('版本内容'), _code(v['spec'])),
                                      child: Text(ui('查看配置'))),
                                  TextButton(
                                      onPressed: v['version_id'] == against
                                          ? null
                                          : () async {
                                              try {
                                                final delta = await store.diff(
                                                    a,
                                                    against,
                                                    v['version_id']);
                                                if (!c.mounted) return;
                                                await _inspect(
                                                    c,
                                                    '版本 ${delta["before_version_number"]} → ${delta["after_version_number"]}',
                                                    Column(
                                                        crossAxisAlignment:
                                                            CrossAxisAlignment
                                                                .start,
                                                        children: [
                                                          if (delta[
                                                                  'changed'] !=
                                                              true)
                                                            Text(
                                                                ui('两个版本内容相同')),
                                                          for (final change
                                                              in delta[
                                                                  'changes']) ...[
                                                            _section(change[
                                                                'label']),
                                                            Text(ui('原内容')),
                                                            _code(change[
                                                                'before']),
                                                            gap,
                                                            Text(ui('新内容')),
                                                            _code(
                                                                change['after'])
                                                          ]
                                                        ]));
                                              } catch (e) {
                                                if (c.mounted)
                                                  await _inspect(c, '无法比较',
                                                      Text(friendly(e)));
                                              }
                                            },
                                      child: Text(ui('查看差异'))),
                                  for (final action in {
                                    if (v['spec']['workspace'] != null)
                                      'preview': '预览此版本页面',
                                    'edit': '以此版本编辑',
                                    'draft': '恢复为草稿',
                                    'publish': '恢复并发布'
                                  }.entries)
                                    TextButton(
                                        onPressed: () => Navigator.pop(
                                                c, <String, dynamic>{
                                              'action': action.key,
                                              'version': v
                                            }),
                                        child: Text(ui(action.value)))
                                ]))
                        ]))),
                    actions: [
                      TextButton(
                          onPressed: () => Navigator.pop(c),
                          child: Text(ui('关闭')))
                    ])));
    if (target == null || !mounted) return;
    final Json version = target['version'];
    final operation = target['action'];
    if (operation == 'preview' || operation == 'edit') {
      await studio(agent: a, version: version, preview: operation == 'preview');
      return;
    }
    final publish = operation == 'publish';
    if (publish) await checkPublication(version['spec']);
    if (!mounted ||
        !await confirm(
            context,
            '恢复版本 ${version["version_number"]}？',
            publish
                ? '将恢复并发布为新版本。新会话使用该版本，原有会话和历史版本保持不变。'
                : '将创建新草稿。当前发布版和旧会话保持不变。',
            yes: publish ? ui('恢复并发布') : ui('恢复为草稿'))) return;
    await store.restore(a, version, publish: publish);
    message = publish ? '已恢复并发布为新版本。' : '已恢复为新草稿，可在编辑器确认后发布。';
    await refresh();
  }

  Future<void> checkPublication(Json value) async {
    if (missingCapabilities(value['workspace']).isNotEmpty)
      throw Problem('仍有待接通的能力，请先编辑并检查。');
    await api.call('agents/teaching/check',
        body: {'spec': value, 'requirements': []});
  }

  Future<void> documents(Json a) async {
    final path = '${store.path(a)}/knowledge';
    while (mounted) {
      final data = await api.call(path);
      if (!mounted) return;
      final choice = await showDialog<String>(
          context: context,
          builder: (c) => AlertDialog(
                  title: Text('${a["name"]} · 专属资料'),
                  content: SizedBox(
                      width: 480,
                      child: SingleChildScrollView(
                          child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                            Text(
                                '${data["file_count"]} 份资料 · ${data["chunk_count"]} 个索引片段'),
                            for (final name in data['sources'])
                              ListTile(
                                  title: Text(name),
                                  trailing: icon(
                                      Icons.delete_outline,
                                      ui('删除资料'),
                                      () => Navigator.pop(c, name))),
                            gap,
                            const Text(
                                '支持 TXT、MD、CSV、PDF、PPT 和 PPTX。同名文件将替换原资料。')
                          ]))),
                  actions: [
                    TextButton(
                        onPressed: () => Navigator.pop(c),
                        child: Text(ui('关闭'))),
                    FilledButton(
                        onPressed: () => Navigator.pop(c, ''),
                        child: Text(ui('上传资料')))
                  ]));
      if (choice == null || !mounted) break;
      if (choice.isEmpty) {
        final file = await pick('file');
        if (file == null) continue;
        final f = File(file), name = f.uri.pathSegments.last;
        if (await f.length() > 100 * 1024 * 1024) throw Problem('文件过大，请拆分后上传');
        if (!mounted) return;
        if (data['sources'].contains(name) &&
            !await confirm(context, '替换同名文件？', name)) continue;
        final bytes = await f.readAsBytes();
        if (!mounted) return;
        await api.upload(path, name, bytes);
      } else if (await confirm(context, ui('删除专属资料？'), choice, yes: ui('删除'))) {
        await api.call('$path?filename=${Uri.encodeQueryComponent(choice)}',
            method: 'DELETE');
      }
    }
    if (mounted) await refresh();
  }

  Future<void> package([Json? a]) async {
    final importing = a == null;
    Uint8List? bytes;
    if (importing) {
      final path = await pick('file');
      if (path == null) return;
      final file = File(path);
      if (await file.length() > 64 * 1024 * 1024)
        throw Problem('分享包不能超过 64 MB');
      bytes = await file.readAsBytes();
      if (!mounted) return;
    }
    final info =
        importing ? await store.inspect(bytes!) : await store.manifest(a);
    if (!mounted) return;
    final spec = info['spec'], docs = <String>{};
    bool image = false;
    final yes = await showDialog<bool>(
        context: context,
        builder: (c) => StatefulBuilder(
            builder: (c, update) => AlertDialog(
                    title: Text(importing ? ui('检查分享包') : ui('分享已发布版本')),
                    content: SizedBox(
                        width: 560,
                        child: SingleChildScrollView(
                            child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                              Text(
                                  '${spec["name"]} · v${info["source_version"]}',
                                  style: _heading),
                              gap,
                              Text(importing
                                  ? '此处只查看内容，不执行脚本。确认后加入你的助教库，使用你的模型和资料设置。'
                                  : '只导出发布配置及下方勾选的附件。请先核对源码和资料中是否包含私人内容。'),
                              _section('声明的能力'),
                              Text(info['permissions'].isEmpty
                                  ? ui('无平台操作')
                                  : info['permissions'].join('、')),
                              ExpansionTile(
                                  tilePadding: EdgeInsets.zero,
                                  title: Text(ui('查看配置与源码')),
                                  children: [_code(spec)]),
                              if (info['background_missing'] == true)
                                const Text('原背景图缺失，无法打包'),
                              if (info['background'] != null)
                                importing
                                    ? Text(
                                        '已附背景图 · ${info["background"]["size"]} 字节')
                                    : CheckboxListTile(
                                        title: Text(ui('包含背景图')),
                                        value: image,
                                        onChanged: (v) =>
                                            update(() => image = v!)),
                              _section('专属资料'),
                              if (info['documents'].isEmpty) Text(ui('无附件')),
                              for (final doc in info['documents'])
                                importing
                                    ? Text('${doc["name"]} · ${doc["size"]} 字节')
                                    : CheckboxListTile(
                                        title: Text(doc['name']),
                                        subtitle: Text(doc['error'] ??
                                            '${doc["size"]} 字节'),
                                        value: docs.contains(doc['name']),
                                        onChanged: doc['sha256'] == null
                                            ? null
                                            : (v) => update(() {
                                                  if (v!)
                                                    docs.add(doc['name']);
                                                  else
                                                    docs.remove(doc['name']);
                                                }))
                            ]))),
                    actions: [
                      TextButton(
                          onPressed: () => Navigator.pop(c),
                          child: Text(ui('取消'))),
                      FilledButton(
                          onPressed: () => Navigator.pop(c, true),
                          child: Text(importing ? ui('确认导入') : ui('导出 ZIP')))
                    ])));
    if (yes != true || !mounted) return;
    if (importing) {
      final result = await store.accept(bytes!, info);
      if (!mounted) return;
      search.clear();
      message = result['existing'] ? '已导入过该版本，保留已有修改。' : '已导入 ${spec["name"]}';
      await refresh();
    } else {
      final archive = await store.export(a, info, docs, image);
      if (!mounted) return;
      await save('${spec["name"]}-v${info["source_version"]}.zip', archive,
          () => mounted);
      message = '分享包已导出';
    }
  }

  Future<void> action(Json a, String name) async {
    switch (name) {
      case 'edit':
        await studio(agent: a);
      case 'publish':
        await checkPublication(await store.read(a));
        if (mounted &&
            await confirm(context, '发布已保存草稿？', '新会话将使用此草稿，旧会话保持原样。',
                yes: ui('发布'))) {
          await store.publish(a);
          await refresh();
          message = '已发布已保存的草稿';
        }
      case 'documents':
        await documents(a);
      case 'versions':
        await versions(a);
      case 'share':
        await package(a);
      case 'copy':
        final label =
            await edit(context, '复制助教（优先复制发布版及专属资料）', '${a["name"]} 副本');
        if (label == null) return;
        if (label.runes.length > 48) throw Problem('名称最多 48 字');
        await store.copy(a, label);
        message = '已创建副本';
        await refresh();
      case 'delete':
        if (widget.desk.chat?['agent_id'] == a['agent_id'])
          throw Problem('请先切换到其他对话，再删除当前助教。');
        if (!await confirm(context, '删除“${a["name"]}”？', '助教、版本及专属资料将被删除，无法撤销。',
            yes: ui('删除'))) return;
        await store.remove(a);
        message = '已删除助教';
        await refresh();
    }
  }

  Widget _progressList() => ExpansionTile(
          tilePadding: EdgeInsets.zero,
          title: Text('${ui('制作记录')} · ${progress.length}'),
          children: [
            for (final p in progress)
              ListTile(
                  title: Text(p['title']),
                  subtitle: Text(p['updated_at']),
                  onTap: busy ? null : () => run(() => studio(saved: p)),
                  trailing: icon(
                      Icons.delete_outline,
                      ui('删除制作记录'),
                      busy
                          ? null
                          : () => run(() async {
                                if (await confirm(
                                    context, '删除制作记录？', '不影响已保存的助教。')) {
                                  await api.call(
                                      'agents/teaching/progress/${p["id"]}?revision=${p["revision"]}',
                                      method: 'DELETE');
                                  await refresh();
                                }
                              })))
          ]);

  bool _stackToolbar(double width, double scale) => width < 224 + 320 * scale;

  Widget _toolbar() {
    final searchBox = TextField(
      controller: search,
      onChanged: (_) => setState(() {}),
      style: const TextStyle(fontSize: 14, color: ink),
      decoration: InputDecoration(
        hintText: ui('搜索助教'),
        hintStyle: const TextStyle(color: muted),
        isDense: true,
        filled: true,
        fillColor: const Color(0xfff5f7fa),
        contentPadding:
            const EdgeInsets.symmetric(horizontal: 12, vertical: 11),
        prefixIcon: const Icon(Icons.search_rounded, color: muted, size: 19),
        prefixIconConstraints:
            const BoxConstraints.tightFor(width: 40, height: 40),
        suffixIcon: search.text.isEmpty
            ? null
            : icon(Icons.close_rounded, ui('清空'), () => setState(search.clear)),
        border: OutlineInputBorder(
            borderRadius: BorderRadius.circular(10),
            borderSide: BorderSide.none),
        focusedBorder: OutlineInputBorder(
            borderRadius: BorderRadius.circular(10),
            borderSide: const BorderSide(color: Color(0xffbdcef9))),
      ),
    );
    final actions = Wrap(
        spacing: 6,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          TextButton.icon(
              style: TextButton.styleFrom(foregroundColor: ink),
              onPressed: busy ? null : () => run(() => package()),
              icon: const Icon(Icons.file_download_outlined, size: 18),
              label: Text(ui('导入分享包'))),
          TextButton.icon(
              onPressed: busy ? null : () => run(() => studio()),
              icon: const Icon(Icons.add_rounded, size: 20),
              label: Text(ui('制作助教'))),
        ]);
    return LayoutBuilder(builder: (context, bounds) {
      final scale = MediaQuery.textScalerOf(context).scale(14) / 14;
      if (_stackToolbar(bounds.maxWidth, scale)) {
        return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [searchBox, const SizedBox(height: 6), actions]);
      }
      return Row(children: [
        Expanded(child: searchBox),
        const SizedBox(width: 22),
        actions
      ]);
    });
  }

  Widget _tutor(Json a) {
    final published = a['published_version_id'] != null;
    final draft = a['current_draft_version_id'] != null;
    final english = widget.desk.interfaceEnglish;
    final files = a['file_count'] ?? 0;
    final detail = [
      if (published)
        '${english ? "Published" : "已发布"} v${a["published_version_number"]}',
      if (draft) ui('有草稿'),
      if (a['imported_version'] != null)
        '${english ? "Imported" : "外部导入"} v${a["imported_version"]}',
      english ? '$files ${files == 1 ? "document" : "documents"}' : '$files 份资料'
    ].join('  ·  ');
    final menu = PopupMenuButton<String>(
        tooltip: ui('管理助教'),
        icon: const Icon(Icons.more_horiz, size: 20, color: muted),
        enabled: !busy,
        onSelected: (v) => run(() => action(a, v)),
        itemBuilder: (_) => [
              for (final item in {
                'versions': '版本与差异',
                if (draft) 'publish': '发布已保存草稿',
                'documents': '专属资料',
                'copy': '复制助教',
                if (published) 'share': '分享发布版',
                'delete': '删除助教'
              }.entries)
                PopupMenuItem(value: item.key, child: Text(ui(item.value)))
            ]);
    Widget secondary(IconData glyph, String label, String command) =>
        TextButton.icon(
            style: TextButton.styleFrom(foregroundColor: muted),
            onPressed: busy ? null : () => run(() => action(a, command)),
            icon: Icon(glyph, size: 16),
            label: Text(ui(label)));
    final chat = TextButton.icon(
        onPressed: busy ? null : () => Navigator.pop(context, a['agent_id']),
        iconAlignment: IconAlignment.end,
        icon: const Icon(Icons.arrow_forward_rounded, size: 17),
        label: Text(ui('开始对话')));
    final manage = Wrap(spacing: 6, children: [
      secondary(Icons.edit_outlined, draft ? '继续编辑草稿' : '编辑', 'edit'),
      secondary(Icons.folder_outlined, '专属资料', 'documents')
    ]);
    return Padding(
        key: ValueKey(a['agent_id']),
        padding: const EdgeInsets.only(top: 14, bottom: 16),
        child:
            Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(children: [
            const Icon(Icons.school_outlined, color: brandBlue, size: 22),
            const SizedBox(width: 12),
            Expanded(
                child: Wrap(
                    spacing: 16,
                    runSpacing: 5,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                  Text(a['name'],
                      style: const TextStyle(
                          fontWeight: FontWeight.w600,
                          fontSize: 17,
                          color: ink)),
                  Text(detail,
                      style: const TextStyle(
                          color: muted, fontSize: 13, height: 1.5)),
                ])),
            menu
          ]),
          if (a['description']?.isNotEmpty == true)
            Padding(
                padding: const EdgeInsets.only(left: 34, top: 5, right: 12),
                child: Text(a['description'],
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                        color: Color(0xff455269), fontSize: 13, height: 1.55))),
          const SizedBox(height: 12),
          Padding(
              padding: const EdgeInsets.only(left: 22),
              child: Wrap(
                  alignment: WrapAlignment.spaceBetween,
                  spacing: 12,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [manage, if (published) chat]))
        ]));
  }

  @override
  Widget build(BuildContext context) {
    final query = search.text.trim().toLowerCase();
    final visible = rows
        .where((a) => '${a["name"]} ${a["description"] ?? ""}'
            .toLowerCase()
            .contains(query))
        .toList();
    final scale = MediaQuery.textScalerOf(context).scale(14) / 14;
    // Base the window size on the whole library so filtering leaves the search field in place.
    const width = 780.0;
    const inset = 16.0, padding = 26.0;
    final available = (MediaQuery.sizeOf(context).width - 2 * inset)
            .clamp(0.0, width)
            .toDouble() -
        2 * padding;
    final height = (174 +
            rows.length * 150 * scale +
            (_stackToolbar(available, scale) ? 48 : 0) +
            (progress.isEmpty ? 0 : 100))
        .clamp(330.0, 680.0)
        .toDouble();
    const divider = Divider(height: 1, thickness: 1, color: lineColor);
    return PopScope(
        canPop: !busy,
        child: _PanelDialog(
            insetPadding: const EdgeInsets.all(inset),
            child: Container(
                width: width,
                height: height,
                padding: const EdgeInsets.fromLTRB(padding, 20, padding, 12),
                child: Column(children: [
                  Row(children: [
                    Expanded(child: Text(ui('我的助教'), style: _heading)),
                    icon(Icons.refresh, ui('刷新'),
                        busy ? null : () => run(refresh)),
                    icon(Icons.close, ui('关闭助教库'),
                        busy ? null : () => Navigator.pop(context))
                  ]),
                  const SizedBox(height: 16),
                  _toolbar(),
                  const SizedBox(height: 20),
                  if (busy)
                    const LinearProgressIndicator(minHeight: 2)
                  else
                    divider,
                  Expanded(
                      child: ListView(padding: EdgeInsets.zero, children: [
                    if (message.isNotEmpty)
                      Padding(
                          padding: const EdgeInsets.only(top: 12),
                          child: Text(message,
                              style: TextStyle(
                                  color: failed ? Colors.red : brandBlue))),
                    if (progress.isNotEmpty) ...[
                      _progressList(),
                      divider,
                    ],
                    if (!busy && visible.isEmpty)
                      Padding(
                          padding: const EdgeInsets.symmetric(vertical: 20),
                          child: Column(children: [
                            Image.asset(mascotAsset, width: 90),
                            gap,
                            Text(query.isEmpty
                                ? ui('从一个学习目标开始制作，或导入已有助教。')
                                : ui('没有匹配的助教'))
                          ])),
                    for (final (index, a) in visible.indexed) ...[
                      if (index > 0) divider,
                      _tutor(a)
                    ]
                  ]))
                ]))));
  }
}
