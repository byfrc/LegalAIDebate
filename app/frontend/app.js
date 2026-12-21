const API = window.__API_BASE__ || "/api";

const state = {

  chats: [],

  active: null,

  subject: "law",

  mode:"study",

  language:"zh",

  auth: null,

  currentAgent: null,

  agents: [],

  messageCache: new Map(),
  pendingReply: null,
  chatDrafts: new Map(),

};

const agentEditor = {
  baseline: "", sourceVersion: null, busy: false,
  loadRequest: 0, compareRequest: 0,
  workspace: null,
};
const agentBuilder = { preview: null, controller: null, request: 0, baseVersions: [] };
const imageDrafts = { chat: new Map(), agent: [] };

async function uploadImage(file, purpose) {
  const form = new FormData();
  form.append("file", file);
  const response = await apiFetch(`/images?purpose=${purpose}`, { method: "POST", body: form });
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || "图片上传失败。");
  return data;
}

function draftImages(kind) {
  if (kind === "agent") return imageDrafts.agent;
  const id = getChat()?.id;
  if (!id) return [];
  if (!imageDrafts.chat.has(id)) imageDrafts.chat.set(id, []);
  return imageDrafts.chat.get(id);
}

function renderImageDrafts(kind) {
  const target = $(kind === "agent" ? "#agentImages" : "#chatImages");
  if (!target) return;
  target.replaceChildren();
  if (kind === "chat") updateComposer();
  draftImages(kind).forEach((item, index) => {
    const row = document.createElement("div"); row.className = "image-attachment";
    const image = document.createElement("img"); image.src = item.url; image.alt = item.file.name;
    const label = document.createElement("span"); label.textContent = item.error || (item.pending ? "上传中…" : item.file.name);
    const remove = document.createElement("button"); remove.type = "button"; remove.textContent = "×";
    remove.disabled = kind === "chat" && state.pendingReply?.chat.id === state.active;
    remove.setAttribute("aria-label", "移除图片");
    remove.onclick = () => { if (item.id) apiFetch(`/images/${item.id}`, {method:"DELETE"}).catch(() => {});
      URL.revokeObjectURL(item.url); draftImages(kind).splice(index, 1); renderImageDrafts(kind);
      if (kind === "agent") teaching.imagesChanged(); };
    row.append(image, label, remove); target.append(row);
  });
}

async function addImageFiles(kind, files) {
  if (kind === "chat" && state.pendingReply?.chat.id === state.active) return;
  const draft = draftImages(kind);
  const targetChatId = kind === "chat" ? getChat()?.id : null;
  if (kind === "agent" && agentEditor.busy) return;
  if (kind === "agent" && !$("#agentId").value) teaching.imagesChanged();
  else if (kind === "agent") { agentBuilder.preview = null; $("#agentBuildPreview")?.classList.add("is-hidden"); }
  const status = $(kind === "agent" ? "#agentBuildStatus" : "#chatImageStatus");
  const incoming = [...files];
  const accepted = incoming.filter((file) => ["image/jpeg", "image/png", "image/webp"].includes(file.type));
  const ignored = accepted.length !== incoming.length;
  if (ignored) status.textContent = "仅支持 JPEG、PNG、WebP 图片。";
  if (!accepted.length) return;
  if (accepted.length > 4 - draft.length) {
    status.textContent = "每轮最多添加 4 张图片。";
    return;
  }
  for (const source of accepted) {
    const file = source.name ? source : new File([source], `粘贴图片-${Date.now()}.${source.type.split("/")[1] === "jpeg" ? "jpg" : source.type.split("/")[1]}`, { type: source.type });
    const item = { file, url: URL.createObjectURL(file), pending: true, id: null, error: "" };
    draft.push(item); renderImageDrafts(kind);
    try { item.id = (await uploadImage(file, kind === "agent" ? "agent" : "chat")).image_id;
      if (!draft.includes(item) || (kind === "chat" && getChat()?.id !== targetChatId)) {
        apiFetch(`/images/${item.id}`, {method:"DELETE"}).catch(() => {});
        const index = draft.indexOf(item);
        if (index >= 0) draft.splice(index, 1);
        URL.revokeObjectURL(item.url);
      } }
    catch (error) { item.error = error.message; }
    item.pending = false;
    if (kind === "agent" || getChat()?.id === targetChatId) renderImageDrafts(kind);
  }
  if (kind === "agent" || getChat()?.id === targetChatId) {
    if (kind === "agent" && !$("#agentId").value) teaching.update();
    const failed = draft.filter((item) => item.error).length;
    status.textContent = failed ? `${failed} 张图片上传失败，请移除后重试。`
      : ignored ? `已添加 ${draft.length} 张图片；其他格式未上传。` : `已添加 ${draft.length} 张图片。`;
  }
}


const LANGUAGE_TEXT = {
  zh: {
    brand_name: "法学学习助手", assistant: "法学学习助手", workspace_label: "法学学习工作台",
    new_chat: "新建对话", recent_chat: "最近会话", my_agents: "我的助教", library: "知识库",
    personal_workspace: "个人工作区", manage_keys: "管理 API 密钥", switch_model: "切换模型", enter_send: "Enter 发送",
    study_heading: "今天想研究什么法律问题？", tab_study: "法学学习",
    tab_qa: "辩题研究", tab_plan: "备赛方案", tab_quiz: "辩论质询", tab_coach: "模拟对手",
    exit_agent: "退出当前助教", more_tasks: "更多任务", task_hint: "选择任务后，示例会添加到输入框。编辑后再发送。",
    library_heading: "中国法律与案例", library_online: "允许联网获取", library_search: "查原文", library_clear: "清除缓存",
    library_about: "启用检索后，对话会自动查找相关资料。联网只请求命中的公开文件，关闭后仅使用缓存。",
    library_source: "Chinese Law Dataset · 第三方整理，引用前请到国家法律法规数据库或最高人民法院官网核实。",
    knowledge_title: "知识库管理", select_material: "选择法学资料",
    upload_desc: "支持 TXT、MD、CSV、PDF、PPT、PPTX，单个文件不超过 30 MB。上传前请隐去个人信息。",
    upload_button: "上传并构建索引", source_title: "已入库资料",
    knowledge_readonly: "学生账号仅可查看资料，知识库上传由管理员完成。",
    kb_files: "知识库文件", kb_chunks: "可检索片段", learning_agent: "法学助教",
    current_session: "当前会话", rag_sources: "📚 知识来源",
    local_models: "本机模型", refresh_models: "刷新列表",
    attach: "添加图片，上传前请隐去个人信息", settings: "模型与对话设置", account: "账号与语言", logout: "退出登录",
    answer_limit: "回答上限（词元）",
    answer_limit_hint: "最多 12,288 个词元。写 5,000 字以上的长文时，可将滑块拉到最右，并在提问中注明字数。实际篇幅取决于模型和上下文。",
    stage: "法学对话", question: "法学问题", close: "关闭",
    send: "发送消息", sending: "生成中…", mascot: "计小白挥手说 Hi",
  },
  en: {
    brand_name: "Law Tutor", assistant: "Law Tutor", workspace_label: "Legal Studies",
    new_chat: "New Chat", recent_chat: "Recent Chats", my_agents: "My Tutors", library: "Library",
    personal_workspace: "Personal workspace", manage_keys: "Manage API keys", switch_model: "Switch model", enter_send: "Enter to send",
    study_heading: "What would you like to explore?", tab_study: "Legal Studies",
    tab_qa: "Motion Research", tab_plan: "Debate Preparation", tab_quiz: "Cross-examination", tab_coach: "Debate Opponent",
    exit_agent: "Leave tutor", more_tasks: "More tasks", task_hint: "Select a task to add a prompt to your draft. Edit it before sending.",
    library_heading: "Chinese laws and cases", library_online: "Allow downloads", library_search: "Look up", library_clear: "Clear cache",
    library_about: "Chats with retrieval enabled automatically look up references. Only public files are requested. Turn off downloads to use cached documents only.",
    library_source: "Chinese Law Dataset · Third-party collection. Check citations against the official national database or Supreme People's Court.",
    knowledge_title: "Library", select_material: "Select legal materials",
    upload_desc: "TXT, MD, CSV, PDF, PPT or PPTX, up to 30 MB per file. Redact personal information before uploading.",
    upload_button: "Upload and index", source_title: "Indexed documents",
    knowledge_readonly: "Students can view materials. Only administrators can upload documents.",
    kb_files: "Files", kb_chunks: "Searchable passages", learning_agent: "Law Tutor",
    current_session: "Current chat", rag_sources: "📚 Sources",
    local_models: "Local models", refresh_models: "Refresh",
    attach: "Attach images. Redact personal information before uploading.", settings: "Model and chat settings", account: "Account and language", logout: "Sign out",
    answer_limit: "Reply limit (tokens)",
    answer_limit_hint: "Up to 12,288 tokens. For long drafts, move the slider all the way right and specify the desired length in your prompt. Actual length depends on the model and context.",
    stage: "Legal studies chat", question: "Legal question", close: "Close",
    send: "Send message", sending: "Generating…", mascot: "Ji Xiaobai waving hello",
  },
};

const STUDY_TASKS = [
  { icon: "book-open",
    zh: ["读懂法条", "适用条件、例外与法律效果", "请用通俗的语言解读以下条文，分别说明适用条件、例外与法律效果。请区分原文和解释。"],
    en: ["Read a statute", "Conditions, exceptions and effects", "Explain the following provision in plain language. Distinguish its wording from interpretation and identify conditions, exceptions and legal effects."] },
  { icon: "text-search",
    zh: ["分析案例", "梳理事实、争点与证据", "请根据以下脱敏案例梳理时间线，区分已知事实和各方主张，列出争点及待补证据。"],
    en: ["Analyze a case", "Facts, issues and evidence", "Build a timeline for this case. Separate verified facts from claims, identify the issues and list missing evidence."] },
  { icon: "list-checks",
    zh: ["练习答题", "逐题练习，作答后再讲解", "请围绕法律规则与法律原则出一道案例题。先只给题目，等我作答后再逐点点评。"],
    en: ["Practice questions", "Answer first, then get feedback", "Give me one case question about legal rules and principles. Wait for my answer before offering feedback."] },
  { icon: "square-pen",
    zh: ["修改文稿", "检查论证、用词与引注", "请保留我的原意，逐段检查以下文稿的论证和用词，说明修改理由，标出需要补充或核实的引注。"],
    en: ["Review a draft", "Reasoning, language and citations", "Review my draft without changing its meaning. Explain suggested edits to the reasoning and wording, and flag citations that need verification."] },
  { icon: "scale",
    zh: ["辨析概念", "比较定义与适用边界", "请比较以下两个法学概念，并用一组简短的假设情境说明区别。"],
    en: ["Compare concepts", "Definitions and boundaries", "Compare these legal concepts and illustrate the distinction with brief hypothetical examples."] },
  { icon: "file-text",
    zh: ["审阅合同", "核对权利义务与表述", "请从学习角度审阅这份脱敏合同，按条款整理权利义务、歧义和待确认事项。"],
    en: ["Review a contract", "Rights, duties and ambiguities", "For study purposes, review this redacted contract clause by clause. Identify rights, duties, ambiguities and open questions."] },
  { icon: "search",
    zh: ["研究选题", "细化问题与检索思路", "请帮我将以下论文方向缩小为可研究的问题，列出检索关键词和需要核对的资料类型。"],
    en: ["Plan research", "Questions and search terms", "Narrow my topic to a research question and suggest search terms and types of sources to check."] },
  { icon: "layout-grid",
    zh: ["整理证据", "对照待证事实与材料", "请根据以下材料制作证据表，按待证事实、现有材料、来源和证据缺口列示。未知信息请留空。"],
    en: ["Map evidence", "Link facts and sources", "Create a table of facts to prove, available evidence, sources and gaps. Leave unknown details blank."] },
];

function renderStudyTasks() {
  function taskButton(task) {
    const [name, description, prompt] = task[state.language];
    const button = document.createElement("button");
    button.type = "button";
    button.innerHTML = `<svg class="ic" aria-hidden="true"><use href="./workspace/icons.svg#i-${task.icon}"></use></svg>
      <span><strong>${esc(name)}</strong><small>${esc(description)}</small></span>`;
    button.onclick = () => {
      $("#taskDialog").close();
      const input = $("#userInput");
      input.value += (input.value ? "\n\n" : "") + prompt + "\n";
      updateComposer();
      input.focus();
      input.setSelectionRange(input.value.length, input.value.length);
    };
    return button;
  }
  $("#allTasks").replaceChildren(...STUDY_TASKS.map(taskButton));
  $("#studyShortcuts").replaceChildren(...STUDY_TASKS.slice(0, 4).map(taskButton));
}

const SUBJECT_COPY = {
  zh: {
    law: {
      switch_label: "法学学习",
      knowledge_label: "法学资料库",
      placeholders: {
        study: "提出问题，或粘贴法条、案例与文稿…",
        custom: "向当前助教提问…",
        qa: "输入辩题，或提出你的问题…",
        learning_path: "例如：帮我制定一周法学辩论备赛方案，包含立论、质询和复盘。",
        quiz: "例如：针对对方关于比例原则的观点，生成 5 个递进式质询问题。",
        coach: "例如：请作为反方，与我模拟‘网络实名制利弊’辩论。",
      },
    },
  },
  en: {
    law: {
      switch_label: "Legal Studies",
      knowledge_label: "Legal materials",
      placeholders: {
        study: "Ask a legal question or paste a statute, case or draft…",
        custom: "Ask your tutor…",
        qa: "For example: map the key arguments for both sides of AI-generated content copyright ownership.",
        learning_path: "For example: create a one-week legal debate preparation plan with cases and cross-examination.",
        quiz: "For example: generate 5 escalating cross-examination questions about proportionality.",
        coach: "For example: debate me as the opposing side on the benefits and risks of real-name registration.",
      },
    },
  },
};

function getSubjectCopy(subject = state.subject, language = state.language) {
  const langPack = SUBJECT_COPY[language] || SUBJECT_COPY.zh;
  return langPack[subject] || langPack.law;
}

function updateSubjectChrome() {
  const copy = getSubjectCopy();
  const knowledgeSubjectLabel = $("#knowledgeSubjectLabel");
  if (knowledgeSubjectLabel) {
    knowledgeSubjectLabel.textContent = copy.knowledge_label;
  }

  const sidebarAvatar = $("#sidebarUserAvatar");
  const sidebarUsername = $("#sidebarUsername");
  if (state.auth?.username) {
    if (sidebarAvatar) sidebarAvatar.textContent = state.auth.username.slice(0, 1).toUpperCase();
    if (sidebarUsername) sidebarUsername.textContent = state.auth.username;
  }

  updateKnowledgeAccess();

}

function updateKnowledgeAccess() {
  const isAdmin = state.auth?.role === "admin";
  const languagePack = LANGUAGE_TEXT[state.language] || LANGUAGE_TEXT.zh;
  const uploadForm = $("#uploadForm");
  const readOnlyNotice = $("#knowledgeReadOnly");

  if (uploadForm) {
    uploadForm.classList.toggle("is-hidden", !isAdmin);
  }
  if (readOnlyNotice) {
    readOnlyNotice.textContent = languagePack.knowledge_readonly;
    readOnlyNotice.classList.toggle("is-hidden", isAdmin);
  }
}

function updateComposerPlaceholder() {
  const copy = getSubjectCopy();
  const placeholders = copy.placeholders || {};
  const textarea = $("#userInput");

  if (!textarea) {
    return;
  }

  textarea.placeholder = placeholders[state.mode] || placeholders.study || "";
}

function cacheConversation(chat) {
  if (!chat?.id) {
    return;
  }

  state.messageCache.set(chat.id, chat.messages || []);
}

const $ = (selector) => document.querySelector(selector);
const teaching = createTeachingBuilder();
const messagesBox = $("#chatMessages");
const historyBox = $("#historyList");

function getStoredAuth() {
  try {
    const saved = JSON.parse(sessionStorage.getItem("gemma4_auth") || "null");
    if (!saved?.token || saved?.subject !== "law" || !saved?.username) {
      return null;
    }
    return saved;
  } catch {
    return null;
  }
}

function showLogin(message = "") {
  $("#appShell").classList.add("is-hidden");
  $("#loginScreen").classList.remove("is-hidden");
  setAuthMode("login");
  $("#loginError").textContent = message;
}

function showWorkspace() {
  $("#loginScreen").classList.add("is-hidden");
  $("#appShell").classList.remove("is-hidden");
  updateSubjectChrome();
  updateKnowledgeAccess();
  updateComposerPlaceholder();
  updateModeTitle();
}

const smallWindow = window.matchMedia("(max-width: 730px)");
function closeSidebar() {
  $("#appShell").classList.remove("mobile-open");
  $("#sidebarScrim").hidden = true;
  $("#conversationWorkspace").inert = false;
}

function toggleSidebar(open) {
  if (smallWindow.matches) {
    $("#appShell").classList.toggle("mobile-open", open);
    $("#sidebarScrim").hidden = !open;
    $("#conversationWorkspace").inert = open;
  } else {
    $("#appShell").classList.toggle("folded", !open);
  }
  $(open ? "#collapse" : "#expand").focus();
}

function selectChat(chat) {
  if (state.active !== chat.id) {
    if (getChat() && $("#userInput").value) state.chatDrafts.set(state.active, $("#userInput").value);
    else state.chatDrafts.delete(state.active);
    $("#userInput").value = state.chatDrafts.get(chat.id) || "";
    state.chatDrafts.delete(chat.id);
    $("#chatImageStatus").textContent = "";
  }
  state.active = chat.id;
  state.currentAgent = chat.agent_config;
  $("#usePublicKnowledge").checked = Boolean(chat.use_public_knowledge);
  closeSidebar();
  cacheConversation(chat);
  setMode(chat.agent_id ? "custom" : chat.agent_mode);
  renderHistory();
  renderMessages();
  renderImageDrafts("chat");
}

function setAuth(data) {
  state.auth = {
    token: data.access_token,
    username: data.username,
    role: data.role || "student",
    subject: data.subject,
    expires_at: data.expires_at,
  };
  state.subject = data.subject;
  sessionStorage.setItem("gemma4_auth", JSON.stringify(state.auth));
}

async function refreshAuthProfile() {
  const response = await apiFetch("/auth/me");
  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    throw new Error(data.detail || "登录状态校验失败。");
  }

  state.auth = {
    ...state.auth,
    username: data.username,
    role: data.role || "student",
    subject: data.subject,
  };
  state.subject = data.subject;
  sessionStorage.setItem("gemma4_auth", JSON.stringify(state.auth));
}

function clearAuth(message = "") {
  keyPage.signOut();
  personal.reset();
  agentBuilder.controller?.abort();
  resetAgentBuilder();
  setAgentEditorBusy(false);
  agentEditor.loadRequest += 1;
  agentEditor.compareRequest += 1;
  $("#agentsDialog").close();
  $("#agentEditorPane").classList.add("is-hidden");
  document.querySelectorAll("dialog[open]").forEach((dialog) => dialog.close());
  $("#userInput").value = "";
  $("#historyQuery").value = "";
  $("#historyMatches").replaceChildren();
  closeSidebar();
  $("#libraryQuery").value = "";
  $("#libraryResults").replaceChildren();
  state.pendingReply?.controller.abort();
  state.pendingReply = null;
  ++modelPicker.revision;
  clearTimeout(modelPicker.timer);
  modelPicker.inventory = null;
  modelPicker.provider = null;
  $("#modelRows").replaceChildren();
  state.auth = null;
  state.currentAgent = null;
  state.active = null;
  state.chats = [];
  state.messageCache.clear();
  state.chatDrafts.clear();
  for (const draft of imageDrafts.chat.values()) draft.forEach((item) => URL.revokeObjectURL(item.url));
  imageDrafts.chat.clear();
  sessionStorage.removeItem("gemma4_auth");
  showLogin(message);
}

async function apiFetch(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (state.auth?.token) {
    headers.set("Authorization", `Bearer ${state.auth.token}`);
  }

  const response = await fetch(`${API}${path}`, {
    ...options,
    headers,
  });

  if (response.status === 401 && state.auth) {
    clearAuth("登录已失效，请重新登录。");
  }

  return response;
}

async function submitLogin(event) {
  event.preventDefault();

  const username = $("#loginUsername").value.trim();
  const password = $("#loginPassword").value;
  const subject = "law";
  const button = $("#loginBtn");

  if (!username || !password) {
    showLogin("请输入账号和密码。");
    return;
  }

  button.disabled = true;
  button.textContent = "登录中…";
  $("#loginError").textContent = "";

  try {
    const response = await fetch(`${API}/auth/login`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ username, password, subject }),
    });
    const data = await response.json().catch(() => ({}));

    if (!response.ok) {
      throw new Error(data.detail || "登录失败。");
    }

    setAuth(data);
    await boot();
  } catch (error) {
    showLogin(error.message);
  } finally {
    button.disabled = false;
    button.textContent = "登录并进入工作台 →";
  }
}

function setAuthMode(mode) {
  const registering = mode === "register";
  $("#loginForm").classList.toggle("is-hidden", registering);
  $("#registerForm").classList.toggle("is-hidden", !registering);
  $("#showRegisterBtn").classList.toggle("is-hidden", registering);
  $("#authTitle").textContent = registering ? "注册学习账号" : "登录学习工作台";
  $("#loginError").textContent = "";
  $("#registerError").textContent = "";
}

async function submitRegistration(event) {
  event.preventDefault();

  const username = $("#registerUsername").value.trim();
  const password = $("#registerPassword").value;
  const passwordConfirm = $("#registerPasswordConfirm").value;
  const button = $("#registerBtn");

  if (password !== passwordConfirm) {
    $("#registerError").textContent = "两次输入的密码不一致。";
    return;
  }

  button.disabled = true;
  button.textContent = "注册中…";
  $("#registerError").textContent = "";

  try {
    const response = await fetch(`${API}/auth/register`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        username,
        password,
        password_confirm: passwordConfirm,
      }),
    });
    const data = await response.json().catch(() => ({}));

    if (!response.ok) {
      throw new Error(data.detail || "注册失败。");
    }

    $("#registerForm").reset();
    $("#loginUsername").value = data.username;
    setAuthMode("login");
    $("#loginError").textContent = data.message || "注册成功，请登录。";
  } catch (error) {
    $("#registerError").textContent = error.message;
  } finally {
    button.disabled = false;
    button.textContent = "注册账号 →";
  }
}

function logout() {
  clearAuth();
  $("#loginForm").reset();
  $("#registerForm").reset();
  state.subject = "law";
  setMode("study");

  changeLanguage("zh");
}


function changeLanguage(lang) {
  state.language = lang;
  const copy = LANGUAGE_TEXT[lang];
  document.documentElement.lang = lang === "zh" ? "zh-CN" : "en";
  $("#libraryQuery").placeholder = lang === "zh" ? "民法典第577条、指导案例1号或公报案名" : "Chinese statute, article or case title";
  $("#libraryQuery").setAttribute("aria-label", $("#libraryQuery").placeholder);
  document.title = copy.brand_name + " v1.5.1 · " + copy.workspace_label;
  $("#zhBtn").classList.toggle("active", lang === "zh");
  $("#enBtn").classList.toggle("active", lang === "en");
  document.querySelectorAll("[data-i18n]").forEach((element) => {
    element.textContent = copy[element.dataset.i18n];
  });
  if (personal.name) displayModel();
  $("#stage").setAttribute("aria-label", copy.stage);
  $("#userInput").setAttribute("aria-label", copy.question);
  document.querySelectorAll(".wd-head .icon-btn, #closeKnowledgeBtn, #closeAgentsBtn").forEach(button => {
    button.setAttribute("aria-label", copy.close);
  });
  for (const [selector, text] of [["#attach", copy.attach], ["#accountBtn", copy.account], ["#settingsBtn", copy.settings], ["#modelInfo", copy.settings]]) {
    $(selector).setAttribute("aria-label", text);
    $(selector).title = text;
  }
  $("#sendBtn").setAttribute("aria-label", copy.send);
  $("#stopReply").title = lang === "zh" ? "停止生成" : "Stop generating";
  $("#stopReply").setAttribute("aria-label", $("#stopReply").title);
  $("#sendBtn").title = copy.send;
  $("#moreTasks").title = copy.more_tasks;
  $(".empty-mascot").alt = copy.mascot;
  renderStudyTasks();
  updateSubjectChrome();
  updateComposerPlaceholder();
  updateModeTitle();
  renderHistory();
  renderMessages();
}

// Old conversations retain their original mode. New conversations always start in study.
const modeLabels = {
  study: ["tab_study", "book-open"],
  qa: ["tab_qa", "scale"],
  learning_path: ["tab_plan", "list-checks"],
  quiz: ["tab_quiz", "messages-square"],
  coach: ["tab_coach", "swords"],
  custom: ["learning_agent", "blocks"],
};

function updateModeTitle() {
  const [key, icon] = modeLabels[state.mode];
  $("#modeHeading").textContent = state.currentAgent?.name || LANGUAGE_TEXT[state.language][key];
  $(".mode-label use").setAttribute("href", "./workspace/icons.svg#i-" + icon);
}

/*语言切换函数*/

function esc(text = "") {
  return text.replace(
    /[&<>"']/g,
    (char) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#039;",
    }[char]),
  );
}

function renderText(text = "") {
  const cleaned = text.replace(/\r\n/g, "\n").replace(/\n[ \t]*\n[ \t]*\n+/g, "\n\n").trim();
  if (!window.marked || !window.DOMPurify) return esc(cleaned).replace(/\n/g, "<br>");

  return DOMPurify.sanitize(marked.parse(cleaned, { gfm: true, breaks: false }), {
    ALLOWED_TAGS: ["p", "br", "h1", "h2", "h3", "h4", "h5", "h6", "strong", "em",
      "del", "blockquote", "ul", "ol", "li", "pre", "code", "hr", "table", "thead",
      "tbody", "tr", "th", "td", "a", "sup", "sub"],
    ALLOWED_ATTR: ["href", "title", "start", "align"],
    ALLOW_DATA_ATTR: false, ALLOW_ARIA_ATTR: false,
  });
}

function getChat() {
  return state.chats.find((chat) => chat.id === state.active) || null;
}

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

async function loadWorkspaceFrame(frame, workspace, runtime) {
  let markdownRuntime = "";
  try {
    markdownRuntime = await getWorkspaceMarkdownSource();
  } catch (error) {
    console.warn(error);
  }
  const imageId = workspace?.background_image_id;
  let backgroundUrl = "";
  if (imageId) {
    try {
      const response = await apiFetch(`/agent-backgrounds/${encodeURIComponent(imageId)}`);
      if (!response.ok) throw new Error("背景图片读取失败");
      const blob = await response.blob();
      backgroundUrl = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = reject;
        reader.readAsDataURL(blob);
      });
    } catch (error) {
      if (frame.isConnected) frame.srcdoc = `<p style="font:16px system-ui;padding:20px">背景图片无法读取，请重新上传后保存。${error.message}</p>`;
      return;
    }
  }
  if (frame.isConnected) frame.srcdoc = workspaceDocument(workspace, frame.bridgeToken, runtime, backgroundUrl, markdownRuntime);
}

function setWorkspaceStatus(text = "", kind = "") {
  const status = $("#agentWorkspaceStatus");
  if (!status) return;
  status.textContent = text;
  status.className = `agent-workspace-status${kind ? ` is-${kind}` : ""}`;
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

window.addEventListener("message", async (event) => {
  if (event.data?.channel !== "agent-workspace-v1" || !event.data.requestId) return;
  const frames = [$("#agentWorkspaceFrame"), $("#agentPagePreviewFrame"),
    ...document.querySelectorAll(".agent-generated-preview")];
  const frame = frames.find((item) => item?.contentWindow === event.source);
  if (!frame) return;
  if (!frame.isConnected) return;
  if (event.data.bridgeToken !== frame.bridgeToken) return;
  const preview = frame !== $("#agentWorkspaceFrame");
  const chat = getChat();
  if (!preview && (!chat || frame.workspaceChatId !== chat.id)) return;
  const workspace = preview ? frame.workspaceSpec : chat?.agent_config?.workspace;
  const action = workspaceCapabilities(workspace).find((item) => item.id === event.data.actionId);
  const bridgeToken = frame.bridgeToken;
  const reply = (ok, result, error) => {
    if (!frame.isConnected || frame.bridgeToken !== bridgeToken) return;
    event.source.postMessage({
      channel: "agent-workspace-v1-response", bridgeToken,
      requestId: event.data.requestId, ok, result, error,
    }, "*");
  };
  const updateStatus = (text, kind) => {
    if (frame.isConnected && state.active === chat?.id && $("#agentWorkspaceFrame") === frame) {
      setWorkspaceStatus(text, kind);
    }
  };
  if (!action) { reply(false, null, "该页面未声明此操作。"); return; }
  if (JSON.stringify(event.data.payload || {}).length > 34000) { reply(false, null, "操作内容过长。"); return; }
  if (preview) { reply(true, sampleWorkspaceResult(action.kind, event.data.payload, frame)); return; }
  if (action.kind === "generate_text" && event.data.payload?.image_ids) {
    reply(false, null, "页面不能自行指定图片标识；请使用平台附图入口。"); return;
  }
  if (action.kind === "generate_text" && draftImages("chat").some((item) => item.pending || item.error)) {
    reply(false, null, "请等待图片上传完成，或移除失败图片。"); return;
  }
  const actionImages = action.kind === "generate_text" ? [...draftImages("chat")] : [];
  if (action.kind === "delete_record" && !confirm(`确定要删除这条工作台记录吗？删除后无法恢复。`)) {
    reply(false, null, "已取消删除。");
    return;
  }
  const cloud = action.kind === "generate_text"
    ? personal.requestOptions(actionImages, { evidence: event.data.payload?.use_rag !== false }) : null;
  if (chat.agent_config.imported_version && ["generate_text", "export_text", "retrieve_knowledge"].includes(action.kind)) {
    if (!agentShare.authorize(frame, action.kind, actionImages.length, cloud, chat.use_public_knowledge)) {
      reply(false, null, "未授权本次操作。");
      return;
    }
  }
  updateStatus(`${action.label}进行中…`, "loading");
  try {
    const response = await apiFetch(`/conversations/${chat.id}/workspace/actions`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cloud, action_id: action.id, payload: event.data.payload || {},
        image_ids: actionImages.map((item) => item.id) }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "操作失败。");
    if (actionImages.length) {
      imageDrafts.chat.set(chat.id, draftImages("chat").filter((item) => !actionImages.includes(item)));
      actionImages.forEach((item) => { apiFetch(`/images/${item.id}`, {method:"DELETE"}).catch(() => {}); URL.revokeObjectURL(item.url); });
      if (state.active === chat.id) {
      $("#chatImageStatus").textContent = "";
      renderImageDrafts("chat");
    }
    }
    if (action.kind === "export_text" && frame.isConnected && state.active === chat.id) {
      const blob = new Blob([data.result.content], { type: "text/plain;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = data.result.filename;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    }
    updateStatus(`${action.label}已完成 · 真实平台结果`, "success");
    reply(true, data.result);
  } catch (error) {
    updateStatus(`${action.label}失败：${error.message}。页面输入已保留，可重试。`, "error");
    reply(false, null, error.message);
  }
});

function renderActiveWorkspace() {
  const chat = getChat();
  const workspace = chat?.agent_config?.workspace;
  const panel = $("#agentWorkspacePanel");
  const view = $("#conversationWorkspace");
  const previousKey = panel.dataset.workspaceKey || "";
  const nextKey = workspace ? `${chat.id}:${chat.agent_config.agent_version_id || "legacy"}` : "";
  panel.classList.toggle("is-hidden", !workspace);
  if (!workspace) {
    view.classList.remove("workspace-first");
    replaceFrame($("#agentWorkspaceFrame"));
    panel.dataset.workspaceKey = "";
    setWorkspaceStatus("");
    return;
  }
  if (previousKey !== nextKey) {
    const frame = replaceFrame($("#agentWorkspaceFrame"));
    frame.workspaceSpec = workspace;
    frame.workspaceChatId = chat.id;
    frame.bridgeToken = crypto.randomUUID();
    loadWorkspaceFrame(frame, workspace, "live");
    panel.dataset.workspaceKey = nextKey;
    view.classList.add("workspace-first");
  }
  $("#agentWorkspaceVersion").textContent = `v${chat.agent_config.version_number || "?"} · 已发布工作台`;
  const declaredActions = workspaceCapabilities(workspace);
  const connectedKinds = new Set(declaredActions.map((action) => action.kind));
  const connectedIds = new Set(declaredActions.map((action) => action.id));
  // Older v2 snapshots sometimes copied a capability kind (for example
  // `generate_text`) into required_capabilities even after declaring an
  // action that already provides it. Keep the historical data intact, but do
  // not tell users that a connected page operation is still unavailable.
  const capabilities = (workspace.required_capabilities || [])
    .filter((item) => !connectedKinds.has(item) && !connectedIds.has(item));
  const connectedCount = declaredActions.length;
  $("#agentWorkspaceNotice").textContent = capabilities.length
    ? `已接通 ${connectedCount} 项页面操作；仍需扩展：${capabilities.join("、")}。`
    : `已接通 ${connectedCount} 项页面操作。`;
  if (previousKey !== nextKey) setWorkspaceStatus("工作台已加载。页面操作会标记为真实平台结果；失败时可重试。", "success");
  $("#agentWorkspaceToggle").textContent = view.classList.contains("workspace-first") ? "显示对话" : "显示工作台";
}

$("#agentWorkspaceToggle").onclick = () => {
  $("#conversationWorkspace").classList.toggle("workspace-first");
  renderActiveWorkspace();
};

function setMode(mode) {
  if (!Object.hasOwn(modeLabels, mode)) mode = "study";
  $("#studyIntro").hidden = mode !== "study";
  $("#moreTasks").hidden = mode !== "study";
  state.mode = mode;
  const customAgent = mode === "custom";

  $("#appShell")?.classList.toggle("custom-agent", customAgent);
  updateComposerPlaceholder();
  updateModeTitle();
  renderActiveWorkspace();
  $("#publicKnowledgeControl")?.classList.toggle("is-hidden", !customAgent);
  $("#exitAgentBtn")?.classList.toggle("is-hidden", !customAgent);
}

function renderHistory() {
  historyBox.innerHTML = "";
  const current = getChat();
  const fresh = !current || (current.title === "新对话" && !current.messages.length);
  $("#currentTitle").textContent = fresh ? (state.language === "zh" ? "新会话" : "New chat") : current.title;
  $("#newChatBtn").classList.toggle("active", fresh);
  const today = new Date();
  const yesterday = new Date(today);
  yesterday.setDate(today.getDate() - 1);
  const groups = (state.language === "zh" ? ["今天","昨天","更早"] : ["Today","Yesterday","Earlier"])
    .map((label) => ({label, chats: []}));
  for (const chat of state.chats) {
    const day = new Date(chat.updated_at || chat.created_at).toDateString();
    groups[day === today.toDateString() ? 0 : day === yesterday.toDateString() ? 1 : 2].chats.push(chat);
  }
  groups.forEach((group) => {
    if (!group.chats.length) return;
    const heading = document.createElement("h3");
    heading.className = "history-group";
    heading.textContent = group.label;
    historyBox.append(heading);
    group.chats.forEach((chat) => {
      const row = document.createElement("div");
    row.className = `history-item ${
      chat.id === state.active ? "active current" : ""
    }`;

    const titleButton = document.createElement("button");
    titleButton.type = "button";
    titleButton.className = "history-title";
    const title = document.createElement("span");
    title.textContent = chat.title && chat.title !== "新对话" ? chat.title : (state.language === "zh" ? "新对话" : "New chat");
    titleButton.innerHTML = '<svg class="ic" aria-hidden="true"><use href="./workspace/icons.svg#i-message-square"></use></svg>';
    titleButton.append(title);
    titleButton.title = title.textContent;

    titleButton.onclick = async () => {
      try {
        await openConversation(chat.id);
      } catch (error) {
        alert(`读取会话失败：${error.message}`);
      }
    };

    const actions = document.createElement("div");
    actions.className = "history-actions";

    const renameButton = document.createElement("button");
    renameButton.type = "button";
    renameButton.className = "history-action";
    renameButton.textContent = "✎";
    renameButton.title = "重命名会话";
    renameButton.setAttribute("aria-label", "重命名会话");

    renameButton.onclick = async (event) => {
      event.stopPropagation();

      try {
        await renameConversation(chat);
      } catch (error) {
        alert(`重命名失败：${error.message}`);
      }
    };

    const deleteButton = document.createElement("button");
    deleteButton.type = "button";
    deleteButton.className = "history-action danger";
    deleteButton.textContent = "×";
    deleteButton.title = "删除会话";
    deleteButton.setAttribute("aria-label", "删除会话");

    const exportButton = document.createElement("button");
    exportButton.type = "button";
    exportButton.className = "history-action";
    exportButton.textContent = "⇩";
    exportButton.title = "导出 Markdown";
    exportButton.setAttribute("aria-label", "导出 Markdown");

    exportButton.onclick = async (event) => {
      event.stopPropagation();
      try {
        await downloadConversation(chat, "markdown");
      } catch (error) {
        alert(`导出失败：${error.message}`);
      }
    };


    deleteButton.onclick = async (event) => {
      event.stopPropagation();

      try {
        await removeConversation(chat);
      } catch (error) {
        alert(`删除失败：${error.message}`);
      }
    };

    actions.append(renameButton, exportButton, deleteButton);
    row.append(titleButton, actions);
    historyBox.appendChild(row);
    });
  });
}

async function renameConversation(chat) {
  const nextTitle = window.prompt(
    "请输入新的会话名称：",
    chat.title || "新对话",
  );

  if (nextTitle === null) {
    return;
  }

  const title = nextTitle.trim();

  if (!title) {
    throw new Error("会话名称不能为空。");
  }

  const response = await apiFetch(`/conversations/${chat.id}`, {
    method: "PATCH",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      title,
    }),
  });

  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    throw new Error(data.detail || "服务器未能更新会话名称。");
  }

  chat.title = data.title;
  chat.updated_at = data.updated_at;

  renderHistory();
}


async function downloadConversation(chat, format = "markdown") {
  const extension = format === "json" ? "json" : "md";
  const response = await apiFetch(
    `/conversations/${chat.id}/export?format=${format}`,
  );

  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.detail || "服务器未能导出会话。");
  }

  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = `conversation_${chat.id}.${extension}`;

  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(objectUrl), 60000);
}


async function removeConversation(chat) {
  if (state.pendingReply?.chat.id === chat.id) {
    alert("请先停止生成，再删除此会话。");
    return;
  }
  const title = chat.title || "这个会话";

  const confirmed = window.confirm(
    `确定删除“${title}”吗？\n\n删除后，该会话中的全部聊天记录和 RAG 证据都会从 SQLite 中移除，无法恢复。`,
  );

  if (!confirmed) {
    return;
  }

  const wasActive = state.active === chat.id;

  const response = await apiFetch(`/conversations/${chat.id}`, {
    method: "DELETE",
  });

  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    throw new Error(data.detail || "服务器未能删除会话。");
  }

  state.chats = state.chats.filter((item) => item.id !== chat.id);
  state.messageCache.delete(chat.id);
  state.chatDrafts.delete(chat.id);
  (imageDrafts.chat.get(chat.id) || []).forEach((item) => URL.revokeObjectURL(item.url));
  imageDrafts.chat.delete(chat.id);

  if (wasActive) {
    state.active = null;

    if (state.chats.length > 0) {
      await openConversation(state.chats[0].id);
    } else {
      await newChat();
    }
  } else {
    renderHistory();
  }
}


function evidenceHtml(items = [], notice = "") {
  const hint = notice ? `<p class="library-notice">${esc(notice)}</p>` : "";
  if (!items.length) return hint;
  return `${hint}
    <details>
      <summary data-i18n="rag_sources">查看本轮 RAG 候选资料（${items.length} 条）</summary>
      <small>按词汇相似度检索，仅供核查；命中不代表法律适用或现行有效。</small>
      ${items
        .map(
          (item) => `
            <div class="evidence">
              <small>
                ${item.knowledge_scope === "agent" ? "Agent 专属" : item.knowledge_scope === "library" ? "法律与案例" : "平台公共"} ·
                ${esc(item.source_file)}
                ${item.location ? ` · ${esc(item.location)}` : ""}
                ${item.jurisdiction ? ` · 法域：${esc(item.jurisdiction)}` : ""}
                ${item.source ? ` · 来源：${esc(item.source)}` : ""}
                ${item.effective_date ? ` · 生效：${esc(item.effective_date)}` : ""}
                · 检索相似度：${item.score}
              </small>
              ${esc(item.text)}
            </div>
          `,
        )
        .join("")}
    </details>
  `;
}

function findMessageById(messageId) {
  for (const chat of state.chats) {
    const message = (chat.messages || []).find(
      (item) => item.message_id === messageId,
    );

    if (message) {
      return message;
    }
  }

  return null;
}


function qualityFeedbackHtml(message) {
  if (!message.message_id) {
    return "";
  }

  const quality = message.quality_feedback || null;
  const rating = quality?.rating || 0;
  const trainingSelected = Boolean(quality?.training_selected);

  const stars = Array.from(
    { length: 5 },
    (_, index) => {
      const star = index + 1;

      return `
        <button
          type="button"
          class="quality-star ${star <= rating ? "selected" : ""}"
          data-message-id="${message.message_id}"
          data-rate="${star}"
          title="评分 ${star} 星"
          aria-label="评分 ${star} 星"
        >★</button>
      `;
    },
  ).join("");

  const feedbackText = quality?.feedback
    ? "修改评价"
    : "填写评价";

  const selectedText = trainingSelected
    ? '<span class="training-tag">已加入训练候选</span>'
    : "";

  return `
    <div class="quality-panel" data-message-id="${message.message_id}">
      <div class="quality-topline">
        <span class="quality-label">回答质量</span>
        <div class="quality-stars">${stars}</div>
        <span class="quality-score">
          ${rating ? `${rating}/5` : "未评分"}
        </span>
      </div>

      <div class="quality-actions">
        <label class="training-check">
          <input
            class="training-select"
            type="checkbox"
            data-message-id="${message.message_id}"
            ${trainingSelected ? "checked" : ""}
          >
          <span>加入训练样本</span>
        </label>

        <button
          type="button"
          class="feedback-note-btn"
          data-message-id="${message.message_id}"
        >${feedbackText}</button>

        ${selectedText}
      </div>
    </div>
  `;
}

async function saveQualityFeedback(
  messageId,
  rating,
  feedback,
  trainingSelected,
) {
  const response = await apiFetch(
    `/messages/${messageId}/feedback`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        rating,
        feedback,
        training_selected: trainingSelected,
      }),
    },
  );

  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    throw new Error(data.detail || "评分保存失败。");
  }

  const message = findMessageById(messageId);

  if (message) {
    message.quality_feedback = data;
  }

  renderMessages();
}


function bindQualityActions() {
  messagesBox.querySelectorAll(".quality-star").forEach((button) => {
    button.onclick = async () => {
      const messageId = button.dataset.messageId;
      const rating = Number(button.dataset.rate);
      const message = findMessageById(messageId);

      if (!message) {
        return;
      }

      const panel = button.closest(".quality-panel");
      const trainingSelected = Boolean(
        panel?.querySelector(".training-select")?.checked,
      );

      const currentFeedback =
        message.quality_feedback?.feedback || "";

      const feedback = window.prompt(
        "可选：填写这条回答的优点、问题或改进建议。",
        currentFeedback,
      );

      if (feedback === null) {
        return;
      }

      try {
        await saveQualityFeedback(
          messageId,
          rating,
          feedback.trim(),
          trainingSelected,
        );
      } catch (error) {
        alert(`评分保存失败：${error.message}`);
      }
    };
  });

  messagesBox.querySelectorAll(".training-select").forEach((checkbox) => {
    checkbox.onchange = async () => {
      const messageId = checkbox.dataset.messageId;
      const message = findMessageById(messageId);
      const rating = message?.quality_feedback?.rating || 0;

      if (!rating) {
        checkbox.checked = false;
        alert("请先为该回答选择 1 到 5 星评分。");
        return;
      }

      try {
        await saveQualityFeedback(
          messageId,
          rating,
          message.quality_feedback?.feedback || "",
          checkbox.checked,
        );
      } catch (error) {
        checkbox.checked = !checkbox.checked;
        alert(`训练样本状态保存失败：${error.message}`);
      }
    };
  });

  messagesBox.querySelectorAll(".feedback-note-btn").forEach((button) => {
    button.onclick = async () => {
      const messageId = button.dataset.messageId;
      const message = findMessageById(messageId);
      const rating = message?.quality_feedback?.rating || 0;

      if (!rating) {
        alert("请先为该回答选择 1 到 5 星评分。");
        return;
      }

      const feedback = window.prompt(
        "填写评价或改进建议：",
        message.quality_feedback?.feedback || "",
      );

      if (feedback === null) {
        return;
      }

      try {
        await saveQualityFeedback(
          messageId,
          rating,
          feedback.trim(),
          Boolean(message.quality_feedback?.training_selected),
        );
      } catch (error) {
        alert(`评价保存失败：${error.message}`);
      }
    };
  });
}


function renderMessages(follow = true) {
  const chat = getChat();

  messagesBox.hidden = !chat?.messages?.length;
  if (messagesBox.hidden) {
    messagesBox.replaceChildren();
    return;
  }
  messagesBox.innerHTML = chat.messages
    .map(
      (message) => `
        <section class="message ${message.role}">
          <span class="who">
              ${message.role === "user" ? "" : '<svg class="ic" aria-hidden="true"><use href="./workspace/icons.svg#i-scale"></use></svg>' + esc(chat.agent_config?.name || LANGUAGE_TEXT[state.language].assistant)}
          </span>
          <div class="bubble" data-message-content></div>
          ${
            message.pending ? '<div class="reply-progress" role="status"></div>' :
            message.role === "assistant"
              ? `${replyStats(message)}${evidenceHtml(message.evidence || [], message.library_notice)}${qualityFeedbackHtml(message)}`
              : ""
          }
        </section>
      `,
    )
    .join("");


  const bubbles = messagesBox.querySelectorAll(
    "[data-message-content]"
  );


  chat.messages.forEach((message, index)=>{

    const bubble = bubbles[index];

    if(!bubble){
      return;
    }

    bubble.innerHTML = message.role === "user" ? esc(message.content) : renderText(message.content);
    if (message.role === "user" && message.images?.length) {
      const gallery = document.createElement("div"); gallery.className = "message-images";
      message.images.forEach((attachment) => {
        const img = document.createElement("img"); img.alt = attachment.original_name || "附图";
        apiFetch(`/conversations/${encodeURIComponent(chat.id)}/images/${encodeURIComponent(attachment.image_id)}`).then((res) => res.ok ? res.blob() : null)
          .then((blob) => { if (blob) { const url = URL.createObjectURL(blob); img.src = url; img.onload = () => URL.revokeObjectURL(url); } });
        gallery.append(img);
      });
      bubble.append(gallery);
    }


    if(window.renderMathInElement){

      renderMathInElement(
        bubble,
        {
          delimiters:[
            {
              left:"$$",
              right:"$$",
              display:true
            },
            {
              left:"$",
              right:"$",
              display:false
            }
          ],
          throwOnError:false
        }
      );

    }

  });

  bindQualityActions();
  if (state.pendingReply?.chat.id === chat.id) paintReply(state.pendingReply, true);
  if (follow) $("#stage").scrollTop = $("#stage").scrollHeight;
}

function addMessage(message) {
  const chat = getChat();

  if (!chat) {
    return;
  }

  chat.messages.push(message);
  renderMessages();
}

async function loadAgents() {
  const response = await apiFetch(`/agents?subject=${encodeURIComponent(state.subject)}`);
  const data = await response.json().catch(() => []);
  if (!response.ok) throw new Error(data.detail || "无法读取 Agent 列表。");
  state.agents = data;
  renderAgents();
}

function renderAgents() {
  const list = $("#agentsList");
  if (!list) return;
  if (!state.agents.length) {
    list.innerHTML = '<div class="agents-empty">还没有自制 Agent</div>';
    return;
  }
  list.replaceChildren();
  state.agents.forEach((agent) => {
    const row = document.createElement("article");
    row.className = `agent-list-item ${state.currentAgent?.agent_id === agent.agent_id ? "active" : ""}`;
    const copy = document.createElement("div");
    copy.className = "agent-list-copy";
    const name = document.createElement("b");
    name.textContent = agent.name;
    const description = document.createElement("small");
    const versionLabel = agent.published_version_id ? `已发布 v${agent.published_version_number}` : "尚未发布";
    description.textContent = `${agent.description || agent.role} · ${versionLabel}${agent.current_draft_version_id ? " · 有草稿" : ""}`;
    copy.append(name, description);
    if (agent.imported_version) {
      const source = document.createElement("small");
      source.textContent = `外部导入 · 来源 v${agent.imported_version}`;
      copy.append(source);
    }
    const actions = document.createElement("div");
    actions.className = "agent-list-actions";
    const action = (label, title, handler, danger = false) => {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = label;
      button.title = title;
      button.className = danger ? "danger" : "";
      button.onclick = handler;
      return button;
    };
    actions.append(
      action(agent.published_version_id ? "开始" : "完善草稿", "使用发布版本或完善草稿", () => agent.published_version_id ? startAgent(agent) : editAgent(agent)),
      action("编辑", "编辑 Agent", () => editAgent(agent)),
      action("知识库", "管理此 Agent 的专属知识库", () => manageAgentKnowledge(agent)),
      action("分享", "导出已发布版本", () => agentShare.open(agent)),
      action("复制", "复制 Agent 和专属资料", () => copyAgent(agent)),
      action("删除", "删除 Agent 和专属资料", () => removeAgent(agent), true),
    );
    row.append(copy, actions);
    list.append(row);
  });
  setAgentEditorBusy(agentEditor.busy);
}

function fillAgentFields(fields) {
  $("#agentName").value = fields?.name || "";
  $("#agentDescription").value = fields?.description || "";
  $("#agentRole").value = fields?.role || "法学学习助手";
  $("#agentInstructions").value = fields?.instructions || "";
  $("#agentStyle").value = fields?.response_style || "";
  $("#agentPublicDefault").checked = Boolean(fields?.use_public_knowledge_default);
  fillWorkspaceFields(fields?.workspace);
}

function fillWorkspaceFields(workspace) {
  agentEditor.workspace = workspace ? structuredClone(workspace) : null;
  renderEditorWorkspacePreview();
}

function collectWorkspaceFields() {
  return agentEditor.workspace ? structuredClone(agentEditor.workspace) : null;
}

function renderEditorWorkspacePreview() {
  const workspace = agentEditor.workspace;
  if ($("#agentsDialog").classList.contains("creating")) return;
  const panel = $("#agentPagePreview");
  const button = $("#previewAgentPageBtn");
  button.disabled = !workspace || agentEditor.busy;
  if (!workspace) {
    replaceFrame($("#agentPagePreviewFrame"));
    panel.classList.add("is-hidden");
    $("#agentPageStatus").textContent = "此 Agent 使用对话界面。描述页面需求后可生成专属工作台。";
    return;
  }
  const frame = replaceFrame($("#agentPagePreviewFrame"));
  frame.workspaceSpec = workspace;
  frame.bridgeToken = crypto.randomUUID();
  frame.previewRecords = [];
  panel.classList.remove("is-hidden");
  loadWorkspaceFrame(frame, workspace, "preview");
  $("#agentPageStatus").textContent = "页面预览使用模拟操作；发布后的新会话才会调用真实平台能力。";
}

$("#previewAgentPageBtn").onclick = renderEditorWorkspacePreview;

function agentFormSnapshot() {
  return JSON.stringify({
    fields: [...$("#agentForm").querySelectorAll("input:not([type=hidden]), select, textarea")]
      .map((input) => input.type === "checkbox" ? input.checked : input.value),
    workspace: agentEditor.workspace,
  });
}

function serializeAgentFormPayload(agentId, publish) {
  return {
    name: $("#agentName").value.trim(),
    description: $("#agentDescription").value.trim(),
    role: $("#agentRole").value.trim(),
    instructions: $("#agentInstructions").value.trim(),
    response_style: $("#agentStyle").value.trim(),
    use_public_knowledge_default: $("#agentPublicDefault").checked,
    workspace: collectWorkspaceFields(),
    publish,
    ...(agentId ? { expected_revision: Number($("#agentRevision").value) } : {}),
  };
}

function hasUnsavedAgentChanges() {
  return !$("#agentEditorPane").classList.contains("is-hidden")
    && (agentEditor.sourceVersion !== null || agentFormSnapshot() !== agentEditor.baseline
      || teaching.dirty() || Boolean($("#agentBuildPrompt").value.trim()));
}

function confirmAgentEditorChange() {
  return !hasUnsavedAgentChanges() || confirm("当前有尚未保存的配置或制作进度，离开后将丢失。是否继续？");
}

function setAgentEditorBusy(busy) {
  agentEditor.busy = busy;
  document.querySelectorAll("#agentForm input, #agentForm select, #agentForm textarea, #agentForm button, #agentVersionPane button, #agentVersionPane select, #agentBuilderForm textarea, #agentBuilderForm input, #agentBuilderForm select, #agentBuilderForm button:not(#cancelAgentBuildBtn), #applyAgentBuildBtn, #newAgentBtn, #agentImportBtn, .agent-list-actions button")
    .forEach((control) => { control.disabled = busy || control.dataset.unavailable === "true"; });
  $("#previewAgentPageBtn").disabled = busy || !agentEditor.workspace;
}

function showAgentEditor(agent = null, draft = null, versions = []) {
  agentEditor.loadRequest += 1;
  agentEditor.compareRequest += 1;
  agentEditor.sourceVersion = null;
  resetAgentBuilder();
  configureAgentBuilder(agent, versions);
  const pane = $("#agentEditorPane");
  pane.classList.remove("is-hidden");
  $("#agentId").value = agent?.agent_id || "";
  $("#agentRevision").value = agent?.revision || "";
  $("#agentDraftVersion").value = agent?.current_draft_version_id || "";
  const published = versions.find((item) => item.version_id === agent?.published_version_id);
  fillAgentFields(draft?.spec || published?.spec || agent);
  agentEditor.baseline = agentFormSnapshot();
  $("#agentFormHeading").textContent = agent ? "编辑助教" : "新建助教";
  $("#agentFormStatus").textContent = draft ? `正在编辑草稿 v${draft.version_number}`
    : agent?.published_version_id ? `当前发布版本 v${agent.published_version_number}` : "尚未发布";
  $("#agentVersionPane").classList.toggle("is-hidden", !agent);
  $("#publishAgentDraftBtn").classList.toggle("is-hidden", !draft);
  renderAgentVersions(agent, versions);
  setAgentEditorBusy(agentEditor.busy);
  if (!agent) teaching.update();
  const saved = state.agents.find((item) => item.agent_id === agent?.agent_id);
  const knowledgeFile = $("#agentKnowledgeFile");
  const knowledgeButton = $("#agentUploadForm button[type=submit]");
  const knowledgeHint = $("#agentKnowledgeHint");
  knowledgeFile.disabled = !saved;
  knowledgeButton.disabled = !saved;
  knowledgeHint.textContent = saved
    ? "这些资料只会被当前 Agent 检索；是否同时参考公共知识库可在上方单独设置。"
    : "先保存 Agent 配置，再上传仅供它使用的资料。";
  if (saved) {
    refreshAgentKnowledge(saved.agent_id).catch((error) => {
      $("#agentKnowledgeStatus").textContent = error.message;
    });
  } else {
    $("#agentKnowledgeStatus").textContent = "保存后即可上传，资料与其他 Agent 相互独立";
    $("#agentKnowledgeList").replaceChildren();
    const empty = document.createElement("div");
    empty.className = "agents-empty";
    empty.textContent = "保存 Agent 后，这里会显示它的专属资料。";
    $("#agentKnowledgeList").append(empty);
  }
}

function resetAgentBuilder() {
  teaching.reset();
  imageDrafts.agent.forEach((item) => URL.revokeObjectURL(item.url));
  imageDrafts.agent = [];
  renderImageDrafts("agent");
  agentBuilder.controller?.abort();
  agentBuilder.controller = null;
  agentBuilder.preview = null;
  agentBuilder.request += 1;
  $("#agentBuilderForm").reset();
  $("#agentBuildPreview").classList.add("is-hidden");
  $("#agentBuildPreviewContent").replaceChildren();
  $("#agentBuildChanges").replaceChildren();
  $("#agentBuildChanges").classList.add("is-hidden");
  $("#agentBuildStatus").textContent = "";
  $("#agentBuildStatus").classList.remove("is-error");
  $("#generateAgentBtn").textContent = "生成配置预览";
  $("#cancelAgentBuildBtn").classList.add("is-hidden");
}

function configureAgentBuilder(agent, versions) {
  const editing = Boolean(agent);
  agentBuilder.baseVersions = versions || [];
  teaching.configure(editing);
  $("#agentBuilderPane").classList.remove("is-hidden");
  $("#agentBuilderHeading").textContent = editing ? "用一句话修改助教" : "制作对话";
  $("#agentBuildPreviewHeading").textContent = editing ? "修改方案 · 尚未保存" : "生成方案 · 尚未保存";
  $("#agentBuilderSteps").textContent = editing
    ? "选择版本 → 预览页面变化 → 保存新版" : "描述需求 → 确认教学方案 → 试用并保存";
  $("#agentBuildPromptLabel").textContent = editing ? "你希望怎样修改这个助教？" : "你希望这个助教怎样帮助你？";
  $("#agentBuildPrompt").placeholder = editing
    ? "例如：保留原有页面，增加保存和查看案例笔记的按钮，其他配置保持不变。"
    : "描述你的想法…  Shift + Enter 换行";
  $("#agentBuilderHint").textContent = editing
    ? "已有工作台会按描述增量修改。试用新页面并检查变更后，可保存为新版本。"
    : "制作进度暂存在本次编辑中。预览使用模拟操作，采用并保存后可保留助教配置。";
  $("#generateAgentBtn").textContent = editing ? "生成修改预览" : "发送";
  $("#studioIdeas .agent-builder-examples").classList.toggle("is-hidden", editing);
  $("#agentBuildBaseLabel").classList.toggle("is-hidden", !editing);
  const select = $("#agentBuildBaseVersion");
  select.classList.toggle("is-hidden", !editing);
  select.replaceChildren();
  if (editing) {
    versions.forEach((version) => {
      const option = document.createElement("option");
      option.value = version.version_id;
      option.textContent = `v${version.version_number} · ${version.version_id === agent.current_draft_version_id ? "当前草稿" : version.version_id === agent.published_version_id ? "当前发布" : "历史版本"}`;
      select.append(option);
    });
    select.value = agent.current_draft_version_id || agent.published_version_id || versions[0]?.version_id || "";
  }
  $("#applyAgentBuildBtn").textContent = editing ? "采用修改方案并继续编辑" : "采用方案并继续编辑";
}

function appendAgentChangeRow(parent, change, selectable = false) {
  const row = document.createElement("section");
  row.className = "agent-diff-row";
  const label = document.createElement(selectable ? "label" : "b");
  label.textContent = change.label;
  if (selectable) {
    label.className = "agent-diff-choice";
    const adopt = document.createElement("input");
    adopt.type = "checkbox";
    adopt.checked = true;
    adopt.dataset.field = change.field;
    const hint = document.createElement("small");
    hint.textContent = "采用这项修改";
    label.prepend(adopt);
    label.append(hint);
    adopt.onchange = () => {
      row.classList.toggle("is-kept", !adopt.checked);
      if (change.field === "workspace") refreshGeneratedPreview();
    };
  }
  row.append(label);
  [["原配置", change.before], ["修改后", change.after]].forEach(([caption, value]) => {
    const cell = document.createElement("div");
    const heading = document.createElement("small");
    heading.textContent = caption;
    const text = document.createElement("p");
    text.textContent = agentDiffValue(change.field, value);
    cell.append(heading, text);
    row.append(cell);
  });
  parent.append(row);
}

function selectedPreviewWorkspace() {
  const preview = agentBuilder.preview;
  if (!preview) return null;
  const choice = $("#agentBuildChanges input[data-field=\"workspace\"]");
  if (!choice || choice.checked) return preview.spec.workspace;
  return agentBuilder.baseVersions.find((item) =>
    item.version_id === preview.base_version_id)?.spec.workspace || null;
}

function refreshGeneratedPreview() {
  const container = $("#agentBuildPreviewContent");
  const old = container.querySelector(".agent-generated-preview");
  if (old) old.remove();
  const workspace = selectedPreviewWorkspace();
  if (!workspace) return;
  const frame = document.createElement("iframe");
  frame.className = "agent-generated-preview";
  frame.title = "生成页面隔离预览";
  frame.setAttribute("sandbox", "allow-scripts");
  frame.referrerPolicy = "no-referrer";
  frame.workspaceSpec = workspace;
  frame.bridgeToken = crypto.randomUUID();
  frame.previewRecords = [];
  container.append(frame);
  loadWorkspaceFrame(frame, workspace, "preview");
}

function appendWorkspacePreview(parent, workspace, title) {
  if (!workspace) return;
  const frame = document.createElement("iframe");
  frame.className = "agent-generated-preview";
  frame.title = title;
  frame.setAttribute("sandbox", "allow-scripts");
  frame.referrerPolicy = "no-referrer";
  frame.workspaceSpec = workspace;
  frame.bridgeToken = crypto.randomUUID();
  frame.previewRecords = [];
  frame.onload = () => { frame.previewLoaded = Boolean(frame.srcdoc); };
  parent.append(frame);
  loadWorkspaceFrame(frame, workspace, "preview");
}

function renderAgentBuildPreview(data) {
  const content = $("#agentBuildPreviewContent");
  content.replaceChildren();
  const visibleChanges = (data.changes || []).filter((change) => change.field !== "workflow" && change.field !== "template");
  if (data.warnings?.length) {
    const warnings = document.createElement("div");
    warnings.className = "agent-build-warnings";
    const heading = document.createElement("b");
    heading.textContent = "需要注意：页面可能没有真正接通操作";
    const list = document.createElement("ul");
    data.warnings.forEach((warning) => {
      const item = document.createElement("li");
      item.textContent = warning;
      list.append(item);
    });
    const note = document.createElement("p");
    note.textContent = "可重新描述需求并生成修改预览，检查页面操作是否真正可用。";
    warnings.append(heading, list, note);
    content.append(warnings);
  }
  const summary = document.createElement("p");
  summary.textContent = data.summary;
  content.append(summary);
  if (data.requirement_checks?.length) {
    const section = document.createElement("section");
    section.className = "agent-requirement-checks";
    const heading = document.createElement("b");
    heading.textContent = "需求检查";
    const list = document.createElement("ul");
    const statusLabels = { verified: "已验证", pending: "待确认", unmet: "未满足" };
    data.requirement_checks.forEach((check) => {
      const item = document.createElement("li");
      const label = document.createElement("b");
      label.textContent = `${statusLabels[check.status] || "待确认"} · ${check.request}`;
      const evidence = document.createElement("span");
      evidence.textContent = check.evidence;
      item.append(label, evidence);
      list.append(item);
    });
    section.append(heading, list);
    content.append(section);
  }
  const fields = document.createElement("dl");
  const labels = {
    name: "名称", description: "简介", role: "助教角色",
    instructions: "专属指令", response_style: "回答风格", use_public_knowledge_default: "默认参考公共知识库", workspace: "专属工作台页面",
  };
  Object.entries(labels).forEach(([field, label]) => {
    const term = document.createElement("dt");
    term.textContent = label;
    const value = document.createElement("dd");
    value.textContent = agentDiffValue(field, data.spec[field]);
    fields.append(term, value);
  });
  content.append(fields);
  const changesPanel = $("#agentBuildChanges");
  changesPanel.replaceChildren();
  changesPanel.classList.toggle("is-hidden", !data.base_version_id);
  if (data.base_version_id) {
    const heading = document.createElement("b");
    heading.textContent = `相对 v${data.base_version_number} 的变化：${visibleChanges.length} 项`;
    changesPanel.append(heading);
    if (!visibleChanges.length) {
      const note = document.createElement("p");
      note.textContent = "本次生成未改变配置。请补充更具体的修改要求。";
      changesPanel.append(note);
    } else {
      const note = document.createElement("p");
      note.textContent = "模型可能顺带改动了你没有要求的配置。取消勾选的项目在采用时保留原值。";
      changesPanel.append(note);
      visibleChanges.forEach((change) => appendAgentChangeRow(changesPanel, change, true));
    }
  }
  [["采用的默认设定", data.assumptions], ["使用说明与能力范围", data.limitations]].forEach(([label, notes]) => {
    if (!notes.length) return;
    const heading = document.createElement("b");
    heading.textContent = label;
    const list = document.createElement("ul");
    notes.forEach((note) => {
      const item = document.createElement("li");
      item.textContent = note;
      list.append(item);
    });
    content.append(heading, list);
  });
  $("#agentBuildPreview").classList.remove("is-hidden");
  if ($("#agentId").value) refreshGeneratedPreview();
}

async function generateAgentPreview(event) {
  event.preventDefault();
  if (agentEditor.busy) return;
  const agentId = $("#agentId").value;
  if (!agentId) return teaching.design();
  const baseVersionId = agentId ? $("#agentBuildBaseVersion").value : "";
  const baseVersion = agentBuilder.baseVersions.find((item) => item.version_id === baseVersionId);
  const usePatch = Boolean(agentId && baseVersion?.spec?.workspace);
  if (agentId && !baseVersionId) return;
  const prompt = $("#agentBuildPrompt").value.trim();
  if ([...prompt].length > 4000) {
    $("#agentBuildStatus").textContent = "修改要求超过 4000 字，请分次修改。原文已保留。";
    return;
  }
  const images = [...draftImages("agent")];
  if (!prompt && !images.length) {
    $("#agentBuildStatus").textContent = "请先描述你想要的助教。";
    $("#agentBuildPrompt").focus();
    return;
  }
  if (images.some((item) => item.pending || item.error || !item.id)) {
    $("#agentBuildStatus").textContent = "请等待图片上传完成，或移除失败图片。";
    return;
  }
  const cloud = personal.requestOptions(images);
  const request = ++agentBuilder.request;
  const controller = new AbortController();
  agentBuilder.controller = controller;
  agentBuilder.preview = null;
  $("#agentBuildPreview").classList.add("is-hidden");
  const status = $("#agentBuildStatus");
  status.classList.remove("is-error");
  status.textContent = "正在理解需求并生成配置，可能需要一两分钟…";
  $("#generateAgentBtn").textContent = "正在生成…";
  $("#cancelAgentBuildBtn").classList.remove("is-hidden");
  setAgentEditorBusy(true);
  let timedOut = false;
  const timeout = window.setTimeout(() => { timedOut = true; controller.abort(); }, 160000);
  try {
    const response = await apiFetch(agentId
      ? `/agents/${agentId}/${usePatch ? "patch-preview" : "refine-preview"}`
      : "/agents/build-preview", {
      method: "POST", headers: { "Content-Type": "application/json" }, signal: controller.signal,
      body: JSON.stringify(agentId ? {
        cloud, prompt, image_ids: images.map((item) => item.id), base_version_id: baseVersionId, expected_revision: Number($("#agentRevision").value),
      } : { cloud, prompt, image_ids: images.map((item) => item.id) }),
    });
    const data = await response.json();
    if (request !== agentBuilder.request) return;
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "生成失败，请稍后重试。");
    agentBuilder.preview = data;
    if (images.length) {
      imageDrafts.agent = draftImages("agent").filter((item) => !images.includes(item));
      images.forEach((item) => {
        if (item.id !== data.spec?.workspace?.background_image_id) apiFetch(`/images/${item.id}`, {method:"DELETE"}).catch(() => {});
        URL.revokeObjectURL(item.url);
      });
      renderImageDrafts("agent");
    }
    renderAgentBuildPreview(data);
    status.textContent = data.model_used === "mock" ? "当前为 Mock 示例，未进行真实模型生成。"
      : agentId ? "修改预览已生成。检查变化后，可采用并保存为新版本。" : "配置已生成。检查方案后，采用并继续编辑。";
  } catch (error) {
    if (request !== agentBuilder.request) return;
    status.classList.toggle("is-error", error.name !== "AbortError" || timedOut);
    status.textContent = error.name === "AbortError"
      ? timedOut ? "生成超时，请稍后重试。" : "已取消生成，需求描述已保留。"
      : error.message;
  } finally {
    window.clearTimeout(timeout);
    if (request === agentBuilder.request) {
      agentBuilder.controller = null;
      $("#cancelAgentBuildBtn").classList.add("is-hidden");
      $("#generateAgentBtn").textContent = agentId ? "生成修改预览" : "生成配置预览";
      setAgentEditorBusy(false);
    }
  }
}

function renderAgentVersions(agent, versions) {
  const list = $("#agentVersionList");
  list.replaceChildren();
  const beforeSelect = $("#agentCompareBefore");
  const afterSelect = $("#agentCompareAfter");
  beforeSelect.replaceChildren();
  afterSelect.replaceChildren();
  $("#agentVersionDiff").replaceChildren();
  $("#agentVersionDiff").classList.add("is-hidden");
  versions.forEach((version) => {
    const item = document.createElement("details");
    item.className = "agent-version-item";
    const heading = document.createElement("summary");
    const status = version.version_id === agent.published_version_id ? "当前发布"
      : version.version_id === agent.current_draft_version_id ? "当前草稿"
      : version.status === "published" ? "历史发布" : "历史草稿";
    heading.textContent = `v${version.version_number} · ${status} · ${new Date(version.created_at).toLocaleString()}`;
    [beforeSelect, afterSelect].forEach((select) => {
      const option = document.createElement("option");
      option.value = version.version_id;
      option.textContent = `v${version.version_number} · ${status}`;
      select.append(option);
    });
    const content = document.createElement("p");
    const spec = version.spec;
    content.textContent = `名称：${spec.name}\n简介：${spec.description || "无"}\n角色：${spec.role}\n专属指令：${spec.instructions || "无"}\n回答风格：${spec.response_style || "无"}\n默认参考公共知识库：${spec.use_public_knowledge_default ? "是" : "否"}\n专属工作台：${agentDiffValue("workspace", spec.workspace)}`;
    const actions = document.createElement("div");
    actions.className = "agent-version-actions";
    const action = (label, handler, unavailable = false) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "agent-secondary";
      button.textContent = label;
      button.dataset.unavailable = String(unavailable);
      button.disabled = unavailable || agentEditor.busy;
      button.onclick = handler;
      return button;
    };
    actions.append(
      action("以此版本编辑", () => editFromAgentVersion(version)),
      action("与当前发布版比较", () => {
        beforeSelect.value = agent.published_version_id;
        afterSelect.value = version.version_id;
        compareAgentVersions();
      }, !agent.published_version_id || version.version_id === agent.published_version_id),
      action("恢复为新草稿", () => restoreAgentVersion(version, false)),
      action("恢复并发布", () => restoreAgentVersion(version, true)),
    );
    item.append(heading, content, actions);
    if (spec.workspace) {
      const preview = document.createElement("details");
      preview.className = "agent-version-page-preview";
      const label = document.createElement("summary");
      label.textContent = "预览此版本页面";
      preview.append(label);
      preview.ontoggle = () => {
        if (preview.open && !preview.querySelector("iframe")) {
          appendWorkspacePreview(preview, spec.workspace, `v${version.version_number} 页面预览`);
        }
      };
      item.append(preview);
    }
    list.append(item);
  });
  beforeSelect.value = agent?.published_version_id || versions[versions.length - 1]?.version_id || "";
  afterSelect.value = agent?.current_draft_version_id || versions[0]?.version_id || "";
}

function editFromAgentVersion(version) {
  if (agentEditor.busy || !confirmAgentEditorChange()) return;
  agentEditor.loadRequest += 1;
  agentEditor.sourceVersion = version.version_id;
  fillAgentFields(version.spec);
  $("#agentBuildBaseVersion").value = version.version_id;
  $("#agentFormStatus").textContent = `以 v${version.version_number} 为基础编辑 · 保存将生成新版本`;
  $("#publishAgentDraftBtn").classList.add("is-hidden");
  $("#agentForm").scrollIntoView({ behavior: "smooth", block: "start" });
  $("#agentName").focus({ preventScroll: true });
}

function agentDiffValue(field, value) {
  if (typeof value === "boolean") return value ? "是" : "否";
  if (field === "workspace") {
    if (!value) return "使用对话界面";
    const actions = workspaceCapabilities(value).map((item) => item.label);
    return `专属页面 · 可用操作：${actions.join("、") || "无"}`;
  }
  return value || "未填写";
}

async function compareAgentVersions() {
  const agentId = $("#agentId").value;
  const before = $("#agentCompareBefore").value;
  const after = $("#agentCompareAfter").value;
  if (!agentId || !before || !after || agentEditor.busy) return;
  const request = ++agentEditor.compareRequest;
  const panel = $("#agentVersionDiff");
  panel.classList.remove("is-hidden");
  panel.textContent = "正在比较配置…";
  try {
    const response = await apiFetch(`/agents/${agentId}/versions/${after}/diff?against=${encodeURIComponent(before)}`);
    const data = await response.json();
    if (request !== agentEditor.compareRequest) return;
    if (!response.ok) throw new Error(data.detail || "无法比较版本。");
    panel.replaceChildren();
    const title = document.createElement("p");
    panel.append(title);
    const visibleChanges = data.changes.filter((change) => change.field !== "workflow" && change.field !== "template");
    title.textContent = `v${data.before_version_number}（基准） → v${data.after_version_number}（目标）：${visibleChanges.length ? `${visibleChanges.length} 项变化，其余配置相同` : "配置完全相同"}`;
    data.changes.forEach((change) => {
      if (change.field === "workflow" || change.field === "template") return;
      const row = document.createElement("section");
      row.className = "agent-diff-row";
      const label = document.createElement("b");
      label.textContent = change.label;
      row.append(label);
      [["基准", change.before], ["目标", change.after]].forEach(([caption, value]) => {
        const cell = document.createElement("div");
        const heading = document.createElement("small");
        heading.textContent = caption;
        const text = document.createElement("p");
        text.textContent = agentDiffValue(change.field, value);
        cell.append(heading, text);
        if (change.field === "workspace" && value) {
          appendWorkspacePreview(cell, value, `${caption}页面预览`);
        }
        row.append(cell);
      });
      panel.append(row);
    });
  } catch (error) {
    if (request === agentEditor.compareRequest) panel.textContent = `比较失败：${error.message}`;
  }
}

async function restoreAgentVersion(version, publish) {
  if (agentEditor.busy) return;
  const operation = publish ? "恢复并发布为新版本，新会话将使用该配置" : "恢复为新的当前草稿，发布后用于新会话";
  const unsaved = hasUnsavedAgentChanges() ? "\n当前表单尚未保存的修改将被放弃。" : "";
  if (!confirm(`将 v${version.version_number} ${operation}。原版本和现有草稿会保留在历史中。${unsaved}\n是否继续？`)) return;
  const agentId = $("#agentId").value;
  const revision = Number($("#agentRevision").value);
  setAgentEditorBusy(true);
  try {
    const response = await apiFetch(`/agents/${agentId}/versions/${version.version_id}/restore`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ expected_revision: revision, publish }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "恢复失败。");
    await loadAgents();
    if (await editAgent(data, true)) {
      $("#agentFormStatus").textContent = publish
        ? `已从 v${version.version_number} 恢复并发布为 v${data.published_version_number}`
        : `已从 v${version.version_number} 恢复为新草稿，可继续编辑`;
    }
  } catch (error) {
    alert(`恢复失败：${error.message}`);
  } finally { setAgentEditorBusy(false); }
}

async function editAgent(agent, force = false) {
  if (!force && (agentEditor.busy || !confirmAgentEditorChange())) return false;
  if (!force) setAgentEditorBusy(true);
  const request = ++agentEditor.loadRequest;
  try {
    const [detailResponse, versionResponse] = await Promise.all([
      apiFetch(`/agents/${agent.agent_id}`), apiFetch(`/agents/${agent.agent_id}/versions`),
    ]);
    const detail = await detailResponse.json();
    const versions = await versionResponse.json();
    if (request !== agentEditor.loadRequest) return false;
    if (!detailResponse.ok || !versionResponse.ok) throw new Error(detail.detail || versions.detail || "读取 Agent 失败。");
    showAgentEditor(detail, versions.find((item) => item.version_id === detail.current_draft_version_id), versions);
    return true;
  } catch (error) {
    if (request === agentEditor.loadRequest) alert(`读取 Agent 失败：${error.message}`);
    return false;
  } finally {
    if (!force) setAgentEditorBusy(false);
  }
}

async function manageAgentKnowledge(agent) {
  if (!await editAgent(agent)) return;
  window.setTimeout(() => {
    $("#agentKnowledgePane")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    $("#agentKnowledgeFile")?.focus();
  }, 0);
}

async function startAgent(agent) {
  if (agentEditor.busy || !confirmAgentEditorChange()) return;
  try {
    await newChat(agent.agent_id);
    if ($("#agentsDialog").open) $("#agentsDialog").close();
  } catch (error) {
    alert(`启动 Agent 失败：${error.message}`);
  }
}

async function copyAgent(agent) {
  const name = prompt("为副本命名", `${agent.name}（副本）`);
  if (!name?.trim()) return;
  try {
    const response = await apiFetch(`/agents/${agent.agent_id}/copy`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: name.trim() }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "复制失败。");
    await loadAgents();
    await editAgent(data);
  } catch (error) {
    alert(`复制 Agent 失败：${error.message}`);
  }
}

async function removeAgent(agent) {
  if (!confirm(`删除“${agent.name}”及其专属知识库？历史会话仍保留原配置。`)) return;
  try {
    const response = await apiFetch(`/agents/${agent.agent_id}`, { method: "DELETE" });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "删除失败。");
    state.agents = state.agents.filter((item) => item.agent_id !== agent.agent_id);
    renderAgents();
    if ($("#agentId").value === agent.agent_id) $("#agentEditorPane").classList.add("is-hidden");
    alert(data.message);
  } catch (error) {
    alert(`删除 Agent 失败：${error.message}`);
  }
}

async function refreshAgentKnowledge(agentId) {
  const response = await apiFetch(`/agents/${agentId}/knowledge`);
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || "读取专属知识库失败。");
  $("#agentKnowledgeStatus").textContent = `${data.file_count} 个文件 · ${data.chunk_count} 个可检索片段`;
  const list = $("#agentKnowledgeList");
  list.replaceChildren();
  if (!data.sources.length) {
    list.innerHTML = '<div class="agents-empty">尚未添加专属资料</div>';
    return;
  }
  data.sources.forEach((filename) => {
      const row = document.createElement("div");
    row.className = "agent-knowledge-item";
    const name = document.createElement("span");
    name.textContent = filename;
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "删除";
    remove.title = `删除 ${filename}`;
    remove.onclick = async () => {
      if (!confirm(`从此 Agent 移除“${filename}”？`)) return;
      const deleted = await apiFetch(`/agents/${agentId}/knowledge?filename=${encodeURIComponent(filename)}`, { method: "DELETE" });
      const result = await deleted.json();
      if (!deleted.ok) return alert(result.detail || "删除失败。");
      await refreshAgentKnowledge(agentId);
      await loadAgents();
    };
    row.append(name, remove);
    list.append(row);
  });
}

async function savePublicKnowledgePreference(chat, enabled) {
  const response = await apiFetch(`/conversations/${chat.id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title: chat.title || "新对话", use_public_knowledge: enabled }),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || "保存公共知识库选项失败。");
  chat.use_public_knowledge = data.use_public_knowledge;
  cacheConversation(chat);
}

async function loadConversationList(subject = state.subject) {
  const response = await apiFetch(
    `/conversations?subject=${encodeURIComponent(subject)}`,
  );

  if (!response.ok) {
    throw new Error("无法读取历史会话列表。");
  }

  const summaries = await response.json();

  state.chats = summaries.map((item) => {
    const cachedMessages = state.messageCache.get(item.conversation_id) || [];

    return {
      id: item.conversation_id,
      subject: item.subject || subject,
      title: item.title,
      agent_mode: item.agent_mode,
      agent_id: item.agent_id || null,
      agent_config: item.agent_config || null,
      use_public_knowledge: Boolean(item.use_public_knowledge),
      created_at: item.created_at,
      updated_at: item.updated_at,
      messages: cachedMessages,
    };
  });

  renderHistory();
}

async function openConversation(conversationId) {
  if (state.pendingReply?.chat.id === conversationId) {
    selectChat(state.pendingReply.chat);
    return;
  }
  const response = await apiFetch(`/conversations/${conversationId}`);

  if (!response.ok) {
    throw new Error("会话不存在或读取失败。");
  }

  const detail = await response.json();

  const chat = {
    id: detail.conversation_id,
    subject: detail.subject || state.subject,
    title: detail.title,
    agent_mode: detail.agent_mode || "study",
    agent_id: detail.agent_id || null,
    agent_config: detail.agent_config || null,
    use_public_knowledge: Boolean(detail.use_public_knowledge),
    created_at: detail.created_at,
    updated_at: detail.updated_at,
    messages: (detail.messages || []).map((message) => ({
      message_id: message.message_id,
      role: message.role,
      content: message.content,
      images: message.images || [],
      evidence: message.evidence || [],
      model_used: message.model_used || null,
      quality_feedback: message.quality_feedback || null,
    })),
  };

  const index = state.chats.findIndex((item) => item.id === chat.id);

  if (index >= 0) {
    state.chats[index] = chat;
  } else {
    state.chats.unshift(chat);
  }

  selectChat(chat);
}

async function newChat(agentId = null) {
  const response = await apiFetch(`/conversations`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      title: "新对话",
      agent_mode: agentId ? "custom" : "study",
      agent_id: agentId,
      subject: state.subject,
    }),
  });

  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.detail || "创建会话失败。");
  }

  const item = await response.json();

  const chat = {
    id: item.conversation_id,
    subject: item.subject || state.subject,
    title: item.title,
    agent_mode: item.agent_mode,
    agent_id: item.agent_id || null,
    agent_config: item.agent_config || null,
    use_public_knowledge: Boolean(item.use_public_knowledge),
    created_at: item.created_at,
    updated_at: item.updated_at,
    messages: [],
  };

  state.chats.unshift(chat);
  selectChat(chat);

  return chat;
}

function replyStats(message) {
  const source = message.model_used && /^(deepseek|qwen|glm)\//.test(message.model_used) ? esc(message.model_used) : "";
  if (!message.message_id || (!source && !message.elapsed && message.content.length < 1000)) return "";
  const count = (message.content.match(/\p{Script=Han}/gu) || []).length;
  const size = state.language === "zh" && count ? count + " 个汉字" : message.content.length + " characters";
  return '<div class="reply-progress">' + (source ? source + " · " : "") + size + (message.elapsed ? " · " + message.elapsed + "s" : "") + '</div>';
}

function nearEnd() {
  const stage = $("#stage");
  return stage.scrollHeight - stage.clientHeight - stage.scrollTop < 72;
}

function paintReply(turn, force = false) {
  if (turn !== state.pendingReply || state.active !== turn.chat.id) return;
  const status = messagesBox.querySelector('.reply-progress[role="status"]');
  if (!status) return;
  const text = turn.reply.content;
  const follow = nearEnd();
  if (force || turn.rendered !== text) {
    status.previousElementSibling.innerHTML = renderText(text);
    turn.rendered = text;
    turn.count = (text.match(/\p{Script=Han}/gu) || []).length;
    status.classList.toggle("thinking", !text);
  }
  const seconds = Math.floor((performance.now() - turn.start) / 1000);
  const label = state.language === "zh"
    ? (!text ? "正在思考…" : "正在生成 · " + turn.count + " 个汉字")
    : (!text ? "Thinking…" : "Generating · " + text.length + " characters");
  const next = label + " · " + seconds + "s";
  if (status.textContent !== next) status.textContent = next;
  if (follow) $("#stage").scrollTop = $("#stage").scrollHeight;
}

// HTTP chunks can split UTF-8 characters and individual JSON records.
async function readReply(response, turn) {
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(typeof data.detail === "string" ? data.detail : "模型请求失败。");
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const lines = buffer.split("\n");
      buffer = done ? "" : lines.pop();
      for (const line of lines) {
        if (!line.trim()) continue;
        const event = JSON.parse(line);
        if (event.type === "error") throw new Error(event.detail || "模型请求失败。");
        if (event.type === "delta") turn.reply.content += event.text;
        if (event.type === "done" && typeof event.answer === "string") return event;
      }
      if (done) throw new Error("连接中断，未收到完整回答。");
    }
  } finally {
    reader.releaseLock();
  }
}

$("#stopReply").onclick = () => state.pendingReply?.controller.abort();


async function send() {
  if (state.pendingReply) return;
  const input = $("#userInput");
  const raw = input.value.trim();
  const chat = getChat();
  const images = [...draftImages("chat")];

  if ((!raw && !images.length) || !chat) {
    return;
  }
  if (images.some((item) => item.pending || item.error || !item.id)) {
    alert("请等待图片上传完成，或移除失败图片。");
    return;
  }

  const cloud = personal.requestOptions(images, {
    history: chat.messages.length > 0,
    evidence: $("#useRag").checked && Number($("#topK").value) > 0,
  });
  const submittedText = input.value;
  const submittedMode = state.mode;
  const submittedLanguage = state.language;
  const submittedSubject = state.subject;
  const submittedImages = [...images];
  const userMessage = { role: "user", content: raw, images: submittedImages.map((item) => ({image_id: item.id})) };
  input.value = "";

  const reply = { role: "assistant", content: "", pending: true };
  const turn = { chat, reply, start: performance.now(), controller: new AbortController() };
  state.pendingReply = turn;
  chat.messages.push(userMessage, reply);
  cacheConversation(chat);
  renderMessages();
  renderImageDrafts("chat");
  const timer = setInterval(() => paintReply(turn), 90);

  try {
    const response = await apiFetch("/chat?stream=true", {
      signal: turn.controller.signal,
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        cloud,
        conversation_id: chat.id,
        messages: [
          {
            role: "user",
            content: raw,
            image_ids: submittedImages.map((item) => item.id),
          },
        ],
        agent_mode: submittedMode,
        agent_id: chat.agent_id || null,
        language: submittedLanguage,
        subject: submittedSubject,
        use_rag: $("#useRag").checked,
        use_public_knowledge: chat.agent_id ? $("#usePublicKnowledge").checked : null,
        top_k: Number($("#topK").value),
        temperature: 0.35,
        max_tokens: Number($("#maxTokens").value),
      }),
    });

    const data = await readReply(response, turn);
    if (turn !== state.pendingReply) return;
    const follow = nearEnd();
    chat.title = data.title || chat.title;
    chat.agent_mode = submittedMode;
    chat.subject = data.subject || chat.subject || submittedSubject;

    Object.assign(reply, {
      pending: false,
      elapsed: Math.max(1, Math.round((performance.now() - turn.start) / 1000)),
      message_id: data.assistant_message_id || null,
      role: "assistant",
      content: data.answer,
      evidence: data.evidence || [],
      library_notice: [data.library_notice, data.truncated ? "本次回答已达到模型长度限制，可发送“继续”补全。" : ""].filter(Boolean).join(" "),
      model_used: data.model_used || null,
      quality_feedback: null,
    });

    cacheConversation(chat);
    imageDrafts.chat.set(chat.id, []);
    submittedImages.forEach((item) => URL.revokeObjectURL(item.url));
    if (state.active === chat.id) {
      $("#chatImageStatus").textContent = "";
      renderImageDrafts("chat");
    }

    if (state.active === chat.id) renderMessages(follow);
    try {
      await loadConversationList(submittedSubject);
    } catch {
      renderHistory();
    }
  } catch (error) {
    if (turn !== state.pendingReply || !state.chats.some(item => item.id === chat.id)) return;
    const stopped = turn.controller.signal.aborted;
    const interrupted = Boolean(reply.content);
    const message = stopped ? "已停止生成" : error.message || "模型请求失败";
    if (interrupted) {
      reply.pending = false;
      reply.library_notice = message + "。以上为未完成片段，仅在当前页面保留，未写入历史。";
    } else {
      chat.messages = chat.messages.filter(item => item !== userMessage && item !== reply);
      if (!stopped) chat.messages.push({ role: "assistant", content: message + " 输入已保留，可重试。" });
    }
    cacheConversation(chat);
    if (state.active === chat.id) {
      input.value = input.value ? `${submittedText}\n\n${input.value}` : submittedText;
      input.focus();
      renderMessages(nearEnd());
    } else {
      state.chatDrafts.set(chat.id, submittedText);
    }
  } finally {
    clearInterval(timer);
    if (state.pendingReply === turn) {
      state.pendingReply = null;
      renderImageDrafts("chat");
    }
  }
}

async function refreshStatus() {
  try {
    const response = await apiFetch(
      `/health?subject=${encodeURIComponent(state.subject)}`,
    );
    const data = await response.json();

    if (!response.ok) throw new Error("模型状态读取失败");
    $("#statusDot").style.background = "#16b98d";
    modelPicker.provider = data.provider;
    displayModel(data.model);
  } catch {
    modelPicker.provider = null;
    $("#statusDot").style.background = "#ff7180";
    $("#statusText").textContent = "后端未连接";
    $("#modelName").textContent = "离线";
  }
}

function renderLibrary(info) {
  $("#libraryOnline").checked = info.online;
  const size = (info.bytes / 1048576).toFixed(2);
  const limit = info.limit / 1048576;
  $("#libraryStatus").textContent = state.language === "zh"
    ? `目录 ${info.titles} 份 · 已缓存 ${info.count} 份 · ${size} / ${limit} MB`
    : `${info.titles} titles · ${info.count} cached · ${size} / ${limit} MB`;
  $("#clearLibrary").disabled = !info.count;
}

async function libraryRequest(method, suffix, body) {
  const owner = state.auth;
  const output = $("#libraryResults");
  const controls = [$("#libraryOnline"), $("#clearLibrary"), $("#libraryForm button")];
  const previous = controls.map(el => el.disabled);
  controls.forEach(el => { el.disabled = true; });
  output.textContent = state.language === "zh" ? "正在读取…" : "Loading…";
  try {
    const response = await apiFetch("/knowledge/library" + suffix, {
      method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error();
    const data = await response.json();
    if (owner !== state.auth) return;
    output.textContent = data.notice || "";
    for (const item of data.evidence || []) {
      const row = document.createElement("div");
      row.className = "evidence";
      const label = document.createElement("small");
      label.textContent = [item.source_file, item.location, item.source, item.effective_date && ("生效 " + item.effective_date)].filter(Boolean).join(" · ");
      row.append(label, document.createTextNode(item.text));
      output.append(row);
    }
    output.scrollTop = 0;
    previous[1] = !(data.library || data).count;
    renderLibrary(data.library || data);
  } catch {
    if (owner !== state.auth) return;
    if (method === "PUT") $("#libraryOnline").checked = !body.online;
    output.textContent = state.language === "zh" ? "操作未完成，请重试。" : "Request failed. Try again.";
  } finally {
    controls.forEach((el, i) => { el.disabled = previous[i]; });
  }
}

$("#libraryForm").onsubmit = event => {
  event.preventDefault();
  const query = $("#libraryQuery").value.trim();
  if (query) libraryRequest("POST", "/search", { query });
};
$("#libraryOnline").onchange = event => libraryRequest("PUT", "", { online: event.target.checked });
$("#clearLibrary").onclick = () => {
  if (confirm(state.language === "zh" ? "清除当前账号下载的法律与案例？本地上传资料及历史消息会保留。" : "Clear downloaded legal texts? Uploads and chats will be kept.")) {
    libraryRequest("DELETE", "/cache");
  }
};

async function refreshKnowledge() {
  const response = await apiFetch(
    `/knowledge/status?subject=${encodeURIComponent(state.subject)}`,
  );
  const data = await response.json();
  renderLibrary(data.library);
  const copy = getSubjectCopy();
  const emptyText =
    state.language === "zh"
      ? `暂未上传${copy.knowledge_label}文件。`
      : `No ${copy.knowledge_label} files uploaded yet.`;

  $("#sourceList").innerHTML = data.sources.length
    ? data.sources
        .map((source) => `<div class="source">${esc(source)}</div>`)
        .join("")
    : `<div class="source">${emptyText}</div>`;
}

$("#newChatBtn").onclick = async () => {
  try {
    await newChat();
    $("#userInput").focus();
  } catch (error) {
    alert(`创建新对话失败：${error.message}`);
  }
};

$("#collapse").onclick = () => toggleSidebar(false);
$("#expand").onclick = () => toggleSidebar(true);
$("#sidebarScrim").onclick = () => toggleSidebar(false);
smallWindow.addEventListener("change", closeSidebar);

$("#knowledgeBtn").onclick = async () => {
  closeSidebar();
  try {
    await refreshKnowledge();
    $("#knowledgeDialog").showModal();
  } catch (error) {
    alert(`读取知识库失败：${error.message}`);
  }
};

window.addEventListener("beforeunload", (event) => {
  if ($("#agentsDialog").open && hasUnsavedAgentChanges()) {
    event.preventDefault();
    event.returnValue = "";
  }
});
$("#myAgentsBtn").onclick = async () => {
  closeSidebar();
  try {
    await loadAgents();
    resetAgentBuilder();
    $("#agentEditorPane").classList.add("is-hidden");
    $("#agentsDialog").showModal();
  } catch (error) {
    alert(`读取 Agent 列表失败：${error.message}`);
  }
};

$("#exitAgentBtn").onclick = async () => {
  try {
    await newChat();
  } catch (error) {
    alert(`返回默认 Agent 失败：${error.message}`);
  }
};

$("#closeAgentsBtn").onclick = () => {
  if (agentEditor.busy || !confirmAgentEditorChange()) return;
  agentEditor.loadRequest += 1;
  agentEditor.compareRequest += 1;
  resetAgentBuilder();
  $("#agentsDialog").close();
};
$("#agentsDialog").addEventListener("cancel", (event) => {
  event.preventDefault();
  $("#closeAgentsBtn").click();
});
$("#newAgentBtn").onclick = () => {
  if (!agentEditor.busy && confirmAgentEditorChange()) showAgentEditor();
};
$("#agentBuilderForm").onsubmit = generateAgentPreview;
$("#chatImageInput").onchange = (event) => { addImageFiles("chat", event.target.files); event.target.value = ""; };
$("#agentImageInput").onchange = (event) => { addImageFiles("agent", event.target.files); event.target.value = ""; };
function imageFilesFromTransfer(transfer) {
  const files = [...(transfer?.files || [])].filter((file) => file.type.startsWith("image/"));
  if (files.length) return files;
  return [...(transfer?.items || [])].filter((item) => item.kind === "file" && item.type.startsWith("image/"))
    .map((item) => item.getAsFile()).filter(Boolean);
}

function installImageDropZone(zone, kind) {
  let dragDepth = 0;
  zone.addEventListener("dragenter", (event) => {
    if (![...(event.dataTransfer?.types || [])].includes("Files")) return;
    event.preventDefault();
    dragDepth += 1;
    zone.classList.add("image-drop-active");
  });
  zone.addEventListener("dragover", (event) => {
    if (![...(event.dataTransfer?.types || [])].includes("Files")) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
  });
  zone.addEventListener("dragleave", () => {
    dragDepth = Math.max(0, dragDepth - 1);
    if (!dragDepth) zone.classList.remove("image-drop-active");
  });
  zone.addEventListener("drop", (event) => {
    dragDepth = 0;
    zone.classList.remove("image-drop-active");
    if (![...(event.dataTransfer?.types || [])].includes("Files")) return;
    event.preventDefault();
    const files = imageFilesFromTransfer(event.dataTransfer);
    if (files.length) addImageFiles(kind, files);
    else $(kind === "agent" ? "#agentBuildStatus" : "#chatImageStatus").textContent = "请拖入 JPEG、PNG 或 WebP 图片。";
  });
  zone.addEventListener("paste", (event) => {
    const files = imageFilesFromTransfer(event.clipboardData);
    if (!files.length) return;
    // Preserve any text pasted alongside an image into the focused textarea.
    if (!event.clipboardData.getData("text/plain")) event.preventDefault();
    addImageFiles(kind, files);
  });
}

installImageDropZone($("#chatComposer"), "chat");
installImageDropZone($("#agentBuilderForm"), "agent");
$("#cancelAgentBuildBtn").onclick = () => agentBuilder.controller?.abort();
$("#agentBuildPrompt").oninput = () => {
  teaching.count();
  if (!$("#agentId").value) return teaching.changed();
  agentBuilder.preview = null;
  $("#agentBuildPreview").classList.add("is-hidden");
  $("#agentBuildStatus").textContent = "";
};
$("#agentBuildBaseVersion").onchange = () => {
  agentBuilder.preview = null;
  $("#agentBuildPreview").classList.add("is-hidden");
  $("#agentBuildStatus").textContent = "已切换起点版本，请重新生成修改方案。";
};
document.querySelectorAll(".agent-builder-examples button").forEach((button) => {
  button.onclick = async () => {
    if (button.dataset.example === "debate-compare") {
      if (agentEditor.busy || !confirmAgentEditorChange()) return;
      const id = agentBuilder.request;
      try {
        const response = await fetch("./examples/debate-compare.json");
        if (!response.ok) throw new Error("示例文件读取失败。");
        const example = await response.json();
        if (id !== agentBuilder.request) return;
        showAgentEditor();
        teaching.example(example);
      } catch (error) {
        $("#agentBuildStatus").textContent = error.message;
        $("#agentBuildStatus").classList.add("is-error");
      }
      return;
    }
    $("#agentBuildPrompt").value = button.dataset.prompt;
    $("#agentBuildPrompt").dispatchEvent(new Event("input"));
    $("#agentBuildPrompt").focus();
  };
});
$("#applyAgentBuildBtn").onclick = () => {
  const agentId = $("#agentId").value;
  if (agentEditor.busy || !agentBuilder.preview || (!agentId && !teaching.current())) return;
  if (agentId && (agentBuilder.preview.base_version_id !== $("#agentBuildBaseVersion").value
      || agentBuilder.preview.agent_revision !== Number($("#agentRevision").value))) {
    $("#agentBuildStatus").textContent = "起点版本或 Agent 已变化，请重新生成修改方案。";
    return;
  }
  const kept = agentId ? (agentBuilder.preview.changes || []).filter((change) =>
    change.field !== "workflow" && change.field !== "workspace"
      && !$(`#agentBuildChanges input[data-field="${change.field}"]`)?.checked) : [];
  const workspaceChange = (agentBuilder.preview.changes || []).find((change) => change.field === "workspace");
  const workspaceChoice = $("#agentBuildChanges input[data-field=\"workspace\"]");
  const hasSelectedWorkspace = Boolean(workspaceChoice?.checked);
  const hasSelectedField = (agentBuilder.preview.changes || []).some((change) =>
    change.field !== "workflow" && change.field !== "workspace"
      && $(`#agentBuildChanges input[data-field="${change.field}"]`)?.checked);
  if (agentId && !hasSelectedWorkspace && !hasSelectedField) {
    $("#agentBuildStatus").textContent = "所有修改都已取消勾选，配置不会变化。请至少采用一项修改。";
    return;
  }
  if (agentFormSnapshot() !== agentEditor.baseline
      && !confirm("采用生成方案会替换下方表单中的配置，是否继续？")) return;
  const baseVersion = agentId && agentBuilder.baseVersions.find((item) =>
    item.version_id === agentBuilder.preview.base_version_id);
  if (agentId && !baseVersion) {
    $("#agentBuildStatus").textContent = "基础版本已不在当前列表中，请重新打开编辑后再生成修改方案。";
    return;
  }
  const spec = { ...agentBuilder.preview.spec };
  kept.forEach((change) => { spec[change.field] = change.before; });
  if (agentId) {
    if (workspaceChange && workspaceChoice && !workspaceChoice.checked) {
      spec.workspace = baseVersion.spec.workspace;
      spec.schema_version = baseVersion.spec.schema_version;
    }
  }
  fillAgentFields(spec);
  agentEditor.sourceVersion = agentId ? agentBuilder.preview.base_version_id : "generated";
  $("#agentFormStatus").textContent = agentId
    ? `已采用基于 v${agentBuilder.preview.base_version_number} 的修改${kept.length ? `（保留原值：${kept.map((change) => change.label).join("、")}）` : ""} · 尚未保存`
    : "已采用生成方案 · 尚未保存";
  $("#agentBuildStatus").textContent = agentId
    ? "修改已填入下方配置。可继续调整，再保存为新草稿或发布新版本。"
    : "方案已填入下方配置。可继续调整，再保存草稿或发布。";
  if (agentId) $("#publishAgentDraftBtn").classList.add("is-hidden");
  $("#agentForm").scrollIntoView({ behavior: "smooth", block: "start" });
};
$("#compareAgentVersionsBtn").onclick = compareAgentVersions;
["#agentCompareBefore", "#agentCompareAfter"].forEach((selector) => {
  $(selector).onchange = () => {
    agentEditor.compareRequest += 1;
    $("#agentVersionDiff").classList.add("is-hidden");
  };
});

$("#agentForm").onsubmit = async (event) => {
  event.preventDefault();
  if (agentEditor.busy) return;
  const agentId = $("#agentId").value;
  const publish = event.submitter?.value === "publish";
  if (!agentId && !teaching.canSave(publish)) return;
  const payload = serializeAgentFormPayload(agentId, publish);
  setAgentEditorBusy(true);
  if (!agentId) teaching.update();
  try {
    const response = await apiFetch(agentId ? `/agents/${agentId}` : "/agents", {
      method: agentId ? "PATCH" : "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "保存失败。");
    await loadAgents();
    if (await editAgent(data, true)) {
      $("#agentFormStatus").textContent = publish ? `已发布 v${data.published_version_number}` : "草稿已保存，发布后用于新会话";
    }
  } catch (error) {
    alert(`保存 Agent 失败：${error.message}`);
  } finally {
    setAgentEditorBusy(false);
    if (!$("#agentId").value) teaching.update();
  }
};

$("#publishAgentDraftBtn").onclick = async () => {
  if (agentEditor.busy) return;
  if (hasUnsavedAgentChanges() && !confirm("仅发布已保存的草稿，当前表单未保存的修改不会包含在内。继续发布？")) return;
  setAgentEditorBusy(true);
  try {
    const response = await apiFetch(`/agents/${$("#agentId").value}/publish`, {
      method: "POST", headers: {"Content-Type":"application/json"},
      body: JSON.stringify({version_id:$("#agentDraftVersion").value, expected_revision:Number($("#agentRevision").value)}),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "发布失败。");
    await loadAgents();
    await editAgent(data, true);
  } catch (error) {
    alert(`发布失败：${error.message}`);
  } finally { setAgentEditorBusy(false); }
};

$("#agentUploadForm").onsubmit = async (event) => {
  event.preventDefault();
  const agentId = $("#agentId").value;
  const file = $("#agentKnowledgeFile").files[0];
  if (!agentId || !file) return;
  const formData = new FormData();
  formData.append("file", file);
  const button = event.currentTarget.querySelector("button");
  button.disabled = true;
  button.textContent = "解析并索引中…";
  try {
    const response = await apiFetch(`/agents/${agentId}/knowledge`, {
      method: "POST",
      body: formData,
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "上传失败。");
    $("#agentKnowledgeFile").value = "";
    await refreshAgentKnowledge(agentId);
    await loadAgents();
    alert(data.message);
  } catch (error) {
    alert(`上传 Agent 资料失败：${error.message}`);
  } finally {
    button.disabled = false;
    button.textContent = "上传资料";
  }
};

$("#usePublicKnowledge").onchange = async (event) => {
  const chat = getChat();
  if (!chat?.agent_id) return;
  try {
    await savePublicKnowledgePreference(chat, event.target.checked);
  } catch (error) {
    event.target.checked = chat.use_public_knowledge;
    alert(error.message);
  }
};

$("#closeKnowledgeBtn").onclick = () => {
  $("#knowledgeDialog").close();
};

function updateComposer() {
  const input = $("#userInput");
  input.style.height = "auto";
  input.style.height = Math.max(24, Math.min(input.scrollHeight, 112)) + "px";
  const images = draftImages("chat");
  const busy = Boolean(state.pendingReply);
  const canStop = busy && state.pendingReply.chat.id === state.active;
  $("#stopReply").hidden = !canStop;
  $("#sendBtn").hidden = canStop;
  $("#attach").disabled = canStop;
  $("#exitAgentBtn").disabled = busy || !getChat();
  $("#sendBtn").disabled = busy || !getChat() ||
    (!input.value.trim() && !images.length) || images.some((item) => item.pending || item.error);
}

$("#userInput").oninput = updateComposer;
$("#attach").onclick = () => $("#chatImageInput").click();
$("#chatComposer").onsubmit = (event) => {event.preventDefault(); send();};
$("#userInput").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
    event.preventDefault();
    if (!$("#sendBtn").disabled) send();
  }
});

$("#topK").oninput = (event) => {
  $("#topKValue").textContent = event.target.value;
};

$("#maxTokens").oninput = (event) => {
  $("#maxTokensValue").textContent = Number(event.target.value).toLocaleString("en-US");
};

$("#moreTasks").onclick = () => $("#taskDialog").showModal();
document.addEventListener("keydown", (event) => {
  if (!state.auth || !$("#keyPage").hidden || document.querySelector("dialog[open]") || event.isComposing) return;
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    $("#newChatBtn").click();
  } else if (event.key === "Escape" && $("#appShell").classList.contains("mobile-open")) {
    toggleSidebar(false);
  }
});
if (!/Mac|iPad|iPhone/.test(navigator.platform)) $("#newKey").textContent = "Ctrl K";
const modelPicker = { revision: 0, timer: null, inventory: null };
const modelText = (zh, en) => state.language === "zh" ? zh : en;

function displayModel(tag) {
  const name = personal.name || tag || modelText("请选择模型", "Select a model");
  $("#modelName").textContent = personal.restoreFailed ? modelText("API 未恢复 · 本机", "API unavailable · Local") : name;
  $("#statusText").textContent = [modelText("在线", "Online"), getSubjectCopy().switch_label, name].join(" · ");
}

async function modelRequest(path, tag) {
  const options = tag ? {
    method: path === "/current" ? "PUT" : "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ tag }),
  } : { cache: "no-store" };
  const response = await apiFetch("/models" + path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || modelText("操作失败，请重试。", "Please retry."));
  return data;
}

function modelNotice(message, error = false) {
  $("#modelNotice").textContent = message;
  $("#modelNotice").classList.toggle("error", error);
}

function updateModelProgress(job) {
  const progress = $("#modelRows progress");
  if (!progress) return;
  const meta = progress.previousElementSibling;
  if (job.total > 0 && !job.cancelling) {
    progress.value = job.completed / job.total;
    meta.textContent = modelText("当前分层 ", "Layer ") + Math.floor(progress.value * 100) + "%";
  } else {
    progress.removeAttribute("value");
    meta.textContent = job.message;
  }
  progress.setAttribute("aria-label", meta.textContent);
}

function renderModels(data) {
  const rows = $("#modelRows");
  const job = data.job;
  $("#modelListTitle").textContent = modelText("本机模型", "Local models") + " · " + data.models.length;
  const scroll = rows.scrollTop;
  rows.replaceChildren();
  for (const model of data.models) {
    const active = !personal.name && model.tag === data.current;
    const downloading = job?.running && job.tag === model.tag;
    const row = document.createElement("div");
    row.className = "model-row";
    row.setAttribute("role", "listitem");
    const description = document.createElement("div");
    description.className = "model-description";
    description.textContent = model.label;
    description.title = model.tag;
    const meta = document.createElement("span");
    meta.className = "model-meta";
    meta.textContent = model.installed ? modelText("已下载", "Installed")
      : modelText("约 ", "~") + model.gb.toFixed(1) + " GB";
    description.append(meta);
    if (downloading) description.append(document.createElement("progress"));
    const action = document.createElement(active ? "span" : "button");
    if (active) {
      row.setAttribute("aria-current", "true");
      action.className = "model-current";
      action.innerHTML = '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="m4 12 5 5L20 6"/></svg>';
      action.append(modelText("使用中", "In use"));
    } else {
      action.type = "button";
      action.className = "model-action";
      action.dataset.tag = model.tag;
      action.dataset.action = downloading ? "cancel" : model.installed ? "current" : "download";
      if (downloading) {
        action.textContent = job.can_cancel ? modelText("取消", "Cancel") : modelText("下载中", "Downloading");
        action.disabled = !job.can_cancel;
      } else if (model.installed) {
        action.textContent = modelText("使用", "Use");
      } else {
        action.innerHTML = '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/></svg>';
        action.append(modelText("下载", "Download"));
        action.disabled = !data.can_download || Boolean(job?.running);
      }
      action.setAttribute("aria-label", action.textContent + " " + model.label);
    }
    row.append(description, action);
    rows.append(row);
  }
  rows.scrollTop = scroll;
  displayModel(data.current);
  if (job?.running) {
    updateModelProgress(job);
    modelNotice(modelText("关闭设置后会继续下载，请保持应用运行。", "Downloads continue while the app stays open."));
  } else if (job?.error && !data.models.some(m => m.tag === job.tag && m.installed)) {
    modelNotice(job.tag + " · " + job.error, !job.cancelling);
  } else {
    modelNotice(data.notice);
  }
}

function pollModelDownload(revision) {
  clearTimeout(modelPicker.timer);
  modelPicker.timer = setTimeout(async () => {
    if (!$("#chatSettings").open || revision !== modelPicker.revision) return;
    try {
      const job = await modelRequest("/download");
      if (revision !== modelPicker.revision) return;
      if (!job?.running || job.tag !== modelPicker.inventory.job.tag) return loadModels();
      updateModelProgress(job);
      pollModelDownload(revision);
    } catch (err) {
      if (revision === modelPicker.revision) modelNotice(err.message, true);
    }
  }, 750);
}

async function loadModels() {
  const revision = ++modelPicker.revision;
  clearTimeout(modelPicker.timer);
  $("#modelRefresh").disabled = true;
  $("#modelRows").inert = true;
  modelNotice(modelText("正在读取本机模型…", "Checking local models…"));
  try {
    const data = await modelRequest("");
    if (revision !== modelPicker.revision) return;
    $("#localModels").hidden = !data.enabled;
    if (!data.enabled) return;
    modelPicker.inventory = data;
    renderModels(data);
    if (data.job?.running) pollModelDownload(revision);
  } catch (err) {
    if (revision === modelPicker.revision) modelNotice(err.message, true);
  } finally {
    if (revision === modelPicker.revision) {
      $("#modelRefresh").disabled = false;
      $("#modelRows").inert = false;
    }
  }
}

$("#modelRows").onclick = async event => {
  const button = event.target.closest("button[data-action]");
  if (!button || button.disabled) return;
  const { action, tag } = button.dataset;
  const auth = state.auth;
  const revision = ++modelPicker.revision;
  const data = modelPicker.inventory;
  clearTimeout(modelPicker.timer);
  $("#modelRows").inert = true;
  $("#modelRefresh").disabled = true;
  modelNotice(modelText("正在处理…", "Working…"));
  try {
    const result = await modelRequest("/" + action, tag);
    if (auth !== state.auth) return;
    if (action === "current") { personal.reset(); personal.openSettings(); displayModel(result.current); }
    if (revision !== modelPicker.revision) return $("#chatSettings").open && loadModels();
    if (action === "current") data.current = result.current;
    if (action === "download") data.job = result;
    if (action === "cancel") Object.assign(data.job, {
      can_cancel: false, cancelling: true, message: modelText("正在取消…", "Cancelling…"),
    });
    renderModels(data);
    if (data.job?.running) pollModelDownload(revision);
  } catch (err) {
    if (revision === modelPicker.revision) {
      modelNotice(err.message, true);
      if (data.job?.running) pollModelDownload(revision);
    }
  } finally {
    if (revision === modelPicker.revision) {
      $("#modelRows").inert = false;
      $("#modelRefresh").disabled = false;
    }
  }
};
$("#modelRefresh").onclick = loadModels;
$("#chatSettings").addEventListener("close", () => clearTimeout(modelPicker.timer));
$("#settingsBtn").onclick = $("#modelInfo").onclick = () => {
  $("#modelRows").replaceChildren();
  $("#modelListTitle").textContent = modelText("本机模型", "Local models");
  $("#localModels").hidden = false;
  $("#chatSettings").showModal();
  personal.openSettings();
  loadModels();
};

$("#accountBtn").onclick = () => $("#accountDialog").showModal();
function showMatches() {
  const list = $("#historyMatches");
  const term = $("#historyQuery").value.trim().toLocaleLowerCase();
  list.replaceChildren();
  for (const chat of state.chats.filter((item) => item.title.toLocaleLowerCase().includes(term))) {
    const row = document.createElement("button");
    row.className = "dialog-row";
    row.textContent = chat.title;
    row.onclick = async () => {
      try { await openConversation(chat.id); $("#historySearch").close(); $("#userInput").focus(); }
      catch (error) { alert(error.message); }
    };
    list.append(row);
  }
  if (!list.childElementCount) list.textContent = "没有找到符合条件的会话。";
}
$("#historySearchBtn").onclick = () => {
  $("#historyQuery").value = "";
  showMatches(); $("#historySearch").showModal(); $("#historyQuery").focus();
};
$("#historyQuery").oninput = showMatches;

$("#logoutBtn").onclick = logout;
$("#loginForm").onsubmit = submitLogin;
$("#registerForm").onsubmit = submitRegistration;
$("#showRegisterBtn").onclick = () => setAuthMode("register");
$("#backToLoginBtn").onclick = () => setAuthMode("login");

$("#uploadForm").onsubmit = async (event) => {
  event.preventDefault();

  const file = $("#knowledgeFile").files[0];

  if (!file) {
    return;
  }

  const formData = new FormData();
  formData.append("file", file);

  const button = event.currentTarget.querySelector("button");
  button.disabled = true;
  button.textContent = "索引构建中…";

  try {
    const response = await apiFetch(
      `/knowledge/upload?subject=${encodeURIComponent(state.subject)}`,
      {
      method: "POST",
      body: formData,
      },
    );

    const data = await response.json();

    if (!response.ok) {
      throw new Error(data.detail || "上传失败");
    }

    await refreshKnowledge();
    alert(data.message);
  } catch (error) {
    alert(`上传失败：${error.message}`);
  } finally {
    button.disabled = false;
    button.textContent = LANGUAGE_TEXT[state.language].upload_button;
  }
};

async function boot() {
  await personal.restore();
  if (!state.auth) return;
  showWorkspace();
  keyPage.route();
  try {
    await loadAgents();
    await loadConversationList(state.subject);

    const rememberedChat = state.chats[0] || null;

    if (rememberedChat) {
      await openConversation(rememberedChat.id);
    } else {
      await newChat();
    }

  } catch (error) {
    messagesBox.hidden = false;
    messagesBox.innerHTML = `
      <div class="welcome">
        <h3>会话系统初始化失败</h3>
        <p>${esc(error.message)}</p>
      </div>
    `;
  }

  await Promise.all([refreshStatus(), refreshKnowledge()]);
}

document.addEventListener("DOMContentLoaded", async () => {
    
  $("#zhBtn").onclick=()=>{
  changeLanguage("zh");
  };


  $("#enBtn").onclick=()=>{
  changeLanguage("en");
  };
    
  setMode("study");
  changeLanguage("zh");


  const savedAuth = getStoredAuth();
  if (savedAuth) {
    state.auth = savedAuth;
    state.subject = savedAuth.subject;
    try {
      await refreshAuthProfile();
      await boot();
    } catch {
      clearAuth("登录状态已失效，请重新登录。");
    }
  } else {
    showLogin();
  }

});
