// Serialized into the opaque workspace frame. No parent objects or credentials.
function installWorkspaceSDK(declarations, preview) {
  const kinds = new Map(declarations);
  const busy = new WeakSet();
  const sdk = {
    version: 1, preview,
    async action(id, payload = {}) {
      if (!kinds.has(id)) throw new Error("未声明此操作。");
      return window.agentAction(id, payload);
    },
    markdown(target, text) {
      if (window.agentMarkdown) window.agentMarkdown.render(target, String(text));
      else target.textContent = String(text);
    },
    values(root = document) {
      const values = Object.create(null);
      for (const input of root.querySelectorAll("input,textarea,select")) {
        const name = input.name || input.id;
        if (!name || ["password","file","hidden","submit","button"].includes(input.type)) continue;
        if (input.type === "radio" && !input.checked) continue;
        values[name] = input.type === "checkbox" ? input.checked :
          input.multiple ? Array.from(input.selectedOptions, o => o.value) : input.value;
      }
      return values;
    },
    async run(button, status, task) {
      if (busy.has(button) || button.disabled) return;
      busy.add(button);
      button.disabled = true;
      button.setAttribute("aria-busy","true");
      status.textContent = "处理中…";
      try {
        const value = await task();
        status.textContent = preview ? "预览模拟" : "已完成";
        return value;
      } catch (error) {
        status.textContent = (error?.message || "操作失败") + "，请重试。";
      } finally {
        busy.delete(button);
        button.disabled = false;
        button.removeAttribute("aria-busy");
      }
    }
  };
  for (const kind of ["generate_text","retrieve_knowledge","save_record","list_records","delete_record","export_text"]) {
    sdk[kind] = async (id, payload) => {
      if (kinds.get(id) !== kind) throw new Error("操作类型与声明不一致。");
      return sdk.action(id, payload);
    };
  }
  Object.defineProperty(window, "agentSDK", {value:Object.freeze(sdk)});
}
