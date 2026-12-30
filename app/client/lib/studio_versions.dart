part of 'desktop.dart';

const _changeNames = {
  ..._fields,
  'use_public_knowledge_default': '默认参考公共资料',
  'workflow': '工作流程',
  'workspace': '工作台页面及操作',
  'template': '原版模板'
};

bool _equalJson(dynamic a, dynamic b) {
  if (a is Map && b is Map) {
    return a.length == b.length &&
        a.keys.every((k) => b.containsKey(k) && _equalJson(a[k], b[k]));
  }
  if (a is List && b is List) {
    return a.length == b.length &&
        a.asMap().entries.every((e) => _equalJson(e.value, b[e.key]));
  }
  return a == b;
}

List<String> studioChanges(Json before, Json after) => [
      for (final key in {...before.keys, ...after.keys})
        if (key != 'schema_version' && !_equalJson(before[key], after[key])) key
    ];

// A schema version and its page must always travel together, including v2's
// absence of a version marker. Unselected fields stay on the chosen base.
Json applyStudioChanges(Json before, Json after, Set<String> selected) {
  final next = cloneMap(before);
  for (final key in {
    ...selected,
    if (selected.contains('workspace')) 'schema_version'
  }) {
    if (after.containsKey(key)) {
      next[key] = after[key];
    } else {
      next.remove(key);
    }
  }
  return cloneMap(next);
}

extension StudioVersions on _StudioState {
  Future<void> modifyVersion() async {
    if (agent == null) return;
    if (this.protected.isNotEmpty)
      throw Problem('版本修改可能改变受保护的内容。请使用「继续修改」，或先解除文件保护。');
    final list = await store.versions(agent!);
    checkOpen();
    if (list.isEmpty) throw Problem('没有可修改的版本');
    final initial =
        originTitle == null ? null : widget.baseVersion?['version_id'];
    String baseId = initial ??
        agent!['current_draft_version_id'] ??
        agent!['published_version_id'];
    final ok = await showDialog<bool>(
        context: context,
        barrierDismissible: false,
        builder: (c) => AlertDialog(
                title: Text(ui('基于已保存版本修改')),
                content: SizedBox(
                    width: 550,
                    child: SingleChildScrollView(
                        child: Column(
                            mainAxisSize: MainAxisSize.min,
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                          const Text('本次使用所选版本的配置和页面。可在预览中逐项采用，保存前不会改变已发布内容。'),
                          gap,
                          DropdownButtonFormField<String>(
                              initialValue: baseId,
                              isExpanded: true,
                              decoration:
                                  InputDecoration(labelText: ui('修改起点版本')),
                              items: [
                                for (final v in list)
                                  DropdownMenuItem<String>(
                                      value: v['version_id'],
                                      child: Text(
                                          'v${v["version_number"]} · ${v["version_id"] == agent!["current_draft_version_id"] ? "当前草稿" : v["version_id"] == agent!["published_version_id"] ? "当前发布" : "历史版本"}'))
                              ],
                              onChanged: (id) => baseId = id!),
                          gap,
                          TextField(
                              controller: prompt,
                              minLines: 3,
                              maxLines: 8,
                              decoration: InputDecoration(
                                  labelText: ui('修改要求'),
                                  hintText: '例如，保留页面，只修改助教的回答风格')),
                          if (images.isNotEmpty)
                            Text('已选 ${images.length} 张参考图'),
                        ]))),
                actions: [
                  TextButton(
                      onPressed: () => Navigator.pop(c), child: Text(ui('取消'))),
                  FilledButton(
                      onPressed: () => Navigator.pop(c, true),
                      child: Text(ui('生成修改预览')))
                ]));
    if (!mounted || ok != true) return;
    final text = prompt.text.trim();
    if (text.isEmpty && images.isEmpty) throw Problem('请先填写修改要求或添加参考图');
    if (text.runes.length > 4000) throw Problem('修改要求超过 4000 字，请分次修改。');
    final version = list.singleWhere((v) => v['version_id'] == baseId);
    final Json base = version['spec'];
    final method =
        base['workspace'] == null ? 'refine-preview' : 'patch-preview';
    final result = await request(
        'version',
        {
          'prompt': text,
          'base_version_id': baseId,
          'expected_revision': agent!['revision']
        },
        endpoint: '${store.path(agent!)}/$method');
    if (result['base_version_id'] != baseId ||
        result['agent_revision'] != agent!['revision']) {
      throw Problem('版本已变化，请重新打开编辑器。');
    }
    await reviewChanges(base, result, version: version);
  }

  Future<void> reviewChanges(Json base, Json result,
      {Json? version, Json? replacementPlan}) async {
    final Json candidate = result['spec'];
    final keys = studioChanges(base, candidate);
    if (keys.isEmpty) throw Problem('本次没有可采用的变化。原配置和输入已保留。');
    final chosen = keys.toSet();
    final title = version == null ? '当前编辑内容' : 'v${version["version_number"]}';
    final replace = version != null && !_equalJson(spec, base);
    final ok = await showDialog<bool>(
        context: context,
        barrierDismissible: false,
        builder: (c) => StatefulBuilder(
            builder: (c, set) => AlertDialog(
                    title: Text(ui('修改预览 · 尚未保存')),
                    content: SizedBox(
                        width: 680,
                        child: SingleChildScrollView(
                            child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                mainAxisSize: MainAxisSize.min,
                                children: [
                              Text(result['summary'] ?? '检查本次修改',
                                  style: _heading),
                              gap,
                              Text('未勾选的项目将保留$title 的内容。'),
                              if (replace)
                                const Text('采用后会替换编辑区内容。旧配置可从制作记录恢复。',
                                    style: TextStyle(color: brandBlue)),
                              for (final note in [
                                ...?result['warnings'],
                                ...?result['assumptions'],
                                ...?result['limitations']
                              ])
                                Text(note.toString()),
                              for (final key in keys) ...[
                                const Divider(),
                                Row(children: [
                                  Checkbox(
                                      key: ValueKey("accept-$key"),
                                      value: chosen.contains(key),
                                      onChanged: (value) => set(() {
                                            if (value == true) {
                                              chosen.add(key);
                                            } else {
                                              chosen.remove(key);
                                            }
                                          })),
                                  Expanded(
                                      child: Text(ui(_changeNames[key] ?? key),
                                          style: const TextStyle(
                                              fontWeight: FontWeight.w600))),
                                ]),
                                ExpansionTile(
                                    title: Text(ui('查看前后内容')),
                                    tilePadding: EdgeInsets.zero,
                                    children: [
                                      Align(
                                          alignment: Alignment.centerLeft,
                                          child: Column(
                                              crossAxisAlignment:
                                                  CrossAxisAlignment.start,
                                              children: [
                                                _section('原内容'),
                                                _code(base[key] ?? '未设置'),
                                                _section('修改后'),
                                                _code(candidate[key] ?? '未设置')
                                              ]))
                                    ])
                              ],
                              if ((chosen.contains('workspace')
                                      ? candidate
                                      : base)['workspace'] !=
                                  null)
                                TextButton.icon(
                                    icon: const Icon(Icons.preview_outlined),
                                    label: Text(ui('预览所选页面')),
                                    onPressed: () async {
                                      await showDialog<bool>(
                                          context: c,
                                          barrierDismissible: false,
                                          builder: (_) => AgentStudio(
                                              desk: widget.desk,
                                              spec: applyStudioChanges(
                                                  base, candidate, chosen),
                                              previewOnly: true));
                                      if (mounted && Platform.isMacOS)
                                        previewPage = null;
                                    })
                            ]))),
                    actions: [
                      TextButton(
                          onPressed: () => Navigator.pop(c, false),
                          child: Text(ui('取消修改'))),
                      FilledButton(
                          onPressed: chosen.isEmpty
                              ? null
                              : () => Navigator.pop(c, true),
                          child: Text(ui('采用所选修改')))
                    ])));
    if (!mounted) return;
    if (ok != true) {
      message = '未采用修改，当前配置和输入已保留。';
      if (page == null) discardPage();
      if (page != null && !_equalJson(previewPage, page)) {
        await probe(page!);
        message = '未采用修改，当前配置和输入已保留。';
      }
      return;
    }
    final next = applyStudioChanges(base, candidate, chosen);
    final newPlan = replacementPlan != null &&
        (chosen.contains('workspace') ||
            (!keys.contains('workspace') && chosen.length == keys.length));
    final checked = await api.call('agents/teaching/check', body: {
      'spec': next,
      'requirements': newPlan ? replacementPlan['requirements'] : requirements
    });
    checkOpen();
    final Json? nextPage = next['workspace'];
    if (nextPage != null && jsonEncode(nextPage) != jsonEncode(previewPage)) {
      final issue =
          await probe(nextPage, criteria: checked['requirement_checks'] ?? []);
      if (issue.isNotEmpty) throw Problem(issue['message'] ?? '所选页面未通过隔离检查。');
    }
    if (hasConfig) record('采用前的配置');
    if (newPlan) {
      plan = replacementPlan;
      explicitCustom = plan?['mode'] == 'custom';
      turns = 0;
    }
    final description = prompt.text.isEmpty ? '根据参考图修改' : prompt.text;
    accept({
      ...result,
      'spec': next,
      'warnings': checked['warnings'] ?? [],
      'requirement_checks': checked['requirement_checks'] ?? [],
      'summary': '已采用 ${chosen.length} 项修改 · 基于$title，尚未保存。'
    }, description);
    originTitle = null;
  }
}
