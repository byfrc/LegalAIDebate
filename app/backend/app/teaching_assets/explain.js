  const concept = el("concept");
  function reset() {
    reviews = {};
    resetHint();
    show("main");
    raw.value = "";
    el("output").replaceChildren();
    info("");
  }
  concept.oninput = rubric.oninput = reset;
  el("sample").onclick = () => {
    if (concept.value.trim()) return info("请先清空输入再填入示例。", true);
    concept.value = concept.dataset.example;
    reset();
    concept.focus();
  };
  function snapshot() {
    return {concept:concept.value, rubric:rubric.value};
  }
  function validSnapshot(data) {
    return typeof data.concept === "string" && data.concept.length <= 4000 && data.rubric.length <= 700;
  }
  function restore(data) {
    concept.value = data.concept;
    rubric.value = data.rubric;
    show("main");
  }
  function report() {
    return "输入内容：" + concept.value.trim() + "\n讲解要求：" + rubric.value;
  }
  function prepare() {
    if (!concept.value.trim()) throw new Error("请先输入需要讲解的内容");
    return {key:"main", title:concept.value.trim().slice(0,48), context:"本次输入：" + concept.value.trim(),
      prompt:"请讲解「" + concept.value.trim().slice(0,120) + "」。完整内容见本次输入。按讲解要求直接回答本次输入，说明依据、含义和适用条件并举例。涉及法条时列出能核实的法律名称、条号和要旨，区分原文与概括。没有对应条文或无法核实时明确说明，不编造出处。"};
  }
