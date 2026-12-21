// History belongs to a single creator session. Only “保存制作进度” persists it.
function createStudioHistory(restore) {
  const undo = $("#studioUndo"), redo = $("#studioRedo"), keep = $("#studioKeep");
  const timeline = $("#studioTimeline"), saved = $("#studioSaved"), status = $("#studioHistoryStatus");
  const path = "/agents/teaching/progress";
  let entries = [], cursor = -1, stored = null, epoch = 0, loading = false, pending = false, stale = false;
  const names = {"index.html":"页面", "styles.css":"样式", "script.js":"脚本"};
  function element(tag, text, className = "") {
    const node = document.createElement(tag);
    node.className = className;
    node.textContent = text;
    return node;
  }
  function button(text, handler) {
    const b = element("button", text, "agent-secondary");
    b.type = "button";
    b.onclick = handler;
    return b;
  }
  function update(blocked, changed = stale) {
    pending = blocked;
    stale = changed;
    const busy = loading || agentEditor.busy;
    $("#studioHistory").querySelectorAll("button").forEach(b => b.disabled = busy);
    keep.disabled = busy || pending || stale || cursor < 0;
    undo.disabled = busy || pending || cursor <= 0;
    redo.disabled = busy || pending || cursor < 0 || cursor === entries.length - 1;
    $("#studioUndoBar").classList.toggle("is-hidden", entries.length < 2);
  }
  function reset() {
    epoch++;
    entries = [];
    cursor = -1;
    stored = null;
    loading = false;
    timeline.replaceChildren();
    saved.replaceChildren();
    status.textContent = "";
    update(false,false);
  }
  function record(result, plan, request) {
    entries.splice(cursor + 1);
    entries.push(structuredClone({request, plan, result:{changed_files:[], ...result}}));
    if (entries.length > 20) entries.shift();
    cursor = entries.length - 1;
    status.textContent = "";
    render();
  }
  function sync(spec) {
    // Keep edits made in the final configuration form with their actual page.
    if (cursor >= 0) entries[cursor].result.spec = {...entries[cursor].result.spec, ...spec};
  }
  function move(to) {
    if (loading || agentEditor.busy || pending || !entries[to] || (to === cursor && !stale)) return;
    if (stale && !confirm("恢复此步骤会替换尚未生成的方案，继续吗？")) return;
    if (!restore(structuredClone(entries[to]), to)) return;
    cursor = to;
    status.textContent = "";
    render();
    update(false);
  }
  function differences(parent, entry, old) {
    const changes = element("details", "");
    const titles = [];
    function compare(title, a, b) {
      if (a === b) return;
      titles.push(title);
      const left = (a || "").split("\n"), right = (b || "").split("\n");
      let first = 0;
      while (first < left.length && left[first] === right[first]) first++;
      let end = 0;
      while (end < Math.min(left.length, right.length) - first &&
        left[left.length-1-end] === right[right.length-1-end]) end++;
      changes.append(element("b", title));
      for (const [lines, sign] of [[left,"−"],[right,"+"]]) {
        const excerpt = lines.slice(first, lines.length-end).map(line => sign + " " + line).join("\n");
        if (excerpt) changes.append(element("pre", excerpt, sign === "+" ? "added" : "removed"));
      }
    }
    const a = old.result.spec, b = entry.result.spec;
    for (const key of Object.keys(names)) compare(names[key], workspaceFile(a.workspace,key), workspaceFile(b.workspace,key));
    for (const [key,label] of Object.entries({instructions:"助教指令",response_style:"回答风格",name:"名称",role:"角色",description:"简介"})) {
      compare(label, a[key], b[key]);
    }
    const checklist = item => (item.result.requirement_checks || []).map(c =>
      ({verified:"已核对",pending:"待确认",unmet:"未满足"}[c.status] + " · " + c.request)).join("\n");
    compare("验收要求", checklist(old), checklist(entry));
    compare("平台操作", JSON.stringify(workspaceCapabilities(a.workspace)), JSON.stringify(workspaceCapabilities(b.workspace)));
    if (a.workspace?.background_image_id !== b.workspace?.background_image_id) titles.push("背景图");
    if (!titles.length) return;
    changes.prepend(element("summary","查看变化 · " + titles.join("、")));
    parent.append(changes);
  }
  function render() {
    timeline.replaceChildren();
    if (!entries.length) timeline.append(element("p","生成第一版后，修改记录会出现在这里。"));
    for (let i=entries.length-1; i>=0; i--) {
      const entry = entries[i], active = !stale && i === cursor, row = element("article","",active ? "current" : "");
      const line = element("header","");
      line.append(element("strong", (i+1) + " · " + entry.result.summary));
      if (active) line.append(element("b","当前"));
      else line.append(button("恢复", () => move(i)));
      row.append(line);
      if (entry.request) row.append(element("p", entry.request));
      const todo = (entry.result.requirement_checks || []).filter(c=>c.status !== "verified");
      if (todo.length) row.append(element("p", "未满足 " + todo.filter(c=>c.status==="unmet").length +
        " 项 · 待确认 " + todo.filter(c=>c.status==="pending").length + " 项"));
      const checks = entry.result.checks || [];
      const scopes = {style:"外观",layout:"布局",content:"文案",interaction:"交互",rules:"助教指令",page:"页面"};
      if (checks.length) row.append(element("small", (scopes[entry.result.scope] || "页面") +
        (entry.result.repaired ? " · 已修复并检查 · " : " · 已检查 · ") + checks.join("、")));
      if (i) differences(row, entry, entries[i-1]);
      timeline.append(row);
    }
  }
  async function request(suffix, options = {}) {
    const r = await apiFetch(path+suffix, options);
    const data = await r.json();
    if (!r.ok) throw Object.assign(new Error(typeof data.detail === "string" ? data.detail :
      "请检查助手设置和制作记录的内容。"), {code:r.status});
    return data;
  }
  async function run(work) {
    if (loading || agentEditor.busy) return;
    const id = ++epoch;
    loading = true;
    update(pending);
    status.textContent = "";
    try { await work(() => epoch === id); }
    catch (error) {
      if (id !== epoch) return;
      status.textContent = error.message;
      if (error.code === 409 && stored) status.append(button("另存一份", () => save(true)));
    } finally {
      if (id === epoch) { loading = false; update(pending); }
    }
  }
  async function list(current) {
    const rows = await request("");
    if (!current()) return;
    saved.replaceChildren();
    if (!rows.length) saved.append(element("p","还没有保存的制作进度。"));
    for (const item of rows) {
      const row = element("article","");
      const header = element("header","");
      header.append(element("strong",item.title),button("继续制作",()=>load(item)),
                    button("删除",()=>remove(item)));
      row.append(header,element("small",new Date(item.updated_at).toLocaleString()));
      saved.append(row);
    }
  }
  function save(copy=false) {
    if (pending || cursor<0) return;
    const spec = serializeAgentFormPayload("",false);
    delete spec.publish;
    sync(spec);
    run(async current => {
      const query = stored && !copy ? "?id="+stored.id+"&revision="+stored.revision : "";
      const r = await request(query,{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({entries,cursor})});
      if (!current()) return;
      stored = r;
      status.textContent = "制作进度已保存到本机。后续修改需要再次保存。";
      await list(current);
    });
  }
  function load(item) {
    if (!confirmAgentEditorChange()) return;
    run(async current => {
      const before = agentFormSnapshot(), text = $("#agentBuildPrompt").value, rid = agentBuilder.request;
      const data = await request("/"+item.id);
      if (!current() || rid !== agentBuilder.request || agentEditor.busy ||
          before !== agentFormSnapshot() || text !== $("#agentBuildPrompt").value) return;
      if (!restore(structuredClone(data.entries[data.cursor]), data.cursor, true, data.missing_background)) return;
      entries = data.entries;
      cursor = data.cursor;
      stored = {...item,revision:data.revision};
      render();
      update(false);
    });
  }
  function remove(item) {
    if (!confirm("删除「"+item.title+"」的本机制作进度？已保存的助教和会话会保留。")) return;
    run(async current => {
      await request("/"+item.id+"?revision="+item.revision,{method:"DELETE"});
      if (!current()) return;
      if (stored?.id === item.id) stored = null;
      await list(current);
    });
  }
  undo.onclick = () => move(cursor-1);
  redo.onclick = () => move(cursor+1);
  keep.onclick = () => save();
  $("#studioRefresh").onclick = () => run(list);
  $("#studioHistoryTab").addEventListener("click", () => {render(); run(list);});
  return {record, reset, sync, update};
}
