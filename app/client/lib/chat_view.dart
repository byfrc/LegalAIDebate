part of 'desktop.dart';

const _navigationInk = Color(0xff4b4d52);
const _chatTextSize = 14.0;
const _navigationSurface = Color(0xfff7f7f8);
const _chatColumn = BoxConstraints(maxWidth: 832);
const _replyHeading =
    TextStyle(fontSize: 15, fontWeight: FontWeight.w600, color: ink);

// CommonMark treats punctuation touching a Han character as a word boundary
// in the opposite direction, e.g. 出于**“自我保护”**的本能. Let the existing
// delimiter stack pair these runs, retaining nested markup and source text.
class _ReplyEmphasis extends md.EmphasisSyntax {
  _ReplyEmphasis() : super.asterisk();
  static final _han = RegExp(r'\p{Script=Han}', unicode: true);

  @override
  bool onMatch(md.InlineParser parser, Match match) {
    final source = parser.source;
    if (match[0] == '**' && match.start > 0 && match.end < source.length) {
      final before = source[match.start - 1];
      final after = source[match.end];
      final punctuation = md.DelimiterRun.unicodePunctuationPattern;
      if ((_han.hasMatch(before) && punctuation.hasMatch(after)) ||
          (punctuation.hasMatch(before) && _han.hasMatch(after))) {
        final run = _HanStrongRun(this);
        parser.pushDelimiter(run);
        parser.addNode(run.node);
        return true;
      }
    }
    return super.onMatch(parser, match);
  }
}

class _HanStrongRun implements md.DelimiterRun {
  _HanStrongRun(this.syntax);
  @override
  final _ReplyEmphasis syntax;
  @override
  md.Text node = md.Text('**');
  @override
  int get char => 0x2a;
  @override
  int get length => node.text.length;
  @override
  bool isActive = true;
  @override
  bool get allowIntraWord => true;
  @override
  bool get canOpen => true;
  @override
  bool get canClose => true;
  @override
  List<md.DelimiterTag> get tags => syntax.tags!;
}

class _Formula extends md.InlineSyntax {
  _Formula()
      : super(
            r'\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]|\\\((.+?)\\\)|\$([^\n$]+?)\$');
  @override
  bool onMatch(md.InlineParser parser, Match match) {
    final raw = match.groups([1, 2, 3, 4]).nonNulls.first;
    parser.addNode(md.Element.text('math', raw));
    return true;
  }
}

class _Tex extends MarkdownElementBuilder {
  @override
  Widget? visitElementAfterWithContext(BuildContext context, md.Element element,
      TextStyle? preferredStyle, TextStyle? parentStyle) {
    return SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: Math.tex(element.textContent,
            onErrorFallback: (_) => Text(element.textContent)));
  }
}

Widget response(String content, {List rows = const []}) =>
    // One selection across paragraphs, lists and headings within this reply.
    _ReplySelection(
        child: MarkdownBody(
            data: content,
            selectable: false,
            inlineSyntaxes: [
              _ReplyEmphasis(),
              _Formula(),
              if (rows.isNotEmpty) _ReferenceSyntax(rows.length)
            ],
            builders: {
              'math': _Tex(),
              if (rows.isNotEmpty) 'reference': _ReferenceBuilder(rows)
            },
            imageBuilder: (uri, title, alt) => Text(alt ?? '图片链接'),
            styleSheet: MarkdownStyleSheet(
                p: const TextStyle(
                    fontSize: _chatTextSize, height: 1.7, color: ink),
                h1: _replyHeading.copyWith(fontSize: 19),
                h2: _replyHeading.copyWith(fontSize: 17),
                h3: _replyHeading.copyWith(fontSize: 16),
                h4: _replyHeading,
                h5: _replyHeading,
                h6: _replyHeading,
                tableHead:
                    const TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
                tableBody: const TextStyle(fontSize: 13),
                blockSpacing: 14)));

IconButton _chatIcon(IconData glyph, String label, VoidCallback? tap) =>
    IconButton(icon: Icon(glyph, size: 17), tooltip: label, onPressed: tap);

class WebSearchSwitch extends StatelessWidget {
  final bool enabled, available, english;
  final VoidCallback? onToggle;
  const WebSearchSwitch(
      {super.key,
      required this.enabled,
      required this.available,
      required this.onToggle,
      this.english = false});
  @override
  Widget build(BuildContext context) {
    final active = enabled && available;
    return Tooltip(
        message: !available
            ? (english
                ? 'Check retrieval and sharing settings'
                : '请检查知识库、证据数量、公共资料及个人 API 检索片段设置')
            : (english
                ? 'Send up to 240 characters of each question to Exa. Turn off for private questions.'
                : '自动将本轮问题的前 240 字以内发给 Exa 搜索。涉及隐私请先关闭。'),
        child: TextButton.icon(
          style: TextButton.styleFrom(
              foregroundColor: active ? brandBlue : muted,
              padding: const EdgeInsets.symmetric(horizontal: 6)),
          icon: Icon(active ? Icons.public : Icons.public_off, size: 15),
          onPressed: available ? onToggle : null,
          label: Text(english
              ? (active ? 'Web on' : 'Web off')
              : (active ? '联网搜索开' : '联网搜索关')),
        ));
  }
}

extension ChatView on _DeskState {
  String get workspaceSummary {
    final version = chat?['agent_config']?['version_number'] ?? '?';
    final count =
        (workspace?['capabilities'] ?? workspace?['actions'] ?? const [])
            .length;
    final missing = missingCapabilities(workspace);
    return [
      interfaceEnglish
          ? 'v$version · Published · $count actions'
          : 'v$version · 已发布 · 已接通 $count 项操作',
      if (missing.isNotEmpty)
        (interfaceEnglish ? 'Missing ' : '待接通 ') + missing.join('、')
    ].join(' · ');
  }

  Widget toolbar(bool wide, double width) {
    final title = chat?['agent_config']?['name'] ??
        (chat?['title'] == '新对话' ? ui('新对话') : chat?['title']) ??
        ui('法律学习');
    // WKWebView sits above Flutter overlays. Keep hints within the reserved bar.
    Widget hint(String label, Widget child) => !pageOnly
        ? child
        : MouseRegion(
            onEnter: (_) => barHint.value = label,
            onExit: (_) {
              if (barHint.value == label) barHint.value = null;
            },
            child: child);
    Widget action(IconData glyph, String label, VoidCallback? tap) =>
        hint(ui(label), _chatIcon(glyph, ui(label), tap));

    final heading = Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          Text(title,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(
                  fontSize: 14,
                  height: 1.25,
                  fontWeight: FontWeight.w500,
                  color: workspace == null ? muted : ink)),
          if (workspace != null)
            ValueListenableBuilder<String?>(
                valueListenable: barHint,
                builder: (_, label, __) => Text(
                    pageOnly && label != null
                        ? label
                        : pageOnly && status.isNotEmpty
                            ? status
                            : workspaceSummary,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                        color: pageOnly && label != null ? brandBlue : muted,
                        fontSize: 12,
                        height: 1.25)))
        ]);
    return TooltipVisibility(
        visible: !pageOnly,
        child: SizedBox(
            height: deskToolbarHeight,
            child: Padding(
                padding:
                    EdgeInsets.symmetric(horizontal: width >= 700 ? 18 : 10),
                child: Row(children: [
                  action(Icons.view_sidebar_outlined, '历史与导航', () {
                    if (wide) {
                      refresh(() => drawer = !drawer);
                      syncPane();
                    } else {
                      scaffold.currentState?.openDrawer();
                    }
                  }),
                  if (pageOnly)
                    TextButton.icon(
                        onPressed: () => layout(0),
                        icon: const Icon(Icons.arrow_back_rounded, size: 16),
                        label: Text(ui('返回对话'))),
                  if ((!wide || !drawer) && (workspace == null || width >= 450))
                    action(Icons.add_rounded, '新对话',
                        locked ? null : () => newChat()),
                  const SizedBox(width: 8),
                  Expanded(
                      child: workspace == null
                          ? heading
                          : InkWell(
                              borderRadius: BorderRadius.circular(8),
                              onTap: () => showDialog<void>(
                                  context: context,
                                  builder: (c) => AlertDialog(
                                          title: Text(title),
                                          content: SingleChildScrollView(
                                              child: SelectableText([
                                            workspaceSummary,
                                            if (status.isNotEmpty) status
                                          ].join('\n'))),
                                          actions: [
                                            TextButton(
                                                onPressed: () =>
                                                    Navigator.pop(c),
                                                child: Text(ui('关闭')))
                                          ])),
                              child: heading)),
                  if (workspace != null && !pageOnly)
                    if (width >= 540)
                      TextButton(
                          onPressed: () => layout(1), child: Text(ui('显示工作台')))
                    else
                      _chatIcon(Icons.fullscreen, ui('显示工作台'), () => layout(1)),
                  if (workspace != null)
                    hint(
                        ui('工作台分栏'),
                        PopupMenuButton<double>(
                            tooltip: ui('工作台分栏'),
                            icon: const Icon(Icons.vertical_split_outlined,
                                size: 17),
                            initialValue: showPanel ? split : 0,
                            onSelected: layout,
                            itemBuilder: (_) => [
                                  for (final n in [100, 0, 40, 50, 60])
                                    PopupMenuItem(
                                        value: n / 100,
                                        child: Text(n == 100
                                            ? ui('仅工作台')
                                            : n == 0
                                                ? ui('仅对话')
                                                : interfaceEnglish
                                                    ? 'Workspace $n%'
                                                    : '工作台 $n%'))
                                ])),
                  if (chat?['agent_id'] != null)
                    action(Icons.exit_to_app, '退出当前助教',
                        locked ? null : () => newChat()),
                  action(Icons.tune_rounded, '通用设置', () => settings(0)),
                  action(
                      Icons.library_books_outlined, '资料与法条', () => settings(3))
                ]))));
  }

  Widget desktopView() {
    final ctrl = !Platform.isMacOS;
    SingleActivator mod(LogicalKeyboardKey key) =>
        SingleActivator(key, control: ctrl, meta: !ctrl);
    final shortcuts = <ShortcutActivator, VoidCallback>{
      mod(LogicalKeyboardKey.keyK): () => newChat(),
      mod(LogicalKeyboardKey.equal): () => widget.zoom(.1),
      mod(LogicalKeyboardKey.minus): () => widget.zoom(-.1),
      mod(LogicalKeyboardKey.digit0): () => widget.zoom(0),
      const SingleActivator(LogicalKeyboardKey.escape): () {
        if (searchFocus.hasFocus)
          setSearchOpen(false);
        else if (scaffold.currentState?.isDrawerOpen == true)
          scaffold.currentState?.closeDrawer();
        else if (pageOnly)
          layout(0);
        else
          cancelTurn?.call();
      },
    };
    final pane = LayoutBuilder(builder: (c, b) {
      final wide = b.maxWidth >= wideThreshold;
      final showSidebar = wide && drawer;
      final available = b.maxWidth - (showSidebar ? deskSidebarWidth : 0);
      final gutter = available >= 700 ? 24.0 : 16.0;
      return Scaffold(
          key: scaffold,
          backgroundColor: _navigationSurface,
          onDrawerChanged: (open) {
            refresh(() => drawerOpen = open);
            syncPane();
          },
          drawer: wide ? null : Drawer(child: sidebar()),
          body: Row(children: [
            if (showSidebar)
              SizedBox(width: deskSidebarWidth, child: sidebar()),
            Expanded(
                child: Material(
                    color: Colors.white,
                    shape: showSidebar
                        ? const RoundedRectangleBorder(
                            side:
                                BorderSide(color: Color(0xffe4e4e6), width: .7),
                            borderRadius: BorderRadius.horizontal(
                                left: Radius.circular(14)))
                        : null,
                    clipBehavior: showSidebar ? Clip.antiAlias : Clip.none,
                    child: Column(children: [
                      toolbar(wide, available),
                      if (!pageOnly) ...[
                        if (loading || uploads > 0)
                          const LinearProgressIndicator(minHeight: 2),
                        if (status.isNotEmpty)
                          Text(status,
                              style:
                                  const TextStyle(color: muted, fontSize: 12)),
                        Expanded(
                            child: Center(
                                child: ConstrainedBox(
                                    constraints: _chatColumn,
                                    child: messages.isEmpty &&
                                            question.isEmpty &&
                                            failure.isEmpty
                                        ? welcome()
                                        : thread(gutter + 8)))),
                        Center(
                            child: ConstrainedBox(
                                constraints: _chatColumn,
                                child: LayoutBuilder(
                                    builder: (_, size) =>
                                        composer(size.maxWidth, gutter)))),
                        const SizedBox(height: 16)
                      ]
                    ])))
          ]));
    });
    return CallbackShortcuts(
        bindings: shortcuts,
        child: Focus(
            autofocus: true,
            child: !Platform.isWindows
                ? pane
                : LayoutBuilder(
                    builder: (c, b) => Stack(children: [
                          Positioned.fill(
                              right: showPanel && !pageOnly
                                  ? b.maxWidth * split
                                  : 0,
                              child: pane),
                          if (windows != null)
                            Positioned(
                                right: 0,
                                top: pageOnly ? deskToolbarHeight : 0,
                                bottom: 0,
                                width: pageOnly
                                    ? b.maxWidth -
                                        (b.maxWidth >= wideThreshold && drawer
                                            ? deskSidebarWidth
                                            : 0)
                                    : b.maxWidth * split,
                                child: Offstage(
                                    offstage: !showPanel || drawerOpen,
                                    child: Webview(windows!,
                                        permissionRequested: (_, __,
                                                ___) async =>
                                            WebviewPermissionDecision.deny)))
                        ]))));
  }

  Widget _sidebarHeader() {
    if (searchOpen) {
      return Center(
          child: TextField(
              controller: search,
              focusNode: searchFocus,
              onChanged: (_) => refresh(),
              style: const TextStyle(fontSize: 13.5, color: _navigationInk),
              decoration: InputDecoration(
                hintText: ui('搜索对话'),
                hintStyle: const TextStyle(color: muted),
                prefixIcon: const Icon(Icons.search_rounded,
                    size: 16, color: _navigationInk),
                prefixIconConstraints:
                    const BoxConstraints.tightFor(width: 36, height: 38),
                suffixIcon: IconButton(
                    tooltip: ui('关闭搜索'),
                    onPressed: () => setSearchOpen(false),
                    icon: const Icon(Icons.close_rounded,
                        size: 15, color: _navigationInk)),
                suffixIconConstraints:
                    const BoxConstraints.tightFor(width: 36, height: 36),
                filled: true,
                fillColor: const Color(0xffeef0f3),
                contentPadding: const EdgeInsets.symmetric(vertical: 9),
                border: OutlineInputBorder(
                    borderSide: BorderSide.none,
                    borderRadius: BorderRadius.circular(10)),
                isDense: true,
              )));
    }
    return Row(children: [
      const SizedBox(width: 10),
      const Icon(Icons.balance_rounded,
          color: brandBlue,
          size: 20,
          // Material Icons has a fixed weight. Thicken the mark within its existing slot.
          shadows: [
            Shadow(color: brandBlue, offset: Offset(.3, 0)),
            Shadow(color: brandBlue, offset: Offset(-.3, 0)),
            Shadow(color: brandBlue, offset: Offset(0, .3)),
            Shadow(color: brandBlue, offset: Offset(0, -.3)),
          ]),
      const SizedBox(width: 9),
      const Expanded(
          child: FittedBox(
              alignment: Alignment.centerLeft,
              fit: BoxFit.scaleDown,
              child: Text('LegalAIDebate',
                  style: TextStyle(
                      color: _navigationInk,
                      fontWeight: FontWeight.w800,
                      fontSize: 14)))),
      IconButton(
          tooltip: ui('搜索对话'),
          onPressed: () => setSearchOpen(true),
          style: IconButton.styleFrom(shape: const CircleBorder()),
          icon:
              const Icon(Icons.search_rounded, color: _navigationInk, size: 17))
    ]);
  }

  Widget sidebar() {
    sidebarScroll.reduceMotion = MediaQuery.disableAnimationsOf(context);
    final query = search.text.trim().toLowerCase();
    final now = DateTime.now();
    final yesterday = DateTime(now.year, now.month, now.day - 1);
    final groups = [<Json>[], <Json>[], <Json>[]];
    String historyTitle(Json row) => row['title'] == '新对话'
        ? (row['agent_config']?['name'] ?? ui('新对话'))
        : row['title'];
    for (final h in history) {
      final title = historyTitle(h);
      if (!'$title ${h['agent_config']?['name'] ?? ''}'
          .toLowerCase()
          .contains(query)) continue;
      final day = DateTime.tryParse(h['updated_at'] ?? h['created_at'] ?? '')
          ?.toLocal();
      groups[DateUtils.isSameDay(day, now)
              ? 0
              : DateUtils.isSameDay(day, yesterday)
                  ? 1
                  : 2]
          .add(h);
    }
    final labels = interfaceEnglish
        ? ['Today', 'Yesterday', 'Earlier']
        : ['今天', '昨天', '更早'];
    final rows = <Json>[
      for (var i = 0; i < groups.length; i++)
        if (groups[i].isNotEmpty) ...[
          {'heading': labels[i]},
          ...groups[i]
        ],
      if (groups.every((g) => g.isEmpty))
        {'heading': interfaceEnglish ? 'No matching chats' : '没有匹配的对话'}
    ];
    void menuVisibility(bool open) {
      sidebarMenuOpen = open;
      if (showPanel && pageOnly) syncPane();
    }

    void close() {
      scaffold.currentState?.closeDrawer();
    }

    Widget item(IconData glyph, String label, VoidCallback? tap) => TextButton(
        key: ValueKey(label),
        style: TextButton.styleFrom(
            alignment: Alignment.centerLeft,
            minimumSize: const Size(0, 38),
            padding: const EdgeInsets.symmetric(horizontal: 10),
            visualDensity: VisualDensity.standard,
            tapTargetSize: MaterialTapTargetSize.shrinkWrap,
            foregroundColor: _navigationInk,
            textStyle:
                const TextStyle(fontSize: 14, fontWeight: FontWeight.w400)),
        onPressed: tap == null
            ? null
            : () {
                close();
                tap();
              },
        child: Row(children: [
          SizedBox(width: 19, child: Center(child: Icon(glyph, size: 17))),
          const SizedBox(width: 10),
          Flexible(child: Text(ui(label), overflow: TextOverflow.ellipsis))
        ]));

    return ColoredBox(
        color: _navigationSurface,
        child: Padding(
            padding: const EdgeInsets.fromLTRB(14, 0, 14, 10),
            child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  SizedBox(height: deskToolbarHeight, child: _sidebarHeader()),
                  item(Icons.add_rounded, '新对话',
                      locked ? null : () => newChat()),
                  item(Icons.school_outlined, '我的助教',
                      locked ? null : chooseAgent),
                  item(Icons.library_books_outlined, '知识库', () => settings(3)),
                  const SizedBox(height: 20),
                  Expanded(
                      child: ListView.builder(
                          controller: sidebarScroll,
                          itemCount: rows.length,
                          itemBuilder: (c, i) {
                            final row = rows[i], key = row['conversation_id'];
                            if (row.containsKey('heading'))
                              return Padding(
                                  padding:
                                      const EdgeInsets.fromLTRB(10, 12, 0, 6),
                                  child: Text(row['heading'],
                                      style: const TextStyle(
                                          fontWeight: FontWeight.w600,
                                          fontSize: 12,
                                          color: muted)));
                            return Material(
                                color:
                                    key == id ? blueTint : Colors.transparent,
                                borderRadius: BorderRadius.circular(9),
                                child: ListTile(
                                    dense: true,
                                    shape: RoundedRectangleBorder(
                                        borderRadius: BorderRadius.circular(8)),
                                    minTileHeight: 36,
                                    titleTextStyle: const TextStyle(
                                        fontSize: 13.5, color: _navigationInk),
                                    contentPadding:
                                        const EdgeInsets.only(left: 10),
                                    title: Text(historyTitle(row),
                                        maxLines: 1,
                                        overflow: TextOverflow.ellipsis),
                                    onTap: () {
                                      close();
                                      navigate(key);
                                    },
                                    trailing: SidebarMenu(
                                        account: false,
                                        english: interfaceEnglish,
                                        enabled: !locked,
                                        onVisibility: menuVisibility,
                                        onSelected: (action) => guard(() =>
                                            historyAction(row, action)))));
                          })),
                  const Divider(),
                  ListTile(
                      contentPadding: const EdgeInsets.only(left: 8),
                      dense: true,
                      leading: CircleAvatar(
                          radius: 15,
                          backgroundColor: blueTint,
                          foregroundColor: brandBlue,
                          child: Text(widget.user['username']
                              .toString()
                              .characters
                              .first
                              .toUpperCase())),
                      title: Text(widget.user['username'],
                          style: const TextStyle(color: _navigationInk),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis),
                      subtitle: Text(widget.user['role'] == 'admin'
                          ? ui('管理员')
                          : ui('学员')),
                      trailing: SidebarMenu(
                          account: true,
                          english: interfaceEnglish,
                          zoom: widget.zoom,
                          onVisibility: menuVisibility,
                          onSelected: (action) async {
                            close();
                            switch (action) {
                              case 'en':
                              case 'zh':
                                setLanguage(action == 'en');
                              case 'logout':
                                if (await confirm(context, ui('退出登录？'),
                                    ui('未发送的草稿和工作台临时输入将清空。'))) widget.logout();
                              case 'restart':
                                widget.restart();
                              case 'data':
                                widget.openData();
                              case 'model':
                                settings(2);
                            }
                          }))
                ])));
  }

  Future<void> historyAction(Json row, String action) async {
    final key = row['conversation_id'];
    final path = 'conversations/$key';
    if (action == 'rename') {
      final title = await edit(context, ui('重命名'), row['title']);
      if (title == null) return;
      await api.call(path, method: 'PATCH', body: {'title': title});
      refresh(() {
        row['title'] = title;
        if (id == key) chat!['title'] = title;
      });
    } else if (action == 'delete') {
      if (!await confirm(context, ui('删除此对话？'), ui('将删除这段历史和关联的工作台记录，无法撤销。'),
          yes: ui('删除'))) return;
      await api.call(path, method: 'DELETE');
      history.remove(row);
      files.remove(key);
      drafts.remove(key);
      if (key == id) {
        host.revoke();
        chat = null;
        input.clear();
        showPanel = false;
        await panel();
        await clearView();
        await load(history.firstOrNull?['conversation_id']);
      }
      refresh();
    } else {
      await save('${row["title"]}.${action == "json" ? "json" : "md"}',
          await api.bytes('$path/export?format=$action'));
    }
  }

  Future<void> chooseAgent() async {
    if (locked) return;
    final key = await showDialog<String>(
        context: context,
        barrierDismissible: false,
        builder: (_) => AgentLibrary(this));
    if (mounted && key != null) newChat(key);
  }

  Future<void> moreTasks() async {
    final index = await showDialog<int>(
        context: context,
        builder: (c) => AlertDialog(
              title: Text(english ? 'More tasks' : '更多任务'),
              content: SizedBox(
                  width: 558,
                  child: SingleChildScrollView(
                      child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                        Text(
                            english
                                ? 'Choose a prompt to add to your draft.'
                                : '选择任务后，示例会添加到输入框。编辑后再发送。',
                            style: const TextStyle(color: muted)),
                        gap,
                        StudyShortcuts(
                            english: english,
                            all: true,
                            onSelect: (i) => Navigator.pop(c, i))
                      ]))),
              actions: [
                TextButton(
                    onPressed: () => Navigator.pop(c),
                    child: Text(english ? 'Close' : ui('关闭')))
              ],
            ));
    if (index != null && mounted) insertTask(index);
  }

  void insertTask(int index) {
    if (loading || sending) return;
    final prompt = studyTasks[index][english ? 1 : 0][2];
    input.text =
        [input.text, prompt].where((s) => s.isNotEmpty).join('\n\n') + '\n';
    input.selection = TextSelection.collapsed(offset: input.text.length);
    focus.requestFocus();
  }

  Widget welcome() => EmptyChat(
        english: english,
        study: chat?['agent_id'] == null,
        onSelect: insertTask,
      );

  Widget thread(double inset) {
    final history = messages;
    final count = history.length;
    final tail = <Widget>[
      if (question.isNotEmpty)
        message({
          'role': 'user',
          'content': question,
          'documents': documents.toList()
        }),
      if (sending && question.isNotEmpty || partial.isNotEmpty)
        ValueListenableBuilder<int>(
            valueListenable: liveRevision,
            builder: (_, revision, child) => Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      if (partial.isNotEmpty) response(partial),
                      if (sending && question.isNotEmpty)
                        SearchProgress(
                            key: const ValueKey('liveProgress'),
                            flowing: flowing,
                            steps: progress.values.toList(),
                            seconds: seconds),
                    ])),
      if (failure.isNotEmpty)
        Wrap(crossAxisAlignment: WrapCrossAlignment.center, children: [
          Text(failure),
          TextButton(
              onPressed: () {
                input.text = attempt;
                send();
              },
              child: Text(ui('重试')))
        ])
    ];
    scroll.reduceMotion = MediaQuery.disableAnimationsOf(context);
    return ListView.builder(
      controller: scroll,
      padding: EdgeInsets.symmetric(horizontal: inset, vertical: 14),
      itemCount: count + tail.length,
      itemBuilder: (_, index) =>
          index < count ? message(history[index]) : tail[index - count],
    );
  }

  Widget message(Json m) {
    final mine = m['role'] == 'user', text = m['content'] as String;
    return Padding(
        padding: const EdgeInsets.only(bottom: 22),
        child: mine
            ? Align(
                alignment: Alignment.centerRight,
                child: Container(
                    padding: const EdgeInsets.symmetric(
                        vertical: 13, horizontal: 18),
                    decoration: BoxDecoration(
                        color: const Color(0xffedf2fe),
                        borderRadius: const BorderRadius.only(
                            topLeft: Radius.circular(15),
                            topRight: Radius.circular(15),
                            bottomLeft: Radius.circular(15),
                            bottomRight: Radius.circular(4))),
                    child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          for (final doc in m['documents'] ?? [])
                            Padding(
                                padding: const EdgeInsets.only(bottom: 7),
                                child: Row(
                                    mainAxisSize: MainAxisSize.min,
                                    children: [
                                      const Icon(Icons.description_outlined,
                                          size: 15, color: brandBlue),
                                      const SizedBox(width: 6),
                                      Flexible(
                                          child: Text(doc['name'],
                                              maxLines: 2,
                                              overflow: TextOverflow.ellipsis,
                                              style: const TextStyle(
                                                  fontWeight:
                                                      FontWeight.w600))),
                                      Text(" · ${doc['characters']} 字",
                                          style: const TextStyle(
                                              fontSize: 12, color: muted)),
                                    ])),
                          for (final img in m['images'] ?? [])
                            FutureBuilder<Uint8List>(
                                future: thumbnails.putIfAbsent(
                                    img['image_id'],
                                    () => api.bytes(
                                        'conversations/$id/images/${img["image_id"]}')),
                                builder: (c, s) => s.hasData
                                    ? Image.memory(s.data!, height: 116)
                                    : const Icon(Icons.image_outlined,
                                        size: 20)),
                          SelectableText(text,
                              style: const TextStyle(
                                  fontSize: _chatTextSize,
                                  height: 1.55,
                                  color: ink))
                        ])))
            : Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(m['model_used'] ?? ui('助教'),
                    style: const TextStyle(
                        color: brandBlue, fontWeight: FontWeight.w600)),
                gap,
                if ((m['steps'] as List?)?.isNotEmpty == true)
                  SearchProgress(
                      steps: m['steps'],
                      seconds: m['elapsed'] ?? 0,
                      pending: false),
                response(text, rows: m['evidence'] ?? []),
                if (m['truncated'] == true) Text(ui('已达到长度限制，可发送“继续”。')),
                if (m['library_notice']?.isNotEmpty == true)
                  Text(m['library_notice']),
                if ((m['evidence'] as List?)?.isNotEmpty == true)
                  ExpansionTile(
                      tilePadding: EdgeInsets.zero,
                      leading:
                          const Icon(Icons.library_books_outlined, size: 15),
                      title: Text('查看资料来源（${m["evidence"].length} 条）',
                          style:
                              const TextStyle(fontSize: 13, color: brandBlue)),
                      children: [evidence(m['evidence'])]),
                Wrap(crossAxisAlignment: WrapCrossAlignment.center, children: [
                  Text(
                      interfaceEnglish
                          ? '${text.runes.length} characters${m['elapsed'] == null ? '' : ' · ${m["elapsed"]} s'}'
                          : '${text.runes.length} 字${m['elapsed'] == null ? '' : ' · ${m["elapsed"]} 秒'}',
                      style: const TextStyle(color: muted, fontSize: 12)),
                  _chatIcon(Icons.copy_outlined, ui('复制正文'),
                      () => Clipboard.setData(ClipboardData(text: text))),
                  if (m['message_id'] != null)
                    _chatIcon(
                        m['quality_feedback'] == null
                            ? Icons.rate_review_outlined
                            : Icons.check_circle_outline,
                        ui('评价回答'),
                        () => feedback(m))
                ])
              ]));
  }

  Widget composer(double width, double gutter) {
    final ctrl = !Platform.isMacOS;
    return DropTarget(
        onDragDone: (d) => guard(() async {
              if (ModalRoute.of(context)?.isCurrent != true) return;
              await attachPaths(d.files.map((file) => file.path));
            }),
        child: Padding(
            padding: EdgeInsets.symmetric(horizontal: gutter),
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              Container(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 5, vertical: 4),
                  decoration: BoxDecoration(
                      color: Colors.white,
                      borderRadius: BorderRadius.circular(16),
                      border: Border.all(color: const Color(0xffdce0e6)),
                      boxShadow: const [
                        BoxShadow(
                            blurRadius: 13,
                            color: Color(0x0824477d),
                            offset: Offset(0, 2))
                      ]),
                  child: Column(mainAxisSize: MainAxisSize.min, children: [
                    if (attachments.isNotEmpty && !sending)
                      SingleChildScrollView(
                          scrollDirection: Axis.horizontal,
                          child: Row(children: [
                            for (final item in attachments)
                              InputChip(
                                  tooltip: item['name'],
                                  avatar: item['document_id'] != null
                                      ? const Icon(Icons.description_outlined,
                                          size: 16, color: brandBlue)
                                      : Image.memory(item['bytes'],
                                          cacheWidth: 70),
                                  label: Text(item['name']
                                      .toString()
                                      .characters
                                      .take(12)
                                      .toString()),
                                  onDeleted: locked
                                      ? null
                                      : () =>
                                          guard(() => removeAttachment(item)))
                          ])),
                    Row(children: [
                      _chatIcon(
                          Icons.add_rounded,
                          ui('添加图片或文件'),
                          locked
                              ? null
                              : () => guard(() async {
                                    final target = id;
                                    final paths = await pickImages(
                                        includeDocuments: true);
                                    if (!mounted || target != id || locked)
                                      return;
                                    await attachPaths(paths);
                                  })),
                      Expanded(
                          child: CallbackShortcuts(
                              bindings: {
                            SingleActivator(LogicalKeyboardKey.keyV,
                                meta: !ctrl, control: ctrl): () => guard(paste)
                          },
                              child: Focus(
                                  onKeyEvent: (node, event) {
                                    if (event.logicalKey ==
                                            LogicalKeyboardKey.enter &&
                                        !HardwareKeyboard
                                            .instance.isShiftPressed &&
                                        !input.value.composing.isValid) {
                                      if (event is KeyDownEvent) send();
                                      return KeyEventResult.handled;
                                    }
                                    return KeyEventResult.ignored;
                                  },
                                  child: TextField(
                                      controller: input,
                                      focusNode: focus,
                                      style: const TextStyle(
                                          fontSize: _chatTextSize),
                                      readOnly: sending || loading,
                                      minLines: 1,
                                      maxLines: 5,
                                      decoration: InputDecoration(
                                          hintText: english
                                              ? 'Ask a question…'
                                              : '输入问题，Shift + Enter 换行',
                                          border: InputBorder.none,
                                          contentPadding:
                                              const EdgeInsets.symmetric(
                                                  vertical: 9, horizontal: 4),
                                          isDense: true))))),
                      IconButton(
                          style:
                              IconButton.styleFrom(foregroundColor: brandBlue),
                          tooltip: sending ? ui('停止') : ui('发送'),
                          onPressed: sending
                              ? cancelTurn
                              : locked
                                  ? null
                                  : send,
                          icon: Icon(
                              sending
                                  ? Icons.stop_rounded
                                  : Icons.arrow_upward_rounded,
                              size: 20))
                    ])
                  ])),
              const SizedBox(height: 4),
              Row(children: [
                if (width > 640)
                  TextButton.icon(
                      style: TextButton.styleFrom(foregroundColor: muted),
                      onPressed: moreTasks,
                      icon: const Icon(Icons.grid_view_rounded, size: 15),
                      label: Text(english ? 'More tasks' : '更多任务'))
                else
                  _chatIcon(Icons.grid_view_rounded,
                      english ? 'More tasks' : '更多任务', moreTasks),
                WebSearchSwitch(
                    enabled: webSearch,
                    available: canSearchWeb,
                    english: interfaceEnglish,
                    onToggle: locked
                        ? null
                        : () => refresh(() => webSearch = !webSearch)),
                if (width > 430)
                  Expanded(
                      child: Align(
                          alignment: Alignment.centerLeft,
                          child: TextButton.icon(
                              style:
                                  TextButton.styleFrom(foregroundColor: muted),
                              onPressed: () => settings(cloud == null ? 1 : 2),
                              icon: Icon(
                                  cloud == null
                                      ? Icons.computer
                                      : Icons.cloud_outlined,
                                  size: 15),
                              label: Text(model,
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis))))
                else
                  _chatIcon(
                      cloud == null ? Icons.computer : Icons.cloud_outlined,
                      interfaceEnglish
                          ? 'Models & keys · $model'
                          : '模型与密钥 · $model',
                      () => settings(2)),
                const SizedBox(width: 6),
                IconButton(
                    tooltip: ui('参考资料'),
                    style: IconButton.styleFrom(
                        foregroundColor: rag ? brandBlue : muted),
                    icon: Icon(
                        rag
                            ? Icons.bookmark_added_outlined
                            : Icons.bookmark_border,
                        size: 17),
                    onPressed: () => refresh(() => rag = !rag)),
              ])
            ])));
  }
}

class EmptyChat extends StatelessWidget {
  final bool english, study;
  final ValueChanged<int> onSelect;
  const EmptyChat(
      {super.key,
      required this.english,
      required this.study,
      required this.onSelect});
  @override
  Widget build(BuildContext context) {
    final size = MediaQuery.sizeOf(context);
    final compact = size.height <= 580 || size.width <= 590;
    return Center(
        child: SingleChildScrollView(
            padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 12),
            child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 558),
                child: Column(mainAxisSize: MainAxisSize.min, children: [
                  Opacity(
                      opacity: .82,
                      child: Image.asset(mascotAsset,
                          width: (size.height * .16).clamp(104.0, 148.0),
                          fit: BoxFit.contain,
                          semanticLabel: english
                              ? 'Ji Xiaobai waving hello'
                              : '计小白挥手说 Hi')),
                  if (study) ...[
                    SizedBox(height: compact ? 8 : 14),
                    Text(
                        english
                            ? 'What would you like to explore?'
                            : '今天想研究什么法律问题？',
                        textAlign: TextAlign.center,
                        style: TextStyle(
                            fontSize: (size.width * .019).clamp(19.0, 24.0),
                            fontWeight: FontWeight.w600,
                            letterSpacing: .45,
                            color: const Color(0xff233453))),
                    SizedBox(height: compact ? 16 : 26),
                    StudyShortcuts(english: english, onSelect: onSelect)
                  ]
                ]))));
  }
}

class StudyShortcuts extends StatelessWidget {
  final bool english, all;
  final ValueChanged<int> onSelect;
  const StudyShortcuts(
      {super.key,
      required this.english,
      required this.onSelect,
      this.all = false});

  @override
  Widget build(BuildContext context) {
    const icons = [
      Icons.menu_book_outlined,
      Icons.manage_search,
      Icons.fact_check_outlined,
      Icons.edit_note,
      Icons.balance,
      Icons.article_outlined,
      Icons.travel_explore,
      Icons.folder_copy_outlined
    ];
    return LayoutBuilder(builder: (context, b) {
      final scale = MediaQuery.textScalerOf(context).scale(14) / 14;
      final narrow =
          b.maxWidth < 510 || MediaQuery.sizeOf(context).height <= 580;
      final compact = narrow && !all;
      final single =
          (all && narrow) || b.maxWidth / scale < (english ? 390 : 315);
      final spacing = compact ? 8.0 : 12.0;
      return Wrap(
          spacing: spacing,
          runSpacing: spacing,
          children: List.generate(all ? studyTasks.length : 4, (i) {
            final copy = studyTasks[i][english ? 1 : 0];
            return SizedBox(
                width: single ? b.maxWidth : (b.maxWidth - spacing) / 2,
                child: Material(
                    color: Colors.white,
                    borderRadius: BorderRadius.circular(10),
                    clipBehavior: Clip.antiAlias,
                    child: InkWell(
                        onTap: () => onSelect(i),
                        hoverColor: const Color(0xfff2f5fa),
                        child: Padding(
                            padding: EdgeInsets.symmetric(
                                horizontal: compact ? 8 : 16,
                                vertical: compact ? 9 : 10),
                            child: Row(
                                mainAxisAlignment: compact
                                    ? MainAxisAlignment.center
                                    : MainAxisAlignment.start,
                                children: [
                                  Icon(icons[i],
                                      size: compact ? 15 : 17,
                                      color: brandBlue),
                                  SizedBox(width: compact ? 6 : 13),
                                  Flexible(
                                      child: Column(
                                          crossAxisAlignment:
                                              CrossAxisAlignment.start,
                                          children: [
                                        Text(copy[0],
                                            style: TextStyle(
                                                color: ink,
                                                fontWeight: FontWeight.w500,
                                                fontSize: compact ? 13 : 14)),
                                        if (!compact) ...[
                                          const SizedBox(height: 3),
                                          Text(copy[1],
                                              style: const TextStyle(
                                                  color: muted, fontSize: 12))
                                        ]
                                      ]))
                                ])))));
          }));
    });
  }
}
