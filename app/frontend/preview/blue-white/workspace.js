const byId = (id) => document.getElementById(id);
const draft = byId("draft");
const dialog = byId("dialog");
const narrow = window.matchMedia("(max-width: 730px)");

function element(tag, className, label) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (label) node.textContent = label;
  return node;
}

function icon(name) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("class", "ic");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(ns, "use");
  use.setAttribute("href", "#i-" + name);
  svg.append(use);
  return svg;
}

function button(className, onClick) {
  const control = element("button", className);
  control.type = "button";
  control.addEventListener("click", onClick);
  return control;
}

document.querySelectorAll("[data-icon]").forEach((node) => {
  node.replaceWith(icon(node.dataset.icon));
});

const modes = {
  research: {
    name: "辩题研究",
    icon: "scale",
    prompt: "输入辩题，或提出你的问题…",
    reply:
      "先把辩题写成一句双方能够争论的主张。圈出其中需要定义的词，再列出一个支持该主张的案例和一个可能推翻它的反例。你想先讨论哪个词？",
  },
  plan: {
    name: "备赛方案",
    icon: "list-checks",
    prompt: "输入辩题、持方和备赛时间…",
    reply:
      "可以分三轮准备。第一轮统一概念和胜负标准，第二轮为每个核心论点配一个案例，第三轮交换持方做一次反驳练习。你们持哪一方，还有多少准备时间？",
  },
  questions: {
    name: "辩论质询",
    icon: "messages-square",
    prompt: "输入你想质询的论点…",
    reply:
      "第一问：你的判断标准是什么？\n第二问：如果存在一个满足这个标准、结果却相反的例子，你会怎样修正主张？\n先回答第一问，我们再看第二问是否成立。",
  },
  opponent: {
    name: "模拟对手",
    icon: "swords",
    prompt: "写下你的立场和第一条论据…",
    reply:
      "作为对方辩手，我想先检验你的推论：这条论据能够支持所有情形，还是只支持其中一类？请举出你最有把握的案例，我们从这个案例展开攻防。",
  },
};

function example(title, group, mode, question, answer) {
  return {
    title,
    group,
    mode,
    messages: [
      { role: "user", text: question },
      { role: "assistant", text: answer, mode },
    ],
  };
}

const sessions = [
  example(
    "AI 生成内容的著作权归属",
    "今天",
    "research",
    "讨论 AI 生成图像的著作权，双方最值得争的是什么？",
    "可以从人的创作选择入手。\n\n正方可以逐步说明构图、取舍和修改如何体现个人表达。反方可以追问，同样的指令能生成许多不同的画面，哪些具体表达能归因于人？\n\n先选一张有完整创作记录的图，再让双方用同一组事实论证。",
  ),
  example(
    "正当防卫的限度如何界定",
    "昨天",
    "questions",
    "如何质询「造成重伤就属于防卫过当」这个观点？",
    "先请对方把判断时点放回侵害正在发生时：防卫人当时面对什么危险？他知道哪些信息？\n\n再追问，对方如何从事后伤情推导出防卫手段明显超过必要限度。这一步需要独立论证。",
  ),
  example(
    "公共利益与个人隐私",
    "昨天",
    "plan",
    "准备一场有关公共利益与隐私的辩论，第一轮该做什么？",
    "第一轮先固定同一个事例，例如为寻找失踪人员而公开其行踪。双方分别写下公开对象、公开范围和持续时间。\n\n然后只改变其中一个条件，观察双方的结论在哪一步发生变化。",
  ),
];
const materials = [
  {
    title: "辩题拆解笔记",
    meta: "研习笔记",
    text: "辩题：为寻找失踪人员，是否应公开其行踪？\n\n先确定谁有权决定公开、可以公开给谁，以及何时应当撤回。逐一改变这些条件，可以检验双方提出的判断标准。",
  },
  {
    title: "交叉质询提纲",
    meta: "备赛资料",
    text: "一、确认对方主张的适用范围。\n二、请对方给出一个符合其标准的实例。\n三、提出与该例只相差一个条件的反例，追问其结论是否改变。",
  },
];

let current = null;
let mode = "research";
let imageNames = [];
const drafts = new Map();

function toggleModeMenu(open) {
  byId("modeMenu").hidden = !open;
  byId("modeBtn").setAttribute("aria-expanded", String(open));
}

function selectMode(key) {
  mode = key;
  if (current) current.mode = key;
  byId("modeName").textContent = modes[key].name;
  byId("modeBtn").firstElementChild.replaceWith(icon(modes[key].icon));
  draft.placeholder = modes[key].prompt;
  for (const item of byId("modeMenu").children) {
    item.setAttribute("aria-pressed", String(item.dataset.mode === key));
  }
  toggleModeMenu(false);
}

for (const [key, info] of Object.entries(modes)) {
  const choice = button("", () => {
    selectMode(key);
    draft.focus();
  });
  choice.dataset.mode = key;
  choice.append(icon(info.icon), info.name);
  byId("modeMenu").append(choice);
}

function setSidebar(open) {
  const shell = byId("shell");
  if (narrow.matches) {
    shell.classList.toggle("mobile-open", open);
    byId("scrim").hidden = !open;
    document.querySelector("main").inert = open;
  } else {
    shell.classList.toggle("folded", !open);
  }
  (open ? byId("collapse") : byId("expand")).focus();
}

function closeMobileSidebar() {
  if (byId("shell").classList.contains("mobile-open")) setSidebar(false);
}

narrow.addEventListener("change", () => {
  byId("shell").classList.remove("mobile-open");
  byId("scrim").hidden = true;
  document.querySelector("main").inert = false;
});

function renderHistory() {
  const history = byId("history");
  history.replaceChildren();
  for (const group of ["今天", "昨天"]) {
    const members = sessions.filter((session) => session.group === group);
    if (members.length) history.append(element("h3", "history-group", group));
    for (const session of members) {
      const row = button("history-item", () => openSession(session));
      row.title = session.title;
      if (current === session) {
        row.classList.add("current");
        row.setAttribute("aria-current", "true");
      }
      row.append(icon("message-square"), element("span", "", session.title));
      history.append(row);
    }
  }
  byId("newChat").classList.toggle("active", !current);
}

function chip(name) {
  const tag = element("span", "chip");
  tag.append(icon("image"), element("span", "", name));
  return tag;
}

function renderThread() {
  const thread = byId("thread");
  const messages = current?.messages || [];
  thread.hidden = messages.length === 0;
  thread.replaceChildren();
  byId("currentTitle").textContent = current?.title || "新会话";
  for (const message of messages) {
    const article = element("article", "msg " + message.role);
    article.setAttribute(
      "aria-label",
      message.role === "user" ? "你的消息" : "辩体回复",
    );
    if (message.role === "assistant") {
      const heading = element("div", "msg-head");
      heading.append(
        icon(modes[message.mode].icon),
        modes[message.mode].name,
        element("small", "", "示例回复"),
      );
      article.append(heading);
    }
    for (const name of message.images || []) article.append(chip(name));
    if (message.text) article.append(element("p", "", message.text));
    thread.append(article);
  }
  const stage = byId("stage");
  stage.scrollTop = stage.scrollHeight;
}

function updateComposer() {
  draft.style.height = "auto";
  draft.style.height = Math.min(draft.scrollHeight, 112) + "px";
  byId("send").disabled = !(draft.value.trim() || imageNames.length);
}

function showAttachments() {
  const list = byId("attachments");
  list.replaceChildren();
  list.hidden = !imageNames.length;
  imageNames.forEach((name, index) => {
    const tag = chip(name);
    const remove = button("", () => {
      imageNames.splice(index, 1);
      showAttachments();
      draft.focus();
    });
    remove.setAttribute("aria-label", "移除 " + name);
    remove.append(icon("x"));
    tag.append(remove);
    list.append(tag);
  });
  updateComposer();
}

function openSession(session, preferredMode) {
  if (draft.value || imageNames.length)
    drafts.set(current, { text: draft.value, images: imageNames, mode });
  else drafts.delete(current);
  current = session;
  const saved = drafts.get(session);
  selectMode(preferredMode || saved?.mode || session?.mode || "research");
  draft.value = saved?.text || "";
  imageNames = [...(saved?.images || [])];
  closeMobileSidebar();
  showAttachments();
  renderHistory();
  renderThread();
}

byId("newChat").onclick = () => {
  openSession(null);
  draft.focus();
};
byId("modeBtn").onclick = () => {
  const open = byId("modeMenu").hidden;
  toggleModeMenu(open);
  if (open) byId("modeMenu").querySelector('[aria-pressed="true"]').focus();
};
document.addEventListener("click", (event) => {
  if (!event.target.closest(".popover-anchor")) toggleModeMenu(false);
});
document
  .querySelector(".popover-anchor")
  .addEventListener("focusout", (event) => {
    if (!event.currentTarget.contains(event.relatedTarget))
      toggleModeMenu(false);
  });
byId("modeMenu").addEventListener("keydown", (event) => {
  const options = [...event.currentTarget.children];
  const offset = { ArrowUp: -1, ArrowDown: 1 }[event.key];
  if (offset) {
    event.preventDefault();
    options[
      (options.indexOf(document.activeElement) + offset + options.length) %
        options.length
    ].focus();
  }
});
byId("collapse").onclick = () => setSidebar(false);
byId("expand").onclick = () => setSidebar(true);
byId("scrim").onclick = closeMobileSidebar;

draft.addEventListener("input", updateComposer);
draft.addEventListener("keydown", (event) => {
  if (
    event.key === "Enter" &&
    !event.shiftKey &&
    !event.isComposing &&
    event.keyCode !== 229
  ) {
    event.preventDefault();
    if (!byId("send").disabled) byId("composer").requestSubmit();
  }
});
byId("attach").onclick = () => byId("files").click();
byId("files").onchange = (event) => {
  const files = [...event.target.files];
  const accepted = files.filter((file) =>
    ["image/png", "image/jpeg", "image/webp"].includes(file.type),
  );
  imageNames.push(...accepted.map((file) => file.name));
  if (accepted.length < files.length) notify("可添加 PNG、JPG 或 WebP 图片");
  event.target.value = "";
  showAttachments();
  draft.focus();
};

byId("composer").onsubmit = (event) => {
  event.preventDefault();
  const text = draft.value.trim();
  if (!text && !imageNames.length) return;
  drafts.delete(current);
  if (!current) {
    current = {
      title: [...(text || imageNames[0])].slice(0, 28).join(""),
      mode,
      messages: [],
    };
  } else {
    sessions.splice(sessions.indexOf(current), 1);
  }
  current.group = "今天";
  sessions.unshift(current);
  current.messages.push({ role: "user", text, images: imageNames });
  const answer = text
    ? modes[mode].reply
    : "这张图片已作为附件显示在会话中。网页预览只展示附件样式；你可以继续输入辩题，查看对话排版。";
  current.messages.push({ role: "assistant", text: answer, mode });
  imageNames = [];
  draft.value = "";
  showAttachments();
  renderHistory();
  renderThread();
  draft.focus();
};

function showDialog(title) {
  byId("dialogTitle").textContent = title;
  const body = byId("dialogBody");
  body.replaceChildren();
  if (!dialog.open) dialog.showModal();
  return body;
}

function dialogRow(symbol, label, detail, action) {
  const row = button("dialog-row", action);
  const copy = element("span");
  copy.append(element("strong", "", label));
  if (detail) copy.append(element("small", "", detail));
  row.append(icon(symbol), copy, icon("chevron-right"));
  return row;
}

byId("search").onclick = () => {
  const body = showDialog("搜索会话");
  const input = element("input", "search-input");
  input.type = "search";
  input.placeholder = "输入会话名称…";
  input.setAttribute("aria-label", "会话名称");
  const results = element("div");
  function filter() {
    results.replaceChildren();
    const term = input.value.trim().toLowerCase();
    for (const session of sessions.filter((item) =>
      item.title.toLowerCase().includes(term),
    )) {
      results.append(
        dialogRow("message-square", session.title, "", () => {
          dialog.close();
          openSession(session);
          draft.focus();
        }),
      );
    }
    if (!results.childElementCount)
      results.append(element("p", "dialog-info", "没有找到符合条件的会话。"));
  }
  input.oninput = filter;
  body.append(input, results);
  filter();
  input.focus();
};
byId("agents").onclick = () => {
  const body = showDialog("我的辩体");
  const people = [
    ["案例研习伙伴", "research"],
    ["质询陪练", "questions"],
    ["反方辩手", "opponent"],
  ];
  for (const [name, key] of people) {
    body.append(
      dialogRow(modes[key].icon, name, modes[key].name + " · 示例辩体", () => {
        dialog.close();
        openSession(null, key);
        draft.focus();
      }),
    );
  }
};

function showLibrary() {
  const body = showDialog("知识库");
  for (const material of materials) {
    body.append(
      dialogRow(
        "file-text",
        material.title,
        material.meta + " · 示例资料",
        () => {
          const detail = showDialog(material.title);
          const back = button("back", () => {
            showLibrary();
            byId("dialogBody").firstElementChild.focus();
          });
          back.textContent = "← 返回知识库";
          detail.append(back, element("p", "file-content", material.text));
          back.focus();
        },
      ),
    );
  }
}
byId("library").onclick = showLibrary;
function showInfo() {
  showDialog("网页预览").append(
    element(
      "p",
      "dialog-info",
      "这里使用示例会话和资料演示界面。发送消息后会显示预设回复，图片只展示文件名。本页不连接 Ollama，会话只保留到刷新前。",
    ),
  );
}
byId("about").onclick = showInfo;
byId("viewInfo").onclick = showInfo;
byId("modelInfo").onclick = showInfo;
byId("closeDialog").onclick = () => dialog.close();
dialog.addEventListener("click", (event) => {
  if (event.target !== dialog) return;
  const bounds = dialog.getBoundingClientRect();
  if (
    event.clientX < bounds.left ||
    event.clientX > bounds.right ||
    event.clientY < bounds.top ||
    event.clientY > bounds.bottom
  )
    dialog.close();
});

let toastTimer;
function notify(message) {
  const toast = byId("toast");
  toast.textContent = message;
  toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    toast.hidden = true;
  }, 2600);
}

document.addEventListener("keydown", (event) => {
  if (dialog.open || event.isComposing) return;
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    byId("newChat").click();
  } else if (event.key === "Escape") {
    if (!byId("modeMenu").hidden) {
      toggleModeMenu(false);
      byId("modeBtn").focus();
    } else {
      closeMobileSidebar();
    }
  }
});
if (!/Mac|iPad|iPhone/.test(navigator.platform))
  byId("newKey").textContent = "Ctrl K";
selectMode(mode);
renderHistory();
updateComposer();
