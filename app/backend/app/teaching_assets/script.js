(() => {
  "use strict";
  const el = id => document.getElementById(id);
  const kind = el("lesson").dataset.kind, rubric = el("rubric"), raw = el("raw");
  let busy = false, reviews = {}, key = "main", hintLevel = 0;
  function info(text, error = false) {
    el("notice").textContent = text;
    el("notice").classList.toggle("error", error);
  }
  function render() {
    if (window.agentMarkdown) window.agentMarkdown.render(el("output"), raw.value);
    else el("output").textContent = raw.value;
  }
  function show(id) {
    key = id;
    const item = reviews[key];
    // @@if explain@@
    el("emptyResult").hidden = !!item;
    // @@end@@
    el("review").hidden = !item;
    if (!item) return;
    raw.value = item.text;
    el("heading").textContent = item.title;
    el("source").textContent = item.preview ? "预览模拟" : (kind === "explain" ? "模型讲解" : "模型反馈");
    render();
  }
  raw.oninput = () => { reviews[key].text = raw.value; render(); };
  function resetHint() {
    hintLevel = 0;
    if (el("hint")) {
      el("hint").textContent = "获取提示";
      el("clue").hidden = true;
    }
  }
  async function action(task, work) {
    if (busy) return;
    const controls = [...document.querySelectorAll("button,textarea,select,input")];
    busy = true;
    controls.forEach(node => node.disabled = true);
    info(task + "…");
    try {
      await work();
    } catch (error) {
      info((error.message || "操作失败") + "。输入与已有结果已保留，请重试。", true);
    } finally {
      controls.forEach(node => node.disabled = false);
      busy = false;
    }
  }
  function checkSize(text, limit) {
    if ([...text].length > limit) throw new Error("内容超出 " + limit + " 字，请精简或分轮操作");
  }
  function run(type) {
    action(kind === "explain" ? "正在生成讲解" : "正在准备反馈", async () => {
      const task = prepare(type);
      const hint = type === "hint";
      if (hint) {
        task.title = hintLevel ? "提示二 · 检验思路" : "提示一 · 找准方向";
        task.prompt = (hintLevel ? "追问证据缺口或给一个反向检验问题。" : "只指出第一步思考方向。")
          + "只给一条线索，不给结论或参考答案。";
      }
      const context = "本次标准\n" + (rubric.value.trim() || "按事实、依据、推理定性点评") + "\n" + task.context;
      checkSize(context, 8000);
      const result = await window.agentAction("coach", {
        prompt: task.prompt + (kind === "explain" ? "" : " 未提供分值时仅作定性说明。"), context: context, use_rag: Boolean(el("find"))
      });
      if (!result.text?.trim()) throw new Error("未收到反馈");
      if (hint) {
        hintLevel = 1;
        el("hint").textContent = "进一步提示";
        el("clueTitle").textContent = task.title;
        el("clueSource").textContent = result.preview ? "预览模拟" : "模型提示";
        el("clueText").textContent = result.text;
        el("clue").hidden = false;
      } else {
        resetHint();
        reviews[task.key] = {title:task.title, text:result.text, preview:!!result.preview};
        show(task.key);
        task.done?.();
      }
      info(hint ? "根据提示继续作答。" : kind === "explain" ?
        (result.preview ? "这是预览示例，发布后可在会话中生成讲解。" : "讲解已生成，引用条文请对照原文核实。") : "反馈已生成，可继续修改或查看。");
      el(hint ? "clue" : "review").scrollIntoView({block:"nearest"});
    });
  }
  el("grade").onclick = () => run("grade");
  if (el("hint")) el("hint").onclick = () => run("hint");
  /* lesson */
  /* tools */
})();
