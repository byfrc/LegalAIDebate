  // @@if search@@
  el("find").onclick = () => action("正在检索", async () => {
    const query = el("query").value.trim();
    if (!query) throw new Error("请输入检索词");
    const result = await window.agentAction("find", {query:query, top_k:3});
    const sources = el("sources");
    sources.replaceChildren();
    for (const item of result.evidence || []) {
      const row = document.createElement("p");
      row.textContent = [item.source_file || item.source || "资料", item.text].join("\n");
      sources.append(row);
    }
    if (!sources.childElementCount) sources.textContent = "未检索到资料。";
    info(result.preview ? "预览模拟，未查询真实资料。" : "已完成资料检索。");
  });
  // @@end@@
  // @@if records@@
  const history = el("history");
  el("save").onclick = () => action("正在保存", async () => {
    const data = {exercise:JSON.stringify(snapshot()), review:JSON.stringify(reviews)};
    checkSize(data.exercise,12000);
    checkSize(data.review,12000);
    const result = await window.agentAction("save", {data:data});
    history.hidden = true;
    info(result.preview ? "预览模拟，仅在本次预览中保留。" : "练习已保存到本次会话。");
  });
  el("list").onclick = () => action("正在读取", async () => {
    const result = await window.agentAction("list", {});
    history.hidden = false;
    history.replaceChildren();
    if (!result.records.length) history.textContent = "本次会话还没有练习记录。";
    for (const record of result.records) {
      const row = document.createElement("div"), load = document.createElement("button");
      row.className = "row";
      row.textContent = new Date(record.updated_at).toLocaleString();
      load.textContent = "载入练习";
      load.onclick = () => {
        if (busy) return;
        if (load.dataset.ready !== "yes") {
          load.dataset.ready = "yes";
          load.textContent = "确认替换当前输入与反馈";
          return;
        }
        try {
          const data = JSON.parse(record.data.exercise);
          const prior = JSON.parse(record.data.review);
          if (!data || !prior || typeof data.rubric !== "string" ||
              !Object.values(prior).every(r => typeof r.text === "string" && typeof r.title === "string") ||
              !validSnapshot(data)) throw new Error();
          reviews = prior;
          resetHint();
          restore(data);
          history.hidden = true;
          info("已载入练习记录。");
        } catch { info("这份记录与当前页面不兼容。", true); }
      };
      row.appendChild(load);
      history.appendChild(row);
    }
    info(result.preview ? "预览模拟，仅列出本次模拟记录。" : "显示当前会话最近的练习。");
  });
  // @@end@@
  // @@if export@@
  el("export").onclick = () => action("正在导出", async () => {
    const notes = Object.values(reviews).map(r => r.title + "\n" + r.text);
    const content = [el("lesson").querySelector("h1").textContent,report(),...notes].join("\n\n");
    checkSize(content,30000);
    const result = await window.agentAction("export", {filename:"学习复盘.md",content:content});
    info(result.preview ? "预览模拟，未写入文件。" : "已提交导出。");
  });
  // @@end@@
