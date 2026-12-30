part of 'desktop.dart';

const _menuSurface = MenuStyle(
    backgroundColor: WidgetStatePropertyAll(Colors.white),
    surfaceTintColor: WidgetStatePropertyAll(Colors.transparent),
    shadowColor: WidgetStatePropertyAll(Color(0x33141b2b)),
    elevation: WidgetStatePropertyAll(8),
    padding: WidgetStatePropertyAll(EdgeInsets.all(5)),
    side:
        WidgetStatePropertyAll(BorderSide(color: Color(0xffe4e6ea), width: .8)),
    shape: WidgetStatePropertyAll(RoundedRectangleBorder(
        borderRadius: BorderRadius.all(Radius.circular(13)))));

const _menuDivider = Divider(
    height: 11,
    thickness: .7,
    indent: 7,
    endIndent: 7,
    color: Color(0xffe8e9ed));

class SidebarMenu extends StatelessWidget {
  final bool account, english, enabled;
  final ValueChanged<String> onSelected;
  final ValueChanged<bool>? onVisibility;
  final ValueChanged<double>? zoom;

  const SidebarMenu(
      {super.key,
      required this.account,
      required this.english,
      required this.onSelected,
      this.onVisibility,
      this.enabled = true,
      this.zoom});

  String label(String text) => english ? _translations[text] ?? text : text;

  ButtonStyle itemStyle({bool danger = false, bool selected = false}) =>
      MenuItemButton.styleFrom(
        minimumSize: Size(account ? 200 : 172, 35),
        visualDensity: VisualDensity.standard,
        padding: const EdgeInsets.symmetric(horizontal: 11),
        foregroundColor: danger
            ? const Color(0xffbb363d)
            : selected
                ? brandBlue
                : ink,
        iconColor: danger
            ? const Color(0xffbb363d)
            : selected
                ? brandBlue
                : const Color(0xff535962),
        iconSize: 15,
        textStyle: const TextStyle(fontSize: 13.5, fontWeight: FontWeight.w400),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(8)),
        tapTargetSize: MaterialTapTargetSize.shrinkWrap,
      ).copyWith(
          // InkHighlight retains its initial alpha when hover hands off to
          // focus. Paint the row itself so a lingering focus cannot tint it.
          overlayColor: const WidgetStatePropertyAll(Colors.transparent),
          animationDuration: Duration.zero,
          backgroundColor: WidgetStateProperty.resolveWith((states) =>
              states.contains(WidgetState.hovered)
                  ? (danger ? const Color(0xffffeeee) : const Color(0xfff0f2f5))
                  : Colors.white));

  Widget action(String id, String text, IconData icon,
          {bool danger = false, bool selected = false}) =>
      MenuItemButton(
          style: itemStyle(danger: danger, selected: selected),
          leadingIcon: Icon(icon),
          trailingIcon: selected
              ? const Icon(Icons.check_rounded, color: brandBlue)
              : null,
          onPressed: () => onSelected(id),
          child: Text(label(text)));

  Widget group(String text, IconData icon, List<Widget> children) =>
      SubmenuButton(
          style: itemStyle(),
          menuStyle: _menuSurface,
          alignmentOffset: const Offset(5, 0),
          hoverOpenDelay: const Duration(milliseconds: 150),
          leadingIcon: Icon(icon),
          submenuIcon: const WidgetStatePropertyAll(
              Icon(Icons.chevron_right_rounded, size: 15)),
          menuChildren: children,
          child: Text(label(text)));

  Widget zoomRow(BuildContext context) {
    final percent = MediaQuery.textScalerOf(context).scale(100).round();
    Widget step(IconData icon, String text, double delta, bool enabled) =>
        IconButton(
            style: IconButton.styleFrom(
                visualDensity: VisualDensity.standard,
                minimumSize: const Size.square(28),
                tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                padding: EdgeInsets.zero),
            tooltip: label(text),
            icon: Icon(icon, size: 14),
            onPressed: enabled ? () => zoom!(delta) : null);
    return Padding(
        padding: const EdgeInsets.fromLTRB(11, 3, 5, 3),
        child: Row(children: [
          const Icon(Icons.zoom_in_rounded, size: 15, color: Color(0xff535962)),
          const SizedBox(width: 8),
          Text(label('缩放'), style: const TextStyle(fontSize: 13.5, color: ink)),
          const SizedBox(width: 10),
          const Spacer(),
          step(Icons.remove_rounded, '缩小', -.1, percent > 80),
          Tooltip(
              message: label('恢复默认大小'),
              child: TextButton(
                  style: TextButton.styleFrom(
                      minimumSize: const Size(48, 28),
                      padding: const EdgeInsets.symmetric(horizontal: 4),
                      tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                      foregroundColor: ink),
                  onPressed: () => zoom!(0),
                  child: Text('$percent%',
                      style: const TextStyle(fontSize: 12.5)))),
          step(Icons.add_rounded, '放大', .1, percent < 150),
        ]));
  }

  @override
  Widget build(BuildContext context) {
    return MenuAnchor(
        style: _menuSurface,
        consumeOutsideTap: true,
        onOpen: () => onVisibility?.call(true),
        onClose: () => onVisibility?.call(false),
        builder: (_, controller, child) => IconButton(
            tooltip: label(account ? '账号与语言' : '对话操作'),
            icon: Icon(account ? Icons.settings_outlined : Icons.more_horiz,
                size: account ? 19 : 16,
                color: controller.isOpen ? brandBlue : _navigationInk),
            onPressed: !enabled
                ? null
                : () =>
                    controller.isOpen ? controller.close() : controller.open()),
        menuChildren: account
            ? [
                action('model', '模型与密钥', Icons.key_outlined),
                group('界面语言', Icons.language_rounded, [
                  action('zh', '中文', Icons.translate_rounded,
                      selected: !english),
                  action('en', 'English', Icons.translate_rounded,
                      selected: english),
                ]),
                group('本地目录', Icons.folder_outlined, [
                  action(
                      'restart', '选择模型目录…', Icons.drive_folder_upload_outlined),
                  action('data', '打开数据目录', Icons.folder_open_rounded),
                ]),
                _menuDivider,
                if (zoom != null) zoomRow(context),
                _menuDivider,
                action('logout', '退出登录', Icons.logout_rounded, danger: true),
              ]
            : [
                action('rename', '重命名', Icons.edit_outlined),
                group('导出对话', Icons.file_download_outlined, [
                  action('markdown', 'Markdown', Icons.article_outlined),
                  action('json', 'JSON', Icons.data_object_rounded),
                ]),
                _menuDivider,
                action('delete', '删除', Icons.delete_outline_rounded,
                    danger: true),
              ]);
  }
}
