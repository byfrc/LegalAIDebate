// Fixture driver only. Never inject exercise() into imported user content.
const frame = document.querySelector("iframe");

// This function is serialized into the fixed fixture frame only, never a user package.
async function exercise(key,local,recovery) {
  const send = value => parent.postMessage({channel:"lab-report",bridgeToken,value},"*");
  const click = id => document.getElementById(id).click();
  const pause = ms => new Promise(resolve=>setTimeout(resolve,ms));
  try {
    if (key==="actions") {
      if (Number.isInteger(recovery)) {
        const list=async()=> (await window.agentSDK.list_records("op1")).records.map(r=>r.data.title).sort();
        const expected=Array.from({length:recovery},(_,i)=>"row-"+i);
        if(JSON.stringify(await list())!==JSON.stringify(expected)) throw Error("mismatch");
        if(recovery<10){
          expected.push("row-"+recovery);
          await window.agentSDK.save_record("op0",{data:{title:"row-"+recovery}});
          if(JSON.stringify(await list())!==JSON.stringify(expected))throw Error("write");
        }
        send("actions-ok");
        return;
      }
      if (!getComputedStyle(document.body).backgroundImage.includes("data:image/")) throw Error("background");
      const input = document.querySelector("#term");
      if (window.agentSDK.preview) {
        input.value = "试填内容";
        await pause(250);
        if (getComputedStyle(document.querySelector("main")).borderLeftWidth !== "4px" ||
            input.value !== "试填内容") throw Error("style");
        input.value = "意思表示";
      }
      await document.querySelector("#go").onclick();
      const ok = document.querySelector("#out strong") && document.querySelector("#term").value==="意思表示";
      send(ok ? "actions-ok" : "failed");
    } else if (key==="quiz" || key==="edited") {
      for (const want of [3,0]) {
        for (const id of ["direct","indirect","direct"]) {
          click("btn-"+(want ? id : id==="direct" ? "indirect" : "direct"));
          await pause(300); click("btn-next"); await pause(180);
        }
        if (!document.getElementById("score-display").textContent.includes(want+" / 3")) throw Error();
        await pause(650); click("btn-retry");
      }
      send(document.getElementById("current-step-num").textContent==="1" ? "quiz-ok" : "failed");
    } else {
      click("sample");
      click("grade");
      for (let n=0;n<(local?1500:80) && document.querySelector("#grade").disabled;n++) await pause(100);
      const expected = window.agentSDK.preview ? "预览示例" : "本地验证响应";
      const raw = document.querySelector("#raw").value;
      const real = local && !window.agentSDK.preview;
      const valid = real ? raw.trim().length>0 && !raw.includes(expected) : raw.includes(expected);
      send(valid ? "civil-ok" : "failed");
    }
  } catch (_) { send("failed"); }
}
async function start() {
  const host = await desktopWorkspace(frame);
  const {job} = host;
  const {page:current, mode} = job;
  window.addEventListener("message", e => {
    if (e.source === frame.contentWindow && e.origin === "null" && frame.bridgeToken &&
        e.data?.bridgeToken === frame.bridgeToken && e.data.channel === "lab-report") {
      host.report(e.data.value);
    }
  });
  if (job.key.startsWith("audit_")) {
    if(mode!=="preview")throw Error("preview only");
    return host.report(await auditWorkspace(current,job.key.slice(6)));
  }
  if (job.key === "actions" && mode==="preview") {
    const broken = {...current, script_js:"throw Error('fixture');"};
    const check = page=>checkStudioPage({spec:{workspace:page}},null,new AbortController().signal);
    const problem = await check(broken);
    const fixed = {...broken,script_js:current.script_js};
    if (problem?.code !== "runtime.script" || await check(fixed)) throw Error("probe");
    await host.report("repair-ok");
  }
  frame.onload = () => {
    if (mode==="preview") {
      const css = workspaceFile(current,"styles.css")+" main { border-left:4px solid teal }";
      const files = workspaceFiles(current).map(f => f.path==="styles.css" ? {...f, content:css} : f);
      updateWorkspaceStyle(frame, {...current, files});
    }
  };
  return host.mount(doc => {
    if (!job.auto) return doc;
    const args = [job.key, job.local, job.recovery].map(value=>JSON.stringify(value)).join(",");
    return doc.replace(/<\/body><\/html>$/,()=>"<script>("+exercise.toString()+")("+args+")<\/script></body></html>");
  });
}
start().catch(error=>console.error(error.message));
