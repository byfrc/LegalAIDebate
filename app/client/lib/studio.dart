part of 'desktop.dart';

const _modes = {
  'chat': '纯对话',
  'grading': '答题批改',
  'case': '案例分析',
  'debate': '辩论对练',
  'compare': '双栏对照',
  'explain': '双栏讲解',
  'custom': '自定义工作台'
};
const _scopes = {
  'auto': '自动判断',
  'style': '外观',
  'layout': '布局',
  'content': '文案',
  'interaction': '交互脚本',
  'rules': '助教指令',
  'page': '综合修改'
};
const _planFields = {
  'title': '助教名称',
  'audience': '适用对象',
  'goal': '学习目标',
  'materials': '输入材料',
  'steps': '学习步骤',
  'feedback': '反馈方式',
  'result': '预期成果'
};
const _fields = {
  'name': '助教名称',
  'description': '简介',
  'role': '角色',
  'instructions': '助教指令',
  'response_style': '回答风格'
};

class AgentStudio extends StatefulWidget {
  final _DeskState desk;
  final Json? agent, spec, progress, baseVersion;
  final bool previewOnly;
  final String? progressId;
  const AgentStudio(
      {required this.desk,
      this.agent,
      this.baseVersion,
      this.previewOnly = false,
      this.spec,
      this.progressId,
      this.progress});
  @override
  State<AgentStudio> createState() => _StudioState();
}

class _StudioState extends State<AgentStudio> {
  String ui(String label) => widget.desk.ui(label);
  late final store = AgentStore(widget.desk.api);
  Api get api => store.api;
  late final sandbox = LiveWorkspace(widget.desk.widget.root, api);
  final timeline = StudioHistory();
  final dialogue = <({String text, bool user})>[];
  String? originTitle;
  final promptFocus = FocusNode();
  final dialogueEnd = GlobalKey();
  bool get hasConfig => (spec['name'] ?? '').toString().trim().isNotEmpty;
  void say(String text, {bool user = false}) {
    if (text.trim().isNotEmpty)
      update(() => dialogue.add((text: text, user: user)));
  }

  final sourceKey = GlobalKey<StudioSourceState>();
  Json? sourceIssue;
  void locateIssue() {
    final issue = sourceIssue;
    if (issue == null || !hasPage) return;
    update(() {
      path = issue['file'];
      tab = 2;
    });
    WidgetsBinding.instance.addPostFrameCallback((_) {
      sourceKey.currentState?.jump(issue['line'] ?? 1, issue['column'] ?? 1);
    });
  }

  final prompt = TextEditingController(), question = TextEditingController();
  final trial = <Json>[], images = <Json>[];
  final protected = <String>{};
  late final bool cloud = widget.desk.cloud != null;
  late int repairs = cloud ? 0 : 3;
  Json? agent, plan, previewPage, recovery, guidance;
  String? draftContent;
  VoidCallback? cancelRequest;
  String stageLabel = '', lastIssue = '';
  bool instructionsReady = false;
  bool get missingFields =>
      (page?['data_fields'] as List? ?? const []).isEmpty &&
      (page?['capabilities'] ?? page?['actions'] ?? const [])
          .any((item) => _recordKinds.contains(item['kind']));
  bool get blocked =>
      missingFields ||
      checks.any((c) => c['status'] == 'unmet') ||
      missingCapabilities(page).isNotEmpty;
  final verified = <String>{};

  Json spec = {
    'name': '',
    'role': '法学学习助教',
    'description': '',
    'instructions': '',
    'response_style': '',
    'workflow': [],
    'use_public_knowledge_default': false
  };
  List checks = [], warnings = [];
  bool newReferences = false;
  int tab = 0, epoch = 0, calls = 0, turns = 0;
  String message = '', scope = 'auto', path = 'index.html', summary = '手工编辑';
  bool busy = false,
      dirty = false,
      failed = false,
      changed = false,
      started = false,
      planPending = false,
      explicitCustom = false;
  bool get hasPage => spec['workspace'] != null;
  Json? get page => spec['workspace'];
  List get requirements => plan?['requirements'] ?? [];
  WebviewController? web;
  @override
  void initState() {
    super.initState();
    agent = widget.agent;
    if (widget.progress != null) {
      timeline.load(widget.progressId!, widget.progress!);
      restore(timeline.cursor);
      if (widget.progress!['missing_background'] == true)
        message = '背景图已失效，请重新添加。';
    } else if (widget.spec != null) {
      spec = cloneMap(widget.spec!);
      if (agent?['current_draft_version_id'] != null &&
          (widget.baseVersion == null ||
              widget.baseVersion?['version_id'] ==
                  agent?['current_draft_version_id']))
        draftContent = jsonEncode(spec);
      if (widget.baseVersion != null) {
        originTitle = 'v${widget.baseVersion!['version_number']}';
        message = '以 $originTitle 为基础编辑，保存将生成新草稿。';
      }
      if (widget.previewOnly) {
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (mounted)
            run(() async {
              final issue = await probe(page!);
              if (issue.isNotEmpty) throw Problem(issue['message'] ?? '请检查页面');
              message = '仅模拟操作，未写入会话。';
            });
        });
        return;
      }
      tab = 1;
      record('打开已有版本');
    } else {
      tab = 5;
      run(() async {
        final data = await api
            .call('agents/teaching/plan', body: {'manual': true, 'prompt': ''});
        plan = data['plan'];
        epoch++;
      });
    }
  }

  @override
  void dispose() {
    cancelRequest?.call();
    sandbox.close();
    if (Platform.isMacOS && started) native.invokeMethod('discardPreview');
    web?.dispose();
    promptFocus.dispose();
    prompt.dispose();
    question.dispose();
    super.dispose();
  }

  void update([VoidCallback? change]) {
    if (mounted) setState(change ?? () {});
  }

  void info(String s) => update(() => message = s);
  Future<void> run(Future<void> Function() job) async {
    if (!mounted || busy) return;
    update(() {
      busy = true;
      stageLabel = '';
      sourceIssue = null;
      message = '';
      failed = false;
    });
    try {
      await job();
    } catch (e) {
      message = friendly(e);
      failed = true;
      lastIssue = stageLabel.isEmpty
          ? message
          : '${const {
              "version": "修改版本",
              "refine": "修改助教配置",
              "plan": "教学方案",
              "base": "助教指令",
              "page": "生成页面",
              "patch": "修改工作台",
              "test": "隔离检查",
              "trial": "试聊"
            }[stageLabel]} · $message';
    } finally {
      update(() => busy = false);
      if (tab == 5 && dialogue.isNotEmpty)
        WidgetsBinding.instance.addPostFrameCallback((_) {
          final target = dialogueEnd.currentContext;
          if (target != null) Scrollable.ensureVisible(target, alignment: 1);
        });
    }
  }

  void checkOpen() {
    if (!mounted || !widget.desk.mounted) throw Problem('制作页已关闭');
  }

  void edited({bool scheme = false}) {
    sourceIssue = null;
    dirty = true;
    verified.clear();
    failed = false;
    message = '';
    recovery = null;
    if (scheme) planPending = true;
    checks = [];
    warnings = [];
  }

  void record(String request) {
    final entry = <String, dynamic>{
      'request': request,
      'plan': plan,
      'result': {
        'spec': spec,
        'summary': summary,
        'model_used': widget.desk.model,
        'warnings': warnings,
        'assumptions': [],
        'limitations': plan?['limitations'] ?? [],
        'changed_files': [],
        'requirement_checks': checks
      }
    };
    if (timeline.cursor >= 0) {
      final last = timeline.selected;
      if (jsonEncode(last['result']['spec']) == jsonEncode(spec) &&
          jsonEncode(last['plan']) == jsonEncode(plan) &&
          jsonEncode(last['result']['requirement_checks'] ?? []) ==
              jsonEncode(checks)) return;
    }
    timeline.push(entry);
  }

  void restore(int i) {
    discardPage();
    sourceIssue = null;
    timeline.cursor = i;
    final entry = timeline.selected;
    final r = entry['result'];
    spec = r['spec'];
    plan = entry['plan'];
    summary = r['summary'];
    checks = r['requirement_checks'] ?? [];
    warnings = r['warnings'] ?? [];
    dirty = true;
    planPending = false;
    tab = 1;
    epoch++;
    recovery = null;
    guidance = null;
    trial.clear();
    verified.clear();
    verified.addAll(checks
        .where((c) => c['status'] == 'verified' && c['evidence'] == '已手动试用并核对')
        .map<String>((c) => c['request'] as String));
    prompt.clear();
    explicitCustom = plan?['mode'] == 'custom';
    info('已载入第 ${i + 1} 步 · ${entry["request"]}');
  }

  Future<bool> allow(String title, String text) async {
    checkOpen();
    final yes = await confirm(context, title, text);
    checkOpen();
    return yes;
  }

  Future<void> close() async {
    if (busy) return;
    if ((dirty ||
            prompt.text.isNotEmpty ||
            question.text.isNotEmpty ||
            images.isNotEmpty) &&
        !await allow('退出制作？', '未保存的更改与试聊将被清空。可先保存草稿或制作记录。')) return;
    if (mounted) Navigator.pop(context, changed);
  }

  Future<Json> request(String stage, Json data,
      {bool model = true, String? endpoint}) async {
    checkOpen();
    final ids = stage == 'trial' || !model
        ? <String>[]
        : images.map((e) => e['id'] as String).toList();
    Json? route;
    if (model && cloud) {
      final history =
          stage == 'trial' && trial.isNotEmpty && widget.desk.shareHistory;
      final content = {
        'refine': '修改要求和当前助教配置',
        'version': '修改要求和选定版本的完整配置与页面源码',
        'plan': '要求和教学方案',
        'page': '要求、教学方案及待修复文件',
        'patch': '修改要求、当前配置和源码',
        'trial': '助教指令与试聊输入'
      }[stage];
      if (!await allow('使用个人 API？',
          '将向 ${widget.desk.model} 发送$content${history ? "及试聊历史" : ""}${ids.isEmpty ? "" : "、${ids.length} 张图片"}，可能产生费用。只允许本次请求。'))
        throw Problem('已取消，输入已保留。');
      route = {
        ...widget.desk.options(evidence: false)!,
        'images': ids.isNotEmpty,
        'history': history
      };
    }
    if (model) calls++;
    stageLabel = stage;
    info('正在${const {
      "refine": "修改助教配置",
      "version": "生成版本修改预览",
      "plan": "整理方案",
      "base": "生成指令",
      "page": "构建工作台",
      "patch": "修改当前页",
      "trial": "试聊"
    }[stage]}…');
    final client = directClient();
    bool cancelled = false;
    if (model)
      update(() => cancelRequest = () {
            cancelled = true;
            client.close();
          });
    try {
      final result = await api.call(endpoint ?? 'agents/teaching/$stage',
          client: client,
          body: {
            ...data,
            if (stage != 'trial') 'image_ids': ids,
            'cloud': route
          });
      checkOpen();
      if (cancelled) throw Problem('已停止等待');
      return result;
    } catch (e) {
      if (cancelled) throw Problem('已停止等待，保留上次结果。已经发出的请求仍可能计费。');
      rethrow;
    } finally {
      client.close();
      update(() => cancelRequest = null);
    }
  }

  Future<void> design({bool direct = false}) async {
    if (prompt.text.trim().isEmpty && images.isEmpty)
      throw Problem('请先输入制作要求或添加参考图');
    final text = prompt.text.runes.toList();
    final r = await request('plan', {
      'prompt': String.fromCharCodes(text.take(4000)),
      'guided': true,
      'direct': direct,
      'turns': turns,
      // The initial blank form is not a confirmed plan. Passing it skips
      // the first guided question and can override the selected study mode.
      'previous': planPending || hasConfig || turns > 0 ? plan : null
    });
    final Json next = r['plan'];
    if (explicitCustom) next['mode'] = 'custom';
    edited(scheme: true);
    plan = next;
    guidance = r['guidance'];
    epoch++;
    if (guidance?['ask'] == true) turns++;
    newReferences = false;
    lastIssue = '';
    message = guidance?['message'] ?? '请核对方案，然后生成助教。';
    prompt.text = String.fromCharCodes(text.skip(4000));
    if (prompt.text.isNotEmpty) message = '已处理前 4000 字，剩余内容保留在输入框，请继续整理。';
  }

  Future<void> attach({bool background = false}) async {
    if (background) {
      final path = await pick('file');
      if (path != null) await attachPath(path, background: true);
      return;
    }
    final paths = await pickImages();
    if (images.length + paths.length > 4) throw Problem('最多上传四张参考图');
    for (final path in paths) {
      await attachPath(path);
    }
  }

  Future<void> attachPath(String path, {bool background = false}) async {
    final f = File(path);
    if (await f.length() > 8388608) throw Problem('单张图片最大 8 MB');
    await uploadImage(f.uri.pathSegments.last, await f.readAsBytes(),
        background: background);
  }

  Future<void> uploadImage(String name, Uint8List bytes,
      {bool background = false}) async {
    checkOpen();
    if (!background && images.length >= 4) throw Problem('最多上传四张参考图');
    if (bytes.length > 8388608) throw Problem('单张图片最大 8 MB');
    recovery = null;
    final image = await api.upload('images?purpose=agent', name, bytes);
    checkOpen();
    if (background) {
      page!['background_image_id'] = image['image_id'];
      edited();
    } else {
      images.add({'name': name, 'id': image['image_id']});
      newReferences = true;
    }
  }

  Future<void> tryChat() async {
    if (question.text.trim().isEmpty) throw Problem('请输入试聊问题');
    final data = await request('trial', {
      'prompt': question.text,
      'history': trial.reversed.take(4).toList().reversed.toList(),
      for (final key in ['instructions', 'role', 'response_style'])
        key: spec[key] ?? ''
    });
    trial.add({'user': question.text, 'assistant': data['text']});
    question.clear();
    message = '试聊未写入正式会话';
  }

  Future<Json> probe(Json candidate,
      {String? area, Json? previous, List? criteria}) async {
    checkOpen();
    stageLabel = 'test';
    info('正在隔离预览并检查 390 px 窄屏布局…');
    if (!started) {
      await sandbox.start();
      started = true;
      if (!mounted) {
        await sandbox.close();
        throw Problem('已关闭');
      }
    }
    final params = <String, dynamic>{
      'previous': previous,
      'scope': area,
      'requirements': criteria ?? checks,
      'custom': plan == null || plan?['mode'] == 'custom'
    };
    Json withoutCSS(Json value) {
      final copy = cloneMap(value);
      setSource(copy, 'styles.css', '');
      return copy;
    }

    var reused = false;
    if (previewPage != null &&
        jsonEncode(withoutCSS(previewPage!)) ==
            jsonEncode(withoutCSS(candidate)) &&
        sourceOf(previewPage!, 'styles.css') !=
            sourceOf(candidate, 'styles.css')) {
      sandbox.resetProbe();
      if (Platform.isMacOS) {
        reused = await native.invokeMethod<bool>(
                'previewStyle', {'page': candidate, 'checks': params}) ??
            false;
      } else if (web != null) {
        await web!.executeScript(
            'void window.refreshPreviewStyle(${jsonEncode(candidate)},${jsonEncode(params)})');
        reused = true;
      }
    }
    if (!reused) {
      final url = sandbox.preview(candidate, params);
      if (Platform.isMacOS) {
        await native.invokeMethod('preview', url);
      } else {
        if (web == null) {
          final view = WebviewController();
          await view.initialize();
          await view.setPopupWindowPolicy(WebviewPopupWindowPolicy.deny);
          if (!mounted) {
            await view.dispose();
            throw Problem('已关闭');
          }
          update(() => web = view);
        }
        await web!.loadUrl(url);
      }
    }
    final issue = await sandbox.outcome;
    checkOpen();
    previewPage = issue.isEmpty ? cloneMap(candidate) : null;
    return issue;
  }

  Future<Json> generate(String stage, Json original,
      {bool model = true}) async {
    final seen = <String>{}, watch = Stopwatch()..start();
    var body = cloneMap(original);
    for (int round = 0;; round++) {
      Json issue;
      try {
        final result = await request(stage, {...body, 'repair_round': round},
            model: model);
        final Json? candidate = result['spec']['workspace'];
        if (candidate == null || result['scope'] == 'rules') return result;
        if (stage == 'patch') {
          for (final path in protected) {
            if (sourceOf(candidate, path) != sourceOf(page!, path))
              throw Problem('已停止修改，受保护的 $path 发生变化。');
          }
        }
        issue = await probe(candidate,
            area: result['scope'],
            previous: stage == 'patch' ? page : null,
            criteria: result['requirement_checks'] ?? []);
        if (issue.isEmpty) return result;
        if (stage == 'page' && model && issue['file'] != null)
          recovery = {
            'targets': [issue['file']],
            'probe': {
              'workspace': candidate,
              'issue': issue['probe'],
              'line': issue['line'],
              'column': issue['column']
            }
          };
      } on Problem catch (e) {
        if (e.diagnostic == null) rethrow;
        issue = e.diagnostic!;
        if (stage == 'page') {
          recovery = issue['recovery'];
          if (recovery == null || recovery!['targets'].isEmpty) rethrow;
        } else if (![
          'interaction',
          'binding',
          'markup',
          'script.syntax_error',
          'patch',
          'format'
        ].contains(issue['code'])) {
          rethrow;
        }
      }
      final key = [
        issue['file'],
        issue['reason'] ?? issue['code'],
        issue['line'],
        issue['column']
      ].join('/');
      final description = [
        issue['message'],
        issue['suggestion'],
        issue['file'],
        issue['line'],
        issue['column'],
        issue['diagnostic']
      ].nonNulls.join(' · ');
      if (!model ||
          (stage == 'patch' &&
              issue['code'] == 'patch' &&
              issue['file'] == null &&
              issue['probe'] == null) ||
          issue['probe'] == 'timeout' ||
          round >= (repairs < 0 ? 3 : repairs) ||
          !seen.add(key) ||
          watch.elapsed.inMinutes >= 5) throw Problem(description);
      if (stage == 'patch') {
        body['repair_issue'] = issue['probe'] ??
            ({'styles.css': 'style', 'index.html': 'empty'}[issue['file']] ??
                'script');
      } else {
        if (recovery == null) throw Problem(description);
        body['resume'] = recovery!['token'];
        body['probe'] = recovery!['probe'];
      }
      if (repairs < 0 && !await allow('追加第 ${round + 1} 次修复？', description))
        throw Problem(description);
      if (watch.elapsed.inMinutes >= 5) throw Problem('修复已超时。$description');
    }
  }

  Future<void> buildPlan({bool resume = false, bool confirmed = false}) async {
    if (plan == null) throw Problem('请先填写方案');
    if (prompt.text.trim().isNotEmpty)
      throw Problem('输入框里还有待处理的要求。请先整理方案或清空输入。');
    if (!resume && hasPage && !planPending && dirty) record('重新设计前的配置');
    if (!resume &&
        !confirmed &&
        hasPage &&
        (protected.isNotEmpty ||
            !await allow('重新设计工作台？', '将按方案重新设计，当前配置可从制作步骤恢复。'))) {
      if (protected.isNotEmpty) throw Problem('重新设计前请先解除文件保护。');
      return;
    }
    final mode = plan!['mode'];
    final body = <String, dynamic>{'plan': plan, 'prompt': prompt.text};
    if (!resume) recovery = null;
    final base = await request('base', body, model: false);
    instructionsReady = true;
    if (!hasConfig) {
      spec = base['spec'];
      epoch++;
      dirty = true;
    }
    if (resume && recovery != null) {
      body['resume'] = recovery!['token'];
      body['probe'] = recovery!['probe'];
    }
    final result = mode == 'chat'
        ? base
        : await generate('page', body, model: mode == 'custom');
    if (mode != 'chat' && result['spec']['workspace'] == null)
      throw Problem('未生成工作台，请重试，或主动选择其他模式。');
    final original = dialogue.where((e) => e.user).lastOrNull?.text;
    accept(
        result,
        tab == 5 && original != null
            ? String.fromCharCodes(original.runes.take(4000))
            : '按方案生成');
  }

  void accept(Json result, String request) {
    verified.clear();
    lastIssue = '';
    spec = result['spec'];
    if (!hasPage) discardPage();
    summary = result['summary'];
    checks = result['requirement_checks'] ?? [];
    warnings = result['warnings'] ?? [];
    record(request);
    recovery = null;
    guidance = null;
    trial.clear();
    images.clear();
    newReferences = false;
    prompt.clear();
    epoch++;
    tab = 1;
    dirty = true;
    planPending = false;
    message = summary;
  }

  void discardPage() {
    if (!started) return;
    sandbox.revoke();
    if (Platform.isMacOS) native.invokeMethod('discardPreview');
    web?.dispose();
    web = null;
    previewPage = null;
  }

  Future<void> patch() async {
    if (prompt.text.trim().isEmpty && images.isEmpty)
      throw Problem('请填写修改要求或添加参考图');
    if (prompt.text.runes.length > 4000) throw Problem('本次修改超过 4000 字，请拆分提交。');
    if (!hasPage) {
      final result =
          await request('refine', {'prompt': prompt.text, 'spec': spec});
      await reviewChanges(spec, result);
      return;
    }
    final result = await generate('patch', {
      'prompt': prompt.text,
      'spec': spec,
      'scope': scope,
      'protected_files': protected.toList(),
      'requirements': requirements
    });
    await reviewChanges(spec, result);
  }

  Future<void> validate({bool preview = false}) async {
    if (spec['name'].toString().trim().isEmpty) throw Problem('请填写助教名称');
    if (missingFields) throw Problem('记录操作需要至少一个数据字段。请到「源码 → 数据字段」添加。');
    final dynamic data;
    try {
      data = await api.call('agents/teaching/check',
          body: {'spec': spec, 'requirements': requirements});
    } on Problem catch (e) {
      // Only offer a link for the currently edited document. A failed AI
      // candidate may refer to an entirely different source.
      if (hasPage && sourceKeys.containsKey(e.diagnostic?['file']))
        sourceIssue = e.diagnostic;
      rethrow;
    }
    checkOpen();
    checks = data['requirement_checks'];
    warnings = data['warnings'];
    for (final item in checks) {
      if (item['status'] == 'pending' && verified.contains(item['request'])) {
        item['status'] = 'verified';
        item['evidence'] = '已手动试用并核对';
      }
    }
    if (preview && hasPage) {
      final issue = await probe(page!);
      if (issue.isNotEmpty && sourceKeys.containsKey(issue['file']))
        sourceIssue = issue;
      if (issue.isNotEmpty)
        throw Problem([
          issue['message'],
          issue['file'],
          issue['line'],
          issue['column'],
          issue['suggestion'],
          issue['diagnostic']
        ].nonNulls.join(' · '));
    }
    if (preview) lastIssue = '';
    message = blocked
        ? '有未满足的要求，请在检查与试聊中查看。'
        : hasPage
            ? (preview ? '隔离检查通过，请在模拟预览中试用关键操作。' : '配置格式通过，尚未运行预览。')
            : '对话配置检查通过。';
  }

  Future<void> persist(
      {bool publish = false, bool progress = false, bool copy = false}) async {
    if (planPending) throw Problem('教学方案有待实现的修改，请先按方案生成。');
    if ((publish || progress) && prompt.text.trim().isNotEmpty)
      throw Problem('还有待发送的要求，请先应用或清空输入。');
    await validate(preview: publish);
    if (publish) {
      if (blocked) throw Problem('存在未满足的要求或尚未接通的能力，请先修改。');
      if (!await allow(
          '发布“${spec["name"]}”？', '请确认已经试用关键流程。新会话将使用此版本，旧会话继续使用原快照。')) return;
    }
    record('手工修改');
    if (progress) {
      await timeline.save(api, copy: copy, origin: agent);
      message = '制作记录已保存，可从助教库继续。';
    } else {
      if (draftContent != jsonEncode(spec) ||
          agent?['current_draft_version_id'] == null) {
        agent = await store.draft(agent, spec,
            sourceProgress: timeline.imported ? timeline.key : null);
        draftContent = jsonEncode(spec);
        originTitle = null;
      }
      checkOpen();
      if (publish) {
        agent = await store.publish(agent!);
        draftContent = null;
        message = '已发布 v${agent!["published_version_number"]}';
      } else
        message = '草稿已保存，尚未发布。';
    }
    dirty = false;
    changed = true;
  }

  Widget button(String title, Future<void> Function() task,
          {bool primary = false}) =>
      primary
          ? FilledButton(
              onPressed: busy ? null : () => run(task), child: Text(ui(title)))
          : OutlinedButton(
              onPressed: busy ? null : () => run(task), child: Text(ui(title)));
  Widget field(Json data, String key, String label,
          {int lines = 1, bool scheme = false}) =>
      Padding(
          padding: const EdgeInsets.only(top: 14),
          child: TextFormField(
              key: ValueKey('$epoch-$key'),
              initialValue: data[key] ?? '',
              minLines: lines,
              maxLines: lines == 1 ? 1 : lines + 6,
              decoration: InputDecoration(labelText: ui(label)),
              onChanged: (s) {
                data[key] = s;
                edited(scheme: scheme);
              }));
  Widget toolbar(List<Widget> children) => Wrap(
      spacing: 8,
      runSpacing: 6,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: children);
  Future<void> pasteReference({bool allowText = false}) async {
    final bytes = await Pasteboard.image;
    checkOpen();
    if (bytes != null) {
      await uploadImage('粘贴.png', bytes);
    }
    if (allowText) {
      final text = (await Clipboard.getData(Clipboard.kTextPlain))?.text;
      checkOpen();
      if (text == null) return;
      final selection = prompt.selection;
      final start = selection.isValid ? selection.start : prompt.text.length;
      prompt.value = TextEditingValue(
          text: prompt.text.replaceRange(
              start, selection.isValid ? selection.end : start, text),
          selection: TextSelection.collapsed(offset: start + text.length));
      recovery = null;
    } else if (bytes == null) {
      throw Problem('剪贴板中没有图片。');
    }
  }

  Widget promptBox(String hint, {bool compact = false}) => DropTarget(
      onDragDone: (details) {
        if (busy || ModalRoute.of(context)?.isCurrent != true) return;
        run(() async {
          if (images.length + details.files.length > 4)
            throw Problem('最多上传四张参考图');
          for (final file in details.files) {
            await attachPath(file.path);
          }
        });
      },
      child: CallbackShortcuts(
          bindings: {
            SingleActivator(LogicalKeyboardKey.keyV,
                    meta: Platform.isMacOS, control: !Platform.isMacOS):
                () => run(() => pasteReference(allowText: true))
          },
          child:
              Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            TextField(
                controller: prompt,
                readOnly: busy,
                focusNode: promptFocus,
                minLines: 2,
                maxLines: compact ? 4 : 6,
                decoration: compact
                    ? InputDecoration(
                        hintText: hint,
                        border: InputBorder.none,
                        enabledBorder: InputBorder.none,
                        focusedBorder: InputBorder.none,
                        isCollapsed: true)
                    : InputDecoration(hintText: hint),
                onChanged: (_) => recovery = null),
            ValueListenableBuilder<TextEditingValue>(
                valueListenable: prompt,
                builder: (ctx, value, child) {
                  final n = value.text.runes.length;
                  if (compact && n < 3600) return const SizedBox.shrink();
                  return Align(
                      alignment: Alignment.centerRight,
                      child: Text(
                          n <= 4000
                              ? '$n / 4000'
                              : hasConfig && !planPending
                                  ? '$n · 请分次修改'
                                  : '$n · 本次处理前 4000 字，剩余 ${n - 4000} 字保留在输入框',
                          style: TextStyle(
                              fontSize: 12,
                              color: n > 4000 ? Colors.red : muted)));
                }),
            toolbar([
              if (!compact)
                TextButton.icon(
                    onPressed: busy ? null : () => run(() => attach()),
                    icon: const Icon(Icons.add_photo_alternate_outlined),
                    label: Text(ui('参考图'))),
              if (!compact)
                TextButton.icon(
                    onPressed: busy ? null : () => run(pasteReference),
                    icon: const Icon(Icons.content_paste),
                    label: Text(ui('粘贴图片'))),
              for (final image in images)
                InputChip(
                    label: Text(image['name'],
                        maxLines: 1, overflow: TextOverflow.ellipsis),
                    onDeleted: busy
                        ? null
                        : () => update(() {
                              images.remove(image);
                              recovery = null;
                            }))
            ]),
          ])));
  Widget repairOptions() => DropdownButtonFormField<int>(
      initialValue: repairs,
      decoration: InputDecoration(labelText: ui('检查失败时自动追加修复')),
      items: [
        for (final e in {
          0: ui('不追加'),
          1: ui('最多 1 次'),
          3: ui('最多 3 次'),
          -1: ui('逐次询问（最多 3 次）')
        }.entries)
          DropdownMenuItem(value: e.key, child: Text(ui(e.value)))
      ],
      onChanged: (v) => update(() => repairs = v!));
  Widget planEditor() {
    final p = plan;
    if (p == null)
      return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        const Text('当前版本没有保存教学方案。可在配置中直接编辑，或新建方案重新设计。'),
        gap,
        button('新建教学方案', () async {
          final data = await api.call('agents/teaching/plan',
              body: {'manual': true, 'prompt': ''});
          plan = data['plan'];
          plan!['title'] = spec['name'];
          epoch++;
        })
      ]);
    final Json components = p['components'];
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      promptBox('描述希望助教完成的任务，例如根据合同案例引导学生找出争议焦点。'),
      toolbar([
        button('根据要求整理方案', design, primary: true),
        Text('当前模型 · ${widget.desk.model}',
            style: const TextStyle(color: muted))
      ]),
      if (guidance != null) ...[
        gap,
        Text(guidance!['message']),
        toolbar([
          for (final s in guidance!['choices'])
            ActionChip(label: Text(s), onPressed: () => prompt.text = s)
        ])
      ],
      for (final s in [...p['questions'], ...p['limitations']]) Text(s),
      if (dialogue.any((turn) => turn.user))
        ExpansionTile(
            tilePadding: EdgeInsets.zero,
            title: Text(
                widget.desk.interfaceEnglish ? 'Original requests' : '原始要求'),
            children: [
              for (final turn in dialogue.where((e) => e.user))
                Align(
                    alignment: Alignment.centerLeft,
                    child: SelectableText(turn.text))
            ]),
      _section(ui('选择学习方式')),
      toolbar([
        for (final e in _modes.entries)
          ChoiceChip(
              label: Text(ui(e.value)),
              selected: p['mode'] == e.key,
              onSelected: (_) => update(() {
                    p['mode'] = e.key;
                    explicitCustom = e.key == 'custom';
                    edited(scheme: true);
                  }))
      ]),
      gap,
      if (p['mode'] == 'custom') ...[
        gap,
        const Text('可让模型编写页面，或在「源码」中手写。自定义工作台不会自动改成内置页。'),
      ] else if (p['mode'] != 'chat') ...[
        toolbar([
          for (final e in {
            'hints': '提示',
            'search': '检索',
            'records': '练习记录',
            'export': '导出'
          }.entries)
            FilterChip(
                label: Text(ui(e.value)),
                selected: components[e.key] == true,
                onSelected: (v) => update(() {
                      components[e.key] = v;
                      edited(scheme: true);
                    }))
        ]),
        if (p['mode'] == 'debate')
          DropdownButton<int>(
              value: components['rounds'],
              items: [
                for (int i = 1; i <= 8; i++)
                  DropdownMenuItem(value: i, child: Text('$i 轮'))
              ],
              onChanged: (v) => update(() {
                    components['rounds'] = v;
                    edited(scheme: true);
                  })),
      ],
      for (final e in _planFields.entries)
        field(p, e.key, e.value, scheme: true, lines: e.key == 'steps' ? 3 : 1),
      SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: Text(ui('默认参考公共资料')),
          value: p['public_knowledge'],
          onChanged: (v) => update(() {
                p['public_knowledge'] = v;
                edited(scheme: true);
              })),
      _section('实现要求'),
      for (final r in requirements)
        ListTile(
            contentPadding: EdgeInsets.zero,
            title: Text(r['request']),
            subtitle: Text(r['check']),
            trailing: icon(
                Icons.remove_circle_outline,
                ui('移除要求'),
                () => update(() {
                      requirements.remove(r);
                      edited(scheme: !hasPage);
                    })),
            onTap: () => requirement(r),
            leading: hasPage
                ? icon(Icons.playlist_add, ui('继续实现'),
                    () => queueRequirement(r['request']))
                : null),
      TextButton.icon(
          onPressed: () => requirement(null),
          icon: const Icon(Icons.add),
          label: Text(ui('添加要求'))),
      gap,
      if (p['mode'] == 'custom') ...[repairOptions(), gap],
      toolbar([
        if (p['mode'] == 'custom' && failed)
          button('改用本地双栏页', () => switchMode('explain')),
        if (p['mode'] != 'chat') button('改为纯对话', () => switchMode('chat')),
        button(hasPage ? ui('按方案重新设计') : ui('按方案生成'), () => buildPlan(),
            primary: true),
        if (recovery != null)
          button('修复 ${(recovery!["targets"] as List).join("、")}',
              () => buildPlan(resume: true))
      ])
    ]);
  }

  Future<void> requirement(Json? item) async {
    final s = await edit(context, ui('实现要求'), item?['request'] ?? '');
    if (s == null || !mounted) return;
    if (item != null && item['request'] == s) return;
    if (item == null && requirements.length >= 24) {
      info('最多保留 24 项要求，请先合并或移除。');
      return;
    }
    update(() {
      final value = {
        'request': s,
        'priority': 'must',
        'origin': 'explicit',
        'expected': s,
        'check': '试用时核对 $s'
      };
      if (item == null)
        requirements.add(value);
      else
        item.addAll(value);
      edited(scheme: true);
    });
  }

  Future<void> editOptions(Json data, StudioSection section) async {
    final key = section.nameKey;
    final initial = data[key] as List? ?? const [];
    final result = await showDialog<List>(
        context: context,
        barrierDismissible: false,
        builder: (_) => StudioOptions(
            section: section,
            initial: initial,
            fields: page?["data_fields"] ?? const []));
    if (!mounted || result == null || jsonEncode(result) == jsonEncode(initial))
      return;
    update(() {
      data[key] = result;
      if (section == StudioSection.capabilities && data['actions'] is List) {
        data['actions'] = [
          for (final item in result)
            {
              for (final k in ['id', 'label', 'kind']) k: item[k]
            }
        ];
      }
      edited();
      message = '已更新${section.title}，请检查后保存。';
    });
  }

  Widget configuration() =>
      Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (planPending) const Text('教学方案有待实现的变动，可先试聊，回到方案页生成后再保存。'),
        for (final e in _fields.entries)
          field(spec, e.key, e.value,
              lines: e.key == 'instructions'
                  ? 5
                  : e.key == 'response_style'
                      ? 2
                      : 1),
        SwitchListTile(
            contentPadding: EdgeInsets.zero,
            value: spec['use_public_knowledge_default'] == true,
            title: Text(ui('新会话默认参考公共资料')),
            onChanged: (v) => update(() {
                  spec['use_public_knowledge_default'] = v;
                  edited();
                })),
        toolbar([
          button('编辑工作流程', () => editOptions(spec, StudioSection.workflow)),
          button('查看完整配置', () => _inspect(context, '当前配置', _code(spec)))
        ]),
        if (agent != null) button('基于已保存版本修改', modifyVersion),
        if (hasConfig && !hasPage) ...[
          promptBox('描述要调整的内容'),
          button('继续修改', patch, primary: true)
        ],
        if (hasPage) ...[
          _section(ui('继续修改')),
          promptBox('描述要调整的内容。受保护文件不会被模型改写。'),
          DropdownButtonFormField<String>(
              initialValue: scope,
              decoration: InputDecoration(labelText: ui('修改范围')),
              items: [
                for (final e in _scopes.entries)
                  DropdownMenuItem(value: e.key, child: Text(ui(e.value)))
              ],
              onChanged: (v) => update(() => scope = v!)),
          _section(ui('保护文件')),
          toolbar([
            for (final file in sourceKeys.keys)
              FilterChip(
                  label: Text(file),
                  selected: protected.contains(file),
                  onSelected: (v) => update(() {
                        if (v)
                          protected.add(file);
                        else
                          protected.remove(file);
                      }))
          ]),
          gap,
          repairOptions(),
          gap,
          button('继续修改', patch, primary: true)
        ],
      ]);
  Widget sourceEditor() {
    final p = page;
    if (p == null)
      return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        const Text('此配置使用纯对话。可直接创建工作台，编写交互界面和自定义脚本。'),
        gap,
        button('新建自定义工作台', () async {
          if (planPending &&
              !await allow('改为手工实现？', '将使用当前指令和手写页面，方案中的要求仍会接受检查。')) return;
          spec['workspace'] = <String, dynamic>{
            'files': [
              for (final e in sourceKeys.keys)
                {
                  'path': e,
                  'content': e == 'index.html' ? '<h2>学习工作台</h2>' : ''
                }
            ],
            'capabilities': [],
            'data_fields': [],
            'required_capabilities': []
          };
          spec['schema_version'] = 3;
          spec['name'] =
              spec['name'] == '' ? (plan?['title'] ?? '学习助教') : spec['name'];
          plan?['mode'] = 'custom';
          explicitCustom = true;
          planPending = false;
          edited();
          epoch++;
        }, primary: true)
      ]);
    final paths = {
      ...sourceKeys.keys,
      for (final f in p['files'] ?? []) f['path'] as String
    };
    if (!paths.contains(path)) path = 'index.html';
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      toolbar([
        for (final file in paths)
          ChoiceChip(
              label: Text(file),
              selected: path == file,
              onSelected: (_) => update(() => path = file)),
        icon(Icons.search, ui('查找源码'),
            () => sourceKey.currentState?.showSearch()),
      ]),
      gap,
      StudioSource(
          key: sourceKey,
          path: path,
          source: sourceOf(p, path),
          onChanged: (s) {
            final hadDiagnostic = sourceIssue != null || failed;
            setSource(p, path, s);
            edited();
            if (hadDiagnostic) update(() => lastIssue = '');
          }),
      gap,
      toolbar([
        for (final section in [
          p['capabilities'] is List
              ? StudioSection.capabilities
              : StudioSection.actions,
          StudioSection.fields,
          StudioSection.pending
        ])
          button(section.title, () => editOptions(p, section)),
        button('选择背景图', () => attach(background: true)),
        if (p['background_image_id'] != null)
          button('移除背景', () async {
            p.remove('background_image_id');
            edited();
          })
      ]),
      gap,
      if (missingFields)
        const Text('已声明记录操作，请添加至少一个数据字段。', style: TextStyle(color: Colors.red)),
      const Text(
          '预览中所有平台操作均为模拟。工作台可用 window.agentAction 和 SDK v1。仅正式会话会执行已声明的操作。',
          style: TextStyle(color: muted))
    ]);
  }

  void queueRequirement(String request) {
    prompt.text =
        [prompt.text.trim(), request].where((e) => e.isNotEmpty).join('\n');
    update(() {
      tab = 1;
      message = '要求已加入修改框，可以调整后再发送。';
    });
  }

  Widget review() =>
      Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        _section('实现进度'),
        Text(
            '方案 ${plan == null ? "未关联" : planPending ? "待实现" : "已就绪"}  ·  指令 ${instructionsReady || spec["instructions"]?.isNotEmpty == true ? "可试聊" : "待填写"}  ·  工作台 ${hasPage ? "已生成" : plan?["mode"] == "custom" ? "待生成" : "未创建"}'),
        if (lastIssue.isNotEmpty)
          SelectableText(lastIssue, style: const TextStyle(color: Colors.red)),
        if (blocked)
          const Text('发布已暂停。请先处理未满足的要求和待接通能力。',
              style: TextStyle(color: Colors.red)),
        _section('检查与试用'),
        const Text('隔离预览使用模拟结果。试聊会调用当前模型，不创建正式会话，也不访问资料库。'),
        for (final s in warnings) Text('提示 · $s'),
        for (final c in checks) ...[
          _section(c['request']),
          Text('${const {
            "unmet": "未满足",
            "pending": "请试用",
            "verified": "已验证"
          }[c["status"]]} · ${c["evidence"]}'),
          toolbar([
            if (c['status'] == 'pending')
              TextButton(
                  onPressed: () => update(() {
                        verified.add(c['request']);
                        c['status'] = 'verified';
                        c['evidence'] = '已手动试用并核对';
                        dirty = true;
                      }),
                  child: Text(ui('已试用并核对'))),
            if (hasPage && c['status'] != 'verified')
              TextButton(
                  onPressed: () => queueRequirement(c['request']),
                  child: Text(ui('继续实现')))
          ])
        ],
        for (final r in missingCapabilities(page)) Text('待接通 · $r'),
        if (plan != null && checks.isEmpty && requirements.isNotEmpty)
          const Text('请检查当前配置以更新要求清单。'),
        _section('试聊 · ${widget.desk.model}'),
        for (final t in trial) ...[
          Text(t['user'], style: const TextStyle(color: brandBlue)),
          gap,
          response(t['assistant']),
          gap
        ],
        Focus(
            onKeyEvent: (_, event) {
              if (event.logicalKey != LogicalKeyboardKey.enter ||
                  HardwareKeyboard.instance.isShiftPressed ||
                  question.value.composing.isValid)
                return KeyEventResult.ignored;
              if (event is KeyDownEvent && !busy) run(tryChat);
              return KeyEventResult.handled;
            },
            child: TextField(
                controller: question,
                minLines: 2,
                maxLines: 5,
                decoration: InputDecoration(hintText: ui('用当前指令试问一个问题')))),
        gap,
        toolbar([
          button('发送试聊', tryChat, primary: true),
          button('清空试聊', () async {
            trial.clear();
          })
        ])
      ]);
  Widget history() =>
      Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        const Text('保留最近 20 步。制作记录单独保存，不进入发布版本和分享包。'),
        gap,
        toolbar([
          button('记录此步', () async {
            await validate();
            record('手工修改');
            message = '已记录当前配置';
          }),
          button('保存制作记录', () => persist(progress: true)),
          if (timeline.key != null)
            button('另存为新记录', () => persist(progress: true, copy: true))
        ]),
        for (int i = timeline.entries.length - 1; i >= 0; i--)
          ListTile(
              contentPadding: EdgeInsets.zero,
              selected: timeline.cursor == i,
              leading: Text('${i + 1}'),
              title: Text(timeline.entries[i]['request']),
              subtitle: Text(timeline.entries[i]['result']['summary']),
              trailing: icon(
                  Icons.difference_outlined,
                  ui('比较步骤'),
                  () => _inspect(
                      context,
                      '第 ${i + 1} 步与当前配置',
                      Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            for (final key in {
                              ...spec.keys,
                              ...(timeline.entries[i]['result']['spec'] as Json)
                                  .keys
                            })
                              if (jsonEncode(spec[key]) !=
                                  jsonEncode(timeline.entries[i]['result']
                                      ['spec'][key])) ...[
                                _section(key),
                                _code(
                                    timeline.entries[i]['result']['spec'][key]),
                                gap,
                                _code(spec[key])
                              ]
                          ]))),
              onTap: () => jump(i))
      ]);
  Future<void> jump(int index) async {
    if (index < 0 || index >= timeline.entries.length) return;
    if ((prompt.text.isNotEmpty ||
            timeline.cursor >= 0 &&
                jsonEncode(timeline.selected['result']['spec']) !=
                    jsonEncode(spec)) &&
        !await allow('恢复第 ${index + 1} 步？', '将替换当前未记录的编辑。')) return;
    restore(index);
  }

  @override
  Widget build(BuildContext context) {
    const tabs = ['方案', '配置', '源码', '检查与试聊', '制作记录', '制作对话'];
    final panel = tab == 5
        ? simpleStudio()
        : Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              const Icon(Icons.school_outlined, color: brandBlue),
              const SizedBox(width: 10),
              Expanded(
                  child: Text(agent == null ? ui('制作助教') : ui('编辑助教'),
                      style: _heading)),
              icon(
                  Icons.undo,
                  ui('撤销'),
                  busy || timeline.cursor <= 0
                      ? null
                      : () => jump(timeline.cursor - 1)),
              icon(
                  Icons.redo,
                  ui('重做'),
                  busy || timeline.cursor + 1 >= timeline.entries.length
                      ? null
                      : () => jump(timeline.cursor + 1)),
              icon(Icons.close, ui('退出制作'), busy ? null : close)
            ]),
            gap,
            SingleChildScrollView(
                scrollDirection: Axis.horizontal,
                child: Row(children: [
                  for (final i in [5, 0, 1, 2, 3, 4])
                    Padding(
                        padding: const EdgeInsets.only(right: 8),
                        child: ChoiceChip(
                            label: Text(ui(tabs[i])),
                            selected: tab == i,
                            onSelected:
                                busy ? null : (_) => update(() => tab = i)))
                ])),
            const Divider(height: 24),
            Expanded(
                child: ExcludeFocus(
                    excluding: busy,
                    child: IgnorePointer(
                        ignoring: busy,
                        child: SingleChildScrollView(
                            key: ValueKey('tab-$tab-$epoch'),
                            child: [
                              planEditor,
                              configuration,
                              sourceEditor,
                              review,
                              history
                            ][tab]())))),
            if (busy) const LinearProgressIndicator(),
            if (message.isNotEmpty)
              InkWell(
                  onTap: () =>
                      _inspect(context, '制作详情', SelectableText(message)),
                  child: Padding(
                      padding: const EdgeInsets.symmetric(vertical: 7),
                      child: Text(message,
                          maxLines: 3,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                              color: failed ? Colors.red : brandBlue)))),
            const Divider(height: 18),
            toolbar([
              if (sourceIssue != null)
                OutlinedButton.icon(
                    onPressed: locateIssue,
                    icon: const Icon(Icons.my_location),
                    label: Text(ui('定位源码'))),
              button(hasPage ? ui('模拟预览') : ui('检查配置'),
                  () => validate(preview: true)),
              button('保存草稿', () => persist()),
              button('发布', () => persist(publish: true), primary: true),
              if (cancelRequest != null)
                TextButton(onPressed: cancelRequest, child: Text(ui('停止等待'))),
              if (calls > 0)
                Text('模型请求 $calls 次',
                    style: const TextStyle(color: muted, fontSize: 12))
            ])
          ]);
    return PopScope(
        canPop: false,
        child: _PanelDialog(
            insetPadding: const EdgeInsets.all(12),
            child: Container(
                padding: const EdgeInsets.all(18),
                width: web == null ? (tab == 5 ? 700 : 800) : 1300,
                height: tab == 5 ? 610 : 850,
                child: Row(children: [
                  if (!widget.previewOnly)
                    Expanded(child: panel)
                  else
                    Expanded(
                        child:
                            Column(mainAxisSize: MainAxisSize.min, children: [
                      Text('${spec["name"]} · ${originTitle ?? "修改预览"}',
                          style: _heading),
                      gap,
                      Text(message),
                      gap,
                      FilledButton(
                          onPressed: () => Navigator.pop(context, false),
                          child: Text(ui('关闭预览')))
                    ])),
                  if (web != null) ...[
                    const VerticalDivider(),
                    Expanded(
                        child: Column(children: [
                      Row(children: [
                        Expanded(child: Text(ui('模拟预览'))),
                        icon(
                            Icons.close,
                            ui('收起预览'),
                            busy
                                ? null
                                : () {
                                    final old = web;
                                    update(() => web = null);
                                    sandbox.revoke();
                                    previewPage = null;
                                    old?.dispose();
                                  })
                      ]),
                      Expanded(
                          child: Webview(web!,
                              permissionRequested: (_, __, ___) async =>
                                  WebviewPermissionDecision.deny))
                    ]))
                  ]
                ]))));
  }
}
