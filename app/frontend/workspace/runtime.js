// Shared by the browser and Flutter hosts. All account, API and file access
// belongs to the host adapter. Only workspaceDocument's output enters srcdoc.
// Chrome can leave a sandboxed iframe blank when its srcdoc is replaced while
// the frame is hidden, so every page load gets a new iframe element. This also
// discards the previous page's scripts and pending operations.
function replaceFrame(frame) {
  const next = frame.cloneNode(false);
  next.removeAttribute("srcdoc");
  frame.replaceWith(next);
  return next;
}

// The server allows a workspace model call 150 s; other operations are quick.
const WORKSPACE_ACTION_TIMEOUT_MS = 30000;
const WORKSPACE_GENERATE_TIMEOUT_MS = 160000;
let workspaceMarkdownSource;

async function getWorkspaceMarkdownSource() {
  if (!workspaceMarkdownSource) {
    workspaceMarkdownSource = Promise.all([
      "./vendor/marked.umd.js", "./vendor/purify.min.js", "./workspace_markdown_runtime.js",
    ].map(async (path) => {
      const response = await fetch(path);
      if (!response.ok) throw new Error(`Markdown 组件加载失败：${path}`);
      return (await response.text()).replace(/<\/script/gi, "<\\/script");
    })).then((parts) => parts.join("\n"));
  }
  return workspaceMarkdownSource;
}

function workspaceFiles(workspace) {
  if (!workspace) return [];
  if (Array.isArray(workspace.files) && workspace.files.length) return workspace.files;
  return [
    { path: "index.html", content: workspace.entry_html || "" },
    { path: "styles.css", content: workspace.styles_css || "" },
    { path: "script.js", content: workspace.script_js || "" },
  ];
}

function workspaceFile(workspace, path, fallback = "") {
  return workspaceFiles(workspace).find((file) => file.path === path)?.content ?? fallback;
}

function workspaceCapabilities(workspace) {
  if (!workspace) return [];
  if (Array.isArray(workspace.capabilities)) return workspace.capabilities;
  return Array.isArray(workspace.actions) ? workspace.actions : [];
}

function workspaceDocument(workspace, bridgeToken, runtime = "preview", backgroundUrl = "", markdownRuntime = "") {
  const html = workspaceFile(workspace, "index.html");
  if (!html) return "";
  const css = workspaceFile(workspace, "styles.css").replace(/<\/style/gi, "<\\/style");
  const js = workspaceFile(workspace, "script.js").replace(/<\/script/gi, "<\\/script");
  const generateIds = JSON.stringify(workspaceCapabilities(workspace)
    .filter((action) => action.kind === "generate_text").map((action) => action.id)).replace(/</g, "\\u003c");
  const bridge = `const bridgeToken=${JSON.stringify(bridgeToken)};const pending=new Map();window.agentAction=(actionId,payload={})=>new Promise((resolve,reject)=>{const requestId=crypto.randomUUID();const timer=setTimeout(()=>{pending.delete(requestId);reject(new Error('操作超时'))},${generateIds}.includes(actionId)?${WORKSPACE_GENERATE_TIMEOUT_MS}:${WORKSPACE_ACTION_TIMEOUT_MS});pending.set(requestId,{resolve,reject,timer});parent.postMessage({channel:'agent-workspace-v1',bridgeToken,requestId,actionId,payload},'*')});window.addEventListener('message',event=>{if(event.source!==parent||event.data?.channel!=='agent-workspace-v1-response'||event.data.bridgeToken!==bridgeToken)return;const item=pending.get(event.data.requestId);if(!item)return;clearTimeout(item.timer);pending.delete(event.data.requestId);event.data.ok?item.resolve(event.data.result):item.reject(new Error(event.data.error||'操作失败'))});`;
  const styleBridge = runtime === "preview" ? `window.addEventListener("message", event => {
    if (event.source !== parent || event.data?.channel !== "studio-preview-style" ||
        event.data.bridgeToken !== bridgeToken || typeof event.data.css !== "string") return;
    document.getElementById("agent-workspace-styles").textContent = event.data.css;
  });` : "";
  const declarations = JSON.stringify(workspaceCapabilities(workspace).map(c => [c.id,c.kind])).replace(/</g,"\\u003c");
  const sdk = "(" + installWorkspaceSDK.toString() + ")(" + declarations + "," + (runtime === "preview") + ");";
  const markdownBridge = `window.agentMarkdown?.watchActions(${generateIds});`;
  const badge = runtime === "live" ? "真实平台结果" : "预览模拟结果";
  const responsiveSafety = `@media (max-width:720px){html,body{max-width:100%;overflow-x:hidden}body{padding:12px}textarea,input,select,button{max-width:100%;min-width:0} [style*="display: flex"],[style*="display:flex"]{flex-direction:column!important;min-width:0!important;max-width:100%!important} [style*="flex: 1"],[style*="flex:1"]{width:100%!important;min-width:0!important;max-width:100%!important} [style*="grid-template-columns"],[style*="grid-template-columns:"]{grid-template-columns:minmax(0,1fr)!important}}`;
  const background = backgroundUrl ? `html,body{min-height:100%;background-image:url("${backgroundUrl}")!important;background-position:center center!important;background-size:cover!important;background-attachment:fixed!important}` : "";
  return `<!doctype html><html lang="zh"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; connect-src 'none'; form-action 'none'; base-uri 'none'; frame-src 'none'"><style>html{box-sizing:border-box;font-family:system-ui,sans-serif}*,*:before,*:after{box-sizing:inherit}body{margin:0;padding:20px;overflow-wrap:anywhere}#agent-workspace-runtime-badge{display:inline-block;margin:0 0 12px;padding:4px 8px;border-radius:999px;background:${runtime === "live" ? "#eaf7f1" : "#fff5df"};color:${runtime === "live" ? "#26795d" : "#8b651f"};font:700 11px/1.2 system-ui,sans-serif}</style><style>${responsiveSafety}</style><style id="agent-workspace-styles">${css}</style><style>${background}</style></head><body><div id="agent-workspace-runtime-badge" role="status">${badge}</div>${html}<script>${markdownRuntime}\n${bridge}\n${styleBridge}\n${markdownBridge}\n${sdk}\n${js}<\/script></body></html>`;
}

function sampleWorkspaceResult(kind, payload, frame) {
  const records = frame.previewRecords || (frame.previewRecords = []);
  if (kind === "list_records") return { preview: true, mode: "preview", records: [...records] };
  if (kind === "retrieve_knowledge") return { preview: true, mode: "preview", evidence: [] };
  if (kind === "generate_text") return { preview: true, mode: "preview", text: "预览示例：发布后将在会话中调用模型生成真实内容。", model_used: "preview", evidence: [] };
  if (kind === "save_record") {
    const now = new Date().toISOString();
    const existing = records.find((item) => item.record_id === payload?.record_id);
    const record = { record_id: existing?.record_id || `preview-${crypto.randomUUID()}`,
      data: payload?.data || {}, created_at: existing?.created_at || now, updated_at: now };
    if (existing) Object.assign(existing, record);
    else records.unshift(record);
    return { preview: true, mode: "preview", record };
  }
  if (kind === "delete_record") {
    const index = records.findIndex((item) => item.record_id === payload?.record_id);
    if (index >= 0) records.splice(index, 1);
    return { preview: true, mode: "preview", deleted: index >= 0, record_id: payload?.record_id || "" };
  }
  if (kind === "export_text") return { preview: true, mode: "preview", filename: payload?.filename || "preview.md", content: payload?.content || "预览内容" };
  return null;
}

// A host may resolve an opaque ID into a Blob. Never pass fetch credentials
// or an authenticated URL to the document in the sandbox.
async function mountWorkspaceFrame(frame, workspace, runtime, options = {}) {
  const token = frame.bridgeToken;
  const current = () => frame.isConnected && frame.bridgeToken === token;
  const markdown = await getWorkspaceMarkdownSource().catch(error => {
    console.warn(error);
    return "";
  });
  if (!current()) return;
  let background = "";
  if (workspace?.background_image_id) {
    try {
      const blob = await options.readBackground(workspace.background_image_id);
      background = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = reject;
        reader.readAsDataURL(blob);
      });
    } catch {
      if (current()) frame.srcdoc = '<p style="font:16px system-ui;padding:20px">背景图片无法读取，请重新上传后保存。</p>';
      return;
    }
  }
  if (current()) {
    const doc = workspaceDocument(workspace, token, runtime, background, markdown);
    frame.srcdoc = options.decorate ? options.decorate(doc) : doc;
  }
}

function updateWorkspaceStyle(frame, workspace) {
  frame.contentWindow.postMessage({channel:"studio-preview-style", bridgeToken:frame.bridgeToken,
    css:workspaceFile(workspace, "styles.css")}, "*");
  frame.workspaceSpec = workspace;
}

function routePreviewMessage(event, editorFrame) {
  if (event.data?.channel !== "agent-workspace-v1") return;
  const frame = [editorFrame, ...document.querySelectorAll(".agent-generated-preview")]
    .find(item => item?.contentWindow === event.source);
  if (frame) return routeWorkspaceMessage(event, frame, frame.workspaceSpec);
}

// A new token starts a new instance, even if a host reuses an iframe element.
// Keep replay state outside the untrusted document and drop it with the frame.
const workspaceRequests = new WeakMap();
async function routeWorkspaceMessage(event, frame, workspace, execute, active = () => true) {
  const message = event.data;
  if (event.origin !== "null" || message?.channel !== "agent-workspace-v1" ||
      typeof message.requestId !== "string" || !message.requestId || !message.bridgeToken) return;
  const {bridgeToken, requestId, actionId} = message;
  const current = () => frame.isConnected && frame.contentWindow === event.source &&
    frame.bridgeToken === bridgeToken && active();
  if (!current()) return;
  let requests = workspaceRequests.get(frame);
  if (requests?.token !== bridgeToken) {
    requests = {token:bridgeToken, ids:new Set()};
    workspaceRequests.set(frame, requests);
  }
  if (requests.ids.has(requestId)) return;
  requests.ids.add(requestId);
  const reply = (ok, result, error) => {
    if (current()) event.source.postMessage({
      channel:"agent-workspace-v1-response", bridgeToken, requestId, ok, result, error
    }, "*");
  };
  const action = workspaceCapabilities(workspace).find(item => item.id === actionId);
  if (!action) return reply(false, null, "该页面未声明此操作。");
  const payload = message.payload || {};
  let length;
  try { length = JSON.stringify(payload).length; }
  catch { return reply(false, null, "操作参数无效。"); }
  if (length > 34000) return reply(false, null, "操作内容过长。");
  if (!execute) return reply(true, sampleWorkspaceResult(action.kind, message.payload, frame));
  if (action.kind === "generate_text" && payload.image_ids) {
    return reply(false, null, "页面不能自行指定图片标识；请使用平台附图入口。");
  }
  try {
    reply(true, await execute(action, payload, requestId, current));
  } catch (error) {
    reply(false, null, error.message || "操作失败");
  }
}
