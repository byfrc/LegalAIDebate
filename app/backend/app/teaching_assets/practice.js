  const problem = el("problem"), answer = el("answer");
  const detail = kind === "case", ids = detail ? ["issues","facts","answer"] : ["answer"];
  if (detail) answer.maxLength = 1200;
  let first = "";
  const initialLabel = el("grade").textContent;
  function phase() {
    el("grade").textContent = first ? "提交补答" : initialLabel;
    el("round").textContent = first ? "修改再答" : "首次练习";
  }
  function reset() {
    first = "";
    resetHint();
    reviews = {};
    show("main");
    phase();
    info("先独立作答，首次反馈后可修改再答，补答后查看参考分析。");
  }
  problem.oninput = rubric.oninput = reset;
  reset();
  el("sample").onclick = () => {
    if (problem.value.trim()) return info("请先清空原材料再填入模拟题。", true);
    problem.value = "【模拟题 · 网络购物】小陈订购一盏台灯，收货后发现灯罩有裂纹。店家称发货时完好，小陈只有签收次日拍摄的照片。\n请列出争议焦点，分别说明双方可用的证据和仍需核实的事实。";
    reset();
    el(ids[0]).focus();
  };
  function snapshot() {
    return {problem:problem.value, rubric:rubric.value, values:ids.map(id => el(id).value), first};
  }
  function restore(data) {
    problem.value = data.problem;
    rubric.value = data.rubric;
    ids.forEach((id,i) => el(id).value = data.values[i]);
    first = data.first;
    phase();
    show("main");
  }
  function response() {
    return ids.map((id,i) => ((detail ? ["争点","事实与推断","分析"][i] : "答案") + "：" + el(id).value.trim())).join("\n");
  }
  function report(includeRubric = true) {
    return problem.value + (includeRubric ? "\n反馈标准：" + rubric.value : "") +
      (first ? "\n首次回答：" + first : "") + "\n当前作答\n" + response();
  }
  function prepare(type) {
    const current = response();
    if (!problem.value.trim()) throw new Error("请填写材料或选择模拟题");
    if (type !== "hint") {
      if (!ids.some(id => el(id).value.trim())) throw new Error("请先作答");
      if (current === first) throw new Error("请修改作答后再提交");
    }
    return {key:"main", title:first ? "补答反馈与参考分析" : "首次反馈",
      context:report(false),
      prompt:(detail ? "区分已知事实、主张和推断，追问遗漏的争点与证据缺口。" : "") +
        (first ? "学生已补答。对照两次回答指出改善和遗漏，再展示参考分析。" :
          "首次作答。引用学生原句，按标准逐项点评并指出修改方向，等待补答。不得给出完整参考答案。"),
      done:() => { if (!first) first = current; phase(); }};
  }
  function validSnapshot(data) {
    return typeof data.problem === "string" && typeof data.first === "string" &&
      Array.isArray(data.values) && data.values.length === ids.length && data.values.every(t => typeof t === "string");
  }
