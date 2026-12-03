/* Host-owned Markdown display for isolated Agent workspaces. */
(() => {
  const allowedTags = ["p", "br", "h1", "h2", "h3", "h4", "h5", "h6", "strong", "em",
    "del", "blockquote", "ul", "ol", "li", "pre", "code", "hr", "table", "thead",
    "tbody", "tr", "th", "td"];
  const style = document.createElement("style");
  style.textContent = `.agent-markdown{white-space:normal;overflow:auto;overflow-wrap:anywhere;line-height:1.6;max-height:500px;padding:12px;border:1px solid #d7dce2;border-radius:8px;background:rgba(255,255,255,.96);color:#202936}.agent-markdown>:first-child{margin-top:0}.agent-markdown>:last-child{margin-bottom:0}.agent-markdown h1,.agent-markdown h2,.agent-markdown h3,.agent-markdown h4{line-height:1.35;margin:1em 0 .5em}.agent-markdown p,.agent-markdown ul,.agent-markdown ol,.agent-markdown blockquote{margin:.65em 0}.agent-markdown pre{overflow:auto;padding:12px;background:#f2f4f7;border-radius:6px}.agent-markdown code{font-family:ui-monospace,monospace}.agent-markdown table{border-collapse:collapse;display:block;overflow:auto}.agent-markdown td,.agent-markdown th{border:1px solid #d7dce2;padding:5px 8px}.agent-markdown blockquote{padding-left:12px;border-left:3px solid #8b9aaa}.agent-markdown-toggle{display:block;margin:8px 0;font:inherit;cursor:pointer}.agent-markdown-source{position:absolute!important;left:-10000px!important;width:1px!important;height:1px!important;opacity:0!important;pointer-events:none!important}.agent-markdown[hidden],.agent-markdown-toggle[hidden]{display:none!important}`;
  document.head.append(style);

  function render(target, source) {
    if (!(target instanceof Element)) throw new TypeError("Markdown 目标必须是页面元素");
    const text = String(source ?? "");
    if (typeof marked === "undefined" || typeof DOMPurify === "undefined") {
      target.textContent = text;
      return;
    }
    const html = marked.parse(text, {gfm: true, breaks: false});
    target.innerHTML = DOMPurify.sanitize(html, {
      ALLOWED_TAGS: allowedTags, ALLOWED_ATTR: [],
      ALLOW_DATA_ATTR: false, ALLOW_ARIA_ATTR: false,
    });
  }

  function renderLegacyTextarea(textarea, source) {
    let preview = textarea.agentMarkdownPreview;
    if (!preview) {
      preview = document.createElement("div");
      preview.className = "agent-markdown";
      preview.setAttribute("role", "region");
      preview.setAttribute("aria-label", "格式化生成结果");
      const toggle = document.createElement("button");
      toggle.type = "button";
      toggle.className = "agent-markdown-toggle";
      toggle.textContent = "查看原文";
      toggle.addEventListener("click", () => {
        const showRaw = textarea.classList.contains("agent-markdown-source");
        textarea.classList.toggle("agent-markdown-source", !showRaw);
        preview.hidden = showRaw;
        toggle.textContent = showRaw ? "查看格式化结果" : "查看原文";
      });
      textarea.insertAdjacentElement("afterend", preview);
      preview.insertAdjacentElement("afterend", toggle);
      textarea.agentMarkdownPreview = preview;
    }
    render(preview, source);
    textarea.classList.add("agent-markdown-source");
    preview.hidden = false;
    preview.nextElementSibling.hidden = false;
    preview.nextElementSibling.textContent = "查看原文";
  }

  const originalValue = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value");
  const pending = new Map();
  Object.defineProperty(HTMLTextAreaElement.prototype, "value", {
    configurable: true, enumerable: originalValue.enumerable,
    get: originalValue.get,
    set(value) {
      originalValue.set.call(this, value);
      const text = String(value ?? "");
      if (pending.has(text)) {
        pending.delete(text);
        renderLegacyTextarea(this, text);
      } else if (this.agentMarkdownPreview) {
        if (this.agentMarkdownPreview.hidden) return;
        this.agentMarkdownPreview.hidden = true;
        this.agentMarkdownPreview.nextElementSibling.hidden = true;
        this.classList.remove("agent-markdown-source");
      }
    },
  });

  window.agentMarkdown = {
    render,
    watchActions(generateIds) {
      const action = window.agentAction;
      if (typeof action !== "function") return;
      window.agentAction = (id, payload) => action(id, payload).then((result) => {
        if (generateIds.includes(id) && typeof result?.text === "string" && result.text) {
          pending.set(result.text, Date.now());
          setTimeout(() => pending.delete(result.text), 10000);
        }
        return result;
      });
    },
  };
})();
