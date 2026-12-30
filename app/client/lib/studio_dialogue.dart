part of 'desktop.dart';

const _ideas = {
  "案例题批改": "帮我做个案例题批改助教",
  "民法案例分析": "帮我学会分析民法案例，先让我找争点，区分已知事实和推断，再提醒我还需要哪些材料。",
  "多轮辩论": "制作辩论对练工作台，左右输入双方辩词，中央设置辩题和轮数，二辩三辩可多轮输入，最后逐轮反馈。",
  "观点对照": "制作双栏观点对照工作台，比较双方的主张、依据、论证漏洞和可追问的问题。",
  "反方质询教练": "制作一个民法反方质询教练，每轮只提出一个关键问题，等待我回答后指出论证漏洞，再给出追问，语言严谨克制。",
  "辩题资料研究员": "制作一个法学辩论资料研究员，先询问辩题和法域，再梳理双方争议与论证链，区分事实和观点，不编造法条与案例，参考平台公共知识库。",
  "模拟辩论裁判": "制作一个模拟辩论裁判，先询问辩题和比赛规则，等双方完成发言后，从论证、证据、回应和表达四方面给出点评和改进建议。",
  "可保存的备赛工作台":
      "制作一个法学辩论备赛工作台：填写辩题和立场，调用模型生成立论稿，保存和查看草稿，检索专属资料，并将成稿导出为 Markdown。页面按钮使用已声明的受控操作；缺少的能力要列出来。"
};

String expandStudioChoice(String original, List choices) {
  if (choices.isEmpty) return original;
  final parts = original
      .trim()
      .replaceFirst(RegExp(r'^(?:选择|选)'), '')
      .replaceFirst(RegExp(r'[。！!]$'), '')
      .split(RegExp(r'[、,，和及]+'));
  final selected = <String>{};
  for (final part in parts) {
    final match = RegExp(r'^第?([一二三四1-4])(?:个|项|种)?$').firstMatch(part.trim());
    if (match == null) return original;
    final key = match[1]!;
    final index = (int.tryParse(key) ?? '一二三四'.indexOf(key) + 1) - 1;
    if (index >= choices.length) return original;
    selected.add(choices[index]);
  }
  return selected.join('，');
}

// Only match a single-round, two-sided verdict. Extra design constraints,
// different layouts and multi-round workflows belong to the general builder.
bool isDebateVerdict(String request) {
  final text = request.replaceAll(RegExp(r'\s+'), '');
  if (RegExp(
          r'多轮|[二三四五六七八九十2-9]轮|轮数|二辩|三辩|倒计时|计时|打分|评分|分数|满分|上传|配色|颜色|背景|图表|动画|自定义|只修改|保留|不要|不需要|无需|仅对话|纯对话|禁止|去掉|删除|关闭|右.{0,5}正方|左.{0,5}反方|顶部|上方|英文|评委团|多人|联网|按钮|新增|加上')
      .hasMatch(text)) return false;
  return text.length <= 140 &&
      RegExp(r'辩论|辩题|辩[词辞]').hasMatch(text) &&
      RegExp(r'正方.*反方|正反方|双方辩[词辞]').hasMatch(text) &&
      RegExp(r'哪[一方边].{0,10}(更好|更强|更有说服力|获胜)|胜负|胜方|谁赢|谁.{0,5}更好|判定.{0,6}获胜|裁判.{0,20}(比较|评判|对比)')
          .hasMatch(text) &&
      RegExp(r'裁判|法官|评委|评判|判决|判定|评审|理由|原因').hasMatch(text);
}

extension StudioDialogue on _StudioState {
  void chooseReply(String reply, {bool example = false}) {
    if (busy) return;
    final pending = prompt.text.trim().isNotEmpty;
    prompt.text = (!example && pending) ? '${prompt.text}，$reply' : reply;
    prompt.selection = TextSelection.collapsed(offset: prompt.text.length);
    recovery = null;
    promptFocus.requestFocus();
    if (!example && !pending) run(() => createTurn());
  }

  Future<Json> bundled(String name) async {
    final file =
        File('${widget.desk.widget.root}/app/frontend/examples/$name.json');
    final data = jsonDecode(await file.readAsString()) as Json;
    data['schema_version'] = 3;
    checkOpen();
    return data;
  }

  Future<void> examplePage({bool judge = false, String? requestText}) async {
    if (this.protected.isNotEmpty) throw Problem('请先解除文件保护。');
    if (requestText == null &&
        (hasConfig ||
            planPending ||
            prompt.text.isNotEmpty ||
            images.isNotEmpty) &&
        !await allow('载入示例？', '将替换当前编辑内容，请先保存需要的修改。')) return;
    final sample = await bundled(judge ? 'debate-judge' : 'debate-compare');
    await api.call('agents/teaching/check', body: {'spec': sample});
    final issue = await probe(sample['workspace']);
    if (issue.isNotEmpty) throw Problem(issue['message'] ?? '示例预览失败');
    if (hasConfig) record('载入示例前');
    plan = null;
    explicitCustom = false;
    accept({
      'spec': sample,
      'summary': judge ? '已生成辩论赛裁判。发布后，输入辩题和双方辩词即可评判。' : '已载入双栏对比示例。'
    }, requestText ?? sample['name']);
    tab = 5;
    say(message);
  }

  Future<bool> canUseJudge(String text) async {
    if (!isDebateVerdict(text) ||
        agent != null ||
        images.isNotEmpty ||
        planPending ||
        this.protected.isNotEmpty ||
        explicitCustom ||
        scope != 'auto') return false;
    if (!hasConfig) return !dirty && !hasPage && timeline.cursor < 0;
    // Never replace an edited, saved or imported workspace automatically.
    return widget.progress == null &&
        plan == null &&
        _equalJson(spec, await bundled('debate-compare'));
  }

  // Build a separate candidate. Never discard in-flight edits, or send
  // existing source files to a model when the user asks to start over.
  Future<void> rebuildPreview() async {
    if (this.protected.isNotEmpty) throw Problem('重新设计前请先解除文件保护。');
    final text = prompt.text.trim();
    if (text.isEmpty && images.isEmpty) throw Problem('请描述完整需求。');
    if (text.runes.length > 4000) throw Problem('每次最多 4000 字，请精简后再试。');
    if (!await allow('按需求重新生成？', '只用输入框中的要求和参考图重新设计。你可以先预览，再决定采用哪些修改。')) return;
    final previousRecovery = recovery;
    final previousPlan = plan;
    try {
      final result = await request('plan', {
        'prompt': text,
        'guided': true,
        'direct': true,
        'turns': 0,
        'previous': null
      });
      final Json proposal = result['plan'];
      final body = <String, dynamic>{'plan': proposal, 'prompt': text};
      final Json candidate;
      plan = proposal;
      try {
        candidate = proposal['mode'] == 'chat'
            ? await request('base', body, model: false)
            : await generate('page', body, model: proposal['mode'] == 'custom');
      } finally {
        plan = previousPlan;
      }
      checkOpen();
      await reviewChanges(spec, candidate, replacementPlan: proposal);
      tab = 5;
    } finally {
      if (identical(plan, previousPlan)) recovery = previousRecovery;
    }
  }

  Future<void> switchMode(String mode) async {
    if (this.protected.isNotEmpty) throw Problem('请先解除文件保护。');
    if (prompt.text.trim().isNotEmpty) throw Problem('请先处理输入框中的要求，或清空后再切换。');
    if (!await allow(mode == 'chat' ? '改为纯对话？' : '改用本地双栏页？',
        '保留当前教学方案，重新组装内容。自定义页面和特殊交互会被替换，不请求模型。')) return;
    if (hasConfig) record('切换前的配置');
    plan!['mode'] = mode;
    explicitCustom = false;
    planPending = true;
    recovery = null;
    await buildPlan(confirmed: true);
    say(message);
    tab = 5;
  }

  Future<void> createTurn({bool direct = false}) async {
    if (guidance != null) {
      prompt.text = expandStudioChoice(prompt.text, guidance!['choices'] ?? []);
    }
    final text = prompt.text.trim();
    final skip =
        RegExp(r'^(?:你看着设计|你决定|直接生成|先做出来看看|跳过|都行)[。！!]*$').hasMatch(text);
    if (text.isEmpty &&
        images.isEmpty &&
        (!direct || (!planPending && !hasConfig)))
      throw Problem('请先描述需求或添加参考图。');
    final sent = text.isEmpty ? (images.isEmpty ? '直接生成' : '使用参考图') : text;
    final useJudge = await canUseJudge(text);
    if (editingPage &&
        hasPage &&
        !direct &&
        RegExp(r'^(?:请|帮我|请帮我|为我|请为我)?(?:重新)?(?:制作|创建|做|生成)一[个套款]')
            .hasMatch(text) &&
        !useJudge) {
      await rebuildPreview();
      return;
    }
    final start = dialogue.length;
    say(sent, user: true);
    try {
      if (useJudge) {
        await examplePage(judge: true, requestText: text);
        return;
      }
      if (hasConfig && !planPending && !direct) {
        await patch();
      } else {
        if (skip && planPending && plan != null) prompt.clear();
        if (prompt.text.trim().isNotEmpty ||
            (images.isNotEmpty && newReferences)) {
          await design(direct: direct || skip);
          say(message);
          final ask = guidance?['ask'] == true ||
              (plan?['limitations'] ?? []).isNotEmpty ||
              requirements.any((item) => item['origin'] == 'unsupported');
          if (prompt.text.trim().isNotEmpty || (!direct && !skip && ask)) {
            for (final note in plan?['limitations'] ?? []) {
              say(note.toString());
            }
            for (final item
                in requirements.where((r) => r['origin'] == 'unsupported')) {
              say('尚未支持 · ${item['request']}');
            }
            return;
          }
        }
        if (plan == null) {
          tab = 0;
          throw Problem('请新建方案，或直接描述希望实现的功能。');
        }
        await buildPlan();
      }
      tab = 5;
      say(message);
    } catch (e) {
      // Unsent text is still in the composer. Display a single error
      // with details on demand and avoid duplicating it in the thread.
      if (prompt.text.trim() == text && dialogue.length == start + 1)
        dialogue.removeLast();
      rethrow;
    }
  }

  bool get editingPage => hasConfig && !planPending;
  void openEditor(int index) => update(() => tab = index);

  Widget examplesMenu() => PopupMenuButton<String>(
      tooltip: ui('更多示例'),
      enabled: !busy,
      onSelected: (key) {
        if (key == 'sample' || key == 'judge') {
          run(() => examplePage(judge: key == 'judge'));
        } else {
          chooseReply(_ideas[key]!, example: true);
        }
      },
      itemBuilder: (_) => [
            PopupMenuItem(value: 'judge', child: Text(ui('辩论赛裁判'))),
            PopupMenuItem(value: 'sample', child: Text(ui('试用双栏对比工作台'))),
            const PopupMenuDivider(),
            for (final name in _ideas.keys)
              PopupMenuItem(value: name, child: Text(name))
          ],
      child: Padding(
          padding: const EdgeInsets.all(9),
          child: Row(mainAxisSize: MainAxisSize.min, children: [
            const Icon(Icons.lightbulb_outline_rounded, color: muted, size: 18),
            const SizedBox(width: 4),
            Text(ui('示例'), style: const TextStyle(color: muted)),
            const Icon(Icons.expand_more, size: 16, color: muted)
          ])));

  Widget creatorMenu() => PopupMenuButton<String>(
      enabled: !busy,
      tooltip: ui('更多制作选项'),
      icon: const Icon(Icons.more_horiz, color: muted),
      onSelected: (item) {
        switch (item) {
          case 'paste':
            run(pasteReference);
          case 'repair':
            showDialog<void>(
                context: context,
                builder: (c) => AlertDialog(
                        title: Text(ui('自动修复')),
                        content: SizedBox(width: 320, child: repairOptions()),
                        actions: [
                          TextButton(
                              onPressed: () => Navigator.pop(c),
                              child: Text(ui('关闭')))
                        ]));
          case 'direct':
            run(() => createTurn(direct: true));
          case 'redo':
            run(rebuildPreview);
          case 'plan':
            openEditor(0);
          case 'trial':
            openEditor(3);
          case 'version':
            run(modifyVersion);
          case 'history':
            openEditor(4);
        }
      },
      itemBuilder: (_) => [
            for (final option in {
              if (!editingPage) 'direct': '直接生成',
              if (editingPage) 'redo': '按需求重新生成',
              'plan': editingPage ? '调整方案' : '手动填写方案',
              if (hasConfig) 'trial': '对话试用',
              if (agent != null) 'version': '基于已保存版本修改',
              'paste': '粘贴图片',
              'repair': '自动修复',
              'history': '制作记录'
            }.entries)
              PopupMenuItem(value: option.key, child: Text(ui(option.value)))
          ]);

  Widget composerCard() => Container(
      padding: const EdgeInsets.fromLTRB(14, 16, 12, 9),
      decoration: BoxDecoration(
          color: Colors.white,
          border: Border.all(color: const Color(0xffc6d4f1)),
          borderRadius: BorderRadius.circular(20),
          boxShadow: const [
            BoxShadow(
                color: Color(0x0d315bd7), offset: Offset(0, 5), blurRadius: 20)
          ]),
      child: Column(mainAxisSize: MainAxisSize.min, children: [
        Padding(
            padding: const EdgeInsets.symmetric(horizontal: 5),
            child: Focus(
                onKeyEvent: (node, event) {
                  if (event.logicalKey != LogicalKeyboardKey.enter ||
                      HardwareKeyboard.instance.isShiftPressed ||
                      prompt.value.composing.isValid ||
                      !promptFocus.hasFocus) return KeyEventResult.ignored;
                  if (event is KeyDownEvent && !busy) run(() => createTurn());
                  return KeyEventResult.handled;
                },
                child: promptBox(
                    ui(editingPage ? '描述你想修改的地方…' : '例如，做一个辩论赛裁判，比较双方辩词并说明理由…'),
                    compact: true))),
        const SizedBox(height: 8),
        Row(children: [
          icon(Icons.add_photo_alternate_outlined, ui('参考图'),
              busy ? null : () => run(() => attach())),
          if (!editingPage) examplesMenu(),
          creatorMenu(),
          const Spacer(),
          if (busy && cancelRequest != null)
            TextButton(onPressed: cancelRequest, child: Text(ui('停止等待')))
          else
            FilledButton(
                onPressed: busy ? null : () => run(() => createTurn()),
                style: FilledButton.styleFrom(minimumSize: const Size(90, 40)),
                child: Text(ui(editingPage
                    ? '发送修改'
                    : guidance?['ask'] == true
                        ? '继续'
                        : '生成助教')))
        ])
      ]));

  Widget conversationTurns() =>
      Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        for (final turn in dialogue)
          Align(
              alignment:
                  turn.user ? Alignment.centerRight : Alignment.centerLeft,
              child: Container(
                  padding:
                      const EdgeInsets.symmetric(vertical: 12, horizontal: 16),
                  margin: EdgeInsets.only(
                      bottom: 12,
                      left: turn.user ? 50 : 0,
                      right: turn.user ? 0 : 30),
                  decoration: BoxDecoration(
                      color: turn.user ? blueTint : sidebarColor,
                      borderRadius: BorderRadius.circular(16)),
                  child: SelectableText(turn.text,
                      style: const TextStyle(
                          fontSize: 15, height: 1.5, color: ink)))),
        if (guidance?['ask'] == true) ...[
          toolbar([
            for (final s in guidance!['choices'] ?? [])
              ActionChip(
                  label: Text(s), onPressed: busy ? null : () => chooseReply(s))
          ]),
          if ((guidance?['choices'] ?? []).length > 2)
            Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text(
                    widget.desk.interfaceEnglish
                        ? 'Select by number, e.g. 1, 3.'
                        : '也可以输入多个编号，例如 1、3。',
                    style: const TextStyle(color: muted, fontSize: 12)))
        ],
        SizedBox(key: dialogueEnd, height: 3)
      ]);

  Widget studioStatus() {
    final show = failed ||
        busy ||
        message.isNotEmpty &&
            (dialogue.isEmpty || dialogue.last.text != message);
    if (!show) return const SizedBox.shrink();
    final patchFailed = failed &&
        hasConfig &&
        (stageLabel == 'patch' || stageLabel == 'refine');
    final summary = patchFailed ? ui('修改未生效，原内容已保留。') : message;
    return Padding(
        padding: const EdgeInsets.symmetric(vertical: 7),
        child:
            Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          if (busy) const LinearProgressIndicator(minHeight: 2),
          if (summary.isNotEmpty)
            Row(children: [
              Expanded(
                  child: Text(summary,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(
                          color: failed ? const Color(0xffad412a) : muted,
                          fontSize: 13))),
              if (failed)
                TextButton(
                    onPressed: () =>
                        _inspect(context, ui('制作详情'), SelectableText(message)),
                    child: Text(ui('详情'))),
            ]),
          if (!busy &&
              (patchFailed || failed && planPending || recovery != null))
            toolbar([
              if (patchFailed)
                TextButton(
                    onPressed: () => run(rebuildPreview),
                    child: Text(ui('按需求重新生成'))),
              if (sourceIssue != null)
                TextButton(onPressed: locateIssue, child: Text(ui('定位源码'))),
              if (recovery != null)
                button('继续修复', () => buildPlan(resume: true)),
              if (!editingPage && plan?['mode'] == 'custom')
                button('改用本地双栏页', () => switchMode('explain')),
              if (!editingPage && plan != null && plan?['mode'] != 'chat')
                button('改为纯对话', () => switchMode('chat')),
              if (!editingPage && failed && planPending)
                button('重试生成', () => createTurn(direct: true)),
            ])
        ]));
  }

  Widget simpleStudio() {
    final empty = dialogue.isEmpty && !hasConfig && !planPending;
    final composer = IgnorePointer(
        ignoring: busy && cancelRequest == null, child: composerCard());
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Row(children: [
        const Icon(Icons.school_outlined, color: brandBlue),
        const SizedBox(width: 9),
        Expanded(
            child: Text(hasConfig ? spec['name'] : ui('制作助教'),
                maxLines: 1, overflow: TextOverflow.ellipsis, style: _heading)),
        if (timeline.cursor > 0)
          icon(Icons.undo, ui('撤销'),
              busy ? null : () => jump(timeline.cursor - 1)),
        if (timeline.cursor + 1 < timeline.entries.length)
          icon(Icons.redo, ui('重做'),
              busy ? null : () => jump(timeline.cursor + 1)),
        TextButton(
            onPressed: busy ? null : () => openEditor(hasConfig ? 1 : 0),
            child: Text(ui('高级编辑'))),
        icon(Icons.close, ui('退出制作'), busy ? null : close)
      ]),
      if (empty)
        Expanded(
            child: Center(
                child: SingleChildScrollView(
                    child: Padding(
                        padding: const EdgeInsets.fromLTRB(12, 12, 12, 30),
                        child:
                            Column(mainAxisSize: MainAxisSize.min, children: [
                          Image.asset(mascotAsset, width: 86, height: 86),
                          const SizedBox(height: 16),
                          Text(ui('想做一个什么样的助手？'),
                              style: const TextStyle(
                                  fontSize: 19,
                                  fontWeight: FontWeight.w600,
                                  color: ink)),
                          const SizedBox(height: 24),
                          composer,
                          studioStatus(),
                          const SizedBox(height: 12),
                          Wrap(
                              spacing: 6,
                              runSpacing: 6,
                              alignment: WrapAlignment.center,
                              children: [
                                for (final idea in [
                                  '我在准备辩论赛，想做个助手',
                                  '我总是分不清相近的民法概念',
                                  '我想给学生批改案例题'
                                ])
                                  ActionChip(
                                      label: Text(idea,
                                          style: const TextStyle(
                                              fontSize: 12, color: muted)),
                                      backgroundColor: sidebarColor,
                                      side: BorderSide.none,
                                      onPressed:
                                          busy ? null : () => chooseReply(idea))
                              ])
                        ])))))
      else ...[
        const Divider(height: 22),
        Expanded(child: SingleChildScrollView(child: conversationTurns())),
        studioStatus(),
        const SizedBox(height: 8),
        ConstrainedBox(
            constraints: BoxConstraints(
                maxHeight: MediaQuery.sizeOf(context).height * .36),
            child: SingleChildScrollView(child: composer)),
        if (hasConfig && !planPending) ...[
          const SizedBox(height: 10),
          Wrap(alignment: WrapAlignment.end, spacing: 6, children: [
            TextButton(
                onPressed: busy ? null : () => openEditor(3),
                child: Text(ui('对话试用'))),
            if (hasPage)
              TextButton(
                  onPressed:
                      busy ? null : () => run(() => validate(preview: true)),
                  child: Text(ui('模拟预览'))),
            TextButton(
                onPressed: busy ? null : () => run(() => persist()),
                child: Text(ui('保存草稿'))),
            button('发布', () => persist(publish: true))
          ])
        ]
      ]
    ]);
  }
}
