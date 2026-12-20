// Host UI only. Never mount imported pages or interpret their markup during preview.
const agentShare = (() => {
  const dialog = $("#agentShare"), body = $("#shareBody"), status = $("#shareStatus");
  const primary = $("#shareConfirm"), secondary = $("#shareCancel"), close = $("#shareClose");
  const fileInput = $("#agentImportFile"), total = $("#shareTotal");
  let thumbnail, busy = false, generation = 0;
  const size = n => n < 1024 ? n + " B" : n < 1048576
    ? (n / 1024).toFixed(1) + " KB" : (n / 1048576).toFixed(1) + " MB";
  function add(tag, text, parent = body, cls = "") {
    const el = document.createElement(tag);
    el.textContent = text;
    el.className = cls;
    parent.append(el);
    return el;
  }
  function message(text, error = false) {
    status.className = error ? "error" : "";
    status.textContent = text;
  }
  function lock(value) {
    busy = value;
    primary.disabled = secondary.disabled = close.disabled = value;
    body.inert = value;
  }
  function reset() {
    generation++;
    if (thumbnail) URL.revokeObjectURL(thumbnail);
    thumbnail = null;
    primary.onclick = null;
    primary.hidden = true;
    secondary.textContent = "取消";
    secondary.onclick = close.onclick = () => dialog.close();
    total.textContent = "";
    body.replaceChildren();
    message("");
    lock(false);
  }
  dialog.oncancel = e => { if (busy) e.preventDefault(); };
  dialog.onclose = reset;

  async function request(path, options) {
    const response = await apiFetch("/agents/" + path, options);
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(typeof data.detail === "string" ? data.detail : "无法处理此分享包，请检查文件和所选内容。");
    }
    return response;
  }
  async function upload(file, ticket) {
    const form = new FormData();
    form.append("file", file);
    if (ticket) form.append("ticket", ticket);
    const response = await request(ticket ? "import/confirm" : "import/preview", {method: "POST", body: form});
    return response.json();
  }
  async function showBackground(imageId, img, id) {
    const response = await apiFetch("/agent-backgrounds/" + encodeURIComponent(imageId));
    if (!response.ok) return;
    const blob = await response.blob();
    if (id !== generation || !img.isConnected) return;
    thumbnail = URL.createObjectURL(blob);
    img.src = thumbnail;
  }
  function show(data, importing) {
    const spec = data.spec;
    add("h3", spec.name);
    add("small", `${importing ? "来源" : "已发布"} v${data.source_version} · ${data.subject === "law" ? "法学" : data.subject} · ${spec.role}`);
    if (spec.description) add("p", spec.description);
    const details = add("details", "");
    add("summary", "查看角色指令、流程" + (spec.workspace ? "与工作台源码" : ""), details);
    add("pre", JSON.stringify(spec, null, 2), details);
    if (spec.workspace) {
      add("h4", "工作台操作");
      add("p", data.permissions.join("、") || "仅运行页面，不调用平台操作");
    }
    add("small", spec.use_public_knowledge_default ? "默认参考接收方的公共知识库。" : "默认不参考公共知识库。");
    add("h4", importing ? "随包附件" : "选择附件");
    const choices = [];
    function resource(item, background) {
      const row = add(importing ? "div" : "label", "", body, "share-resource");
      if (!importing) {
        const box = add("input", "", row);
        box.type = "checkbox";
        box.disabled = Boolean(item.error);
        box.onchange = update;
        choices.push({box, item, background});
        if (background) {
          const img = add("img", "", row);
          img.alt = "背景预览";
          showBackground(item.image_id, img, generation).catch(() => img.remove());
        }
      }
      add("span", background ? "工作台背景图" : item.name, row);
      add("small", item.error || size(item.size), row);
    }
    if (data.background_missing) add("small", "原背景图不可用，将移除引用。");
    if (data.background) resource(data.background, true);
    data.documents.forEach(item => resource(item, false));
    if (!data.documents.length && !data.background) add("small", "无附件");
    add("p", importing
      ? "仅导入可信来源。确认后会在本账号创建独立副本，解析附件并重建索引。打开工作台时会运行其中的代码。使用自己的模型和外发设置，个人 API 可能产生费用。"
      : "分享包包含已发布的配置和工作台，专属资料仅包含勾选项。接收者可查看、修改和转发指令、源码及附件。请检查其中是否有隐私信息或密钥。", body, "share-notice");
    function update() {
      const selected = importing ? [...data.documents, ...(data.background ? [data.background] : [])]
        : choices.filter(c => c.box.checked).map(c => c.item);
      const bytes = selected.reduce((n, item) => n + item.size, 0);
      total.textContent = `${selected.length} 个附件 · ${size(bytes)}`;
      if (!importing) {
        primary.disabled = bytes > 64 * 1048576 || choices.filter(c => c.box.checked && !c.background).length > 32;
        message(primary.disabled ? "最多选择 32 份资料，分享包上限 64 MB。" : "", true);
      }
    }
    update();
    return () => {
      const selection = {version_id: data.version_id, documents: {}};
      choices.forEach(({box, item, background}) => {
        if (!box.checked) return;
        if (background) selection.background = item.sha256;
        else selection.documents[item.name] = item.sha256;
      });
      return selection;
    };
  }
  async function open(agent, file) {
    if (agent && !agent.published_version_id) return alert("请先编辑并发布助教，再分享已发布版本。");
    reset();
    const id = generation;
    $("#shareTitle").textContent = file ? "导入助教" : "分享助教";
    message(file ? "正在校验分享包…" : "正在读取已发布版本…");
    dialog.showModal();
    try {
      if (file?.size > 64 * 1048576) throw new Error("分享包不能超过 64 MB。");
      const data = file ? await upload(file) : await (await request(agent.agent_id + "/share-preview")).json();
      if (id !== generation || !dialog.open) return;
      message("");
      const selection = show(data, Boolean(file));
      primary.hidden = false;
      primary.textContent = file ? "确认导入" : "导出分享包";
      primary.onclick = async () => {
        lock(true);
        message(file ? "正在导入并建立索引…" : "正在生成分享包…");
        try {
          if (file) {
            const result = await upload(file, data.ticket);
            await loadAgents();
            const imported = state.agents.find(a => a.agent_id === result.agent_id);
            if (!imported) throw new Error("请刷新助教列表查看导入结果。");
            reset();
            $("#shareTitle").textContent = result.existing ? "已导入过此文件" : "导入成功";
            add("h3", imported.name);
            add("p", result.existing ? "已找到原先导入的副本，保留了你的修改。" : "已保存至「我的助教」，可以独立编辑和使用。");
            primary.hidden = false;
            primary.textContent = "开始对话";
            secondary.textContent = "编辑助教";
            primary.onclick = () => { dialog.close(); startAgent(imported); };
            secondary.onclick = () => { dialog.close(); editAgent(imported); };
          } else {
            const response = await request(agent.agent_id + "/export", {
              method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(selection()),
            });
            const url = URL.createObjectURL(await response.blob());
            const a = document.createElement("a");
            a.href = url;
            a.download = "助教-" + data.spec.name.replace(/[<>:"/\\|?*\x00-\x1f\u202a-\u202e\u2066-\u2069]/g, "_") + "-v" + data.source_version + ".zip";
            document.body.append(a);
            a.click();
            a.remove();
            setTimeout(() => URL.revokeObjectURL(url), 60000);
            dialog.close();
          }
        } catch (error) { message(error.message, true); }
        finally { lock(false); }
      };
    } catch (error) { if (id === generation) message(error.message, true); }
  }
  $("#agentImportBtn").onclick = () => fileInput.click();
  fileInput.onchange = () => {
    const file = fileInput.files[0];
    fileInput.value = "";
    if (file) open(null, file);
  };
  function authorize(frame, kind, count, cloud, publicKnowledge) {
    const limits = frame.nextShareAction ||= {};
    if (Date.now() < (limits[kind] || 0)) return false;
    const question = kind === "export_text" ? "下载工作台生成的文本文件"
      : kind === "retrieve_knowledge" ? "读取专属资料" + (publicKnowledge ? "和公共资料" : "")
      : (cloud ? "将工作台输入发送到个人 API（可能包含检索内容并产生费用）" : "调用本机模型") +
        (count ? `，并发送输入框中的 ${count} 张图片` : "");
    const accepted = confirm("导入的工作台请求" + question + "。允许本次操作吗？");
    limits[kind] = Date.now() + (accepted ? 1000 : 5000);
    return accepted;
  }
  return {open, authorize};
})();
