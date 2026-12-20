// A separate, same-document route preserves drafts and temporary API connections.
const keyPage = (() => {
  const el = id => document.getElementById(id);
  const page = el("keyPage"), shell = el("appShell"), list = el("keyProviders");
  const feedback = el("keyMessage"), retry = el("keyRetry"), back = el("keyBack");
  const title = document.title;
  const names = personal.names;
  let saved = [], revision = 0, busy = false;

  function message(text, error = false) {
    feedback.textContent = text;
    feedback.classList.toggle("error", error);
  }

  function node(tag, text, className) {
    const element = document.createElement(tag);
    element.textContent = text;
    if (className) element.className = className;
    return element;
  }

  function button(text, className, action) {
    const control = node("button", text, className);
    control.type = "button";
    control.onclick = action;
    return control;
  }

  function label(item) {
    const place = personal.regions[item.provider].find(([id]) => id === item.region)?.[1];
    return [place, item.workspace].filter(Boolean).join(" · ") || names[item.provider];
  }

  function matches(a, b) {
    return a.provider === b.provider && a.region === b.region && a.workspace === b.workspace;
  }

  let unavailable = false;
  function draw() {
    list.replaceChildren();
    for (const [provider, name] of Object.entries(names)) {
      const records = saved.filter(item => item.provider === provider);
      const card = node("section", "", "key-card");
      card.dataset.provider = provider;
      const header = node("div", "", "key-header");
      const symbol = node("span", provider[0].toUpperCase(), "key-symbol");
      symbol.setAttribute("aria-hidden", "true");
      const info = node("div", "", "key-info");
      const state = unavailable ? "无法读取保存状态" : records.length ? "已保存 " + records.length + " 把密钥" : "未添加";
      info.append(node("h2", name), node("span", state, "key-state" + (records.length ? " saved" : "")));
      header.append(symbol, info);
      card.append(header);
      const canAdd = provider === "qwen" || records.length < (provider === "glm" ? 2 : 1);
      if (canAdd) header.append(button("添加密钥", "key-add", () => edit(card, provider)));
      for (const item of records) {
        const row = node("div", "", "key-record");
        if (provider !== "deepseek") row.append(node("span", label(item)));
        row.append(button("更换", "key-change", () => edit(card, provider, item)),
          button("删除", "key-remove", () => {
            if (confirm("从本机删除 " + label(item) + " 的密钥？使用这把密钥的连接会断开。")) {
              modify(item, "forget", {});
            }
          }));
        (provider === "deepseek" ? header : card).append(row);
      }
      list.append(card);
    }
  }

  function edit(card, provider, current) {
    message("");
    list.querySelector(".key-editor")?.remove();
    const form = el("keyEditor").content.firstElementChild.cloneNode(true);
    const {region, workspace, secret, cancel} = form.elements;
    const error = form.querySelector(".key-error");
    const places = personal.regions[provider];
    for (const [id, name] of places) {
      if (!current && provider === "glm" && saved.some(m => m.provider === provider && m.region === id)) continue;
      region.add(new Option(name, id));
    }
    region.parentElement.hidden = !places.length;
    workspace.parentElement.hidden = provider !== "qwen";
    if (unavailable) form.querySelector(".key-primary").hidden = true;
    if (current) {
      region.value = current.region;
      workspace.value = current.workspace;
      region.disabled = workspace.disabled = true;
      form.querySelector(".key-primary").textContent = "确认更换";
    }
    cancel.onclick = () => { form.remove(); card.querySelector("button")?.focus(); };
    form.onsubmit = event => {
      event.preventDefault();
      if (busy) return;
      const item = {provider, region: region.value, workspace: workspace.value.trim()};
      if (!current && saved.some(row => matches(row, item))) {
        error.textContent = "该位置已保存密钥，请点击对应的「更换」。";
        return;
      }
      const value = secret.value.trim();
      if (!/^[!-~]{8,512}$/.test(value)) {
        error.textContent = "请检查 API Key 格式。";
        return;
      }
      if (item.workspace && (item.workspace.includes(value) || item.workspace.startsWith("sk-"))) {
        error.textContent = "请检查业务空间 ID，勿在此填写密钥。";
        return;
      }
      secret.value = "";
      const once = unavailable || event.submitter?.name === "once";
      modify(item, once ? "temporary" : "save", {key: value, replace: Boolean(current)}, error);
    };
    card.append(form);
    (current || !places.length ? secret : region).focus();
    form.scrollIntoView({block: "nearest"});
  }

  async function modify(item, action, body, errorBox) {
    if (busy) return;
    const rev = revision, auth = state.auth;
    const deleting = action === "forget";
    list.inert = back.disabled = busy = true;
    if (errorBox) errorBox.textContent = "";
    message(deleting ? "正在删除…" : action === "temporary" ? "正在准备临时连接…" : "正在保存…");
    try {
      const response = await apiFetch("/personal/" + item.provider + "/" + action, {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({region: item.region, workspace: item.workspace, ...body}),
      });
      const result = await response.json();
      if (auth !== state.auth) return;
      if (!response.ok) {
        if (response.status === 409 && rev === revision) retry.hidden = false;
        throw new Error(result.detail || "操作失败，请重试。");
      }
      if (action === "temporary") {
        if (rev !== revision) {
          personal.disconnect({...item, ...result});
          return;
        }
        exit();
        personal.useOnce({...item, ...result});
        return;
      }
      personal.keyChanged(item, deleting);
      if (rev !== revision) return;
      saved = saved.filter(row => !matches(row, item));
      if (!deleting) saved.push(item);
      personal.updateServices(saved);
      retry.hidden = true;
      draw();
      message(label(item) + (deleting ? " 密钥已删除。" : body.replace ? " 密钥已更换。" : " 密钥已保存。"));
    } catch (err) {
      if (rev !== revision) return;
      message(errorBox ? "" : err.message, true);
      if (errorBox) errorBox.textContent = err.message;
    } finally {
      if (rev === revision) list.inert = back.disabled = busy = false;
    }
  }

  async function load() {
    const rev = ++revision;
    list.replaceChildren();
    retry.hidden = true;
    message("正在读取密钥状态…");
    try {
      const response = await apiFetch("/personal/keys", {cache: "no-store"});
      const data = await response.json();
      if (rev !== revision) return;
      if (!response.ok) throw new Error(data.detail || "无法读取密钥状态。");
      unavailable = false;
      saved = data.saved;
      personal.updateServices(saved);
      message("");
      draw();
    } catch (err) {
      if (rev !== revision) return;
      message(err.message, true);
      retry.hidden = false;
      saved = [];
      unavailable = true;
      draw();
    }
  }

  function hide() {
    revision++;
    saved = [];
    list.replaceChildren();
    list.inert = back.disabled = busy = false;
    message("");
    page.hidden = true;
    shell.hidden = false;
    document.title = title;
  }

  function route() {
    if (!state.auth || !el("loginScreen").classList.contains("is-hidden")) return;
    if (location.hash !== "#api-keys" || el("personalPanel").hidden || new URL(API, location.href).origin !== location.origin) {
      if (!page.hidden) {
        hide();
        el("manageKeys").focus();
      }
      return;
    }
    document.querySelectorAll("dialog[open]").forEach(dialog => dialog.close());
    page.hidden = false;
    shell.hidden = true;
    page.scrollTop = 0;
    document.title = "API 密钥管理 · 法学学习助手";
    el("keyTitle").focus();
    load();
  }

  function open() {
    history.pushState({fromWorkspace: true}, "", "#api-keys");
    route();
  }

  function exit() {
    hide();
    if (location.hash === "#api-keys") history.replaceState(null, "", location.pathname + location.search);
  }

  el("manageKeys").onclick = open;
  back.onclick = () => {
    if (history.state?.fromWorkspace) history.back();
    else { exit(); el("manageKeys").focus(); }
  };
  retry.onclick = load;
  window.addEventListener("hashchange", route);
  window.addEventListener("pagehide", () => list.querySelector(".key-editor")?.remove());
  return {open, route, signOut: exit};
})();
