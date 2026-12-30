const assert = require("node:assert/strict");
module.exports = async function verifySDK(page) {
  const requests = [];
  page.on("request", r => { if (r.url().endsWith("/workspace/actions")) requests.push(r.postDataJSON().action_id); });
  for (const mode of ["preview","live"]) {
    const selector = await page.evaluate(async mode => {
      const workspace = {
        actions:["generate_text","retrieve_knowledge","save_record","list_records","delete_record","export_text"]
          .map((kind,i)=>({id:"op"+i,kind,label:kind})),
        data_fields:[{key:"title",label:"标题"}],
        entry_html:'<input id="title" value="案件"><button>保存</button><p></p><div id="out"></div>'
      };
      let frame;
      if (mode === "live") {
        const post = async (url,body) => {
          const res = await apiFetch(url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
          if (!res.ok) throw Error(await res.text());
          return res.json();
        };
        const agent = await post("/agents",{name:"SDK",workspace,publish:true});
        const chat = await post("/conversations",{agent_id:agent.agent_id});
        state.active = chat.conversation_id;
        state.chats.push({id:state.active,agent_config:{workspace}});
        frame = document.querySelector("#agentWorkspaceFrame");
        frame.workspaceChatId = state.active;
      } else {
        frame = document.createElement("iframe");
        frame.className = "agent-generated-preview";
        frame.id = "sdk-test";
        frame.sandbox = "allow-scripts";
        document.body.append(frame);
      }
      frame.workspaceSpec = workspace;
      frame.bridgeToken = crypto.randomUUID();
      await loadWorkspaceFrame(frame,workspace,mode);
      return "#"+frame.id;
    }, mode);
    const frame = await page.locator(selector).elementHandle().then(el=>el.contentFrame());
    await frame.waitForFunction(()=>!!window.agentSDK);
    const result = await frame.evaluate(async()=>{
      const s = window.agentSDK;
      let denied=0;
      for (const fn of [()=>s.generate_text("op2",{}),()=>s.action("unknown")]) {
        try { await fn(); } catch { denied++; }
      }
      const button=document.querySelector("button"), status=document.querySelector("p");
      let calls=0;
      const task=async()=>{calls++; throw Error("测试异常");};
      button.disabled=true;
      await s.run(button,status,task);
      if (calls || !button.disabled) throw Error("run must skip a disabled control");
      button.disabled=false;
      await Promise.all([s.run(button,status,task),s.run(button,status,task)]);
      const record = await s.save_record("op2",{data:s.values()});
      const list = await s.list_records("op3");
      await s.delete_record("op4",{record_id:record.record.record_id});
      const after = await s.list_records("op3");
      const search = await s.retrieve_knowledge("op1",{query:"测试"});
      const reply = await s.generate_text("op0",{prompt:"测试",use_rag:false});
      const exported = await s.export_text("op5",{content:"正文",filename:"test.md"});
      const out=document.querySelector("#out");
      s.markdown(out,"**正文**");
      return [denied,calls,button.disabled,status.textContent.includes("重试"),list.records[0].data.title,
        after.records.length,search.evidence.length,!!reply.text,reply.preview,s.preview,exported.content,!!out.querySelector("strong")];
    });
    assert.deepEqual(result,[2,1,false,true,"案件",0,0,true,mode==="preview",mode==="preview","正文",true]);
    assert.equal(requests.length, mode==="preview"?0:7);
  }
  console.log("PASS SDK preview and authenticated live actions");
};
