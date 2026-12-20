// A handle is valid only for this login. Keys never enter app state or browser storage.
const personal = (() => {
  const el = id => document.getElementById(id);
  const panel = el("personalPanel"), provider = el("personalProvider");
  const notice = el("personalNotice"), controls = el("personalControls");
  const names = {deepseek: "DeepSeek", qwen: "千问", glm: "智谱 GLM"};
  const configured = new Map();
  let knownServices = [];
  let pending = null, target = null, settingsRevision = 0;
  const tested = new Map(), directories = new Map();
  const switchRow = el("modelSwitchRow"), switcher = el("modelSwitch");
  let profiles = [];
  let catalog = [];
  let active = null, busy = false, generation = 0, restoreFailed = false;
  const local = ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname);
  el("manageKeys").hidden = panel.hidden = !local;

  function disconnect(connection) {
    if (!connection) return;
    apiFetch("/personal/" + connection.provider + "/disconnect", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({handle: connection.handle}), keepalive: true,
    }).catch(() => {});
  }

  function reset() {
    generation++;
    disconnect(active);
    active = null;
    restoreFailed = false;
    disconnect(pending);
    pending = null;
    settingsRevision++;
    tested.clear();
    directories.clear();
    profiles = [];
    knownServices = [];
    switchRow.hidden = true;
    switcher.replaceChildren();
    el("cloudHistory").checked = el("cloudEvidence").checked = false;
    configured.clear();
    provider.replaceChildren();
    target = null;
    controls.hidden = true;
    el("personalEmpty").hidden = true;
    model.value = "";
    report = null;
    showModels([]);
    notice.textContent = "";
    el("personalLocal").hidden = true;
  }

  const model = el("personalModel"), choices = el("personalChoices"), stream = el("personalStream");
  const defaults = {deepseek: "deepseek-flash", glm: "glm-4.7-flash", qwen: "qwen-plus"};
  const regions = {
    deepseek: [],
    qwen: [["cn-beijing", "北京"], ["cn-hongkong", "中国香港"], ["ap-southeast-1", "新加坡"], ["us-east-1", "美国弗吉尼亚"]],
    glm: [["", "中国 · 智谱"], ["international", "国际 · Z.ai"]],
  };
  function sameTarget() {
    return active && target && scopeOf(active) === scopeOf(target);
  }
  function targetId() {
    return target ? scopeOf(target) : "";
  }
  const bundled = {}, live = {};
  let report = null;
  function sourceId(id = target?.provider, place = target?.region) {
    if (id === "qwen") return "qwen/" + place;
    return id === "glm" && place ? "zai" : id;
  }
  function reference() {
    return live[sourceId()] || bundled[sourceId()] || {models: {}};
  }
  async function refreshPublic(id, location) {
    const name = sourceId(id, location);
    try {
      const response = await apiFetch("/personal/" + id + "/reference?region=" + encodeURIComponent(location));
      if (!response.ok) return false;
      const data = await response.json();
      if (!data.models || !Object.keys(data.models).length) return false;
      live[name] = data;
      return true;
    } catch {
      return false;
    }
  }
  function showModels(ids = catalog) {
    catalog = ids;
    const ref = reference(), prices = ref.models;
    const known = tested.get(targetId()) || new Set();
    const seen = new Set(), groups = [];
    const published = Object.keys(prices);
    const free = published.filter(id => prices[id] === "free");
    const trial = published.filter(id => prices[id] === "trial");
    for (const [label, items] of [
      ["价目表列为免费 · 有调用限制", free],
      ["最近使用", profiles.filter(item => scopeOf(item) === targetId()).map(item => item.model)],
      ["本次已测试", known],
      ["可能有试用额度 · 超额收费", trial],
      ["服务商接口目录", catalog],
      ["公开价目表补充 · 待验证", published],
    ]) {
      const group = document.createElement("optgroup");
      group.label = label;
      for (const id of items) {
        if (seen.has(id)) continue;
        seen.add(id);
        group.append(new Option(id, id));
      }
      if (group.children.length) groups.push(group);
    }
    el("modelSuggestions").replaceChildren(...Array.from(seen, id => new Option(id, id)));
    choices.replaceChildren(new Option("选型号", ""), ...groups);
    choices.hidden = !seen.size;
    choices.title = "从 " + seen.size + " 个候选模型中选择";
    const notes = [];
    if (report) {
      notes.push("接口 " + report.pages + " 页，返回 " + report.received + " 条，过滤 " + report.excluded
        + " 条，去重后 " + catalog.length + " 个" + (report.partial ? "（目录可能不完整）" : ""));
    }
    if (ref.date) {
      notes.push((live[sourceId()] ? "已查询公开价目表" : "内置价目表") + " " + ref.date
        + "，补充 " + published.filter(id => !catalog.includes(id)).length + " 个");
    }
    el("modelHint").textContent = notes.join("。") + (notes.length ? "。" : "") + "可手填 ID，权限以服务商为准。";
    updatePricing();
  }
  function updatePricing() {
    const id = model.value.trim(), prices = reference().models;
    const origin = [];
    if (catalog.includes(id)) origin.push("接口目录");
    if (Object.hasOwn(prices, id)) origin.push("公开价目表");
    if (tested.get(targetId())?.has(id)) origin.push("本次已测试");
    const tier = prices[id];
    const box = el("glmPricing");
    box.hidden = !id;
    box.classList.toggle("paid", tier === "metered" || tier === "trial");
    const message = tier === "free" ? "价目表列为免费，仍有调用限制。"
      : tier === "trial" ? "可能有试用额度，余额和期限以控制台为准，超额会收费。"
      : tier === "metered" ? "按量收费。" : "测试和对话可能收费，请核对定价。";
    el("glmPriceText").textContent = (origin.join("、") || "手动输入") + " · " + message;
    const alternative = Object.keys(prices).find(key => prices[key] === "free");
    el("glmFlash").hidden = !alternative || tier === "free";
    el("glmFlash").textContent = alternative ? "填入 " + alternative : "";
    el("glmFlash").dataset.model = alternative || "";
  }
  el("glmFlash").onclick = () => {
    model.value = el("glmFlash").dataset.model;
    updatePricing();
    notice.textContent = "已填入候选型号，启用后切换。";
  };
  function updateTarget() {
    target = configured.get(provider.value);
    if (!target) return;
    const last = sameTarget() ? active : profiles.find(item => scopeOf(item) === targetId());
    if (!restoreFailed) notice.textContent = "";
    model.value = last?.model || defaults[target.provider];
    stream.checked = last?.stream ?? true;
    report = null;
    showModels(pending ? [] : directories.get(targetId()) || []);
  }

  // A key from older versions may predate the per-account model list.
  function updateServices(items) {
    knownServices = items.map(item => {
      const place = regions[item.provider].find(([id]) => id === item.region)?.[1];
      return {...item, label: [names[item.provider], place, item.workspace].filter(Boolean).join(" · ")};
    });
  }

  function showTargets(items) {
    configured.clear();
    for (const item of items) configured.set(scopeOf(item), item);
    if (active && !pending && !configured.has(scopeOf(active))) configured.set(scopeOf(active), active);
    provider.replaceChildren();
    for (const [scope, item] of configured) {
      const temporary = pending || (active && !active.stored && scope === scopeOf(active));
      provider.add(new Option((item.label || names[item.provider]) + (temporary ? " · 仅本次" : ""), scope));
    }
    if (!pending && active) provider.value = scopeOf(active);
    controls.hidden = !configured.size;
    el("personalEmpty").hidden = Boolean(configured.size);
    updateTarget();
  }

  async function openSettings() {
    if (!local || new URL(API, location.href).origin !== location.origin) return;
    const rev = ++settingsRevision;
    switchRow.hidden = controls.hidden = el("personalEmpty").hidden = true;
    if (!restoreFailed) notice.textContent = "";
    if (pending) {
      showTargets([pending]);
      return;
    }
    try {
      const response = await apiFetch("/personal/profiles", {cache: "no-store"});
      const data = await response.json();
      if (rev !== settingsRevision) return;
      if (!response.ok) throw new Error(data.detail || "无法读取已配置的服务。");
      profiles = data.models;
      showTargets([...knownServices, ...data.targets]);
      renderSwitch();
      if (configured.size && !profiles.length) panel.open = true;
    } catch (err) {
      if (rev === settingsRevision) notice.textContent = err.message;
    }
  }

  function useOnce(item) {
    if (busy) { disconnect(item); return; }
    pending = item;
    panel.open = true;
    el("settingsBtn").click();
  }

  choices.onchange = () => {
    if (choices.value) model.value = choices.value;
    choices.selectedIndex = 0;
    updatePricing();
  };
  model.oninput = updatePricing;
  provider.onchange = updateTarget;
  el("openKeyPage").onclick = () => keyPage.open();
  if (local) fetch("./model_reference.json", {cache: "no-cache"})
    .then(response => response.json())
    .then(data => { Object.assign(bundled, data); showModels(); })
    .catch(() => { /* The live catalog and manual entry remain available. */ });

  async function manage(action, preset = null) {
    if (busy || !local || new URL(API, location.href).origin !== location.origin) return;
    if (!target) return;
    const {provider: id, region, workspace} = target;
    const list = action === "models", direct = action === "activate";
    const chosen = model.value.trim();
    if (!list && (!chosen || /^sk-/i.test(chosen))) {
      notice.textContent = "请填写模型 ID。";
      model.focus();
      return;
    }
    const label = provider.selectedOptions[0].textContent;
    if (list && !confirm("向 " + label + " 查询模型目录并刷新公开价目表。不会发送对话内容。")) return;
    if (action === "connect" && !confirm("向 " + label + " 的 " + chosen + " 发送测试短句「请只回复 OK」。可能消耗额度，成功后启用。")) return;
    const rev = ++generation;
    switcher.disabled = busy = controls.disabled = true;
    notice.textContent = list ? "正在获取模型目录…" : direct ? "正在启用…" : "正在测试连接…";
    const connection = preset ? null : (pending || (sameTarget() ? active : null));
    const stored = !connection || Boolean(connection.stored);
    const auth = connection ? {handle: connection.handle} : {saved: true};
    const body = {region, workspace, ...auth};
    if (!list) Object.assign(body, {model: chosen, remember: stored, stream: stream.checked});
    try {
      const publicRequest = list && refreshPublic(id, target.region);
      const response = await apiFetch("/personal/" + id + "/" + action, {
        method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body),
      });
      const result = await response.json();
      const refreshed = list && await publicRequest;
      if (rev !== generation) return;
      if (list) {
        report = response.ok ? result : null;
        if (response.ok) directories.set(targetId(), result.models);
        showModels(response.ok ? result.models : []);
      }
      if (!response.ok) throw new Error(result.detail || "操作失败。");
      if (list) {
        notice.textContent = refreshed ? "已合并接口目录和公开价目表。选择后可直接启用。" : "价目表刷新失败，已保留可用的候选型号。";
        return;
      }
      disconnect(active);
      if (pending || (active && (!sameTarget() || active.stored !== stored))) {
        el("cloudHistory").checked = el("cloudEvidence").checked = false;
      }
      const wasPending = Boolean(pending);
      pending = null;
      restoreFailed = false;
      active = {...result, region, workspace, label: target.label, stored};
      if (!direct) {
        const scope = targetId();
        if (!tested.has(scope)) tested.set(scope, new Set());
        tested.get(scope).add(result.model);
      }
      if (stored) {
        const scope = targetId();
        const entry = {provider: id, region, workspace, label: target.label, model: chosen, stream: body.stream};
        const same = profiles.filter(m => scopeOf(m) === scope && m.model !== chosen);
        profiles = [entry, ...same.slice(0, 7), ...profiles.filter(m => scopeOf(m) !== scope)];
      }
      if (wasPending) {
        // Replace the single temporary target with the full saved list.
        await openSettings();
        if (rev !== generation) return;
      } else {
        showModels();
      }
      el("personalLocal").hidden = false;
      notice.textContent = "已启用 " + result.name + (stored ? "" : " · 仅本次使用");
      if (modelPicker.inventory?.enabled) renderModels(modelPicker.inventory);
      else displayModel(modelPicker.inventory?.current);
    } catch (err) {
      if (rev === generation && preset) panel.open = true;
      if (rev === generation) notice.textContent = (err.message || "连接失败，请检查网络。") + (list ? " 仍可从公开候选中选择或直接手填。" : active ? " 仍使用 " + active.name : "");
    } finally {
      switcher.disabled = busy = controls.disabled = false;
      if (rev === generation) renderSwitch();
    }
  }

  async function restore() {
    if (!local || new URL(API, location.href).origin !== location.origin) return;
    const rev = ++generation;
    try {
      const response = await apiFetch("/personal/restore", {method: "POST"});
      const result = await response.json();
      if (rev !== generation || response.status === 403) return;
      if (!response.ok) throw new Error(result.detail || "请检查模型设置。");
      if (!result.active) return;
      applySaved(result, "已恢复 ");
    } catch (err) {
      if (rev !== generation) return;
      restoreFailed = true;
      notice.textContent = "未能恢复个人 API，当前使用本机模型。" + err.message;
      el("personalLocal").hidden = false;
      panel.open = true;
    }
  }

  function scopeOf(item) {
    return JSON.stringify([item.provider, item.region, item.workspace]);
  }

  function applySaved(result, prefix) {
    if (active && scopeOf(active) !== scopeOf(result)) {
      el("cloudHistory").checked = el("cloudEvidence").checked = false;
    }
    disconnect(active);
    active = {...result, stored: true};
    restoreFailed = false;
    el("personalLocal").hidden = false;
    notice.textContent = prefix + result.name;
    displayModel();
  }

  // Recent choices use the same activation path as a manually entered model.
  function renderSwitch() {
    switchRow.hidden = Boolean(pending) || !profiles.length;
    if (switchRow.hidden) return;
    switcher.replaceChildren(new Option(modelText("本机模型", "Local model"), "local"));
    if (active && !active.stored) {
      const temporary = new Option(active.name + modelText(" · 仅本次", " · Temporary"), "temporary");
      temporary.disabled = true;
      switcher.add(temporary);
      switcher.value = "temporary";
    }
    for (const [index, item] of profiles.entries()) {
      const option = new Option(item.model + " · " + item.label, String(index));
      switcher.add(option);
      if (active?.stored && scopeOf(active) === scopeOf(item) && active.model === item.model) {
        option.selected = true;
      }
    }
    switcher.add(new Option(modelText("选择其他 API 型号…", "Other API model…"), "other"));
  }

  switcher.onchange = () => {
    if (switcher.value === "local") return el("personalLocal").click();
    if (switcher.value === "other") {
      panel.open = true;
      renderSwitch();
      provider.focus();
      return;
    }
    const item = profiles[Number(switcher.value)];
    if (!item || busy) return;
    if (!configured.has(scopeOf(item))) return openSettings();
    provider.value = scopeOf(item);
    updateTarget();
    model.value = item.model;
    stream.checked = item.stream;
    updatePricing();
    manage("activate", item);
  };

  function keyChanged(item, deleted) {
    const scope = scopeOf(item);
    directories.delete(scope);
    tested.delete(scope);
    if (deleted) knownServices = knownServices.filter(item => scopeOf(item) !== scope);
    if (deleted && active?.stored && scopeOf(active) === scope) {
      reset();
      displayModel(modelPicker.inventory?.current);
      refreshStatus();
    }
  }
  function requestOptions(images, {history = false, evidence = false} = {}) {
    if (!active) return null;
    return {
      provider: active.provider, handle: active.handle, confirmed: true,
      images: images.length > 0,
      history: history && el("cloudHistory").checked,
      evidence: evidence && el("cloudEvidence").checked,
    };
  }
  for (const action of ["connect", "activate", "models"]) el("personal-" + action).onclick = () => manage(action);
  el("personalLocal").onclick = async () => {
    if (busy) return;
    const rev = ++generation;
    switcher.disabled = controls.disabled = busy = true;
    try {
      const response = await apiFetch("/personal/local", {method: "POST"});
      if (rev !== generation) return;
      if (!response.ok) throw new Error("切回本机失败，请重试。");
      reset();
      displayModel(modelPicker.inventory?.current);
      if (modelPicker.inventory?.enabled) renderModels(modelPicker.inventory);
      if (el("chatSettings").open) openSettings();
      refreshStatus();
    } catch (err) {
      if (rev === generation) {
        panel.open = true;
        notice.textContent = err.message;
        renderSwitch();
      }
    } finally {
      switcher.disabled = controls.disabled = busy = false;
    }
  };
  el("chatSettings").addEventListener("close", () => {
    settingsRevision++;
    if (pending) {
      directories.delete(scopeOf(pending));
      disconnect(pending);
      pending = null;
    }
  });
  window.addEventListener("pagehide", reset);
  return {reset, restore, requestOptions, regions, names, keyChanged, updateServices, useOnce, disconnect, openSettings, get name() { return active?.name; }, get restoreFailed() { return restoreFailed; }};
})();
