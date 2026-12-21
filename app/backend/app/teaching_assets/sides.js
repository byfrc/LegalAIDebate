  const debate = kind === "debate", topic = el("topic"), count = el("rounds");
  const roles = debate ? ["一辩","二辩","三辩"] : [""];
  const names = [el("leftName").textContent, el("rightName").textContent];
  const inputs = ["left","right"].flatMap(side => roles.map((role,i) => el(side + (i+1))));
  const blank = () => inputs.map(() => "");
  let rows = Array.from({length:debate ? Number(el("lesson").dataset.rounds) : 1}, blank);
  let active = 0, pendingCount = 0;
  const saveRow = () => { rows[active] = inputs.map(node => node.value); };
  const rowKey = () => "r" + active;
  function switchTo(index) {
    active = index;
    inputs.forEach((node,i) => node.value = rows[index][i]);
    resetHint();
    show(rowKey());
    if (!debate) return;
    count.value = String(rows.length);
    el("reduce").hidden = true;
    el("tabs").replaceChildren();
    rows.forEach((row, i) => {
      const b = document.createElement("button");
      b.textContent = "第 " + (i+1) + " 轮";
      b.setAttribute("aria-pressed", String(i === active));
      b.onclick = () => { if (!busy) { saveRow(); switchTo(i); info("已切换到第 " + (i+1) + " 轮。"); } };
      el("tabs").appendChild(b);
    });
    if (reviews.all) {
      const overview = document.createElement("button");
      overview.textContent = "查看总评";
      overview.onclick = () => { if (!busy) show("all"); };
      el("tabs").appendChild(overview);
    }
  }
  function resize(n) {
    saveRow();
    rows = Array.from({length:n}, (_, i) => rows[i] || blank());
    for (const k of Object.keys(reviews)) if (k === "all" || Number(k.slice(1)) >= n) delete reviews[k];
    switchTo(Math.min(active,n-1));
    info("已设置 " + n + " 轮。");
  }
  if (debate) {
    for (let i=1;i<=8;i++) count.add(new Option(i + " 轮", String(i)));
    count.onchange = () => {
      const n = Number(count.value);
      if (n >= rows.length) return resize(n);
      pendingCount = n;
      count.value = String(rows.length);
      el("impact").textContent = "将移除第 " + (n+1) + " 至 " + rows.length + " 轮的辩词、反馈及总评。";
      el("reduce").hidden = false;
    };
    el("keep").onclick = () => { el("reduce").hidden = true; };
    el("accept").onclick = () => resize(pendingCount);
    el("all").onclick = () => run("all");
  }
  switchTo(0);
  function changed() {
    resetHint();
    info("输入已变更，请重新分析以更新反馈。");
  }
  inputs.forEach(node => node.oninput = changed);
  topic.oninput = rubric.oninput = changed;
  el("sample").onclick = () => {
    saveRow();
    if (topic.value || rows.some(row => row.some(Boolean))) return info("请先清空主题和双方输入，原内容已保留。", true);
    topic.value = "模拟讨论 · 如何评价电子证据的可信度？";
    rows[0][0] = "应重点核对原始载体，避免只凭孤立截图作判断。";
    rows[0][roles.length] = "还应结合交易记录、时间线和双方陈述交叉核对。";
    switchTo(0);
    info("已填入模拟材料，可编辑后提交。");
  };
  function snapshot() {
    saveRow();
    return {topic:topic.value, rubric:rubric.value, rows, active};
  }
  function restore(data) {
    topic.value = data.topic;
    rubric.value = data.rubric;
    rows = data.rows;
    switchTo(data.active);
  }
  function rowText(row, i) {
    const parts = row.map((text,j) => text.trim() ? names[Math.floor(j/roles.length)] + roles[j%roles.length] + "：" + text.trim() : "");
    return (debate ? "第 " + (i+1) + " 轮\n" : "") + parts.filter(Boolean).join("\n");
  }
  function report() {
    saveRow();
    return topic.value + "\n评价标准：" + rubric.value + "\n" + rows.map(rowText).join("\n");
  }
  function prepare(type) {
    saveRow();
    const all = type === "all";
    if (debate && !topic.value.trim()) throw new Error("请填写辩题");
    if (type !== "hint") rows.forEach((row,i) => {
      if (!all && i !== active) return;
      names.forEach((name,j) => {
        if (!row.slice(j*roles.length,(j+1)*roles.length).some(v => v.trim()))
          throw new Error((debate ? "第 " + (i+1) + " 轮" : "") + "请补充" + name + "内容");
      });
    });
    return {key:all ? "all" : rowKey(),
      title:!debate ? "对照分析" : all ? "逐轮复盘" : "第 " + (active+1) + " 轮反馈",
      prompt:(all ? "严格按轮次分别点评每轮双方发言，最后总结变化。" : "仅分析本次输入的双方内容。") +
        "对照主张、依据、回应和论证缺口，逐项给出可追问的问题。不要编造发言。",
      context:"主题：" + topic.value + "\n" + (all ? rows.map(rowText).join("\n") : rowText(rows[active],active)),
      done:() => { if (all) { switchTo(active); show("all"); } }};
  }
  function validSnapshot(data) {
    return typeof data.topic === "string" && Array.isArray(data.rows) && data.rows.length >= 1 &&
      data.rows.length <= (debate ? 8 : 1) && Number.isInteger(data.active) && data.active >= 0 &&
      data.active < data.rows.length && data.rows.every(row => Array.isArray(row) &&
        row.length === inputs.length && row.every(t => typeof t === "string"));
  }
