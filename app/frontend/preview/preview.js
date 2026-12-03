const pageTitles = {
  overview: "学习概览",
  agents: "我的 Agent",
  knowledge: "知识库",
  sessions: "会话记录",
  chat: "学习对话",
};

const pages = [...document.querySelectorAll(".page-view")];
const sidebar = document.querySelector("#sidebar");
const scrim = document.querySelector("#scrim");
const toast = document.querySelector("#toast");
let toastTimer;

function showToast(message) {
  toast.textContent = message;
  toast.classList.add("visible");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("visible"), 2500);
}

function closeMobileNav() {
  sidebar.classList.remove("open");
  scrim.classList.remove("visible");
}

function navigate(page) {
  const target = pageTitles[page] ? page : "overview";
  pages.forEach((section) => {
    section.hidden = section.id !== `page-${target}`;
  });
  document.querySelectorAll(".nav-link[data-page]").forEach((button) => {
    const selected = button.dataset.page === target || (target === "chat" && button.dataset.page === "sessions");
    button.classList.toggle("active", selected);
  });
  document.querySelector("#breadcrumbCurrent").textContent = pageTitles[target];
  closeMobileNav();
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function openChat(agentName, title = "模型评估与过拟合") {
  document.querySelector("#chatTitle").textContent = title;
  document.querySelector("#chatAgentName").textContent = agentName || "机器学习导师";
  document.querySelector("#chatAgentLabel").textContent = agentName || "机器学习导师";
  navigate("chat");
}

document.addEventListener("click", (event) => {
  const pageButton = event.target.closest("[data-page]");
  if (pageButton) navigate(pageButton.dataset.page);

  const pageLink = event.target.closest("[data-page-link]");
  if (pageLink) {
    const sessionTitle = pageLink.dataset.sessionTitle;
    if (pageLink.dataset.pageLink === "chat") openChat("机器学习导师", sessionTitle || "模型评估与过拟合");
    else navigate(pageLink.dataset.pageLink);
  }

  const agentButton = event.target.closest("[data-agent]");
  if (agentButton) openChat(agentButton.dataset.agent);

  const toastButton = event.target.closest("[data-toast]");
  if (toastButton) showToast(toastButton.dataset.toast);

  if (event.target.closest("[data-new-agent]")) document.querySelector("#agentDialog").showModal();
});

document.querySelector("#mobileMenu").addEventListener("click", () => {
  sidebar.classList.add("open");
  scrim.classList.add("visible");
});
scrim.addEventListener("click", closeMobileNav);
document.querySelector("#newAgent").addEventListener("click", () => document.querySelector("#agentDialog").showModal());
document.querySelector("#cancelAgent").addEventListener("click", () => document.querySelector("#agentDialog").close());

document.querySelector("#agentForm").addEventListener("submit", (event) => {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  const name = String(form.get("name") || "新学习 Agent").trim();
  const description = String(form.get("description") || "配置教学方式，开始专属学习。").trim();
  const card = document.createElement("article");
  card.className = "agent-card";
  card.dataset.agentName = name;
  const top = document.createElement("div");
  top.className = "agent-card-top";
  const mark = document.createElement("span");
  mark.className = "agent-art art-blue";
  mark.textContent = name.slice(0, 2);
  top.append(mark);
  const label = document.createElement("p");
  label.className = "agent-type";
  label.textContent = String(form.get("template"));
  const heading = document.createElement("h2");
  heading.textContent = name;
  const summary = document.createElement("p");
  summary.className = "agent-description";
  summary.textContent = description;
  const tags = document.createElement("div");
  tags.className = "agent-tags";
  const tag = document.createElement("span");
  tag.textContent = "新建 Agent";
  tags.append(tag);
  const footer = document.createElement("div");
  footer.className = "agent-card-footer";
  const privateCount = document.createElement("span");
  privateCount.textContent = "专属资料 0";
  const start = document.createElement("button");
  start.className = "button button-small";
  start.type = "button";
  start.dataset.agent = name;
  start.textContent = "开始学习 →";
  footer.append(privateCount, start);
  card.append(top, label, heading, summary, tags, footer);
  document.querySelector("#agentGrid").prepend(card);
  event.currentTarget.reset();
  document.querySelector("#agentDialog").close();
  showToast(`已创建“${name}”演示 Agent`);
});

document.querySelector("#uploadTrigger").addEventListener("click", () => document.querySelector("#filePicker").click());
document.querySelector("#filePicker").addEventListener("change", (event) => {
  const file = event.target.files?.[0];
  if (file) showToast(`已选择 ${file.name}，演示页面不会上传文件`);
  event.target.value = "";
});

function filterRows(inputId, rowSelector, getText) {
  const input = document.querySelector(inputId);
  if (!input) return;
  input.addEventListener("input", () => {
    const query = input.value.trim().toLocaleLowerCase();
    document.querySelectorAll(rowSelector).forEach((row) => {
      row.hidden = query && !getText(row).toLocaleLowerCase().includes(query);
    });
  });
}

filterRows("#agentSearch", ".agent-card", (row) => `${row.dataset.agentName} ${row.textContent}`);
filterRows("#knowledgeSearch", ".file-row[data-file-name]", (row) => `${row.dataset.fileName} ${row.textContent}`);
filterRows("#sessionSearch", ".session-row", (row) => row.textContent);

document.querySelectorAll("[data-agent-filter]").forEach((button) => {
  button.addEventListener("click", () => {
    document.querySelectorAll("[data-agent-filter]").forEach((item) => item.classList.toggle("selected", item === button));
    document.querySelectorAll(".agent-card").forEach((card) => {
      card.hidden = button.dataset.agentFilter === "recent" && card.dataset.agentCategory !== "recent";
    });
  });
});

document.querySelectorAll("[data-scope]").forEach((button) => {
  button.addEventListener("click", () => {
    document.querySelectorAll("[data-scope]").forEach((item) => item.classList.toggle("selected", item === button));
    showToast(button.dataset.scope === "agent" ? "显示 Agent 专属资料（演示数据）" : "显示平台公共资料（演示数据）");
  });
});

document.querySelectorAll("[data-session-filter]").forEach((button) => {
  button.addEventListener("click", () => {
    document.querySelectorAll("[data-session-filter]").forEach((item) => item.classList.toggle("selected", item === button));
    document.querySelectorAll(".session-row").forEach((row) => {
      row.hidden = button.dataset.sessionFilter === "agent" && row.textContent.includes("默认学习助教");
    });
  });
});

document.querySelector("#sendMessage").addEventListener("click", () => {
  const input = document.querySelector("#messageInput");
  const content = input.value.trim();
  if (!content) {
    input.focus();
    return;
  }
  const message = document.createElement("div");
  message.className = "message user-message";
  const body = document.createElement("div");
  const meta = document.createElement("small");
  meta.textContent = "你 · 刚刚";
  const bubble = document.createElement("div");
  bubble.className = "message-bubble";
  bubble.textContent = content;
  body.append(meta, bubble);
  const avatar = document.createElement("span");
  avatar.className = "message-avatar user-message-avatar";
  avatar.textContent = "林";
  message.append(body, avatar);
  document.querySelector("#messageList").append(message);
  input.value = "";
  message.scrollIntoView({ behavior: "smooth", block: "nearest" });
  showToast("这是交互样例，消息尚未连接模型服务");
});

document.addEventListener("keydown", (event) => {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    navigate("chat");
    document.querySelector("#messageInput").focus();
  }
  if (event.key === "Escape") closeMobileNav();
});
