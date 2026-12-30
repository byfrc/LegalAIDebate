part of 'desktop.dart';

class _ReferenceSyntax extends md.InlineSyntax {
  final int count;
  _ReferenceSyntax(this.count)
      : super(
            r'(?:【(?:证据|引用|来源)?\s*(\d{1,3}(?:\s*[,、，和及]\s*\d{1,3})*)(?:[｜|][^】\n]*)?】|\[(?:证据|引用|来源)?\s*(\d{1,3}(?:\s*[,、，和及]\s*\d{1,3})*)\](?![\[(]))');
  @override
  bool onMatch(md.InlineParser parser, Match match) {
    final ids = RegExp(r'\d+')
        .allMatches(match[1] ?? match[2]!)
        .map((m) => int.parse(m[0]!));
    if (ids.any((n) => n < 1 || n > count)) {
      parser.addNode(md.Text(match[0]!));
      return true;
    }
    for (final n in ids) {
      parser.addNode(md.Element.text('reference', '$n'));
    }
    return true;
  }
}

class _ReferenceBuilder extends MarkdownElementBuilder {
  final List rows;
  _ReferenceBuilder(this.rows);
  @override
  Widget? visitElementAfterWithContext(BuildContext context, md.Element element,
      TextStyle? preferredStyle, TextStyle? parentStyle) {
    final n = int.parse(element.textContent);
    final row = rows[n - 1] as Json;
    return Tooltip(
        message: '查看引用 $n · ${row["source_file"]}',
        child: TextButton(
            style: TextButton.styleFrom(
                padding: const EdgeInsets.symmetric(horizontal: 5),
                minimumSize: const Size(21, 19),
                tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(6)),
                backgroundColor: blueTint,
                foregroundColor: brandBlue,
                textStyle:
                    const TextStyle(fontSize: 11, fontWeight: FontWeight.w600)),
            onPressed: () => showDialog<void>(
                context: context,
                builder: (dialog) => AlertDialog(
                        title: Text('引用 $n · ${sourceLabel(row)}',
                            style: _replyHeading),
                        content: SizedBox(
                            width: 540,
                            child: SingleChildScrollView(
                                child:
                                    Column(
                                        crossAxisAlignment:
                                            CrossAxisAlignment.start,
                                        children: [
                                  SelectableText(
                                      row['source_file'] ?? row['doc_id'],
                                      style: _replyHeading),
                                  gap,
                                  Text(_sourceMeta(row),
                                      style: const TextStyle(
                                          color: muted, fontSize: 13)),
                                  const Divider(height: 24),
                                  _sourceBody(row)
                                ]))),
                        actions: [
                          TextButton(
                              onPressed: () => Navigator.pop(dialog),
                              child: const Text('关闭'))
                        ])),
            child: Text('[$n]')));
  }
}

String sourceLabel(Json row) {
  switch (row['knowledge_scope']) {
    case 'library':
      return '法律与案例库';
    case 'agent':
      return '助教专属资料';
    case 'public':
      return '公共知识库';
    case 'web':
      final uri = Uri.tryParse(row['source'] ?? '');
      if (uri?.scheme == 'https' && uri!.host.endsWith('.gov.cn'))
        return '政府及司法机关网站';
      return '网页资料';
    default:
      return '参考资料';
  }
}

String _sourceMeta(Json row) {
  final time = DateTime.tryParse(row['retrieved_at'] ?? '')?.toLocal();
  return [
    row['location'],
    if (row['knowledge_scope'] != 'web') row['source'],
    row['effective_date'],
    if (time != null) '检索时间 ${time.toString().substring(0, 16)}'
  ].nonNulls.join(' · ');
}

Widget _sourceBody(Json row) {
  final url = row['knowledge_scope'] == 'web' ? row['source'] as String? : null;
  final uri = url == null ? null : Uri.tryParse(url);
  return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
    SelectableText(row['text'] ?? '',
        style: const TextStyle(fontSize: 14, height: 1.65)),
    if (url != null) ...[
      gap,
      SelectableText(url,
          style: const TextStyle(fontSize: 13, color: brandBlue)),
      Wrap(children: [
        TextButton.icon(
            icon: const Icon(Icons.copy_outlined),
            label: const Text('复制网址'),
            onPressed: () => Clipboard.setData(ClipboardData(text: url))),
        if (uri != null &&
            uri.scheme == 'https' &&
            uri.host.isNotEmpty &&
            uri.userInfo.isEmpty)
          TextButton.icon(
              icon: const Icon(Icons.open_in_new),
              label: const Text('打开网页'),
              onPressed: () async {
                await Process.start(
                    Platform.isMacOS ? '/usr/bin/open' : 'explorer.exe', [url]);
              })
      ])
    ]
  ]);
}

Widget evidence(List rows) => Column(children: [
      for (final (i, e) in rows.indexed)
        ExpansionTile(
            leading: Tooltip(
                message: sourceLabel(e),
                child: Text('[${i + 1}]',
                    style: const TextStyle(color: brandBlue))),
            tilePadding: EdgeInsets.zero,
            title: Text(e['source_file'] ?? e['doc_id'] ?? '原文',
                style: const TextStyle(color: brandBlue, fontSize: 14)),
            subtitle:
                Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(sourceLabel(e),
                  style: const TextStyle(
                      fontSize: 12, fontWeight: FontWeight.w600, color: muted)),
              Text(_sourceMeta(e), style: const TextStyle(fontSize: 12))
            ]),
            children: [_sourceBody(e)])
    ]);

bool inStreamBurst(int now, int? lastOutput) =>
    lastOutput != null && now - lastOutput < 1000;

class SearchProgress extends StatefulWidget {
  final List steps;
  final int seconds;
  final bool pending;
  final bool flowing;
  const SearchProgress(
      {super.key,
      required this.steps,
      required this.seconds,
      this.flowing = false,
      this.pending = true});
  @override
  State<SearchProgress> createState() => _SearchProgressState();
}

class _SearchProgressState extends State<SearchProgress> {
  bool expanded = false;
  @override
  Widget build(BuildContext context) {
    final busy = widget.steps.where((s) => s['state'] == 'running').toList();
    final hidden = widget.pending && widget.flowing && !expanded;
    final selection = widget.steps
        .where((s) => s['stage'] == 'selection' && s['state'] == 'done');
    final prefix = busy.length == 1 &&
            busy.first['stage'] == 'generation' &&
            selection.isNotEmpty
        ? "${selection.first['label']} · "
        : "";
    final text = !widget.pending
        ? '查看处理过程'
        : busy.length > 1
            ? '正在并行检索资料'
            : busy.isNotEmpty
                ? busy.last['label'] as String
                : widget.steps.isEmpty
                    ? '正在连接服务'
                    : widget.steps.last['label'] as String;
    return IgnorePointer(
        ignoring: hidden,
        child: AnimatedOpacity(
            opacity: hidden ? 0 : 1,
            duration: const Duration(milliseconds: 140),
            child:
                Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              TextButton(
                  onPressed: widget.steps.isEmpty
                      ? null
                      : () => setState(() => expanded = !expanded),
                  style: TextButton.styleFrom(
                      foregroundColor: widget.pending ? brandBlue : muted,
                      padding: const EdgeInsets.symmetric(horizontal: 4)),
                  child: Row(mainAxisSize: MainAxisSize.min, children: [
                    if (widget.pending)
                      const SizedBox.square(
                          dimension: 13,
                          child: CircularProgressIndicator(strokeWidth: 1.6))
                    else
                      const Icon(Icons.history, size: 14),
                    const SizedBox(width: 7),
                    Flexible(
                        child: Text(prefix + text,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(fontSize: 13))),
                    Text(' · ${widget.seconds} 秒',
                        style: const TextStyle(fontSize: 12)),
                    Icon(
                        expanded
                            ? Icons.keyboard_arrow_up
                            : Icons.keyboard_arrow_down,
                        size: 15)
                  ])),
              if (expanded)
                for (final s in widget.steps)
                  Padding(
                      padding: const EdgeInsets.only(left: 6, bottom: 7),
                      child: Row(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Icon(
                                s['state'] == 'notice'
                                    ? Icons.info_outline
                                    : s['state'] == 'done'
                                        ? Icons.check_rounded
                                        : Icons.more_horiz,
                                size: 14,
                                color: s['state'] == 'notice'
                                    ? const Color(0xff996019)
                                    : brandBlue),
                            const SizedBox(width: 8),
                            Expanded(
                                child: Text(s['label'],
                                    style: const TextStyle(
                                        fontSize: 13, color: ink)))
                          ]))
            ])));
  }
}
