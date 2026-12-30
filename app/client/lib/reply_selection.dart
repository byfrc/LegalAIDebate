part of 'desktop.dart';

/// Keep Flutter's native selection and clipboard handling. Only replace the
/// glyph-tight highlight, whose height varies with font fallback and weight.
class _ReplySelection extends StatefulWidget {
  const _ReplySelection({required this.child});
  final Widget child;

  @override
  State<_ReplySelection> createState() => _ReplySelectionState();
}

class _ReplySelectionState extends State<_ReplySelection> {
  final selection = StaticSelectionContainerDelegate();

  @override
  void dispose() {
    selection.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => SelectionArea(
        child: SelectionContainer(
          delegate: selection,
          child: CustomPaint(
            foregroundPainter: _LineHighlight(selection,
                MediaQuery.textScalerOf(context).scale(_chatTextSize)),
            child: DefaultSelectionStyle.merge(
                selectionColor: Colors.transparent, child: widget.child),
          ),
        ),
      );
}

class _LineHighlight extends CustomPainter {
  _LineHighlight(this.selection, this.em) : super(repaint: selection);
  final StaticSelectionContainerDelegate selection;
  final double em;

  @override
  void paint(Canvas canvas, Size size) {
    final boxes = selection.value.selectionRects;
    if (boxes.isEmpty) return;

    // Adjacent runs on a baseline share vertical bounds. Keep the precise
    // horizontal ranges, including gaps for bullets, links and table cells.
    final path = Path();
    for (int i = 0; i < boxes.length;) {
      final first = boxes[i];
      final start = i++;
      var line = first;
      while (i < boxes.length &&
          (boxes[i].center.dy - first.center.dy).abs() < first.height * .45) {
        line = line.expandToInclude(boxes[i++]);
      }
      final height = (line.height + em * .2).clamp(em * 1.4, double.infinity);
      final top = line.center.dy - height / 2;
      for (int j = start; j < i; j++) {
        path.addRect(Rect.fromLTWH(boxes[j].left, top, boxes[j].width, height));
      }
    }
    canvas.drawPath(path, Paint()..color = const Color(0x40315eea));
  }

  @override
  bool shouldRepaint(_LineHighlight old) =>
      selection != old.selection || em != old.em;
}
