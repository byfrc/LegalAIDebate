part of 'desktop.dart';

/// Source diagnostics use one-based Unicode code points. Flutter selections
/// use UTF-16 offsets. Never normalize the author's newlines in the process.
int sourceOffset(String source, int line, int column) {
  final lines = RegExp(r'\r\n?|[\n\u2028\u2029]').allMatches(source);
  int start = 0;
  int row = 1;
  int end = source.length;
  for (final split in lines) {
    if (row >= line) {
      end = split.start;
      break;
    }
    start = split.end;
    row++;
  }
  if (line > row) return source.length;
  if (column <= 1) return start;
  return start +
      String.fromCharCodes(source.substring(start, end).runes.take(column - 1))
          .length;
}

class StudioSource extends StatefulWidget {
  const StudioSource(
      {super.key,
      required this.path,
      required this.source,
      required this.onChanged});
  final String path, source;
  final ValueChanged<String> onChanged;
  @override
  StudioSourceState createState() => StudioSourceState();
}

class StudioSourceState extends State<StudioSource> {
  late final code = TextEditingController(text: widget.source);
  final query = TextEditingController();
  final codeFocus = FocusNode(), searchFocus = FocusNode();
  bool searching = false;
  int active = -1;
  List<int> matches = [];
  @override
  void didUpdateWidget(StudioSource old) {
    super.didUpdateWidget(old);
    if (old.path != widget.path || code.text != widget.source) {
      code.value = TextEditingValue(text: widget.source);
      scan();
    }
  }

  @override
  void dispose() {
    code.dispose();
    query.dispose();
    searchFocus.dispose();
    codeFocus.dispose();
    super.dispose();
  }

  void scan() {
    active = -1;
    matches = query.text.isEmpty
        ? []
        : [for (final m in query.text.allMatches(code.text)) m.start];
  }

  void showSearch() {
    setState(() {
      searching = true;
      scan();
    });
    searchFocus.requestFocus();
    query.selection =
        TextSelection(baseOffset: 0, extentOffset: query.text.length);
  }

  void select(int start, int end) {
    codeFocus.requestFocus();
    code.selection = TextSelection(baseOffset: start, extentOffset: end);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      Scrollable.ensureVisible(context, alignment: 0.15);
      codeFocus.context
          ?.findAncestorStateOfType<EditableTextState>()
          ?.bringIntoView(TextPosition(offset: start));
    });
  }

  void jump(int row, int column) {
    final offset = sourceOffset(code.text, row, column);
    select(offset, offset);
  }

  void step(int delta) {
    if (matches.isEmpty) return;
    setState(() => active = active < 0
        ? (delta > 0 ? 0 : matches.length - 1)
        : (active + delta) % matches.length);
    select(matches[active], matches[active] + query.text.length);
  }

  @override
  Widget build(BuildContext context) => CallbackShortcuts(
          bindings: {
            const SingleActivator(LogicalKeyboardKey.keyF, control: true):
                showSearch,
            const SingleActivator(LogicalKeyboardKey.keyF, meta: true):
                showSearch,
            if (searching)
              const SingleActivator(LogicalKeyboardKey.f3): () => step(1),
            if (searching)
              const SingleActivator(LogicalKeyboardKey.f3, shift: true): () =>
                  step(-1),
          },
          child:
              Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            if (searching) ...[
              TextField(
                  focusNode: searchFocus,
                  controller: query,
                  decoration: InputDecoration(
                      labelText: '在当前文件中查找',
                      prefixIcon: const Icon(Icons.search),
                      suffixIcon: icon(Icons.close, '关闭查找', () {
                        setState(() {
                          searching = false;
                          query.clear();
                          scan();
                        });
                        codeFocus.requestFocus();
                      })),
                  onChanged: (_) => setState(scan),
                  onSubmitted: (_) => step(1)),
              Row(children: [
                Expanded(
                    child: Text(
                        query.text.isEmpty
                            ? '区分大小写'
                            : matches.isEmpty
                                ? '没有匹配内容'
                                : active < 0
                                    ? '共 ${matches.length} 处'
                                    : '${active + 1} / ${matches.length}',
                        style: const TextStyle(color: muted))),
                icon(Icons.keyboard_arrow_up, '上一处',
                    matches.isEmpty ? null : () => step(-1)),
                icon(Icons.keyboard_arrow_down, '下一处',
                    matches.isEmpty ? null : () => step(1)),
              ])
            ],
            TextField(
                key: ValueKey(widget.path),
                controller: code,
                focusNode: codeFocus,
                minLines: 11,
                maxLines: 20,
                keyboardType: TextInputType.multiline,
                autocorrect: false,
                enableSuggestions: false,
                smartQuotesType: SmartQuotesType.disabled,
                smartDashesType: SmartDashesType.disabled,
                style: const TextStyle(
                    fontFamily: 'monospace', fontSize: 13, height: 1.5),
                decoration: InputDecoration(
                    labelText: widget.path, alignLabelWithHint: true),
                onChanged: (text) {
                  widget.onChanged(text);
                  if (searching) setState(scan);
                })
          ]));
}
