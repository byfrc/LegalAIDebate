// Compare public protocol and observable behaviour against the installed release.
const {chromium} = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

// Controlled, deterministic transport events; no host account or backend needed.
async function checkTransport() {
  const calls = [], replies = [];
  const source = { postMessage(reply) { replies.push(reply); } };
  const frame = {isConnected:true, contentWindow:source, bridgeToken:"one"};
  const spec = {capabilities:[{id:"ai",kind:"generate_text"}]};
  const data = {channel:"agent-workspace-v1", bridgeToken:"one", requestId:"request",
    actionId:"ai", payload:{prompt:"问题"}};
  const event = {origin:"null", source, data};
  let active = true;
  const dispatch = (message, execute) => routeWorkspaceMessage(message, frame, spec, execute, () => active);
  async function execute(action, payload, id) {
    calls.push([action.kind, payload.prompt, id]);
    return {text:"测试"};
  }
  for(const bad of [{origin:"https://invalid.example"}, {source:{}},
                    {data:{...data,bridgeToken:"stale"}}, {data:{...data,channel:"unknown"}}]) {
    await dispatch({...event,...bad},execute);
  }
  active = false;
  await dispatch(event, execute);
  active = true;
  if(calls.length || replies.length)throw Error("untrusted message accepted");
  await Promise.all([dispatch(event,execute),dispatch(event,execute)]);
  if(calls.length!==1 || replies.length!==1 || replies[0].requestId!=="request" ||
     replies[0].result.text!=="测试" || replies[0].channel!=="agent-workspace-v1-response")throw Error("replay");
  for(const [requestId, payload] of [["img",{image_ids:["test"]}],["big",{prompt:"a".repeat(34001)}]]){
    await dispatch({...event,data:{...data,requestId,payload}},execute);
    if(replies.at(-1).ok || replies.at(-1).requestId!==requestId)throw Error("payload");
  }
  const circular = {};
  circular.self = circular;
  await dispatch({...event,data:{...data,requestId:"cycle",payload:circular}},execute);
  if(calls.length!==1 || replies.length!==4 || replies.at(-1).ok)throw Error("invalid payload");
  const slow = requestId=>dispatch({...event,data:{...data,requestId}},execute);
  const first = slow("switched");
  active = false;
  await first;
  active = true;
  const second = slow("removed");
  frame.isConnected = false;
  await second;
  frame.isConnected = true;
  const last = slow("expired");
  frame.bridgeToken = "two";
  await last;
  if(replies.length!==4)throw Error("stale response delivered");
  await dispatch({...event,data:{...data,bridgeToken:"two"}},execute);
  if(replies.length!==5 || replies.at(-1).bridgeToken!=="two")throw Error("new instance suppressed");

  const sheet = {entry_html:"<main>甲</main>",background_image_id:"test"};
  const target = {isConnected:true,bridgeToken:"a",srcdoc:""};
  await mountWorkspaceFrame(target,sheet,"preview",{readBackground(){
    target.bridgeToken="b";
    return new Blob(["sample"],{type:"image/png"});
  }});
  if(target.srcdoc)throw Error("late background result");
  await mountWorkspaceFrame(target,sheet,"preview",{readBackground(){
    throw Error("internal details");
  }});
  if(!target.srcdoc.includes("背景图片无法读取") || target.srcdoc.includes("internal details"))throw Error("background error");

  // A completed upload belongs to the submitting chat, even across a switch.
  const originalFetch = apiFetch;
  const chat = {id:"first",agent_config:{workspace:spec}};
  state.chats = [chat,{id:"second"}];
  state.active = chat.id;
  const sent = {id:"sent",url:"blob:fixture"};
  imageDrafts.chat.set(chat.id,[sent]);
  imageDrafts.chat.set("second",[{id:"other"}]);
  const requests = [];
  try {
    apiFetch = async (path, options) => {
      requests.push([path,options.method,options.body && JSON.parse(options.body)]);
      return Response.json({result:{text:"结果"}});
    };
    const pending = runBrowserAction(frame,chat,spec.capabilities[0],data.payload,()=>state.active===chat.id);
    imageDrafts.chat.get(chat.id).push({id:"later"});
    state.active = "second";
    await pending;
    if(requests.length!==2 || requests[0][0]!=="/conversations/first/workspace/actions" ||
       requests[0][2].image_ids.join()!=="sent" || requests[1][0]!=="/images/sent" ||
       requests[1][1]!=="DELETE" || imageDrafts.chat.get(chat.id).map(i=>i.id).join()!=="later" ||
       draftImages("chat").map(i=>i.id).join()!=="other")throw Error("cross-chat attachment cleanup");
  } finally {
    apiFetch = originalFetch;
  }
}

async function snapshot(browser, root, candidate = false) {
  const page = await browser.newPage();
  const errors = [];
  page.on("pageerror", e=>errors.push(e.message));
  await page.route("**/*", async route=>{
    const url = new URL(route.request().url());
    if(url.origin!=="http://127.0.0.1") return route.abort();
    if(url.pathname.startsWith("/api/")) return route.fulfill({status:401,body:"{}"});
    const file = path.resolve(root,"."+(url.pathname==="/"?"/index.html":url.pathname));
    if(!file.startsWith(root+path.sep)||!fs.existsSync(file))return route.abort();
    return route.fulfill({path:file});
  });
  await page.goto("http://127.0.0.1/");
  const value = await page.evaluate(async()=>{
    const actions = ["save_record","list_records","delete_record","generate_text","retrieve_knowledge","export_text"]
      .map((kind,i)=>({kind,id:"custom_"+i,label:kind}));
    const old = {entry_html:'<input id="term"><p id="status"></p>',styles_css:'p{color:red}',
      script_js:'const tricky="</script>";',actions};
    const modern = {files:workspaceFiles(old), capabilities:actions};
    const mixed = {...old,...modern,entry_html:"ignored",actions:[],styles_css:"ignored"};
    const before = JSON.stringify([old,modern,mixed]);
    const md = await getWorkspaceMarkdownSource();
    const docs = [];
    for(const w of [old,modern,mixed]) for(const mode of ["preview","live"]){
      const html = workspaceDocument(w,"fixed-token",mode,"data:image/png;base64,AA==",md);
      const bytes = new TextEncoder().encode(html);
      docs.push([...new Uint8Array(await crypto.subtle.digest("SHA-256",bytes))].join("."));
    }
    const frame = document.createElement("iframe");
    frame.sandbox = "allow-scripts";
    frame.className = "agent-generated-preview";
    frame.workspaceSpec = mixed;
    frame.bridgeToken = crypto.randomUUID();
    document.body.append(frame);
    const script = `(async()=>{
      const s=window.agentSDK;
      const out=document.querySelector("#status");
      const send=v=>parent.postMessage({testValue:v},"*");
      try{
        const a=await s.save_record("custom_0",{data:{title:"甲"}});
        const id=a.record.record_id;
        await s.save_record("custom_0",{data:{title:"乙"},record_id:id});
        const rows=await agentAction("custom_1");
        const del=await s.delete_record("custom_2",{record_id:id});
        const empty=await s.list_records("custom_1");
        const answer=await s.generate_text("custom_3",{prompt:"案例"});
        const refs=await s.retrieve_knowledge("custom_4",{query:"甲"});
        const file=await s.export_text("custom_5",{content:"全文",filename:"报告.txt"});
        const denied=[];
        for(const [k,p] of [["absent",{}],["custom_3",{prompt:"x".repeat(34001)}]]){
          try{await agentAction(k,p)}catch(e){denied.push(e.message)}
        }
        s.markdown(out,"**中文**");
        send([s.version,s.preview,rows.records.map(r=>r.data.title),del.deleted,empty.records.length,
          answer,refs,file,denied,out.querySelector("strong")?.textContent]);
      }catch(e){send(e.message)}
    })()`;
    const flow = new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>reject(Error("preview timeout")),4500);
      function receive(e){
        if(e.source!==frame.contentWindow || !e.data?.testValue)return;
        clearTimeout(timer);window.removeEventListener("message",receive);resolve(e.data.testValue);
      }
      window.addEventListener("message",receive);
    });
    await loadWorkspaceFrame(frame,{...old,script_js:script},"preview");
    const result=await flow;
    frame.remove();
    return {docs,result,unchanged:before===JSON.stringify([old,modern,mixed]),
      empty:workspaceCapabilities({...old,capabilities:[]}), fallback:workspaceFiles({...old,files:[]})};
  });
  if(candidate) await page.evaluate(checkTransport);
  await page.close();
  assert.deepEqual(errors,[]);
  assert.deepEqual(value.docs,[value.docs[0],value.docs[1],value.docs[0],value.docs[1],value.docs[0],value.docs[1]]);
  assert.notEqual(value.docs[0],value.docs[1]);
  assert.equal(value.unchanged,true);
  assert.deepEqual(value.empty,[]);
  assert.equal(value.fallback.length,3);
  assert.deepEqual(value.result.slice(0,5),[1,true,["乙"],true,0]);
  assert.equal(value.result[5].preview,true);
  assert.deepEqual(value.result[6].evidence,[]);
  assert.equal(value.result[7].content,"全文");
  assert.equal(value.result[8].length,2);
  assert.equal(value.result[9],"中文");
  return value;
}
(async()=>{
  const browser=await chromium.launch({channel:"chrome"});
  try{
    const old=await snapshot(browser,path.resolve(process.env.LEGACY_FRONTEND||path.join(process.env.HOME,"Applications/LegalAIDebate.app/Contents/Resources/frontend")));
    const current=await snapshot(browser,path.resolve("app/frontend"),true);
    assert.deepEqual(current,old);
    console.log("PASS v1.5.1 and current: 6 identical documents, file precedence, six actions, update/delete, denial, Markdown, stale frames, duplicate requests and background isolation");
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
