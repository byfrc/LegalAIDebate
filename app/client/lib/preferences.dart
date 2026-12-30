part of 'desktop.dart';

extension Preferences on _DeskState {
  Future<void> feedback(Json message) async {
    final previous = message['quality_feedback'];
    int rating = previous?['rating'] ?? 5;
    String comment = previous?['feedback'] ?? '';
    bool selected = previous?['training_selected'] ?? false;
    final ok = await showDialog<bool>(
        context: context,
        builder: (c) => StatefulBuilder(
            builder: (c, set) => AlertDialog(
                    title: Text(ui('评价回答')),
                    content: Column(mainAxisSize: MainAxisSize.min, children: [
                      Wrap(children: [
                        for (int i = 1; i <= 5; i++)
                          icon(i <= rating ? Icons.star : Icons.star_outline,
                              '$i 分', () => set(() => rating = i))
                      ]),
                      TextFormField(
                          initialValue: comment,
                          onChanged: (s) => comment = s,
                          maxLines: 3,
                          decoration: InputDecoration(labelText: ui('补充说明'))),
                      CheckboxListTile(
                          title: Text(ui('标记为训练候选')),
                          value: selected,
                          onChanged: (v) => set(() => selected = v!))
                    ]),
                    actions: [
                      TextButton(
                          onPressed: () => Navigator.pop(c),
                          child: Text(ui('取消'))),
                      FilledButton(
                          onPressed: () => Navigator.pop(c, true),
                          child: Text(ui('提交')))
                    ])));
    if (ok == true)
      await guard(() async {
        final res = await api.call('messages/${message["message_id"]}/feedback',
            body: {
              'rating': rating,
              'feedback': comment,
              'training_selected': selected
            });
        refresh(() => message['quality_feedback'] = res);
        notice(ui('评价已保存'));
      });
  }

  Future<void> settings(int tab) async {
    if (loading) return;
    await showDialog(context: context, builder: (_) => _Options(this, tab));
  }
}

class _Options extends StatefulWidget {
  final _DeskState desk;
  final int tab;
  const _Options(this.desk, this.tab);
  @override
  State<_Options> createState() => _OptionsState();
}

class _OptionsState extends State<_Options> {
  String ui(String label) => widget.desk.ui(label);
  _DeskState get d => widget.desk;
  Api get api => d.api;
  Json inventory = {}, public = {}, private = {}, library = {};
  List rows = [], models = [], saved = [], profiles = [];
  String message = '', provider = 'deepseek', region = '';
  final secret = TextEditingController(),
      space = TextEditingController(),
      model = TextEditingController(text: 'deepseek-flash'),
      query = TextEditingController();
  bool busy = false, stream = true;
  Json? temporary;
  Json references = {};
  String get table => provider == 'glm' && region.isNotEmpty ? 'zai' : provider;
  Json get prices => references[table]?['models'] ?? <String, dynamic>{};
  void releaseTemporary() {
    if (temporary != null &&
        d.mounted &&
        temporary!['handle'] != d.cloud?['handle']) {
      d.disconnect(temporary);
    }
    temporary = null;
  }

  Timer? timer;
  static const defaults = {
    'deepseek': 'deepseek-flash',
    'glm': 'glm-4.7-flash',
    'qwen': 'qwen-plus'
  };
  static const areas = {
    'deepseek': {'': '默认'},
    'glm': {'': '中国 · 智谱', 'international': '国际 · Z.ai'},
    'qwen': {
      'cn-beijing': '北京',
      'cn-hongkong': '中国香港',
      'ap-southeast-1': '新加坡',
      'us-east-1': '美国弗吉尼亚'
    }
  };
  Json get scope => {'region': region, 'workspace': space.text.trim()};
  bool matches(Json? item) =>
      item != null &&
      item['provider'] == provider &&
      item['region'] == region &&
      item['workspace'] == space.text.trim();
  String? get agent => d.chat?['agent_id'];
  void update([VoidCallback? f]) {
    if (mounted) {
      setState(f ?? () {});
      d.refresh();
    }
  }

  @override
  void initState() {
    super.initState();
    run(() async {
      final file = File('${d.widget.root}/app/frontend/model_reference.json');
      if (await file.exists())
        references = jsonDecode(await file.readAsString());
      if (widget.tab == 3) await knowledge();
      await getModels();
      if (widget.tab != 3) await knowledge();
      await destinations();
    });
  }

  @override
  void dispose() {
    timer?.cancel();
    releaseTemporary();
    for (final c in [secret, space, model, query]) {
      c.clear();
      c.dispose();
    }
    super.dispose();
  }

  Future<void> run(Future<void> Function() task) async {
    if (busy) return;
    update(() {
      busy = true;
      message = '';
    });
    try {
      await task();
    } catch (e) {
      message = friendly(e);
    } finally {
      update(() => busy = false);
    }
  }

  Future<void> getModels() async {
    inventory = await api.call('models');
    if (!mounted) return;
    update();
    timer?.cancel();
    if (inventory['job']?['running'] == true)
      timer = Timer.periodic(const Duration(seconds: 1), (t) async {
        if (!mounted || busy) return;
        try {
          final job = await api.call('models/download');
          if (!mounted || busy) return;
          if (job?['running'] != true) {
            t.cancel();
            await getModels();
          } else {
            update(() => inventory['job'] = job);
          }
        } catch (e) {
          t.cancel();
          update(() => message = friendly(e));
        }
      });
  }

  Future<void> destinations() async {
    profiles = (await api.call('personal/profiles'))['models'];
    saved = (await api.call('personal/keys'))['saved'];
  }

  Future<void> knowledge() async {
    public = await api.call('knowledge/status?subject=law');
    library = public['library'] ?? {};
    if (agent != null) private = await api.call('agents/$agent/knowledge');
  }

  Future<void> local(String action, Json row) async {
    if (d.locked) throw Problem('请先结束当前请求');
    if (action == 'download' &&
        !await confirm(context, '下载 ${row['label']}？',
            '预计 ${row['gb']} GB，必要时会准备随包的 Ollama。',
            yes: ui('下载'))) return;
    final result = await api.call('models/$action',
        method: action == 'current' ? 'PUT' : 'POST',
        body: {'tag': row['tag']});
    if (action == 'current') {
      d.localModel = result['current'];
      choose(null);
    }
    await getModels();
  }

  void choose(Json? value) {
    final old = d.cloud;
    if (temporary != null && temporary!['handle'] == old?['handle']) {
      temporary = null;
    }
    d.cloud = value;
    d.shareHistory = d.shareEvidence = false;
    if (old?['handle'] != value?['handle']) d.disconnect(old);
    message = value == null ? '已切回本机模型' : '已启用 ${value['name']}';
  }

  void target(String id, [Json? profile]) {
    provider = id;
    region = profile?['region'] ?? areas[id]!.keys.first;
    space.text = profile?['workspace'] ?? '';
    model.text = profile?['model'] ?? defaults[id]!;
    stream = profile?['stream'] ?? true;
    secret.clear();
    models = [];
    releaseTemporary();
    message = '';
  }

  Future<void> refreshReference() async {
    if (!await confirm(context, ui('更新公开价目表？'), ui('将读取服务商的公开资料，不发送密钥或对话。')))
      return;
    references[table] = await api.call('personal/$provider/reference?region=' +
        Uri.encodeQueryComponent(region));
    message = '公开资料已更新，最终费用以服务商为准。';
  }

  Future<void> personal(String action) async {
    if (d.locked) throw Problem('请先结束当前请求');
    if (action == 'local') {
      await api.call('personal/local', method: 'POST');
      choose(null);
      return;
    }
    final key = secret.text.trim();
    final changing = saved.any((s) => matches(s));
    final body = scope;
    if (space.text.startsWith('sk-') ||
        key.isNotEmpty && space.text.contains(key))
      throw Problem('请检查业务空间，勿填入密钥');
    if (action == 'forget' || action == 'save' && changing) {
      if (!await confirm(
          context,
          action == 'forget' ? ui('删除此密钥？') : ui('替换此密钥？'),
          '仅操作当前账号下所选服务商、地域及业务空间的系统凭据。')) return;
    }
    if (action == 'save' || action == 'temporary') {
      if (key.isEmpty) throw Problem('请填写密钥');
      body.addAll({'key': key, 'replace': changing});
      secret.clear();
    } else if (action != 'forget') {
      if (key.isNotEmpty) throw Problem('请先选择临时使用或保存密钥');
      if (matches(temporary)) {
        body['handle'] = temporary!['handle'];
      } else {
        body['saved'] = true;
      }
      if (action != 'models') {
        final id = model.text.trim();
        if (id.isEmpty || id.startsWith('sk-')) throw Problem('请填写有效的模型 ID');
        body.addAll(
            {'model': id, 'stream': stream, 'remember': !matches(temporary)});
      }
      if (action != 'activate' &&
          !await confirm(
              context,
              action == 'models' ? ui('查询服务商目录？') : ui('测试连接并启用？'),
              action == 'models'
                  ? '将访问 $provider 的模型目录，不发送对话。'
                  : '将向 $provider 发送测试短句，可能消耗额度。')) return;
    }
    final result = await api.call('personal/$provider/$action', body: body);
    if (!mounted) return;
    switch (action) {
      case 'temporary':
        releaseTemporary();
        temporary = {'provider': provider, ...scope, ...result};
        message = '临时密钥已就绪，请选择模型并启用。';
      case 'save':
      case 'forget':
        releaseTemporary();
        secret.clear();
        if (matches(d.cloud)) choose(null);
        message = action == 'save' ? '已保存到系统凭据库' : '密钥已删除';
        await destinations();
      case 'models':
        models = result['models'];
      default:
        final usingTemporary = matches(temporary);
        choose({...result as Json, ...scope});
        if (usingTemporary) {
          // Activation replaces the unbound handle. Keep the new one for
          // model changes in this dialog, but leave it active when closing.
          temporary = d.cloud;
        } else {
          await destinations();
        }
    }
  }

  Future<void> upload(bool own) async {
    final path = await pick('file');
    if (path == null) return;
    final f = File(path);
    if (await f.length() > 100 * 1024 * 1024) throw Problem('文件过大，请拆分后上传');
    final result = await api.upload(
        own ? 'agents/$agent/knowledge' : 'knowledge/upload?subject=law',
        f.uri.pathSegments.last,
        await f.readAsBytes());
    message = result['message'] ?? '资料已上传并更新索引';
    await knowledge();
  }

  late int page = widget.tab;
  void switchPage(int index) {
    if (busy || page == index) return;
    FocusScope.of(context).unfocus();
    setState(() {
      page = index;
      message = '';
    });
  }

  Widget button(String title, Future<void> Function() task,
      {bool primary = false}) {
    final tap = busy ? null : () => run(task);
    if (primary) return FilledButton(onPressed: tap, child: Text(ui(title)));
    return OutlinedButton(
        style: title == '删除密钥'
            ? OutlinedButton.styleFrom(foregroundColor: const Color(0xffb53644))
            : null,
        onPressed: tap,
        child: Text(ui(title)));
  }

  Widget toggle(String title, bool value, ValueChanged<bool> change) => InkWell(
      borderRadius: BorderRadius.circular(8),
      onTap: () => update(() => change(!value)),
      child: Row(children: [
        Expanded(child: Text(ui(title))),
        SizedBox(
            width: 45,
            height: 40,
            child: FittedBox(
                child: Switch(
                    value: value,
                    activeTrackColor: brandBlue,
                    inactiveTrackColor: const Color(0xffdfe3eb),
                    inactiveThumbColor: Colors.white,
                    trackOutlineColor:
                        const WidgetStatePropertyAll(Colors.transparent),
                    onChanged: (v) => update(() => change(v)))))
      ]));

  Widget section(String title, {bool first = false, Widget? trailing}) =>
      Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        if (!first) const Divider(height: 33, color: _panelLine),
        Row(children: [
          Expanded(
              child: Text(ui(title),
                  style: const TextStyle(
                      fontSize: 14, fontWeight: FontWeight.w600, color: ink))),
          if (trailing != null) trailing
        ]),
        const SizedBox(height: 8)
      ]);
  Widget content(List<Widget> children) => ListView(
      key: PageStorageKey('settings-$page'),
      padding: const EdgeInsets.symmetric(vertical: 20),
      children: children);

  Widget range(String title, int value, int min, int max, int divisions,
          ValueChanged<int> change) =>
      LayoutBuilder(builder: (_, box) {
        final control = Slider(
            min: min.toDouble(),
            max: max.toDouble(),
            divisions: divisions,
            value: value.toDouble(),
            onChanged: (v) => update(() => change(v.round())));
        final label = Text(ui(title));
        final number = Text('$value',
            style: const TextStyle(
                fontSize: 13, color: brandBlue, fontWeight: FontWeight.w500));
        if (box.maxWidth < 400 * MediaQuery.textScalerOf(context).scale(1)) {
          return Column(children: [
            Row(children: [Expanded(child: label), number]),
            control
          ]);
        }
        return Row(children: [
          Expanded(child: label),
          Expanded(flex: 2, child: control),
          SizedBox(
              width: 58,
              child: Align(alignment: Alignment.centerRight, child: number))
        ]);
      });

  Widget chatOptions() => content([
        section('语言偏好', first: true),
        toggle('英文界面', d.interfaceEnglish, d.setLanguage),
        toggle('英文任务与回答', d.english, (v) => d.english = v),
        section('回答与检索'),
        toggle('参考知识库', d.rag, (v) => d.rag = v),
        toggle('参考法条与案例库', d.library, (v) => d.library = v),
        if (agent != null)
          toggle('允许此助教参考公共资料', d.chat!['use_public_knowledge'],
              (v) => run(() => d.patch({'use_public_knowledge': v}))),
        range('检索片段', d.top, 0, 6, 6, (v) => d.top = v),
        range('回答长度上限', d.tokens, 256, 12288, 47, (v) => d.tokens = v),
        section('个人 API 外发范围'),
        toggle('允许附带历史消息', d.shareHistory, (v) => d.shareHistory = v),
        toggle('允许附带检索片段', d.shareEvidence, (v) => d.shareEvidence = v),
        Text(ui('默认关闭。切换个人模型时重置，发送前会显示范围。'), style: _panelNote)
      ]);
  Widget modelOptions() {
    final job = inventory['job'];
    return content([
      Row(children: [
        const Icon(Icons.check_circle_outline_rounded,
            size: 18, color: brandBlue),
        const SizedBox(width: 8),
        Expanded(
            child: Text('${ui("当前使用")} · ${d.model}',
                style: _panelText.copyWith(fontWeight: FontWeight.w500))),
        if (d.cloud != null) button('切回本机', () => personal('local')),
        icon(Icons.refresh_rounded, ui('刷新模型'),
            busy ? null : () => run(getModels))
      ]),
      if (inventory['notice']?.isNotEmpty == true) Text(inventory['notice']),
      if (job != null) ...[
        Text(job['error'] ?? job['message'] ?? ''),
        if (job['running'] == true)
          LinearProgressIndicator(
              value: (job['total'] ?? 0) > 0
                  ? job['completed'] / job['total']
                  : null)
      ],
      section('可用模型'),
      for (final item in inventory['models'] ?? [])
        ListTile(
            leading: const Icon(Icons.memory_rounded, size: 19),
            title: Text(item['label']),
            subtitle: Text(item['installed']
                ? ui('已安装')
                : (d.interfaceEnglish ? 'About ' : '约 ') + '${item["gb"]} GB'),
            trailing: job?['running'] == true && job['tag'] == item['tag']
                ? job['can_cancel'] == true
                    ? button('取消', () => local('cancel', item))
                    : Text(ui('下载中'))
                : d.cloud == null && item['tag'] == d.localModel
                    ? Text(ui('使用中'),
                        style: _panelText.copyWith(color: brandBlue))
                    : item['installed']
                        ? button('使用', () => local('current', item))
                        : inventory['can_download'] == true &&
                                job?['running'] != true
                            ? button('下载', () => local('download', item))
                            : null),
      const Divider(height: 28, color: _panelLine),
      ListTile(
          leading: const Icon(Icons.key_outlined, size: 18),
          title: Text(ui('模型与密钥')),
          trailing: const Icon(Icons.chevron_right_rounded, size: 18),
          onTap: () => switchPage(2))
    ]);
  }

  Widget apiOptions() {
    final free = prices.keys.where((id) => prices[id] == 'free').firstOrNull;
    String price(String id) => ui(const {
          'free': '列为免费，有调用限制',
          'trial': '可能有试用额度',
          'metered': '按量计费'
        }[prices[id]] ??
        '费用待核实');
    return content([
      if (d.cloud != null) ...[
        Row(children: [
          const Icon(Icons.check_circle_outline_rounded,
              size: 18, color: brandBlue),
          const SizedBox(width: 8),
          Expanded(child: Text(d.model)),
          button('切回本机', () => personal('local'))
        ]),
        gap
      ],
      if (profiles.isNotEmpty || saved.isNotEmpty)
        section('已保存的配置', first: true),
      for (final item in profiles)
        ListTile(
            title: Text('${item['label']} · ${item['model']}'),
            onTap: () => update(() => target(item['provider'], item))),
      if (saved.isNotEmpty)
        Wrap(spacing: 6, children: [
          for (final s in saved)
            ActionChip(
                label:
                    Text('${s["provider"]} ${s["region"]} ${s["workspace"]}'),
                onPressed: () => update(() => target(s['provider'], s)))
        ]),
      section('服务商与密钥', first: profiles.isEmpty && saved.isEmpty),
      Wrap(spacing: 6, children: [
        for (final e
            in {'deepseek': 'DeepSeek', 'qwen': '千问', 'glm': '智谱 GLM'}.entries)
          ChoiceChip(
              label: Text(ui(e.value)),
              selected: provider == e.key,
              onSelected: (_) => update(() => target(e.key)))
      ]),
      gap,
      if (provider != 'deepseek') ...[
        DropdownButtonFormField<String>(
            key: ValueKey('$provider-$region'),
            initialValue: region,
            isExpanded: true,
            dropdownColor: Colors.white,
            borderRadius: BorderRadius.circular(10),
            items: [
              for (final e in areas[provider]!.entries)
                DropdownMenuItem(value: e.key, child: Text(ui(e.value)))
            ],
            onChanged: (s) => update(() {
                  region = s!;
                  releaseTemporary();
                  secret.clear();
                  models = [];
                })),
        gap
      ],
      if (provider == 'qwen') ...[
        TextField(
            controller: space,
            decoration: InputDecoration(labelText: ui('业务空间 ID（可选）'))),
        gap
      ],
      TextField(
          controller: secret,
          obscureText: true,
          autocorrect: false,
          enableSuggestions: false,
          decoration: InputDecoration(labelText: ui('API 密钥'))),
      gap,
      Wrap(spacing: 6, children: [
        button('临时使用', () => personal('temporary')),
        button('保存到系统', () => personal('save')),
        button('删除密钥', () => personal('forget'))
      ]),
      section('模型配置'),
      const SizedBox(height: 6),
      TextField(
          controller: model,
          decoration: InputDecoration(labelText: ui('模型 ID'))),
      if (models.isNotEmpty || prices.isNotEmpty) ...[
        gap,
        InputDecorator(
            decoration: const InputDecoration(
                contentPadding:
                    EdgeInsets.symmetric(horizontal: 13, vertical: 9)),
            child: DropdownButtonHideUnderline(
                child: DropdownButton<String>(
                    isDense: true,
                    dropdownColor: Colors.white,
                    borderRadius: BorderRadius.circular(10),
                    style: _panelText,
                    hint: Text(ui('从目录或公开参考表选择')),
                    isExpanded: true,
                    items: [
                      for (final id in {...models, ...prices.keys})
                        DropdownMenuItem<String>(
                            value: id,
                            child: Text('$id · ${price(id)}',
                                overflow: TextOverflow.ellipsis))
                    ],
                    onChanged: (v) => model.text = v!)))
      ],
      const SizedBox(height: 6),
      ValueListenableBuilder<TextEditingValue>(
          valueListenable: model,
          builder: (context, value, child) {
            final id = value.text.trim();
            return Wrap(
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  Text(price(id), style: _panelNote),
                  if (free != null && prices[id] != 'free')
                    TextButton(
                        onPressed: () => model.text = free,
                        child:
                            Text(d.interfaceEnglish ? 'Use $free' : '填入 $free'))
                ]);
          }),
      toggle('流式输出', stream, (v) => stream = v),
      Wrap(spacing: 6, children: [
        button('查询目录', () => personal('models')),
        button('更新公开参考', refreshReference),
        button('测试并启用', () => personal('connect'), primary: true),
        button('直接启用', () => personal('activate'))
      ])
    ]);
  }

  Widget sources(bool own) {
    final data = own ? private : public;
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      section(own ? '助教专属资料' : '公共知识库',
          trailing: own || d.widget.user['role'] == 'admin'
              ? button('上传文件', () => upload(own))
              : null),
      Text(d.interfaceEnglish
          ? '${data['file_count'] ?? 0} files · ${data['chunk_count'] ?? 0} indexed passages'
          : '${data['file_count'] ?? 0} 份资料 · ${data['chunk_count'] ?? 0} 个索引片段'),
      for (final name in data['sources'] ?? [])
        ListTile(
            title: Text(name),
            trailing: own
                ? icon(
                    Icons.delete_outline,
                    ui('删除资料'),
                    () => run(() async {
                          if (await confirm(context, ui('删除专属资料？'), name)) {
                            await api.call(
                                'agents/$agent/knowledge?filename=${Uri.encodeQueryComponent(name)}',
                                method: 'DELETE');
                            await knowledge();
                          }
                        }))
                : null),
    ]);
  }

  Future<void> lookUp() async {
    if (query.text.trim().isEmpty) return;
    final result = await api
        .call('knowledge/library/search', body: {'query': query.text.trim()});
    rows = result['evidence'];
    message = result['notice'] ?? '';
    library = result['library'];
  }

  Widget documents() => content([
        section(d.interfaceEnglish ? 'Chinese laws and cases' : '中国法律与案例',
            first: true),
        const SizedBox(height: 6),
        Row(children: [
          Expanded(
              child: TextField(
                  controller: query,
                  onSubmitted: (_) => run(lookUp),
                  decoration: InputDecoration(
                      prefixIcon: const Icon(Icons.search, size: 18),
                      hintText: ui('法条、案例关键词')))),
          const SizedBox(width: 10),
          button('检索原文', lookUp, primary: true)
        ]),
        const SizedBox(height: 8),
        toggle(
            '允许在线获取法条和案例',
            library['online'] == true,
            (v) => run(() async {
                  library = await api.call('knowledge/library',
                      method: 'PUT', body: {'online': v});
                })),
        Row(children: [
          Expanded(
              child: Text(
                  d.interfaceEnglish
                      ? 'Documents ${library["titles"] ?? 0} · Cached ${library["count"] ?? 0}'
                      : '目录 ${library["titles"] ?? 0} 份 · 已缓存 ${library["count"] ?? 0} 份',
                  style: _panelNote)),
          button('清除缓存', () async {
            if (await confirm(context, ui('清除缓存？'), ui('保留上传资料及历史消息。')))
              library =
                  await api.call('knowledge/library/cache', method: 'DELETE');
          })
        ]),
        const SizedBox(height: 6),
        Text(
            d.interfaceEnglish
                ? 'With downloads off, installed cases and cached documents remain available. Verify third-party Chinese Law Dataset citations against official sources.'
                : '关闭下载后仍可查阅内置案例和缓存文档。Chinese Law Dataset 为第三方整理，引用前请到国家法律法规数据库或最高人民法院官网核实。',
            style: const TextStyle(color: muted, fontSize: 12)),
        evidence(rows),
        sources(false),
        if (agent != null) sources(true),
        gap,
        if (d.widget.user['role'] != 'admin')
          Text(
              d.interfaceEnglish
                  ? 'Students can view shared documents. Only administrators can upload to the shared library.'
                  : '学员可查看公共资料，公共知识库由管理员上传。',
              style: _panelNote),
        Text(
            d.interfaceEnglish
                ? 'TXT, MD, CSV, PDF, PPT and PPTX. Scanned documents require local OCR. Redact personal information before uploading.'
                : '支持 TXT、MD、CSV、PDF、PPT、PPTX。扫描件识别取决于本机 OCR 环境。上传前请隐去个人信息。',
            style: _panelNote)
      ]);
  @override
  Widget build(BuildContext context) => PopScope(
      canPop: !busy,
      child: SettingsPanel(
          page: page,
          select: switchPage,
          ui: ui,
          busy: busy,
          message: message,
          child: [chatOptions, modelOptions, apiOptions, documents][page]()));
}
