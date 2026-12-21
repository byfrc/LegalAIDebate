// New assistants only. Progress is persisted on explicit request.
function createTeachingBuilder() {
  const studio = createAssistantStudio();
  const history = createStudioHistory(restore);
  const delivery = createDeliveryBoard(studio, revise);
  const awaiting = "要求已变更，尚未实现。请点击「继续实现」或按方案重新生成。";
  function revise(i,action,text) {
    if (!lastPreview || !plan || agentEditor.busy || prompt.value.trim()) return;
    if (action === "continue") {
      prompt.value = plan.requirements[i].request;
      prompt.dispatchEvent(new Event("input"));
      studio.focusPrompt();
      return;
    }
    const next = structuredClone(plan);
    const result = structuredClone(lastPreview);
    const checks = result.requirement_checks ||= [];
    if (action === "remove") {
      if (!confirm("仅移除这项验收要求，现有页面和必需能力均保持不变。继续吗？")) return;
      next.requirements.splice(i,1);
      checks.splice(i,1);
    } else if (action === "verify") {
      if (checks[i]?.status !== "pending") return;
      checks[i] = {...checks[i],status:"verified",evidence:"制作者已试用并核对。"};
    } else {
      next.requirements[i] = {request:text,origin:"explicit",priority:"must",expected:text,check:text};
      checks[i] = {request:text,status:"unmet",evidence:awaiting};
    }
    const spec = serializeAgentFormPayload("",false);
    delete spec.publish;
    history.sync(spec);
    result.spec = {...result.spec,...spec};
    result.summary = action==="remove" ? "移除验收要求" : action==="verify" ? "核对验收要求" : "更新验收要求";
    result.changed_files = [];
    plan = next;
    lastPreview = agentBuilder.preview = result;
    failed = recovery = null;
    delivery.set();
    history.record(result,plan,text || result.summary);
    renderChecks();
    renderAgentBuildPreview(result);
    message("");
    update();
  }
  const scopePicker = $("#studioScope"), locks = $("#studioLocks");
  const protectedFiles = () => [...locks.querySelectorAll("input:checked")].map(n => n.value);
  const hints = {
    auto:"", style:"只修改 CSS，保留页面结构和交互。", layout:"可调整结构和样式，保留文字和控件。",
    content:"可改标题、按钮文字和说明，保留结构和逻辑。", interaction:"只修改现有脚本。新增控件请选综合修改。",
    rules:"只更新对话指令和回答风格，页面内的反馈标准保持原样。", page:"可修改结构、样式和交互，保留助手指令。"
  };
  let recovery = null;
  function repairLabel() {
    const labels = {"script.js":"交互脚本", "styles.css":"样式", "index.html":"页面结构", "manifest.json":"能力清单"};
    if (!recovery.targets.length) return "重新检查";
    return recovery.targets.length === 1 ? "修复" + labels[recovery.targets[0]] : "补全剩余文件";
  }
  function scopeHint() {
    const n = protectedFiles().length;
    locks.querySelector("summary").textContent = n ? "已保护 " + n + " 项" : "保护文件";
    $("#studioScopeHint").textContent = hints[scopePicker.value];
  }
  scopePicker.onchange = locks.onchange = scopeHint;
  const prompt = $("#agentBuildPrompt"), status = $("#agentBuildStatus");
  const card = $("#teachingCard"), build = $("#teachingBuild"), mode = $("#teachingMode");
  const progress = $("#teachingProgress"), original = $("#teachingOriginal p");
  const fields = [
    ["title", "助手名称", 1, 48], ["audience", "谁会使用", 1, 100],
    ["goal", "学习目标", 2, 240], ["materials", "学习材料", 2, 300],
    ["steps", "使用步骤", 4, 700], ["feedback", "反馈标准", 3, 400], ["result", "成果形式", 2, 240]
  ];
  const controls = {};
  const options = ["hints", "search", "records", "export"];
  const rounds = $("#teach-rounds");
  for (let n = 1; n <= 8; n++) rounds.add(new Option(n + " 轮", String(n)));
  const steps = {plan:"教学方案", base:"助教指令", page:"工作台", patch:"工作台修改"};
  let plan, base, lastPreview, failed, requests, editing, dirty, manualPlan, turns, imagesPending;
  const hasPage = () => Boolean(!editing && !dirty && agentEditor.workspace &&
    (lastPreview || (!plan && agentEditor.sourceVersion === "example")));
  const show = (node, visible) => node.classList.toggle("is-hidden", !visible);
  function message(text, error = false) {
    status.textContent = text;
    status.classList.toggle("is-error", error);
  }
  function reset() {
    recovery = null;
    plan = base = lastPreview = failed = null;
    delivery.set();
    history.reset();
    studio.reset();
    $("#studioBudget").value = "default";
    scopePicker.value = "auto";
    locks.open = false;
    locks.querySelectorAll("input").forEach(e => e.checked = false);
    scopeHint();
    show($("#studioScopeBar"), false);
    show($("#studioExplain"), false);
    turns = 0;
    imagesPending = false;
    requests = [];
    dirty = manualPlan = false;
    original.textContent = "";
    $("#teachingChecks div").replaceChildren();
    $("#teachingBase p").textContent = "";

    $("#teachingLimits").replaceChildren();
    card.querySelectorAll("details").forEach(node => node.open = false);
    $("#agentBuildActions").append($("#cancelAgentBuildBtn"));
    show(card, false);
    show(progress, false);
    $("#agentBuildPreviewHeading").textContent = "生成方案 · 尚未保存";
  }
  function configure(isEditing) {
    editing = isEditing;
    if (!editing) studio.open();
    show($("#manualTeaching"), !editing);
    count();
  }
  function count() {
    const size = [...prompt.value].length;
    $("#teachingCount").textContent = size > 4000
      ? editing ? size + " 字 · 超过 4000 字，请分次修改" :
        size + " 字 · 本次仅处理前 4000 字，其余 " + (size - 4000) + " 字将留在输入框，等待补充"
      : size + " / 4000 字" + (hasPage() ? " · 基于当前预览修改" : !editing && plan ? " · 可在此补充新要求" : "");
    $("#teachingCount").classList.toggle("over", size > 4000);
  }
  const controlsForOption = key => $("#teach-" + key);
  function readPlan() {
    const result = {...plan, mode: mode.value, public_knowledge: $("#teachingKnowledge").checked};
    result.components = {rounds:Number(rounds.value)};
    options.forEach(key => result.components[key] = controlsForOption(key).checked);
    fields.forEach(([key]) => result[key] = controls[key].value.trim());
    return result;
  }
  function update() {
    if (editing) return;
    const patch = hasPage();
    const pending = Boolean(prompt.value.trim() || (patch && draftImages("agent").length));
    const retry = failed && failed !== "plan" && !pending;
    const repair = recovery && retry && failed === "page";
    show($("#studioExplain"), retry && failed === "page" && !patch && mode.value === "custom" && !agentEditor.busy);
    $("#generateAgentBtn").textContent = patch ? (failed === "patch" ? "重试修改" : "修改工作台") : failed === "plan" ? "重试" : "发送";
    show($("#manualTeaching"), !plan && !patch);
    $("#studioDirect").textContent = repair ? repairLabel() : patch ? (pending ? "重新设计" : "调整方案") : retry ? "重试" + steps[failed] : "直接生成";
    $("#studioDirect").disabled = agentEditor.busy || (!patch && !plan && !pending && !draftImages("agent").length);
    $("#generateAgentBtn").disabled = agentEditor.busy || (!pending && !draftImages("agent").length);
    $("#applyAgentBuildBtn").disabled = agentEditor.busy || !lastPreview || pending;
    studio.update(Boolean(plan), Boolean(lastPreview), pending, !lastPreview && base?.spec);
    show($("#studioScopeBar"), patch);
    delivery.render(plan,base,lastPreview,pending);
    history.update(pending || !!draftImages("agent").length, !lastPreview);
    if (lastPreview?.spec.workspace?.required_capabilities?.length ||
        lastPreview?.requirement_checks?.some(check => check.status === "unmet")) {
      $("#studioPublish").disabled = true;
      $("#studioPublish").title = "请先解决开发进度中未满足的要求，或保存进度。";
    } else $("#studioPublish").title = "";
    if (patch) prompt.placeholder = "描述要改的区域、样式或功能，其他部分会尽量保留…";
    else if (plan) prompt.placeholder = "继续补充想法，或告诉我想改哪里…";
    count();
    if (!plan) return;
    build.disabled = agentEditor.busy || pending;
    build.textContent = repair ? "重新生成全部文件" : patch ? "按方案重新生成" : failed && failed !== "plan" ? "重试" + steps[failed] :
      lastPreview ? "重新生成预览" : dirty ? "按修改后的方案生成" : "按推荐方案生成";
    if (manualPlan && !failed && !lastPreview) build.textContent = "按填写的方案生成";
    show($("#teachingChat"), failed === "page");
    show($("#teachingBase"), Boolean(base));
    show($("#teachingComponents"), !["custom","chat"].includes(mode.value));
    show($("#roundsLabel"), mode.value === "debate");
    $("#teachingModeHint").textContent = {
      chat: "在本地生成助教指令，不创建页面。",
      grading: "根据题干和标准逐项批改，学生修改再答后查看参考分析。",
      case: "引导学生提炼争点、区分事实与推断，完成分析后根据反馈补答。",
      debate: "按轮次记录双方一辩、二辩、三辩的发言。可复盘当前轮或汇总全部轮次。",
      compare: "左右对照两份材料，分析主张、依据和论证缺口。",
      explain: "左侧输入概念或问题，右侧显示讲解。页面在本机组装，实际讲解时才调用模型。",
      custom: "用当前模型生成自定义页面，生成需要一次调用，自动修复次数由输入框下方的选项决定。失败可单独重试。"
    }[mode.value];
  }
  function restore(entry, index, resume=false, missing=false) {
    recovery = null;
    delivery.set();
    base = null;
    const {result} = entry;
    if (resume) {
      resetAgentBuilder();
      editing = false;
      studio.open();
      prompt.value = "";
      agentEditor.sourceVersion = "progress";
      requests = [entry.request];
    }
    const old = agentEditor.workspace, page = result.spec.workspace;
    const samePlan = !dirty && JSON.stringify(plan) === JSON.stringify(entry.plan);
    if (!samePlan && entry.plan) renderPlan({plan:entry.plan,model_used:"制作历史"});
    if (!entry.plan) { plan = null; show(card,false); show($("#studioSetup"),false); }
    dirty = false;
    failed = null;
    lastPreview = agentBuilder.preview = result;
    const withoutCSS = w => ({...w, files:workspaceFiles(w).filter(f => f.path !== "styles.css"), styles_css:""});
    const cssOnly = !resume && samePlan && old && page && JSON.stringify(withoutCSS(old)) === JSON.stringify(withoutCSS(page))
      && result.spec.name === $("#agentName").value && result.spec.instructions === $("#agentInstructions").value
      && result.spec.response_style === $("#agentStyle").value;
    if (cssOnly) {
      studio.patched({...result,scope:"style",changed_files:["styles.css"]});
      fillAgentFields(result.spec);
    } else studio.generated(result,plan || {title:result.spec.name});
    $("#studioTitle").textContent = result.spec.name;
    $("#teachingBase p").textContent = result.spec.instructions;
    renderAgentBuildPreview(result);
    $("#agentBuildPreviewHeading").textContent = "已恢复第 " + (index+1) + " 步 · 尚未保存";
    studio.say((resume ? "已载入本机进度" : "已恢复") + " · 第 " + (index+1) + " 步，" + result.summary);
    message(missing ? "原背景图缺失，请重新添加图片。" : "",missing);
    update();
    return true;
  }
  function changed() {
    if (editing || agentEditor.busy) return;
    if (failed === "patch") failed = null;
    if (lastPreview && !dirty) {
      const spec = serializeAgentFormPayload("",false);
      delete spec.publish;
      history.sync(spec);
    }
    if (plan) {
      const pending = Boolean(prompt.value.trim());
      message(pending ? "有尚未发送的想法，请先发送或清空。" : "");
      if (lastPreview) $("#agentBuildPreviewHeading").textContent = pending ? "上次预览 · 补充要求尚未处理" :
        lastPreview.changed_files ? "工作台已修改 · 尚未保存" : "生成方案 · 尚未保存";
    } else message("");
    update();
  }
  function invalidate() {
    delivery.set();
    recovery = null;
    studio.invalidate();
    base = lastPreview = failed = null;
    dirty = true;
    agentBuilder.preview = null;
    show(progress, false);
    $("#agentBuildPreviewHeading").textContent = "上次预览 · 方案已修改，请重新生成";
    update();
  }
  function imagesChanged() {
    if (editing) return;
    imagesPending = true;
    if (!plan || hasPage()) return update();
    invalidate();
    message("参考图片已变更。可合并到方案，或使用当前方案重新生成页面。");
  }
  function textNode(tag, text) {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
  }
  for (const [key, caption, rows, limit] of fields) {
    const label = textNode("label", caption);
    const input = document.createElement("textarea");
    input.id = "teach-" + key;
    input.rows = rows;
    input.placeholder = caption + "（最多 " + limit + " 字）";
    controls[key] = input;
    label.append(input);
    $("#teachingFields").append(label);
  }
  function renderChecks() {
    const checks = $("#teachingChecks div");
    checks.replaceChildren();
    $("#teachingChecks summary").textContent = "逐项核对要求（" + plan.requirements.length + "）";
    const labels = {explicit:"原要求", inferred:"系统建议", unsupported:"暂不支持"};
    plan.requirements.forEach((r, i) => {
      const item = document.createElement("div");
      const remove = textNode("button", "移除");
      remove.type = "button";
      remove.className = "agent-secondary";
      remove.onclick = () => {
        if (lastPreview) return revise(i,"remove");
        plan.requirements.splice(i, 1);
        renderChecks();
        invalidate();
      };
      item.append(textNode("b", labels[r.origin] + " · " + r.request), remove, textNode("small", r.check));
      checks.append(item);
    });
    const limits = [...plan.limitations, ...plan.requirements.filter(r => r.origin === "unsupported").map(r => r.request)];
    $("#teachingLimits").textContent = limits.length ? "暂不能满足或需要调整的内容\n" + [...new Set(limits)].join("\n") : "";
  }
  function renderPlan(data) {
    plan = data.plan;
    manualPlan = data.model_used === "手动填写";
    $("#teachingOrigin").textContent = manualPlan ? "手动填写 · 可编辑" :
      data.model_used === "mock" ? "模拟方案 · 未调用真实模型" : "系统建议 · " + data.model_used;
    fields.forEach(([key]) => controls[key].value = plan[key]);
    mode.value = plan.mode;
    rounds.value = String(plan.components?.rounds ?? 3);
    options.forEach(key => controlsForOption(key).checked = plan.components?.[key] ?? (key === "hints"));
    $("#teachingKnowledge").checked = plan.public_knowledge;
    original.textContent = requests.join("\n\n");
    renderChecks();
    $("#teachingChecks").open = false;
    invalidate();
    dirty = false;
    show(card, true);
    prompt.placeholder = "继续补充想法，或告诉我想改哪里…";
    count();
    studio.summarize(plan, Boolean($("#studioCanvas").childElementCount));
  }
  card.addEventListener("input", () => {
    invalidate();
    message("方案已修改，重新生成后即可试用和保存。");
  });
  $("#teachingAdd").onclick = studio.focusPrompt;
  function direct() {
    if (recovery && failed === "page" && !prompt.value.trim()) return run("page");
    if (hasPage() && !prompt.value.trim() && !draftImages("agent").length) return studio.select("settings");
    if (!plan || prompt.value.trim() || (imagesPending && draftImages("agent").length)) return run("plan", false, true);
    return run(failed === "page" && base ? "page" : "base");
  }
  $("#studioDirect").onclick = direct;
  prompt.addEventListener("keydown", event => {
    if (!editing && event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      $("#agentBuilderForm").requestSubmit();
    }
  });
  $("#teachingChat").onclick = () => { mode.value = "chat"; invalidate(); run("base"); };
  $("#studioExplain").onclick = () => {
    if (!confirm("保留教学方案，改为左侧输入、右侧讲解。自定义布局和特殊交互不会保留。组装页面不调用 API，继续吗？")) return;
    mode.value = "explain";
    invalidate();
    run("base");
  };
  $("#manualTeaching").onclick = () => run("plan", true);
  build.onclick = () => run(failed === "page" && base && !recovery ? "page" : "base");
  function validateFields() {
    for (const [key, label, , limit] of fields) {
      const value = controls[key].value.trim();
      if (!value || [...value].length > limit) {
        message("请检查「" + label + "」，需要填写 1 至 " + limit + " 字。", true);
        studio.select("settings");
        controls[key].focus();
        return false;
      }
    }
    return true;
  }
  async function run(start, manual = false, directBuild = false) {
    if (agentEditor.busy || editing) return;
    const patch = start === "patch";
    if (patch && !hasPage()) return;
    const images = [...draftImages("agent")];
    const chars = [...studio.expandChoice(prompt.value)];
    const chunk = chars.slice(0, 4000).join("");
    if ((patch || start === "plan") && !manual && !chunk.trim() && !images.length) {
      message("请先描述需求或添加图片。", true);
      prompt.focus();
      return;
    }
    if (images.some(image => image.pending || image.error || !image.id)) return message("请等待图片上传完成或移除失败图片。", true);
    if (!patch && plan && !validateFields()) return;
    if (!patch && !studio.mayReplace()) return;
    if (!patch && start !== "plan" && (!plan || prompt.value.trim())) return;
    let confirmed = plan && readPlan();
    const repair = start === "page" && confirmed.mode === "custom" ? recovery : null;
    const recheck = repair && !repair.targets.length;
    const callsModel = !recheck && !manual && (patch || start === "plan" || confirmed.mode === "custom");
    let cloud = callsModel ? personal.requestOptions(images) : null;
    const choice = $("#studioBudget").value;
    const limit = choice === "default" ? (!cloud && modelPicker.provider === "ollama" ? 3 : 0) : choice === "ask" ? 3 : Number(choice);
    const cost = choice === "ask" ? "每次追加前询问，最多 3 次" :
      limit ? "允许额外调用最多 " + limit + " 次修复，发送相关页面源码、能力、诊断和所选图片" : "不自动追加调用";
    const scope = repair ? "确认后的方案、相关页面源码、能力定义和错误位置（不含试填内容），仅修复 " + repair.targets.join("、") :
      patch ? "本次要求、相关页面源码及能力定义，或涉及的助教指令和回答风格（不含试用输入）" :
      start === "plan" ? (plan ? "补充要求、已有助手方案及上轮问题" : "本次需求") : "确认后的助手方案";
    if (cloud && !confirm("将向 " + personal.name + " 发送" + scope + (images.length ? "及所选参考图片" : "") +
        "，本步调用 1 次，可能产生费用。" + (start === "plan" ? "生成页面将另行确认" : cost) + "。是否继续？")) return;
    if (start === "base") recovery = null;
    const id = ++agentBuilder.request;
    const controller = new AbortController();
    agentBuilder.controller = controller;
    let step = start, timedOut = false;
    const current = () => id === agentBuilder.request && !controller.signal.aborted;
    async function request(stage, payload) {
      step = stage;
      show(progress, true);
      progress.textContent = stage === "patch" ? "正在修改当前工作台并检查代码…" : stage === "plan" ? "正在理解你的想法…" :
        stage === "base" ? "2 / 3　正在生成助教指令…" : repair ? "正在" + repairLabel() + "…" : "3 / 3　正在生成并检查工作台…";
      if (payload.repair_round) progress.textContent = "正在修复并重新检查 · " + payload.repair_round + " / " + limit;
      delivery.set(stage,"",progress.textContent);
      delivery.render(plan,base,lastPreview,true);
      const timeout = {patch:155000, page:140000}[stage] || 95000;
      const timer = setTimeout(() => { timedOut = true; controller.abort(); }, timeout);
      try {
        const response = await apiFetch("/agents/teaching/" + stage, {
          method:"POST", headers:{"Content-Type":"application/json"}, signal:controller.signal,
          body:JSON.stringify(payload)
        });
        const data = await response.json();
        if (!current()) throw new DOMException("已取消", "AbortError");
        if (!response.ok) {
          const detail = data.detail;
          if (stage === "page" && confirmed.mode === "custom") {
            if (detail?.code === "file.expired") recovery = null;
            else if (detail?.recovery) recovery = detail.recovery;
          }
          const error = new Error(typeof detail === "string" ? detail : detail?.message ?
            studioDiagnosticText(detail) : "请检查输入长度、方案字段及参考图片。");
          if (detail?.message) error.detail = detail;
          throw error;
        }
        return data;
      } finally { clearTimeout(timer); }
    }
    // One backend attempt per round. Static and iframe failures share a counter.
    let testing = false;
    async function checked(stage, body, custom) {
      const modifying = stage === "patch";
      const seen = new Set();
      let round = 0;
      const deadline = Date.now() + 300000;
      while (current()) {
        let result, issue;
        try {
          testing = false;
          result = await request(stage,{...body,repair_round:round});
          if (!current()) throw new DOMException("取消","AbortError");
          if (!result.spec.workspace || result.scope === "rules") return result;
          testing = true;
          progress.textContent = "正在隔离检查页面、交互和窄屏布局…";
          delivery.set("test","",progress.textContent);
          delivery.render(plan,base,lastPreview,true);
          issue = await checkStudioPage(result,modifying ? body.spec.workspace : null,controller.signal,custom);
          if (!current()) throw new DOMException("取消","AbortError");
          if (!issue) {
            if (modifying) {
              result.repaired = round > 0;
            }
            (result.checks ||= []).push("页面启动","窄屏预览");
            return result;
          }
          if (!modifying && custom && issue.file) {
            recovery = {targets:[issue.file],probe:{workspace:result.spec.workspace,
              issue:issue.probe,line:issue.line,column:issue.column}};
          }
        } catch (error) {
          if (!current() || !error.detail) throw error;
          issue = error.detail;
          if (!modifying && !issue.recovery?.targets.length) throw error;
          if (modifying && !["interaction","binding","markup","script.syntax_error","patch","format"].includes(issue.code)) throw error;
        }
        const reason = studioDiagnosticText(issue);
        if (!custom && !modifying || !issue.file && !modifying || result?.model_used === "platform" ||
            issue.probe === "timeout" || recheck || round >= limit) throw new Error(reason);
        const key = [issue.file,issue.reason || issue.code,issue.line,issue.column].join("/");
        if (seen.has(key)) throw new Error(reason+"\n同一问题重复出现，已停止自动修复。");
        if (Date.now() >= deadline) throw new Error(reason+"\n已达到修复时限。");
        seen.add(key);
        if (choice === "ask" && !confirm(reason+"\n再调用一次"+(cloud ? personal.name+"，发送相关源码和诊断，可能产生费用" : "当前模型")+"进行修复？")) throw new Error(reason);
        if (!current()) throw new DOMException("取消","AbortError");
        round++;
        if (modifying) {
          if (body.protected_files.includes(issue.file)) throw new Error(reason);
          body = {...body,repair_issue:issue.probe || (issue.file === "styles.css" ? "style" : issue.file === "index.html" ? "empty" : "script")};
        } else {
          body = {...body,resume:recovery.token,probe:recovery.probe};
        }
      }
      throw new DOMException("取消","AbortError");
    }
    failed = null;
    setAgentEditorBusy(true);
    update();
    show($("#cancelAgentBuildBtn"), true);
    $("#studioBar").append($("#cancelAgentBuildBtn"));

    message("");
    const image_ids = images.map(item => item.id);
    function consumeImages() {
      imagesPending = false;
      images.forEach(item => URL.revokeObjectURL(item.url));
      imageDrafts.agent = draftImages("agent").filter(item => !images.includes(item));
      renderImageDrafts("agent");
    }
    try {
      if (patch) {
        const spec = serializeAgentFormPayload("", false);
        delete spec.publish;
        const body = {prompt:chunk, spec, requirements:plan?.requirements || [], cloud, image_ids, scope:scopePicker.value, protected_files:protectedFiles()};
        const result = await checked("patch",body,plan?.mode === "custom");
        if (!current()) return;
        const previous = workspaceCapabilities(spec.workspace);
        const added = workspaceCapabilities(result.spec.workspace).filter(item =>
          !previous.some(old => old.id === item.id && old.kind === item.kind));
        if (added.length && !confirm("这次修改会新增平台操作「" + added.map(item => item.label + " (" + item.kind + ")").join("、") +
            "」。发布后工作台可以调用这些操作，是否采用？")) {
          message("已保留当前工作台和修改要求。");
          return;
        }
        history.sync(spec);
        const retained = studio.patched(result);
        if (result.scope === "rules") $("#teachingBase p").textContent = result.spec.instructions;
        failed = null;
        const labels = {"index.html":"页面结构", "styles.css":"样式", "script.js":"交互逻辑"};
        const changes = result.changed_files.map(file => labels[file]);
        if (spec.workspace.background_image_id !== result.spec.workspace.background_image_id) changes.push("背景图");
        if (added.length) changes.push("平台操作");
        if (result.scope === "rules") changes.push("助教指令");
        if (lastPreview?.requirement_checks) {
          const fresh = result.requirement_checks || [];
          result.requirement_checks = lastPreview.requirement_checks.map((c,i) => {
            if (c.evidence === awaiting && !chunk.includes(c.request)) return c;
            return fresh[i] || (c.status === "verified" ?
              {...c,status:"pending",evidence:"助手已修改，请重新核对。"} : c);
          });
        }
        recovery = null;
        lastPreview = agentBuilder.preview = result;
        history.record(result, plan, chunk);
        renderAgentBuildPreview(result);
        $("#agentBuildPreviewHeading").textContent = "已更新" + changes.join("、") + " · 尚未保存";
        consumeImages();
        studio.record(chunk + (images.length ? "（附 " + images.length + " 张参考图）" : ""));
        prompt.value = chars.slice(4000).join("");
        const note = result.scope === "rules" ? "工作台未变，可在对话试用中核对。" : retained ? "试填内容已保留。" : "页面已重新加载，请试用新效果。";
        studio.say((result.repaired ? "已自动修复并通过检查。" : "") + result.summary.replace(/[。.!！]+$/, "") + "。" + note +
          (result.warnings?.length ? "请在助手设置中检查操作提示。" : "") +
          (prompt.value.trim() ? "剩余文字留在输入框，请继续发送。" : ""));
        return;
      }
      if (start === "plan") {
        const data = await request("plan", {prompt:chunk, previous:confirmed, manual, cloud, image_ids,
          guided:!manual, direct:directBuild, turns});
        if (!current()) return;
        const text = chunk || (images.length ? "使用参考图片" : "手动填写");
        imagesPending = false;
        requests.push(text);
        studio.record(text + (chunk && images.length ? "（附 " + images.length + " 张参考图）" : ""));
        prompt.value = chars.slice(4000).join("");
        renderPlan(data);
        const guide = data.guidance;
        const checkLimits = !directBuild && (plan.limitations.length ||
          plan.requirements.some(r => r.origin === "unsupported"));
        if (manual || prompt.value.trim() || guide?.ask || checkLimits) {
          if (guide?.ask) turns++;
          const warning = $("#teachingLimits").textContent;
          studio.say(manual ? "可以在助手设置里填写方案，准备好后生成预览。" :
            prompt.value.trim() ? "已处理前 4000 字，剩余文字留在输入框，请继续发送。" :
            warning || guide.message, warning ? [] : guide?.choices);
          if (manual || warning) studio.select("settings");
          else studio.select("create");
          return;
        }
        confirmed = readPlan();
        if (confirmed.mode === "custom" && cloud && !confirm("自定义页面需要向 " + personal.name +
            " 发送当前助手方案" + (images.length ? "和参考图片" : "") + "，生成页面调用一次，可能产生费用。" + cost + "。继续吗？")) {
          studio.say("已保留方案。可以调整设置，或稍后点击直接生成。");
          return;
        }
        if (confirmed.mode !== "custom") cloud = null;
      }
      const background = requests.some(text => /作为背景|用作背景|做背景|背景图|设为背景|设成背景|当背景/.test(text));
      const payload = {plan:confirmed, prompt:background ? "用作背景" : requests[requests.length - 1] || ""};
      if (start !== "page") {
        base = await request("base", payload);
        if (!current()) return;
        $("#teachingBase p").textContent = base.spec.instructions;
        show($("#teachingBase"), true);
      }
      const resume = repair?.token, probe = repair?.probe;
      const result = confirmed.mode === "chat" ? base :
        await checked("page", {...payload, cloud, image_ids, resume, probe}, confirmed.mode === "custom");
      if (!current()) return;
      recovery = null;
      const missing = (result.requirement_checks || []).some(r => r.status === "unmet")
        || Boolean(result.spec.workspace?.required_capabilities?.length);
      failed = null;
      lastPreview = result;
      agentBuilder.preview = result;
      renderAgentBuildPreview(result);
      plan = confirmed;
      dirty = false;
      plan.questions = [];
      studio.generated(result, confirmed);
      history.record(result,confirmed,requests.at(-1) || "按方案生成");
      if (result.spec.workspace) consumeImages();
      $("#agentBuildPreviewHeading").textContent = missing ? "部分完成 · 请检查未满足的要求" : "生成方案 · 尚未保存";
      progress.textContent = missing ? "部分完成 · 请核对要求" : confirmed.mode === "chat" ? "对话助教已生成 · 已跳过工作台" : "已生成 · 请试用工作台";
      studio.say("已生成「" + confirmed.title + "」。" + (confirmed.mode === "chat"
        ? "可以在「对话试用」里提问，看看回复是否合适。" : "可以在右侧试用工作台，也可以继续告诉我想改哪里。"));
      message(missing ? "仍有要求未满足，请在开发进度里核对。" : "", missing);
      if (missing) studio.select("progress");
    } catch (error) {
      if (id !== agentBuilder.request) return;
      failed = step;
      const reason = timedOut ? "请求超时。" : controller.signal.aborted ? "已取消。" : error.message;
      const kept = step === "patch" ? "当前工作台和输入已保留，可重试或清空输入。" :
        step === "page" && recovery ? "方案已保留。点击「" + repairLabel() + "」继续，其他文件保持不变。" :
        step === "page" && confirmed.mode === "custom" ? "教学方案和指令已保留。可重试工作台，或改用本地双栏页，无需再次调用模型生成页面。" :
        step === "page" ? "教学方案和指令已保留，可单独重试工作台。" :
        step === "base" ? "教学方案已保留。" : "输入已保留，可重试或手动填写。";
      progress.textContent = (step === "page" ? "部分完成 · " : "") + steps[step] + "未完成";
      delivery.set(testing ? "test" : step,reason);
      message(reason + "\n" + kept, !controller.signal.aborted || timedOut);
      studio.select("create");
    } finally {
      if (id === agentBuilder.request) {
        if (!failed) delivery.set();
        agentBuilder.controller = null;
        show(progress, false);
        show($("#cancelAgentBuildBtn"), false);
        $("#agentBuildActions").append($("#cancelAgentBuildBtn"));
        setAgentEditorBusy(false);
        update();
        if (plan?.questions.length && !failed && !plan.limitations.length) studio.focusPrompt();
      }
    }
  }
  return {reset, configure, count, changed, imagesChanged, update,
    canSave:publish => studio.canSave() && (!publish || !$("#studioPublish").disabled),
    example:spec => {
      agentEditor.sourceVersion = "example";
      const result = {spec, summary:"载入双栏对比示例", assumptions:[], limitations:[], model_used:"platform"};
      studio.generated(result, {title:spec.name});
      lastPreview = agentBuilder.preview = result;
      history.record(result,null,"载入示例");
      studio.say("已载入双栏对比示例。可以继续描述想改的地方，或直接保存。");
      update();
    },
    dirty:() => Boolean(plan || (!editing && draftImages("agent").length)),
    current:() => Boolean(lastPreview && !prompt.value.trim()), design:() => {
      if (hasPage()) return run("patch");
      if (plan && /^(?:你看着设计|你决定|直接生成|先做出来看看|跳过|都行)[。！!]*$/.test(prompt.value.trim())) {
        studio.record(prompt.value.trim());
        prompt.value = "";
        count();
        update();
        return direct();
      }
      return run("plan");
    }};
}
