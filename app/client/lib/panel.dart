part of 'desktop.dart';

const _panelTitle = TextStyle(
    fontSize: 17, height: 1.35, fontWeight: FontWeight.w600, color: ink);
const _panelText = TextStyle(fontSize: 13.5, height: 1.5, color: ink);
const _panelNote = TextStyle(fontSize: 12, height: 1.55, color: muted);
const _panelLine = Color(0xffe6e8ee);
const _panelShape = RoundedRectangleBorder(
  borderRadius: BorderRadius.all(Radius.circular(17)),
  side: BorderSide(color: _panelLine, width: .8),
);
const _controlShape =
    RoundedRectangleBorder(borderRadius: BorderRadius.all(Radius.circular(9)));
const _panelDialogTheme = DialogThemeData(
    backgroundColor: Colors.white,
    surfaceTintColor: Colors.transparent,
    barrierColor: Color(0x40202b40),
    elevation: 14,
    shadowColor: Color(0x40202b40),
    shape: _panelShape,
    titleTextStyle: _panelTitle,
    contentTextStyle: _panelText);

/// Smaller type and lighter controls are scoped to secondary windows.
class _PanelDialog extends StatelessWidget {
  final Widget child;
  final EdgeInsets insetPadding;
  const _PanelDialog({required this.child, required this.insetPadding});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final type = theme.textTheme;
    const buttonText = TextStyle(fontSize: 13, fontWeight: FontWeight.w500);
    const outline = OutlineInputBorder(
        borderRadius: BorderRadius.all(Radius.circular(9)),
        borderSide: BorderSide(color: Color(0xffdce0e8)));
    final panel = theme.copyWith(
      textTheme: type.copyWith(
          bodyLarge: type.bodyLarge?.merge(_panelText),
          bodyMedium: type.bodyMedium?.merge(_panelText),
          bodySmall: type.bodySmall?.merge(_panelNote),
          titleMedium: type.titleMedium?.merge(_panelText),
          titleSmall: type.titleSmall?.merge(buttonText),
          labelLarge: type.labelLarge?.merge(buttonText)),
      listTileTheme: const ListTileThemeData(
          titleTextStyle: _panelText,
          subtitleTextStyle: _panelNote,
          contentPadding: EdgeInsets.zero,
          minVerticalPadding: 6,
          iconColor: muted,
          horizontalTitleGap: 12,
          minLeadingWidth: 18),
      inputDecorationTheme: const InputDecorationTheme(
          isDense: true,
          filled: true,
          fillColor: Color(0xfffbfcfe),
          labelStyle: TextStyle(fontSize: 13, color: muted),
          hintStyle: TextStyle(fontSize: 13, color: muted),
          border: outline,
          enabledBorder: outline,
          focusedBorder: OutlineInputBorder(
              borderRadius: BorderRadius.all(Radius.circular(9)),
              borderSide: BorderSide(color: brandBlue, width: 1.2)),
          contentPadding: EdgeInsets.symmetric(horizontal: 13, vertical: 14)),
      outlinedButtonTheme: OutlinedButtonThemeData(
          style: OutlinedButton.styleFrom(
              textStyle: buttonText,
              foregroundColor: ink,
              minimumSize: const Size(62, 36),
              side: const BorderSide(color: Color(0xffdce0e8)),
              shape: _controlShape,
              padding: const EdgeInsets.symmetric(horizontal: 13))),
      filledButtonTheme: FilledButtonThemeData(
          style: FilledButton.styleFrom(
              textStyle: buttonText,
              shape: _controlShape,
              minimumSize: const Size(68, 36),
              padding: const EdgeInsets.symmetric(horizontal: 15))),
      chipTheme: theme.chipTheme.copyWith(
          backgroundColor: Colors.white,
          selectedColor: blueTint,
          labelStyle: buttonText.copyWith(color: ink),
          checkmarkColor: brandBlue,
          side: const BorderSide(color: _panelLine),
          shape: _controlShape),
      sliderTheme: theme.sliderTheme.copyWith(
          trackHeight: 3,
          activeTrackColor: brandBlue,
          inactiveTrackColor: lineColor,
          thumbShape: const RoundSliderThumbShape(enabledThumbRadius: 6),
          overlayShape: const RoundSliderOverlayShape(overlayRadius: 13)),
    );
    return Theme(
        data: panel,
        child: Dialog(
            insetPadding: insetPadding,
            shape: _panelShape,
            backgroundColor: Colors.white,
            clipBehavior: Clip.antiAlias,
            child: DefaultTextStyle(style: _panelText, child: child)));
  }
}

class SettingsPanel extends StatelessWidget {
  final int page;
  final ValueChanged<int> select;
  final String Function(String) ui;
  final bool busy;
  final String message;
  final Widget child;
  const SettingsPanel(
      {super.key,
      required this.page,
      required this.select,
      required this.ui,
      required this.busy,
      required this.message,
      required this.child});

  static const pages = [
    ('通用设置', Icons.tune_rounded),
    ('本机模型', Icons.memory_rounded),
    ('模型与密钥', Icons.key_outlined),
    ('知识库', Icons.library_books_outlined),
  ];

  @override
  Widget build(BuildContext context) {
    final scale = MediaQuery.textScalerOf(context).scale(1);
    return _PanelDialog(
        insetPadding: const EdgeInsets.all(16),
        child: SizedBox(
            width: 824,
            height: 630,
            child: LayoutBuilder(builder: (context, box) {
              final narrow = box.maxWidth < 660 * scale.clamp(1, 1.2);
              final pad = narrow ? 16.0 : 27.0;
              Widget link(int i) {
                final active = page == i;
                return TextButton.icon(
                    key: ValueKey('settings-page-$i'),
                    onPressed: () => select(i),
                    icon: Icon(pages[i].$2, size: 17),
                    label: Text(ui(pages[i].$1)),
                    style: TextButton.styleFrom(
                        minimumSize: const Size(0, 39),
                        tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                        padding: const EdgeInsets.symmetric(
                            horizontal: 12, vertical: 9),
                        alignment: Alignment.centerLeft,
                        backgroundColor: active ? blueTint : null,
                        foregroundColor: active ? brandBlue : _navigationInk,
                        textStyle: TextStyle(
                            fontSize: 13.5,
                            fontWeight:
                                active ? FontWeight.w600 : FontWeight.w400)));
              }

              return Row(children: [
                if (!narrow)
                  Container(
                      width: 192 * scale.clamp(1, 1.2),
                      padding: const EdgeInsets.symmetric(horizontal: 12),
                      decoration: const BoxDecoration(
                          color: _navigationSurface,
                          border: Border(right: BorderSide(color: _panelLine))),
                      child: ListView(children: [
                        SizedBox(
                            height: 68,
                            child: Align(
                                alignment: Alignment.centerLeft,
                                child: Padding(
                                    padding: const EdgeInsets.only(left: 12),
                                    child: Text(ui('学习设置'),
                                        style: _panelTitle.copyWith(
                                            fontSize: 15))))),
                        for (int i = 0; i < pages.length; i++) ...[
                          link(i),
                          const SizedBox(height: 4)
                        ]
                      ])),
                Expanded(
                    child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                      Padding(
                          padding: EdgeInsets.fromLTRB(pad, 14, 14, 12),
                          child: Row(children: [
                            Expanded(
                                child: narrow
                                    ? DropdownButtonHideUnderline(
                                        child: DropdownButton<int>(
                                            isExpanded: true,
                                            value: page,
                                            style: _panelTitle,
                                            borderRadius:
                                                BorderRadius.circular(12),
                                            dropdownColor: Colors.white,
                                            items: [
                                              for (int i = 0;
                                                  i < pages.length;
                                                  i++)
                                                DropdownMenuItem(
                                                    value: i,
                                                    child:
                                                        Text(ui(pages[i].$1)))
                                            ],
                                            onChanged: (i) {
                                              if (i != null) select(i);
                                            }))
                                    : Text(ui(pages[page].$1),
                                        style: _panelTitle)),
                            icon(Icons.close_rounded, ui('关闭'),
                                busy ? null : () => Navigator.pop(context))
                          ])),
                      if (busy)
                        const LinearProgressIndicator(minHeight: 2)
                      else
                        const Divider(height: 1, color: _panelLine),
                      if (message.isNotEmpty)
                        Padding(
                            padding: EdgeInsets.fromLTRB(pad, 10, pad, 0),
                            child: Text(message,
                                maxLines: 3,
                                overflow: TextOverflow.ellipsis,
                                style: _panelNote.copyWith(color: brandBlue))),
                      Expanded(
                          child: Padding(
                              padding: EdgeInsets.symmetric(horizontal: pad),
                              child: AbsorbPointer(
                                  absorbing: busy,
                                  child: KeyedSubtree(
                                      key: ValueKey(page), child: child))))
                    ]))
              ]);
            })));
  }
}
