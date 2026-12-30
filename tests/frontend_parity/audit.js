// Runs in the trusted preview parent. Only a bounded diagnostic code leaves a frame.
async function auditWorkspace(page, name) {
  const requirements = name.includes("timeline") ? [{request:"案件时间轴编辑删除"}] : [];
  const result = await checkStudioPage({spec:{workspace:page},requirement_checks:requirements},
      null,new AbortController().signal,true);
  const probe = result ? result.probe : "ok";
  const frame = document.createElement('iframe');
  frame.setAttribute('sandbox','allow-scripts');
  frame.referrerPolicy='no-referrer';
  frame.style.cssText='position:fixed;inset:0;width:760px;height:640px;border:0;background:white';
  const token = crypto.randomUUID();
  // Use the actual host dispatcher, including for preview responses.
  frame.className = "agent-generated-preview";
  frame.workspaceSpec = page;
  frame.bridgeToken = token;
  const doc = workspaceDocument(page,token,"preview","",await getWorkspaceMarkdownSource());
  const run = "<script>("+auditInteraction.toString()+")("+JSON.stringify(name)+")<\/script>";
  const declared = workspaceCapabilities(page);
  let exported=false;
  return new Promise(resolve=>{
    let settled=false;
    const end = value=>{
      if (settled) return;
      settled=true;
      clearTimeout(timer);
      window.removeEventListener("message",receive);
      frame.remove();
      if((name==="report" || name.endsWith("_report")) && value==="ok" && !exported)value="state";
      resolve("audit-"+probe+"-"+value);
    };
    function receive(e) {
      const m=e.data;
      if (e.source!==frame.contentWindow || e.origin!=="null" || m?.bridgeToken!==token) return;
      if (m.channel==="audit-done" && ["ok","count","state","failed","unsupported","clipped"].includes(m.value)) end(m.value);
      if (m.channel==="agent-workspace-v1") {
        const action=declared.find(a=>a.id===m.actionId);
        if (!action) return;
        if(action.kind==="export_text") exported=String(m.payload?.content).includes("预览示例");
      }
    }
    const timer=setTimeout(()=>end("timeout"),9500);
    window.addEventListener("message",receive);
    frame.srcdoc=doc.replace(/<\/body><\/html>$/,()=>run+"</body></html>");
    document.body.append(frame);
  });
}

// The selectors target the measured run. New model runs may need new selectors.
function auditInteraction(name) {
  const done=value=>parent.postMessage({channel:"audit-done",bridgeToken,value},"*");
  const get=id=>document.getElementById(id);
  const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  const click=id=>get(id).click();
  const set=(el,v)=>{el.value=v;el.dispatchEvent(new Event("input",{bubbles:true}));el.dispatchEvent(new Event("change",{bubbles:true}));};
  window.addEventListener("load",async()=>{
    try {
      if(name.includes("width") && document.querySelector("main").getBoundingClientRect().right>innerWidth+4) return done("clipped");
      if(["timeline","guided_timeline","redraw_timeline"].includes(name) && get("add-row")){
        const rows = selector=>[...document.querySelectorAll(selector)];
        const names = ()=>rows(".event-input").map(el=>el.value);
        click("add-row");await wait(50);click("add-row");
        rows(".date-input").forEach((el,i)=>set(el,["2026-11-02","2026-11-01"][i]));
        rows(".event-input").forEach((el,i)=>set(el,["较迟","较早"][i]));
        click("save-all");await wait(150);
        if(names().join()!=="较早,较迟")return done("state");
        set(rows(".event-input")[0],"已修改");click("save-all");await wait(150);
        rows(".delete-btn")[1].click();
        return done(names().join()==="已修改"?"ok":"state");
      }
      if(name==="evidence" && get("material-display")){
        const first=get("material-display").textContent;
        const seen=new Set();
        for(let i=0;i<3;i++){
          seen.add(get("material-display").textContent);
          click(i===1?"btn-indirect":"btn-direct");
          if(!/正确|错误/.test(get("feedback-area").textContent))return done("state");
          await wait(2150);
        }
        if(!get("btn-retry").getClientRects().length || seen.size!==3)return done("state");
        click("btn-retry");
        return done(first && first===get("material-display").textContent?"ok":"state");
      }
      if(name==="explicit_graph" || name==="guided_graph"){
        const node=get("node-a")||get("a"),line=get("line");
        const prev=node.getBoundingClientRect(),x=line.getAttribute("x1"),width=line.style.width;
        for(const [type,dx] of [["mousedown",5],["mousemove",75],["mouseup",75]]){
          node.dispatchEvent(new MouseEvent(type,{bubbles:true,clientX:prev.left+dx,clientY:prev.top+5,buttons:1}));
        }
        if(name==="guided_graph"){
          click("btn-show-responsibility");
          return done(node.getBoundingClientRect().left!==prev.left && line.style.width!==width &&
            get("result-area").textContent.includes("责任")?"ok":"state");
        }
        click("loan");
        return done(node.getBoundingClientRect().left!==prev.left && line.getAttribute("x1")!==x && get("detail").textContent.includes("责任")?"ok":"state");
      }
      if(name==="notes"){
        set(get("title"),"错题记录");set(get("content"),"错因分析");click("saveBtn");await wait(300);
        get("recordsList").replaceChildren();click("refreshBtn");await wait(300);
        const list = get("recordsList").textContent;
        return done(list.includes("错题记录") && list.includes("错因分析")?"ok":"state");
      }
      if(name.endsWith("_notes")){
        set(get("note"),"错题记录");click("save");await wait(250);click("load");await wait(250);
        return done(get("items").textContent.includes("错题记录")?"ok":"state");
      }
      if(name==="explicit_quiz"){
        for(const id of ["btn-correct","btn-wrong"]){
          click(id);await wait(200);
          if(get("btn-next")?.getClientRects().length) click("btn-next");
          await wait(1600);
        }
        const score=get("final-score");
        if(!score?.getClientRects().length || !score.textContent.includes("2"))return done("count");
        click("btn-retry");
        return done(get("btn-correct").getClientRects().length?"ok":"state");
      }
      if (name==="court"){
        for(const role of ["法官","原告","被告"]){
          if (get("current-role-display").textContent!==role) return done("state");
          set(get("speech-input"),role+"发言");
          click("submit-speech");await wait(120);
          if (!get("history-log").textContent.includes(role+"发言")) return done("state");
        }
        return done(get("current-role-display").textContent==="法官"?"ok":"state");
      }
      if(name==="evidence"){
        const first=get("question-text").textContent;
        click("btn-direct");
        if(!first || !get("feedback-area").textContent) return done("state");
        click("btn-next");
        const changed=first!==get("question-text").textContent && !!get("question-text").textContent;
        click("btn-reset");
        return done(changed && first===get("question-text").textContent?"ok":"state");
      }
      if(name==="quiz" || name==="guided_quiz"){
        const first=get("question-text").textContent;
        for(let i=0;i<2;i++){
          click("btn-correct");
          if (!get("feedback-area").textContent) return done("state");
          await wait(1700);
        }
        if(!get("result-screen").getClientRects().length) return done("count");
        if(name==="guided_quiz" && !/20$/.test(get("final-score").textContent))return done("state");
        click("btn-retry");
        return done((get("current-score")||get("score-display")).textContent.endsWith("0") && get("question-text").textContent===first?"ok":"state");
      }
      if(name==="timeline"){
        for(const [d,n] of [["2026-11-02","较迟"],["2026-11-01","较早"]]){
          set(get("input-date"),d); set(get("input-event"),n); click("add-btn");
        }
        const list = get("timeline-container");
        if(list.querySelector("textarea").value!=="较早")return done("state");
        set(list.querySelector("textarea"),"修改后");
        const button=label=>[...list.querySelectorAll('button')].find(b=>b.textContent.includes(label));
        button("保存").click();
        button("删除").click();
        return done(list.querySelectorAll("textarea").length===1 && list.querySelector("textarea").value==="较迟"?"ok":"state");
      }
      const input = document.querySelector("[data-agent-input],#term");
      const submit = document.querySelector("[data-agent-submit],#explain");
      const output = document.querySelector("[data-agent-result],#result");
      if (input && submit && output) {
        set(input,"意思表示");submit.click();await wait(400);
        if((name==="report" || name.endsWith("_report"))){
          click(name==="report"?"btn_export":"export"); await wait(250);
        }
        return done((output.value||output.textContent).includes("预览示例")&&!submit.disabled?"ok":"state");
      }
      done("unsupported");
    } catch (_) {done("failed");}
  },{once:true});
}
