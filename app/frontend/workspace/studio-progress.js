// Only display trusted stage transitions and the current snapshot's checks.
function createDeliveryBoard(studio, revise) {
  const board = $("#deliveryBoard"), bar = $("#deliveryStatus");
  bar.onclick = () => studio.select("progress");
  const labels = {plan:"教学方案",base:"助教指令",page:"工作台",patch:"修改工作台",test:"隔离检查"};
  let stage = "", problem = "", detail = "";
  function set(next="", reason="", note="") {
    stage = next;
    problem = reason;
    detail = note;
  }
  function render(plan, base, result, pending) {
    const busy = agentEditor.busy;
    const page = result?.spec.workspace;
    const missing = page?.required_capabilities || [];
    const checks = result?.requirement_checks || [];
    const blocked = missing.length || checks.some(c=>c.status==="unmet");
    const active = stage && !problem;
    const headline = problem ? labels[stage]+"未完成" : active ? detail || labels[stage]+"处理中…" :
      result ? blocked ? "部分完成 · 可先试用" : "可试用 · 已核对 "+checks.filter(c=>c.status==="verified").length+"/"+checks.length+" 项" :
      plan ? "方案已就绪 · 等待生成" : "从描述学习目标开始";
    bar.classList.toggle("is-hidden",!stage && !result && !plan);
    bar.textContent = headline + "　查看进度 ›";
    bar.classList.toggle("attention",Boolean(problem || blocked));
    function add(parent,tag,value,cls="") {
      const el = document.createElement(tag);
      el.className = cls;
      el.textContent = value;
      parent.append(el);
      return el;
    }
    function button(parent,label,action,disabled=false) {
      const b = add(parent,"button",label,"agent-secondary");
      b.type = "button";
      b.disabled = busy || disabled;
      b.onclick = action;
    }
    board.replaceChildren();
    add(board,"h3",headline);
    const tasks = [["plan","开始制作",plan || result],["base","依赖教学方案",base || result]];
    if (plan?.mode !== "chat") {
      tasks.push(["page","依赖助教指令",page || stage==="test"]);
      if (stage==="patch") tasks.push(["patch","依赖已有工作台",false]);
      tasks.push(["test","依赖工作台 · 启动和窄屏",page && result.checks?.includes("窄屏预览")]);
    }
    for (const [key,dependency,done] of tasks) {
      const current = stage===key;
      const state = current ? problem ? "中止" : "进行中" : done ? "完成" :
        key==="test" && page ? "未记录" : "等待";
      const row = add(board,"div","","delivery-step");
      add(row,"b",labels[key]);
      add(row,"small",dependency);
      add(row,"strong",state,current && problem ? "warn" : "");
    }
    if (problem) add(board,"p",problem,"warn");
    if (page || !result && $("#studioCanvas iframe")) {
      if (!page) add(board,"p","当前可试用上次通过检查的工作台。");
      add(board,"p","预览中的生成、检索、记录和导出均为模拟。发布后在正式会话执行真实操作。");
      button(board,"试用工作台",()=>studio.select("preview"));
    }
    if (result) {
      button(board,"对话试用（调用当前模型）",()=>studio.select("trial"),pending);
      button(board,"查看与保存进度",()=>studio.select("history"));
    } else if (plan) {
      if (base) button(board,"先试用助教指令（调用当前模型）",()=>studio.select("trial"),pending);
      button(board,"查看方案",()=>studio.select("settings"));
    }
    if (blocked) add(board,"p","发布已暂停。请处理未满足项和必需能力。","warn");
    for (const name of missing) add(board,"p","尚未接通 · "+name,"warn");
    if (!plan) return;
    add(board,"h3","验收要求");
    function editor(parent,index,value) {
      const input = add(parent,"textarea","");
      input.placeholder = "写下一项可验证的要求";
      input.setAttribute("aria-label","验收要求");
      input.maxLength = 240;
      input.value = value;
      button(parent,"保存要求",()=>{
        if (!input.value.trim()) return input.focus();
        revise(index,"edit",input.value.trim());
      });
      button(parent,"取消",()=>render(plan,base,result,pending));
      input.focus();
    }
    plan.requirements.forEach((req,i)=>{
      const check = checks[i], state = check?.status;
      const row = add(board,"article","");
      add(row,"strong",({verified:"已核对",pending:"待确认",unmet:"未满足"})[state] || "待生成",
        state==="unmet" ? "warn" : "");
      add(row,"b",req.request);
      add(row,"p",check?.evidence || req.check);
      if (!result || pending || active) return;
      if (state==="pending") button(row,"已试用并核对",()=>revise(i,"verify"));
      if (state==="verified") return;
      if (page) button(row,"继续实现",()=>revise(i,"continue"));
      button(row,"调整",()=>{row.replaceChildren();editor(row,i,req.request);});
      button(row,"移除",()=>revise(i,"remove"));
    });
    if (result && !pending && !active && plan.requirements.length<24) {
      const area = add(board,"div","");
      button(area,"＋ 补充要求",()=>{area.replaceChildren();editor(area,plan.requirements.length,"");});
    }
  }
  return {set,render};
}
