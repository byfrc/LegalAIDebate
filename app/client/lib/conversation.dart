part of 'desktop.dart';

class Desk extends StatefulWidget {
  final Api api;
  final Json user;
  final String root;
  final VoidCallback logout, restart, openData;
  final ValueChanged<double> zoom;
  const Desk(
      {super.key,
      required this.api,
      required this.user,
      required this.root,
      required this.logout,
      required this.restart,
      required this.openData,
      required this.zoom});
  @override
  State<Desk> createState() => _DeskState();
}

class _DeskState extends State<Desk> {
  Api get api => widget.api;
  final input = TextEditingController(), search = TextEditingController();
  final focus = FocusNode(), searchFocus = FocusNode();
  bool searchOpen = false;

  void setSearchOpen(bool open) {
    refresh(() {
      searchOpen = open;
      if (!open) search.clear();
    });
    if (open) {
      searchFocus.requestFocus();
    } else {
      searchFocus.unfocus();
    }
  }

  final scroll = ChatScrollController();
  final sidebarScroll = ChatScrollController();
  final liveRevision = ValueNotifier(0);
  final drafts = <String, String>{};
  final files = <String, List<Json>>{};
  final thumbnails = <String, Future<Uint8List>>{};
  final nextImportAction = <String, DateTime>{};
  bool askingImport = false;
  final scaffold = GlobalKey<ScaffoldState>();
  late final host = LiveWorkspace(widget.root, api);
  WebviewController? windows;
  Json? chat, cloud;
  String? get id => chat?['conversation_id'];
  Json? get workspace => chat?['agent_config']?['workspace'];
  List<Json> history = [], agents = [];
  List<Json> get attachments => files.putIfAbsent(id ?? '', () => []);
  Iterable<Json> get images =>
      attachments.where((i) => i['document_id'] == null);
  Iterable<Json> get documents =>
      attachments.where((i) => i['document_id'] != null);
  List get messages => chat?['messages'] ?? [];
  final barHint = ValueNotifier<String?>(null);
  bool drawer = true,
      showPanel = false,
      loading = true,
      english = false,
      rag = true,
      webSearch = true,
      library = true,
      shareHistory = false,
      shareEvidence = false;
  int top = 3, tokens = 8192, actions = 0, uploads = 0;
  double split = 1;
  bool sidebarMenuOpen = false;
  bool covered = false, drawerOpen = false, interfaceEnglish = false;
  String ui(String label) =>
      interfaceEnglish ? _translations[label] ?? label : label;
  void setLanguage(bool value) {
    refresh(() {
      interfaceEnglish = value;
      english = value;
    });
    if (Platform.isMacOS) native.invokeMethod('language', value);
  }

  bool get pageOnly => showPanel && split == 1;
  Future<void> layout(double value) async {
    if (workspace == null) return;
    showPanel = value > 0;
    if (showPanel) split = value;
    barHint.value = null;
    if (pageOnly) {
      FocusManager.instance.primaryFocus?.unfocus();
    }
    await panel();
  }

  Future<void> syncPane() async {
    if (Platform.isMacOS && mounted)
      await native.invokeMethod('split', {
        'fraction': showPanel && !covered && !drawerOpen && !sidebarMenuOpen
            ? split
            : 0.0,
        'top': deskToolbarHeight,
        'leading': drawer ? deskSidebarWidth : 0.0,
      });
  }

  String localModel = '本机模型',
      status = '',
      partial = '',
      question = '',
      attempt = '',
      failure = '';
  String get model => cloud?['name'] ?? localModel;
  bool get locked => sending || actions > 0 || uploads > 0 || loading;
  bool sending = false;
  final progress = <String, Json>{};
  Timer? clock;
  VoidCallback? cancelTurn;
  int seconds = 0;
  bool flowing = false;
  void refresh([VoidCallback? f]) {
    if (mounted) setState(f ?? () {});
  }

  void notice(String s) {
    if (!mounted) return;
    if (pageOnly) {
      refresh(() => status = s);
      return;
    }
    ScaffoldMessenger.of(context)
      ..clearSnackBars()
      ..showSnackBar(SnackBar(content: Text(s)));
  }

  Future<void> guard(Future<void> Function() task) async {
    try {
      await task();
    } catch (e) {
      notice(friendly(e));
    }
  }

  @override
  void initState() {
    super.initState();
    if (Platform.isMacOS) native.invokeMethod('language', false);
    init();
  }

  Future<void> init() async {
    try {
      await host.start();
      if (!mounted) {
        await host.close();
        return;
      }
      try {
        cloud = await api.call('personal/restore', method: 'POST');
        if (cloud?['active'] != true) cloud = null;
      } catch (e) {
        notice('个人模型恢复失败，将使用本机模型。${friendly(e)}');
      }
      localModel =
          (await api.call('health?subject=law'))['model'] ?? localModel;
      agents = (await api.call('agents?subject=law') as List).cast<Json>();
      history =
          (await api.call('conversations?subject=law') as List).cast<Json>();
      if (!mounted) return;
      await load(history.firstOrNull?['conversation_id']);
    } catch (e) {
      notice(friendly(e));
    } finally {
      refresh(() => loading = false);
    }
  }

  void newChat([String? agent]) => navigate(null, agent);
  Future<void> navigate(String? target, [String? agent]) async {
    if (locked) {
      notice('请先结束当前操作');
      return;
    }
    if (target != null && target == id) return;
    if (workspace != null &&
        !await confirm(context, '离开当前工作台？', '已提交的记录会保留，页面内未保存的输入会清空。')) return;
    if (!mounted || locked) return;
    refresh(() => loading = true);
    try {
      await load(target, agent);
    } catch (e) {
      notice(friendly(e));
    } finally {
      refresh(() => loading = false);
    }
  }

  Future<void> load(String? target, [String? agent]) async {
    final next = target == null
        ? await api
            .call('conversations', body: {'subject': 'law', 'agent_id': agent})
        : await api.call('conversations/$target');
    if (!mounted) return;
    if (id != null) drafts[id!] = input.text;
    host.revoke();
    nextImportAction.clear();
    chat = next;
    chat!.putIfAbsent('messages', () => []);
    if (target == null) history.insert(0, chat!);
    input.text = drafts[id] ?? '';
    status = '';
    failure = '';
    attempt = '';
    partial = '';
    question = '';
    showPanel = workspace != null;
    barHint.value = null;
    refresh();
    await panel();
    if (!mounted) return;
    if (showPanel) {
      final url = host.open(workspace!, execute);
      if (Platform.isMacOS) {
        await native.invokeMethod('open', url);
      } else if (Platform.isWindows) {
        if (windows == null) {
          final w = WebviewController();
          await w.initialize();
          await w.setPopupWindowPolicy(WebviewPopupWindowPolicy.deny);
          if (!mounted) {
            await w.dispose();
            return;
          }
          refresh(() => windows = w);
        }
        await windows!.loadUrl(url);
      }
    } else {
      await clearView();
    }
    bottom();
  }

  Future<void> panel() async {
    refresh();
    await syncPane();
  }

  Future<void> clearView() async {
    if (Platform.isMacOS) {
      await native.invokeMethod('clear');
    }
    if (windows != null) await windows!.loadUrl('about:blank');
  }

  void bottom({bool follow = false}) {
    final target = id;
    final before = scroll.hasClients ? scroll.offset : null;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || id != target || !scroll.hasClients) return;
      scroll.revealBottom(follow: follow, previous: before);
    });
  }

  // Reserve the slot before reading the file, so a slow drop cannot follow
  // the user to another conversation or race a pending send.
  Future<void> addAttachment(
      String name, Future<Uint8List> Function() read) async {
    if (sending || actions > 0 || loading || id == null) return;
    if (attachments.length + uploads >= 4) throw Problem('每次最多添加 4 个附件');
    final target = id;
    refresh(() => uploads++);
    try {
      final data = await read();
      if (!mounted || id != target) return;
      if (data.length > 8388608) throw Problem('每个附件最大 8 MB');
      final document =
          chatDocumentExtensions.contains(name.split('.').last.toLowerCase());
      final meta = await api.upload(
          document ? 'conversations/$target/documents' : 'images?purpose=chat',
          name,
          data);
      if (mounted && id == target) {
        attachments.add(document
            ? meta
            : {'id': meta['image_id'], 'name': name, 'bytes': data});
      }
    } finally {
      refresh(() => uploads--);
    }
  }

  Future<void> attachPaths(Iterable<String> paths) async {
    final target = id;
    if (attachments.length + paths.length > 4) throw Problem('每次最多添加 4 个附件');
    for (final path in paths) {
      if (!mounted || id != target || locked) return;
      await attachPath(path);
    }
  }

  Future<void> attachPath(String path) async {
    final f = File(path);
    if (![...chatDocumentExtensions, 'jpg', 'jpeg', 'png', 'webp']
        .contains(path.split('.').last.toLowerCase())) {
      throw Problem('支持 PDF、DOCX、XLSX、PPTX、TXT、MD、CSV 和 PNG、JPEG、WebP 图片');
    }
    await addAttachment(f.uri.pathSegments.last, () async {
      if (await f.length() > 8388608) throw Problem('每个附件最大 8 MB');
      return f.readAsBytes();
    });
  }

  Future<void> removeAttachment(Json item) async {
    if (locked) return;
    final selected = attachments;
    refresh(() => uploads++);
    try {
      await api.call(
          item['document_id'] != null
              ? 'documents/${item['document_id']}'
              : 'images/${item['id']}',
          method: 'DELETE');
      selected.remove(item);
    } finally {
      refresh(() => uploads--);
    }
  }

  Future<void> paste() async {
    if (sending || loading) return;
    final current = id;
    final bytes = await Pasteboard.image;
    if (!mounted || id != current || sending || loading) return;
    if (bytes != null) {
      await addAttachment('粘贴.png', () async => bytes);
    }
    final text = (await Clipboard.getData(Clipboard.kTextPlain))?.text;
    if (!mounted || id != current || text == null || sending || loading) return;
    final s = input.selection;
    if (!s.isValid) {
      input.text += text;
      return;
    }
    input.value = TextEditingValue(
        text: input.text.replaceRange(s.start, s.end, text),
        selection: TextSelection.collapsed(offset: s.start + text.length));
  }

  Json? options({required bool evidence, bool history = false}) => cloud == null
      ? null
      : {
          'handle': cloud!['handle'],
          'provider': cloud!['provider'],
          'confirmed': true,
          'history': history && shareHistory,
          'evidence': evidence && shareEvidence,
          'images': images.isNotEmpty
        };
  String disclosure(Json? route) => route == null
      ? '在本机处理。'
      : '将向 $model 发送本次输入${route['documents'] == true ? '、文件文字或摘录' : ''}${route['history'] ? '、历史消息' : ''}${route['evidence'] ? '、检索片段' : ''}${route['images'] ? '、${images.length} 张图片' : ''}，可能产生费用。';
  Future<Json> execute(
      String kind, String action, Json payload, bool Function() current) async {
    if (!mounted || !current() || id == null) throw Problem('会话已失效');
    final target = id!, gen = kind == 'generate_text';
    if (gen && (uploads > 0 || images.isNotEmpty && (actions > 0 || sending)))
      throw Problem('请等待附图操作完成后再试');
    final selected = gen ? [...images] : <Json>[];
    final allowRetrieval =
        rag && top > 0 && payload['use_rag'] != false && payload['top_k'] != 0;
    final route = gen ? options(evidence: allowRetrieval) : null;
    final imported = chat!['agent_config']['imported_version'] != null;
    final restricted = imported &&
        ['generate_text', 'retrieve_knowledge', 'export_text'].contains(kind);
    if (restricted &&
        (askingImport ||
            nextImportAction[kind]?.isAfter(DateTime.now()) == true)) {
      throw Problem('未授权本次操作，请稍后重试。');
    }
    final label = const {
          'delete_record': '删除记录',
          'generate_text': '生成内容',
          'retrieve_knowledge': '检索资料',
          'export_text': '导出文本'
        }[kind] ??
        '工作台操作';
    refresh(() => actions++);
    try {
      if (kind == 'delete_record' ||
          restricted ||
          gen && (route != null || selected.isNotEmpty)) {
        final sources =
            chat?["use_public_knowledge"] == true ? '专属资料和公共资料' : '专属资料';
        final retrieve =
            allowRetrieval && (route == null || route['evidence'] == true);
        final destination =
            route == null ? '使用本机模型 $localModel。' : disclosure(route);
        final msg = kind == 'delete_record'
            ? '删除后无法恢复。'
            : gen
                ? '$destination${retrieve ? "将检索$sources。" : "本次不检索资料。"}'
                    '${route == null || selected.isEmpty ? "本次附图 ${selected.length} 张。" : ""}'
                    '生成结果${retrieve ? "和匹配片段" : ""}将返回工作台。'
                : kind == 'retrieve_knowledge'
                    ? '将读取$sources，匹配片段会返回导入的页面。'
                    : '由你选择文件保存位置。';
        if (restricted) askingImport = true;
        var allowed = false;
        try {
          allowed = await confirm(
              context, '允许${restricted ? "导入的" : ""}工作台$label？', msg,
              yes: '允许本次');
        } finally {
          if (restricted) {
            askingImport = false;
            nextImportAction[kind] =
                DateTime.now().add(Duration(seconds: allowed ? 1 : 5));
          }
        }
        if (!allowed) throw Problem('本次操作已取消');
      }
      if (!current()) throw Problem('工作台已切换');
      refresh(() => status = '$label中…');
      final data =
          await api.call('conversations/$target/workspace/actions', body: {
        'action_id': action,
        'use_rag': rag,
        'use_law_library': library,
        'top_k': top,
        'payload': payload,
        'image_ids': selected.map((i) => i['id']).toList(),
        'cloud': route
      });
      if (!current()) throw Problem('工作台已切换');
      final result = data['result'] as Json;
      if (kind == 'export_text')
        await save(result['filename'] ?? '工作台.txt',
            utf8.encode(result['content']), current);
      for (final i in selected) {
        files[target]?.remove(i);
        await guard(() async {
          await api.call('images/${i['id']}', method: 'DELETE');
        });
      }
      if (current()) refresh(() => status = '$label已完成');
      return result;
    } catch (e) {
      if (current()) refresh(() => status = friendly(e));
      rethrow;
    } finally {
      refresh(() => actions--);
    }
  }

  bool get canSearchWeb =>
      rag &&
      top > 0 &&
      chat?['use_public_knowledge'] != false &&
      (cloud == null || shareEvidence);

  Future<void> send() async {
    if (locked ||
        chat == null ||
        (input.text.trim().isEmpty && attachments.isEmpty)) return;
    final selected = [...images];
    final docs = [...documents];
    final raw = input.text.trim().isNotEmpty
        ? input.text
        : (docs.isNotEmpty ? '请概括所附文件的主要内容和要点。' : '请分析图片。');
    final route =
        options(evidence: rag && top > 0, history: messages.isNotEmpty);
    if (route != null &&
        (docs.isNotEmpty ||
            (route['history'] == true &&
                messages.any(
                    (m) => (m['documents'] as List?)?.isNotEmpty == true)))) {
      route['documents'] = true;
    }
    final target = id;
    final client = directClient();
    var stopped = false;
    refresh(() {
      progress.clear();
      sending = true;
    });
    final watch = Stopwatch()..start();
    bool showingPreview = false;
    try {
      if (route != null &&
          !await confirm(context, '发送到个人 API？', disclosure(route), yes: '发送'))
        return;
      if (!mounted || target != id) return;
      final body = {
        'conversation_id': target,
        'use_web_search': webSearch && canSearchWeb,
        'stream_progress': true,
        'stream_preview': true,
        'messages': [
          {
            'role': 'user',
            'content': raw.trim(),
            'document_ids': docs.map((e) => e['document_id']).toList(),
            'image_ids': selected.map((e) => e['id']).toList()
          }
        ],
        'subject': 'law',
        'language': english ? 'en' : 'zh',
        'cloud': route,
        // Older ordinary conversations can still carry a retired mode.
        'agent_mode': chat!['agent_id'] == null ? 'study' : 'custom',
        'agent_id': chat!['agent_id'],
        'use_public_knowledge':
            chat!['agent_id'] == null ? null : chat!['use_public_knowledge'],
        'use_rag': rag,
        'use_law_library': library,
        'top_k': top,
        'max_tokens': tokens,
        'temperature': .35
      };
      input.clear();
      refresh(() {
        failure = '';
        question = raw;
        partial = '';
        seconds = 0;
        flowing = false;
        attempt = raw;
        cancelTurn = () {
          stopped = true;
          client.close();
        };
      });
      bottom();
      String buffer = '';
      String preview = '';
      int? lastOutput;
      void receive(String text, {bool provisional = false}) {
        if (text.isEmpty) return;
        lastOutput = watch.elapsedMilliseconds;
        if (provisional) {
          preview += text;
        } else {
          buffer += text;
        }
      }

      clock = Timer.periodic(const Duration(milliseconds: 100), (_) {
        final follow = scroll.following;
        final visible = buffer.isEmpty ? preview : buffer;
        final busy = inStreamBurst(watch.elapsedMilliseconds, lastOutput);
        if (flowing != busy ||
            partial != visible ||
            seconds != watch.elapsed.inSeconds) {
          showingPreview = buffer.isEmpty;
          partial = visible;
          flowing = busy;
          seconds = watch.elapsed.inSeconds;
          liveRevision.value++;
          if (follow) bottom(follow: true);
        }
      });
      final done = await api.chat(body, client, receive,
          onPreview: (s) => receive(s, provisional: true),
          onProgress: (event) {
            if (!mounted ||
                stopped ||
                target != id ||
                event['stage'] is! String ||
                event['label'] is! String) return;
            final follow = scroll.following;
            progress[event['stage']] = event;
            liveRevision.value++;
            if (follow) bottom(follow: true);
          });
      if (stopped) throw Problem('已停止生成');
      if (!mounted || id != target) return;
      final follow = !scroll.hasClients || scroll.following;
      messages.add({
        'role': 'user',
        'content': raw,
        'documents': docs,
        'images': selected.map((i) => {'image_id': i['id']}).toList()
      });
      messages.add({
        ...done,
        'steps': progress.values.toList(),
        'role': 'assistant',
        'content': done['answer'],
        'message_id': done['assistant_message_id'],
        'elapsed': watch.elapsed.inSeconds
      });
      attachments.removeWhere((a) => selected.contains(a) || docs.contains(a));
      chat!['title'] = done['title'] ?? chat!['title'];
      history.removeWhere((e) => e['conversation_id'] == target);
      history.insert(0, chat!);
      question = '';
      partial = '';
      attempt = '';
      if (follow) bottom(follow: true);
    } catch (e) {
      if (mounted && target == id) {
        input.text = raw;
        question = '';
        if (showingPreview) partial = '';
        failure = stopped ? '已停止生成，原问题已恢复。' : friendly(e);
      }
    } finally {
      clock?.cancel();
      client.close();
      refresh(() {
        sending = false;
        cancelTurn = null;
      });
    }
  }

  Future<void> patch(Json fields) async {
    final target = id;
    final row =
        await api.call('conversations/$target', method: 'PATCH', body: fields);
    if (target == id && mounted)
      refresh(() {
        chat!.addAll(row);
        history.firstWhere((c) => c['conversation_id'] == target).addAll(row);
      });
  }

  void disconnect(Json? session) {
    if (session == null || session['handle'] == null) return;
    // Capture credentials synchronously. A later login cannot inherit this handle.
    unawaited(api.call('personal/${session["provider"]}/disconnect', body: {
      'handle': session['handle']
    }).then<void>((_) {}, onError: (Object _) {}));
  }

  void endSession() {
    host.revoke();
    cancelTurn?.call();
    disconnect(cloud);
    cloud = null;
  }

  @override
  void dispose() {
    clock?.cancel();
    cancelTurn?.call();
    host.close();
    if (Platform.isMacOS) {
      native.invokeMethod('split', {'fraction': 0.0});
      native.invokeMethod('clear');
    }
    windows?.dispose();
    barHint.dispose();
    searchFocus.dispose();
    search.dispose();
    focus.dispose();
    input.dispose();
    liveRevision.dispose();
    sidebarScroll.dispose();
    scroll.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => desktopView();
}
