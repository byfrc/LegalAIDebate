part of 'desktop.dart';

const _operationKinds = {
  'generate_text': '生成文字',
  'retrieve_knowledge': '检索资料',
  'save_record': '保存记录',
  'list_records': '读取记录',
  'delete_record': '删除记录',
  'export_text': '导出文本'
};
const _fieldKinds = {
  'text': '文本',
  'number': '数字',
  'boolean': '是非',
  'date': '日期',
  'list': '列表'
};
const _recordKinds = {'save_record', 'list_records', 'delete_record'};

// Render inert example functions. The author chooses where to use them.
String sdkExample(Json action, List fields) {
  final id = action['id'], kind = action['kind'];
  if (id is! String ||
      !_studioId.hasMatch(id) ||
      !_operationKinds.containsKey(kind)) {
    throw Problem('请先填写有效的操作 ID 并选择操作类型。');
  }
  final record = <String, dynamic>{};
  if (kind == 'save_record') {
    if (fields.isEmpty) throw Problem('请先在「数据字段」中添加至少一个字段。');
    for (final field in fields) {
      record[field['key']] = switch (field['kind']) {
        'number' => 0,
        'boolean' => false,
        'date' => '2026-01-01',
        'list' => ['示例'],
        _ => '示例文本'
      };
    }
  }
  final payload = switch (kind) {
    'generate_text' => '{prompt: "请给出提示", use_rag: false}',
    'retrieve_knowledge' => '{query: "请输入检索词", top_k: 3}',
    'export_text' => '{filename: "学习笔记.txt", content: "示例内容"}',
    'delete_record' => '{record_id: recordId}',
    'save_record' =>
      _pretty.convert({'data': record}).replaceAll('\n', '\n    '),
    _ => '{}'
  };
  return 'async function run_${id}(${kind == "delete_record" ? "recordId" : ""}) {\n'
      '  return window.agentSDK.$kind(\n    "$id", $payload\n  );\n}';
}

final _studioId = RegExp(r'^[a-z][a-z0-9_]{0,39}$');

enum StudioSection {
  workflow('workflow', '工作流程', '步骤', 6, '按顺序设置各阶段的目标和指导语。'),
  actions('actions', '能力与操作 ID', '操作', 16, '操作 ID 用于脚本调用。修改 ID 后请同步检查脚本。'),
  capabilities(
      'capabilities', '能力与操作 ID', '操作', 16, '操作 ID 用于脚本调用。高级 JSON 中可以编辑参数定义。'),
  fields('data_fields', '数据字段', '字段', 24, '字段标识对应记录中的键名。修改后请同步检查脚本。'),
  pending('required_capabilities', '待接通能力', '能力', 12,
      '这里记录尚未实现的能力。清单非空时无法发布，删除条目不会接通功能。');

  const StudioSection(this.nameKey, this.title, this.noun, this.max, this.hint);
  final String nameKey, title, noun, hint;
  final int max;
  bool get operation => this == actions || this == capabilities;
  String get identifier => operation ? 'id' : 'key';
  String get idLabel => operation ? '操作 ID' : '字段标识';
  Map<String, String> get kinds => operation ? _operationKinds : _fieldKinds;
  Json blank() => switch (this) {
        workflow => {'title': '', 'objective': '', 'guidance': ''},
        pending => {'label': ''},
        fields => {'key': '', 'label': '', 'kind': 'text'},
        _ => {'id': '', 'label': '', 'kind': 'generate_text'}
      };

  // Only the form uses a map for a pending capability. The wire format
  // remains an array of strings. Preserve nested input_schema verbatim.
  List<Json> rows(List values) => [
        for (final value in values)
          if (this == pending)
            <String, dynamic>{'label': value}
          else
            cloneMap(value as Json)
      ];
  List serialize(List<Json> rows) =>
      this == pending ? [for (final row in rows) row['label']] : rows;

  ({int index, String message})? validate(List values) {
    if (values.length > max) return (index: max, message: '最多可添加 $max 项');
    final seen = <String>{};
    for (int i = 0; i < values.length; i++) {
      final value = values[i];
      ({int index, String message}) error(String reason) =>
          (index: i, message: '第 ${i + 1} 项 · $reason');
      if (this == pending) {
        if (value is! String ||
            value.trim().isEmpty ||
            value.trim().runes.length > 80) {
          return error('请填写 1 至 80 字的能力名称');
        }
        if (!seen.add(value.trim())) return error('能力名称重复');
        continue;
      }
      if (value is! Json) return error('需要 JSON 对象');
      final keys = {...blank().keys, if (this == capabilities) 'input_schema'};
      for (final key in value.keys) {
        if (!keys.contains(key)) return error('不支持的属性 $key');
      }
      if (this == workflow) {
        for (final field in _stageFields.entries) {
          final text = value[field.key];
          if (text is! String ||
              text.trim().isEmpty ||
              text.trim().runes.length > field.value.limit) {
            return error('请输入 1 至 ${field.value.limit} 字的${field.value.label}');
          }
        }
        continue;
      }
      final id = value[identifier];
      if (id is! String || !_studioId.hasMatch(id)) {
        return error('$idLabel 需以小写字母开头，只含小写字母、数字或下划线，最长 40 位');
      }
      if (!seen.add(id)) return error('$idLabel「$id」重复');
      final label = value['label'];
      if (label is! String || label.isEmpty || label.runes.length > 80)
        return error('请填写 1 至 80 字的显示名称');
      if ((operation || value.containsKey('kind')) &&
          !kinds.containsKey(value['kind'])) {
        return error('请选择有效的类型');
      }
      if (value.containsKey('input_schema') &&
          (value['input_schema'] is! Json ||
              value['input_schema'].length > 32)) {
        return error('参数定义须是最多 32 项的 JSON 对象');
      }
    }
    return null;
  }
}

const _stageFields = {
  'title': (label: '阶段名称', limit: 40, lines: 1),
  'objective': (label: '阶段目标', limit: 240, lines: 2),
  'guidance': (label: '指导语', limit: 600, lines: 3),
};

/// An isolated edit session. No changes to a live spec until Apply.
class StudioOptions extends StatefulWidget {
  const StudioOptions(
      {super.key,
      required this.section,
      required this.initial,
      this.fields = const []});
  final StudioSection section;
  final List initial;
  final List fields;
  @override
  State<StudioOptions> createState() => _StudioOptionsState();
}

class _StudioOptionsState extends State<StudioOptions> {
  StudioSection get section => widget.section;
  final input = TextEditingController();
  final scroll = ScrollController();
  late List<Json> rows;
  final anchors = <Json, GlobalKey>{};
  bool advanced = false;
  String error = '';
  @override
  void initState() {
    super.initState();
    // Fall back to raw editing for an unrecognized legacy declaration.
    advanced = section.validate(widget.initial) != null;
    rows = advanced ? [] : section.rows(widget.initial);
    if (advanced) input.text = _pretty.convert(widget.initial);
  }

  @override
  void dispose() {
    input.dispose();
    scroll.dispose();
    super.dispose();
  }

  void reveal(int index) {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || index >= rows.length) return;
      final target = anchors[rows[index]]?.currentContext;
      if (target != null)
        Scrollable.ensureVisible(target,
            duration: const Duration(milliseconds: 170));
    });
  }

  void add() {
    setState(() {
      rows.add(section.blank());
      error = '';
    });
    reveal(rows.length - 1);
  }

  void move(int i, int delta) {
    setState(() {
      rows.insert(i + delta, rows.removeAt(i));
      error = '';
    });
    reveal(i + delta);
  }

  Future<void> remove(int i) async {
    final row = rows[i];
    final name = (row['title'] ?? row['label']) as String;
    if (name.isNotEmpty &&
        !await confirm(
            context, '移除${section.noun}？', '应用后将移除「$name」。取消整个编辑可保留原配置。',
            yes: '移除')) return;
    if (!mounted) return;
    setState(() {
      anchors.remove(row);
      rows.removeAt(i);
      error = '';
    });
  }

  void commit({bool toForm = false}) {
    dynamic data;
    try {
      data = advanced ? jsonDecode(input.text) : section.serialize(rows);
    } on FormatException catch (e) {
      setState(() => error = 'JSON 格式错误，请检查第 ${(e.offset ?? 0) + 1} 个字符附近');
      return;
    }
    if (data is! List) {
      setState(() => error = '请输入 JSON 数组');
      return;
    }
    final issue = section.validate(data);
    if (issue != null) {
      setState(() => error = issue.message);
      if (!advanced) reveal(issue.index);
      return;
    }
    if (!toForm) {
      Navigator.pop(context, data);
      return;
    }
    setState(() {
      rows = section.rows(data);
      anchors.clear();
      advanced = false;
      error = '';
    });
  }

  Future<void> example(Json row) async {
    final String snippet;
    try {
      snippet = sdkExample(row, widget.fields);
    } on Problem catch (e) {
      setState(() => error = e.text);
      return;
    }
    final copy = await showDialog<bool>(
        context: context,
        builder: (c) => AlertDialog(
                title: Text('${_operationKinds[row["kind"]]} · SDK v1'),
                content: SizedBox(
                    width: 540,
                    child: SingleChildScrollView(
                        child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                          const Text('可复制到 script.js，再从按钮事件中调用。这里不会执行操作或修改源码。'),
                          gap,
                          _code(snippet)
                        ]))),
                actions: [
                  TextButton(
                      onPressed: () => Navigator.pop(c),
                      child: const Text('关闭')),
                  FilledButton.icon(
                      onPressed: () => Navigator.pop(c, true),
                      icon: const Icon(Icons.copy),
                      label: const Text('复制代码'))
                ]));
    if (copy == true && mounted) {
      try {
        await Clipboard.setData(ClipboardData(text: snippet));
      } on PlatformException {
        if (mounted) setState(() => error = '无法写入剪贴板，请选中示例手动复制。');
      }
    }
  }

  void toggle() {
    if (advanced) {
      if (input.text == _pretty.convert(section.serialize(rows))) {
        setState(() {
          advanced = false;
          error = '';
        });
        return;
      }
      commit(toForm: true);
      return;
    }
    input.text = _pretty.convert(section.serialize(rows));
    setState(() {
      advanced = true;
      error = '';
    });
  }

  Widget field(Json row, String key, String label,
          {int lines = 1, String? hint}) =>
      TextFormField(
          key: ValueKey(key),
          initialValue: row[key] ?? '',
          minLines: lines,
          maxLines: lines == 1 ? 1 : lines + 4,
          decoration: InputDecoration(
              labelText: label, hintText: hint, alignLabelWithHint: true),
          onChanged: (v) {
            row[key] = v;
            if (error.isNotEmpty) setState(() => error = '');
          });
  Widget card(int i) {
    final row = rows[i];
    final title = section == StudioSection.workflow
        ? '第 ${i + 1} 步'
        : '${section.noun} ${i + 1}';
    return Container(
        key: anchors.putIfAbsent(row, () => GlobalKey()),
        margin: const EdgeInsets.only(bottom: 12),
        padding: const EdgeInsets.fromLTRB(16, 6, 16, 16),
        decoration: BoxDecoration(
            color: Colors.white,
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: lineColor)),
        child:
            Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(children: [
            Expanded(
                child: Text(title,
                    style: const TextStyle(
                        color: brandBlue, fontWeight: FontWeight.bold))),
            icon(Icons.arrow_upward, '上移$title',
                i == 0 ? null : () => move(i, -1)),
            icon(Icons.arrow_downward, '下移$title',
                i + 1 == rows.length ? null : () => move(i, 1)),
            icon(Icons.delete_outline, '移除$title', () => remove(i))
          ]),
          if (section == StudioSection.workflow)
            for (final f in _stageFields.entries) ...[
              gap,
              field(row, f.key, f.value.label, lines: f.value.lines)
            ]
          else if (section == StudioSection.pending) ...[
            gap,
            field(row, 'label', '能力名称')
          ] else ...[
            const SizedBox(height: 8),
            DropdownButtonFormField<String>(
                isExpanded: true,
                initialValue: row['kind'] ?? 'text',
                decoration: InputDecoration(
                    labelText: section.operation ? '操作类型' : '字段类型'),
                items: [
                  for (final pair in section.kinds.entries)
                    DropdownMenuItem(value: pair.key, child: Text(pair.value))
                ],
                onChanged: (v) => setState(() {
                      row['kind'] = v;
                      error = '';
                    })),
            gap,
            LayoutBuilder(builder: (context, box) {
              final id = field(row, section.identifier, section.idLabel,
                  hint: section.operation ? '例如 save_note' : '例如 case_title');
              final label = field(row, 'label', '显示名称');
              if (box.maxWidth < 460) return Column(children: [id, gap, label]);
              return Row(children: [
                Expanded(child: id),
                const SizedBox(width: 12),
                Expanded(child: label)
              ]);
            }),
            if (section.operation)
              Align(
                  alignment: Alignment.centerLeft,
                  child: TextButton.icon(
                      icon: const Icon(Icons.code),
                      label: const Text('调用示例'),
                      onPressed: () => example(row))),
            if (_recordKinds.contains(row['kind']) &&
                widget.fields.isEmpty) ...[
              gap,
              const Text('使用记录操作需要在「数据字段」中声明至少一个字段。',
                  style: TextStyle(color: muted))
            ],
            if ((row['input_schema'] as Map?)?.isNotEmpty == true) ...[
              gap,
              Text('已保留 ${row["input_schema"].length} 项参数定义，可在高级 JSON 中编辑。',
                  style: const TextStyle(color: muted))
            ]
          ]
        ]));
  }

  @override
  Widget build(BuildContext context) {
    final addButton = OutlinedButton.icon(
        onPressed: rows.length < section.max ? add : null,
        icon: const Icon(Icons.add),
        label: Text('添加${section.noun}'));
    return _PanelDialog(
        insetPadding: const EdgeInsets.all(12),
        child: SizedBox(
            width: 680,
            height: 640,
            child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Padding(
                      padding: const EdgeInsets.fromLTRB(20, 14, 14, 12),
                      child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Wrap(
                                spacing: 10,
                                crossAxisAlignment: WrapCrossAlignment.center,
                                children: [
                                  Text(section.title, style: _heading),
                                  if (!advanced)
                                    Text('${rows.length} / ${section.max}',
                                        style: const TextStyle(color: muted)),
                                  TextButton.icon(
                                      onPressed: toggle,
                                      icon: Icon(advanced
                                          ? Icons.view_list_outlined
                                          : Icons.code),
                                      label:
                                          Text(advanced ? '返回表单' : '高级 JSON'))
                                ]),
                            Text(section.hint,
                                style: const TextStyle(color: muted))
                          ])),
                  const Divider(height: 1),
                  Expanded(
                      child: ColoredBox(
                          color: sidebarColor,
                          child: advanced
                              ? Padding(
                                  padding: const EdgeInsets.all(14),
                                  child: TextField(
                                      controller: input,
                                      expands: true,
                                      minLines: null,
                                      maxLines: null,
                                      textAlignVertical: TextAlignVertical.top,
                                      autocorrect: false,
                                      style: const TextStyle(
                                          fontFamily: 'monospace',
                                          fontSize: 13),
                                      decoration: const InputDecoration(
                                          labelText: 'JSON 数组',
                                          alignLabelWithHint: true),
                                      onChanged: (_) {
                                        if (error.isNotEmpty)
                                          setState(() => error = '');
                                      }))
                              : rows.isEmpty
                                  ? Center(
                                      child: Column(
                                          mainAxisSize: MainAxisSize.min,
                                          children: [
                                          Text('还没有${section.noun}',
                                              style: const TextStyle(
                                                  color: muted)),
                                          gap,
                                          addButton
                                        ]))
                                  : SingleChildScrollView(
                                      controller: scroll,
                                      padding: const EdgeInsets.all(14),
                                      child: Column(children: [
                                        for (int i = 0; i < rows.length; i++)
                                          card(i)
                                      ])))),
                  const Divider(height: 1),
                  Padding(
                      padding: const EdgeInsets.all(14),
                      child: Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            if (error.isNotEmpty)
                              Padding(
                                  padding: const EdgeInsets.only(bottom: 10),
                                  child: Text(error,
                                      style: TextStyle(
                                          color: Theme.of(context)
                                              .colorScheme
                                              .error))),
                            Wrap(
                                spacing: 8,
                                runSpacing: 6,
                                alignment: WrapAlignment.end,
                                children: [
                                  if (!advanced && rows.isNotEmpty) addButton,
                                  TextButton(
                                      onPressed: () => Navigator.pop(context),
                                      child: const Text('取消')),
                                  FilledButton(
                                      onPressed: () => commit(),
                                      child: const Text('应用'))
                                ])
                          ]))
                ])));
  }
}
