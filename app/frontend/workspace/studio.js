// New assistants use the full window. Saved versions keep their existing editor.
function createAssistantStudio() {
  const dialog = $("#agentsDialog"), thread = $("#studioThread"), messages = $("#studioMessages");
  const trialInput = $("#trialInput"), trialLog = $("#trialLog"), trialStatus = $("#trialStatus");
  const panelButtons = [...$("#studioTabs").querySelectorAll("button[data-panel]")];
  const narrow = matchMedia("(max-width: 800px)");
  let trialBase = null;
  let trial = [], tab = "preview", edited = false, active = false, ready = false;
  const show = (node, value) => node.classList.toggle("is-hidden", !value);
  function node(tag, text) {
    const item = document.createElement(tag);
    item.textContent = text;
    return item;
  }
  function select(name) {
    tab = name === "create" && !narrow.matches ? "preview" : name;
    dialog.dataset.panel = tab;
    for (const b of panelButtons) b.setAttribute("aria-pressed", String(b.dataset.panel === tab));
    show($("#studioPreview"), tab === "preview");
    show($("#studioSettings"), tab === "settings");
    show($("#studioTrial"), tab === "trial");
    show($("#deliveryBoard"), tab === "progress");
    show($("#studioHistory"), tab === "history");
  }
  panelButtons.forEach(b => b.onclick = () => select(b.dataset.panel));
  narrow.addEventListener("change", () => { if (active) select(tab); });
  function focusPrompt() {
    if (narrow.matches) select("create");
    $("#agentBuildPrompt").focus();
  }
  function answer(text, send) {
    const prompt = $("#agentBuildPrompt");
    if (agentEditor.busy) return;
    const pending = Boolean(prompt.value.trim());
    prompt.value = pending ? prompt.value + "，" + text : text;
    prompt.dispatchEvent(new Event("input"));
    focusPrompt();
    if (send && !pending) $("#agentBuilderForm").requestSubmit();
  }
  $("#studioStart").onclick = focusPrompt;
  $("#studioManual").onclick = () => $("#manualTeaching").click();
  document.querySelectorAll(".studio-starters button").forEach(b => b.onclick = () => answer(b.textContent, true));
  function bubble(parent, who, text) {
    const line = node("div", text);
    line.className = "studio-line " + who;
    parent.append(line);
    return line;
  }
  function bottom() { thread.scrollTop = thread.scrollHeight; }
  function expandChoice(text) {
    const buttons = messages.querySelectorAll(".studio-choices button");
    if (!buttons.length) return text;
    const values = text.trim().replace(/^(?:选择|选)/, "").replace(/[。！!]$/, "").split(/[、,，和及]+/);
    const selected = new Set();
    for (const part of values) {
      const match = part.trim().match(/^第?([一二三四1-4])(?:个|项|种)?$/);
      if (!match) return text;
      const index = Number(match[1]) || "一二三四".indexOf(match[1]) + 1;
      if (!buttons[index - 1]) return text;
      selected.add(buttons[index - 1].textContent);
    }
    return [...selected].join("，");
  }
  function record(text) {
    $("#studioIdeas").open = false;
    thread.classList.add("started");
    messages.querySelectorAll(".studio-choices").forEach(n => n.remove());
    bubble(messages, "author", text);
    bottom();
  }
  function say(text, choices = []) {
    bubble(messages, "assistant", text);
    if (choices.length) {
      const group = node("div", "");
      group.className = "studio-choices";
      for (const value of choices) {
        const b = node("button", value);
        b.type = "button";
        b.onclick = () => answer(value, true);
        group.append(b);
      }
      if (choices.length > 2) group.append(node("small", "也可以输入多个编号，例如 1、3。"));
      messages.append(group);
    }
    bottom();
  }
  function clearTrial() {
    trial = [];
    trialLog.replaceChildren();
    trialInput.value = "";
    trialStatus.textContent = "";
  }
  function reset() {
    active = edited = ready = false;
    dialog.classList.remove("creating");
    $("#agentVersionPane").before($("#agentForm"));
    $("#agentBuilderPane").append($("#agentBuildPreview"));
    $("#studioCanvas").replaceChildren();
    $("#studioSummary").replaceChildren();
    messages.replaceChildren();
    thread.classList.remove("started");
    $("#studioIdeas").open = true;
    $("#studioIdeas details").open = false;
    $("#studioFinal").open = false;
    show($("#studioSetup"), true);
    show($("#studioEmpty"), true);
    show($("#studioSummary"), false);
    show($("#studioNotice"), false);
    clearTrial();
    $("#studioTitle").textContent = "创建学习助手";
    $("#studioSettings").scrollTop = 0;
  }
  function open() {
    active = true;
    dialog.classList.add("creating");
    $("#studioFinal").append($("#agentForm"));
    $("#studioSettings").append($("#agentBuildPreview"));
    select(narrow.matches ? "create" : "preview");
    thread.scrollTop = 0;
    dialog.scrollTop = 0;
    update(false, false, false);
  }
  function summarize(plan, hasPreview = false) {
    show($("#studioSetup"), false);
    show($("#studioEmpty"), false);
    $("#studioTitle").textContent = plan.title;
    const summary = $("#studioSummary");
    summary.replaceChildren();
    show(summary, !hasPreview);
    if (hasPreview) return;
    const heading = node("small", plan.mode === "chat" ? "对话助手" : "工作台方案");
    summary.append(heading, node("h2", plan.title), node("p", plan.goal));
    for (const [label, value] of [["怎么使用", plan.steps], ["你会得到", plan.result]]) {
      summary.append(node("strong", label), node("p", value));
    }
    const btn = node("button", ready ? "去试用对话" : "查看助手设置");
    btn.className = "agent-secondary";
    btn.onclick = () => select(ready ? "trial" : "settings");
    summary.append(btn);
  }
  function generated(result, plan) {
    messages.querySelectorAll(".studio-choices").forEach(n => n.remove());
    fillAgentFields(result.spec);
    edited = false;
    ready = true;
    clearTrial();
    $("#studioCanvas").replaceChildren();
    if (result.spec.workspace) appendWorkspacePreview($("#studioCanvas"), result.spec.workspace, "工作台隔离预览");
    summarize(plan, Boolean(result.spec.workspace));
    select(result.spec.workspace ? "preview" : "trial");
  }
  function patched(result) {
    if (result.scope === "rules") {
      $("#agentInstructions").value = result.spec.instructions;
      $("#agentStyle").value = result.spec.response_style;
      clearTrial();
      select("trial");
      return true;
    }
    const workspace = result.spec.workspace, canvas = $("#studioCanvas");
    const frame = canvas.querySelector("iframe");
    const keepInputs = frame?.previewLoaded && result.changed_files.length === 1 &&
      result.changed_files[0] === "styles.css" && agentEditor.workspace.background_image_id === workspace.background_image_id;
    // Only send new styles into the sandbox. Trial values never leave the frame.
    if (keepInputs) {
      frame.contentWindow.postMessage({channel:"studio-preview-style", bridgeToken:frame.bridgeToken,
        css:workspaceFile(workspace, "styles.css")}, "*");
      frame.workspaceSpec = workspace;
    } else {
      canvas.replaceChildren();
      appendWorkspacePreview(canvas, workspace, "工作台隔离预览");
    }
    fillWorkspaceFields(workspace);
    select("preview");
    return keepInputs;
  }
  function update(hasPlan, current, pending, fallback = null) {
    const newBase = fallback && fallback !== trialBase;
    trialBase = fallback;
    if (!active) return;
    const manual = !hasPlan && $("#agentName").value.trim() && $("#agentRole").value.trim() && $("#agentInstructions").value.trim();
    ready = Boolean((current || manual) && !pending);
    const busy = agentEditor.busy;
    for (const b of document.querySelectorAll("#studioBar button:not(#cancelAgentBuildBtn),#studioThread button,#studioSettings :is(input,select,textarea,button)")) {
      b.disabled = busy;
    }
    for (const b of document.querySelectorAll("#studioDraft,#studioPublish,#trialForm button,#trialInput")) b.disabled = busy || !ready;
    if (trialBase && !pending) {
      trialInput.disabled = $("#trialForm button").disabled = busy;
      if (newBase) trialStatus.textContent = "可先试用已生成的助教指令，发送会调用当前模型。";
    }
    $("#trialClear").disabled = busy;
    trialInput.placeholder = ready || trialBase ? "试着向助手提一个问题…" : "先生成助手，再来这里对话";
    $("#studioState").textContent = busy ? "处理中…" : ready ? "尚未保存" : hasPlan ? "等待生成" : "制作中";
    const stale = !ready && Boolean($("#studioCanvas").childElementCount || (!trialBase && trial.length));
    show($("#studioNotice"), stale);
    $("#studioNotice").textContent = "当前显示的是上一版。请先处理改动，再试用或保存。";
    show($("#studioFinal"), !hasPlan || current);
    show($("#agentBuildPreview"), Boolean(current));
  }
  function invalidate() {
    ready = false;
    clearTrial();
  }
  $("#agentForm").addEventListener("input", () => {
    if (!active) return;
    $("#studioTitle").textContent = $("#agentName").value.trim() || "创建学习助手";
    edited = true;
    clearTrial();
    teaching.changed();
  });
  function mayReplace() {
    if (agentEditor.workspace) return confirm("重新设计会按助手方案重建页面，替换当前工作台和手动编辑的最终配置。继续吗？");
    return !edited || confirm("重新生成会替换手动编辑的最终配置。继续吗？");
  }
  $("#studioBack").onclick = () => {
    if (agentEditor.busy || !confirmAgentEditorChange()) return;
    resetAgentBuilder();
    $("#agentEditorPane").classList.add("is-hidden");
    $("#newAgentBtn").focus();
  };
  function save(publish) {
    if (!ready || agentEditor.busy) return;
    const form = $("#agentForm");
    if (!form.checkValidity()) {
      select("settings");
      $("#studioFinal").open = true;
      form.reportValidity();
      return;
    }
    form.requestSubmit(form.querySelector(publish ? '[value="publish"]' : '[value="draft"]'));
  }
  $("#studioDraft").onclick = () => save(false);
  $("#studioPublish").onclick = () => save(true);
  $("#trialClear").onclick = clearTrial;
  $("#trialForm").onsubmit = async event => {
    event.preventDefault();
    const prompt = trialInput.value.trim();
    if (!prompt || agentEditor.busy || (!ready && (!trialBase || trialInput.disabled))) return;
    const cloud = personal.requestOptions([], {history:true});
    const history = cloud && !cloud.history ? [] : trial.slice(-4);
    if (cloud && !confirm("将向 " + personal.name + " 发送助手指令、本次试用消息" +
      (history.length ? "及最近 " + history.length + " 轮试用记录" : "") +
      "。调用一次，可能产生费用。继续吗？")) return;
    const id = ++agentBuilder.request, controller = new AbortController();
    agentBuilder.controller = controller;
    setAgentEditorBusy(true);
    teaching.update();
    const line = bubble(trialLog, "author", prompt);
    trialLog.scrollTop = trialLog.scrollHeight;
    trialStatus.textContent = "正在试用…";
    const cancel = $("#cancelAgentBuildBtn");
    $("#studioBar").append(cancel);
    show(cancel, true);
    try {
      const response = await apiFetch("/agents/teaching/trial", {
        method:"POST", headers:{"Content-Type":"application/json"}, signal:controller.signal,
        body:JSON.stringify({prompt, history, cloud, role:trialBase?.role ?? $("#agentRole").value.trim(),
          instructions:trialBase?.instructions ?? $("#agentInstructions").value.trim(), response_style:trialBase?.response_style ?? $("#agentStyle").value.trim()})
      });
      const data = await response.json();
      if (id !== agentBuilder.request || controller.signal.aborted) throw new Error("已取消");
      if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "请检查试用内容。");
      trial.push({user:prompt, assistant:data.text});
      trialInput.value = "";
      const reply = bubble(trialLog, "assistant", "");
      reply.innerHTML = renderText(data.text);
      reply.scrollIntoView({block:"start"});
      trialStatus.textContent = data.mock ? "模拟回复" : cloud && !cloud.history ?
        "个人 API 未开启历史，本次只发送当前问题。" : "仅在本页保留，最多参考最近四轮试用。";
    } catch (e) {
      if (id !== agentBuilder.request) return;
      line.remove();
      trialStatus.textContent = (controller.signal.aborted ? "已取消" : e.message) + "，输入已保留。";
    } finally {
      if (id === agentBuilder.request) {
        show(cancel, false);
        $("#agentBuildActions").append(cancel);
        agentBuilder.controller = null;
        setAgentEditorBusy(false);
        teaching.update();
      }
    }
  };
  trialInput.onkeydown = event => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault(); $("#trialForm").requestSubmit();
    }
  };
  return {open, reset, select, record, expandChoice, say, summarize, generated, patched, update, invalidate, focusPrompt, mayReplace,
    canSave:() => !active || ready};
}
