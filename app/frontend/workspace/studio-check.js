// Executed inside an opaque sandbox before the candidate's own scripts.
// Only allowlisted codes and numeric positions leave the frame.
function studioProbe(token, addedCSS, checkControls, checkInput, offset, length) {
  const listeners = new WeakSet(), add = EventTarget.prototype.addEventListener;
  EventTarget.prototype.addEventListener = function(name, fn, opts) {
    if (name === "click" && fn) listeners.add(this);
    return add.call(this, name, fn, opts);
  };
  let error = false;
  let line = null, column = null;
  const failed = event => {
    error = true;
    // The bridge, styles, HTML and probe precede script.js in srcdoc.
    const row = event.lineno - offset;
    if (line === null && row >= 1 && row <= length) {
      line = row;
      column = event.colno || null;
    }
  };
  window.addEventListener("error", failed);
  window.addEventListener("unhandledrejection", failed);
  function issue() {
    if (error) return "script";
    if (!document.body.querySelector(":scope > :not(script,style,#agent-workspace-runtime-badge)") &&
        ![...document.body.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) return "empty";
    if (checkControls) {
      for (const button of document.querySelectorAll("button")) {
        if (button.disabled || button.closest("form") || !button.getClientRects().length) continue;
        let bound = listeners.has(window);
        for (let n=button; n && !bound; n=n.parentNode) bound = !!n.onclick || listeners.has(n);
        if (!bound) return "control";
      }
    }
    if (addedCSS) {
      const style = document.createElement("style");
      style.textContent = addedCSS;
      document.head.append(style);
      const rules = Array.from(style.sheet.cssRules);
      if (!rules.length) return "style";
      let matched = false;
      for (const rule of rules) {
        if (!rule.selectorText) continue;
        if (!rule.style.length) return "style";
        const selector = rule.selectorText.replace(/::[\w-]+|:(?:hover|active|focus-visible|focus-within|focus)\b/g, "");
        try { if (!selector || document.querySelector(selector)) matched = true; }
        catch { /* complex stateful selectors need visual confirmation */ }
      }
      if (!matched && rules.every(rule => rule.selectorText)) return "style";
    }
    if (document.documentElement.scrollWidth > innerWidth + 4) return "overflow";
    return "";
  }
  // Restricted operations on an ephemeral frame. Never interpret model test code.
  async function exercise() {
    if (!checkInput) return "";
    const visible = el => el.getClientRects().length > 0;
    const buttons = () => [...document.querySelectorAll("button")].filter(visible);
    const fields = [...document.querySelectorAll("input,textarea")].filter(el =>
      visible(el) && !el.readOnly && !el.disabled);
    const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
    function fill(field, value) {
      field.value = value;
      for (const type of ["input","change"]) field.dispatchEvent(new Event(type,{bubbles:true}));
    }
    const date = fields.find(f => f.type === "date");
    const input = fields.find(f => ["text","textarea"].includes(f.type));
    if (checkInput.timeline && date && input && fields.length === 2) {
      const save = () => buttons().find(b=>/新增|添加|保存|更新/.test(b.textContent));
      if (!save()) return "";
      for (const [day,name] of [["02","测试乙"],["01","测试甲"]]) {
        fill(date,"2025-06-"+day);
        fill(input,name);
        save()?.click();
        await wait(90);
      }
      const text = () => document.body.textContent;
      if (!text().includes("测试甲") || !text().includes("测试乙") ||
          text().indexOf("测试甲") > text().indexOf("测试乙")) return "order";
      const edit = buttons().find(b=>/编辑|修改/.test(b.textContent));
      if (!edit) return "edit";
      edit.click();
      await wait(100);
      const editing = [...document.querySelectorAll("input,textarea")].find(f=>visible(f) && f.value==="测试甲");
      if (!editing) return "edit";
      fill(editing,"测试丙");
      (buttons().find(b=>/保存|更新|确认/.test(b.textContent)) || save())?.click();
      await wait(100);
      if (!text().includes("测试丙") || text().includes("测试甲")) return "edit";
      buttons().find(b=>/删除/.test(b.textContent))?.click();
      await wait(100);
      return text().includes("测试丙") || !text().includes("测试乙") ? "remove" : "";
    }
    if (!checkInput.generate) return "";
    const button = document.querySelector("[data-agent-submit]") || (buttons().length===1 && buttons()[0]);
    const entries = fields.filter(f=>!f.matches("[data-agent-result],#result,#output"));
    const field = document.querySelector("[data-agent-input]") || (entries.length===1 && entries[0]);
    if (!button || !field || !["text","textarea"].includes(field.type) || field.value) return "";
    const action = window.agentAction;
    let calls = 0, reject = false;
    const marker = "模拟检查"+token.slice(0,8);
    window.agentAction = async (id,payload) => {
      if (!checkInput.generate.includes(id)) return action(id,payload);
      calls++;
      await wait(60);
      if (reject) throw Error("模拟请求失败");
      return {preview:true,text:marker,evidence:[],model_used:"preview"};
    };
    button.click();
    await wait(100);
    if (calls) return "blank";
    fill(field,"测试概念");
    if (!field.validity.valid) return "";
    await wait(button.disabled ? 450 : 50);
    if (button.disabled) return "control";
    button.click();
    button.click();
    await wait(380);
    if (calls>1) return "duplicate";
    const output = [...document.querySelectorAll("textarea,input")].some(el=>visible(el) && el.value.includes(marker));
    if (!calls || (!output && !document.body.innerText.includes(marker))) return "result";
    reject = true;
    fill(field,"测试重试");
    button.click();
    await wait(380);
    if (calls!==2 || field.value!=="测试重试" || button.disabled || !field.isConnected) return "retain";
    return "";
  }
  window.addEventListener("load", () => setTimeout(async () => {
    let code;
    try {
      const failure = !error && await exercise();
      code = issue() || failure || "";
    } catch { code = "script"; }
    parent.postMessage({channel:"studio-check",token,code,line,column}, "*");
  }, 70), {once:true});
}

async function checkStudioPage(result, previous, signal, custom = false) {
  const page = result.spec.workspace;
  if (!page || result.scope === "rules") return null;
  const before = workspaceFile(previous,"styles.css"), css = workspaceFile(page,"styles.css");
  const added = result.scope === "style" && css.startsWith(before) ? css.slice(before.length).trim() : "";
  const count = w => (workspaceFile(w,"index.html").match(/<button\b/gi) || []).length;
  const token = crypto.randomUUID();
  const markdown = await getWorkspaceMarkdownSource().catch(() => "");
  if (signal.aborted) throw new DOMException("取消", "AbortError");
  const frame = document.createElement("iframe");
  frame.className = "agent-generated-preview";
  frame.style.cssText = "position:fixed;left:-6000px;top:0;width:390px;height:780px;visibility:hidden;pointer-events:none";
  frame.setAttribute("sandbox","allow-scripts");
  frame.setAttribute("aria-hidden","true");
  frame.referrerPolicy = "no-referrer";
  frame.workspaceSpec = page;
  frame.bridgeToken = crypto.randomUUID();
  return new Promise((resolve,reject) => {
    function finish(value) {
      clearTimeout(timer);
      signal.removeEventListener("abort", abort);
      window.removeEventListener("message", receive);
      frame.remove();
      if (signal.aborted) reject(new DOMException("取消","AbortError"));
      else resolve(value ? probeDiagnostic(value, previous ? "patch" : "page") : null);
    }
    function receive(event) {
      if (event.source !== frame.contentWindow || event.data?.channel !== "studio-check" || event.data.token !== token) return;
      const {code,line,column} = event.data;
      if (code === "") return finish(null);
      if (!["script","control","empty","style","overflow","blank","duplicate","result","retain","order","edit","remove"].includes(code)) return;
      const number = x => Number.isInteger(x) && x > 0 && x <= 100000 ? x : null;
      finish({code, line:number(line), column:number(column)});
    }
    const abort = () => finish("");
    const timer = setTimeout(() => finish({code:"timeout"}), 5000);
    signal.addEventListener("abort",abort,{once:true});
    window.addEventListener("message",receive);
    const doc = workspaceDocument(page, frame.bridgeToken, "preview", "", markdown);
    const rows = s => s.split(/\r\n?|\n|\u2028|\u2029/).length;
    const scriptLines = rows(workspaceFile(page, "script.js"));
    const inject = offset => {
      const requirements = (result.requirement_checks || []).map(c => c.request).join(" ");
      const ids = workspaceCapabilities(page).filter(c=>c.kind==="generate_text").map(c=>c.id);
      const checkInput = custom && {
        generate:ids.length ? ids : null,
        timeline:/时间轴|时间线/.test(requirements) && /编辑|修改/.test(requirements) && /删除/.test(requirements)
      };
      const args = JSON.stringify([token,added,!!previous && count(page)>count(previous),checkInput,offset,scriptLines]).replace(/</g,"\\u003c");
      return "<script>("+studioProbe.toString()+")(..."+args+");<\/script>";
    };
    const offset = rows(doc) - scriptLines + rows(inject(0)) - 1;
    frame.srcdoc = doc.replace("</head>", () => inject(offset)+"</head>");
    document.body.append(frame);
  });
}

function probeDiagnostic({code,line=null,column=null}, stage) {
  const [file,message,suggestion] = {
    blank:["script.js","操作测试未通过。","空输入不能提交生成请求。"],
    duplicate:["script.js","操作测试未通过。","请求完成前应阻止重复提交。"],
    result:["script.js","操作测试未通过。","请绑定生成按钮并在可见区域展示返回的 text。"],
    retain:["script.js","操作测试未通过。","请求失败时请保留输入并恢复提交按钮。"],
    order:["script.js","操作测试未通过。","新增事件后应按日期升序显示。"],
    edit:["script.js","操作测试未通过。","编辑时请回填事件并在保存时更新原记录。"],
    remove:["script.js","操作测试未通过。","删除时只移除所选事件。"],
    script:["script.js","交互脚本启动失败。","请检查变量、控件引用和异步操作。"],
    control:["script.js","按钮未绑定操作或填写后仍不可用。","请检查事件绑定和启用条件。"],
    style:["styles.css","新样式未匹配有效元素。","请核对选择器和样式属性。"],
    empty:["index.html","页面没有可见内容。","请保留可见的页面主体。"],
    overflow:["styles.css","窄屏预览横向溢出。","请让布局随窗口收缩或换行。"],
    timeout:[null,"隔离试运行超时。","请精简启动逻辑后重试。"]
  }[code];
  return {stage,phase:"runtime",code:"runtime."+code,probe:code,file,line,column,message,suggestion,
          diagnostic:crypto.randomUUID().slice(0,8)};
}

function studioDiagnosticText(detail) {
  const phase = {generation:"生成",parse:"解析",static:"静态检查",bridge:"平台接口",runtime:"试运行"}[detail.phase];
  const location = [phase,detail.file,detail.line && ("第 "+detail.line+" 行"),
    detail.column && ("第 "+detail.column+" 列")].filter(Boolean).join(" · ");
  return [location, detail.message+(detail.suggestion || ""),
    [detail.reason || detail.code,detail.diagnostic && "诊断编号 "+detail.diagnostic].filter(Boolean).join(" · ")].filter(Boolean).join("\n");
}
