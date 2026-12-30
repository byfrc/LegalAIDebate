const { chromium } = require("playwright");
const assert = require("node:assert/strict");

async function run(browser) {
  const page = await browser.newPage({viewport: {width: 1400, height: 900}});
  page.setDefaultTimeout(6000);
  const get = id => page.locator("#" + id);
  const click = id => get(id).click();
  const frame = page.frameLocator("#studioCanvas iframe");
  const field = id => frame.locator("#" + id);
  const ready = () => page.waitForFunction(() => !agentEditor.busy);
  const errors = [];
  let declined = 0;
  page.on("dialog", dialog => {
    if (dialog.message().includes("再调用一次")) {
      declined++;
      return dialog.dismiss();
    }
    return dialog.accept();
  });
  page.on("pageerror", e => { if (e.message !== "intentional") errors.push(e.message); });
  async function build(text) {
    await get("agentBuildPrompt").fill("自定义教学工作台，" + text);
    await click("studioDirect");
  }
  async function repair(phase, line) {
    await ready();
    const status = await get("agentBuildStatus").textContent();
    assert.ok(status.includes("script.js · 第 " + line + " 行"), status);
    assert.ok(status.includes(phase));
    assert.ok(!status.includes("intentional"));
    assert.equal(await get("studioDirect").textContent(), "修复交互脚本");
    await click("studioDirect");
    await ready();
  }
  await page.goto("http://127.0.0.1:" + Number(process.argv[2]));
  await get("loginUsername").fill("workbench");
  await get("loginPassword").fill("student-password");
  await click("loginBtn");
  await click("myAgentsBtn");
  assert.match(await page.title(), /v1\.5\.1/);
  await click("newAgentBtn");
  await get("studioBudget").selectOption("default");
  await build("案件时间轴，新增事件、排序、编辑和删除");
  await ready();
  assert.ok(await get("trialInput").isEnabled());
  assert.ok(await get("studioPublish").isDisabled());
  await repair("script.syntax_error", 1);
  const unordered = await page.evaluate(async () => {
    const workspace = structuredClone(agentEditor.workspace);
    const script = workspace.files.find(f=>f.path==="script.js");
    script.content = script.content.replace("events.sort", "false && events.sort");
    return checkStudioPage({spec:{workspace},requirement_checks:[{request:"时间轴编辑删除"}]},
      null, new AbortController().signal, true);
  });
  assert.equal(unordered.probe,"order");
  const rows = frame.locator("li");
  async function add(date, name) {
    await field("date").fill(date);
    await field("event").fill(name);
    await field("save").click();
  }
  await add("2025-05-04", "乙");
  await add("2025-05-03", "甲");
  assert.match(await rows.first().textContent(), /甲/);
  await rows.first().getByText("编辑").click();
  await add("2025-05-05", "丙");
  assert.match(await rows.last().textContent(), /丙/);
  await rows.first().getByText("删除").click();
  assert.equal(await rows.count(), 1);

  // Hold the request at the browser boundary until the cancellation is visible.
  let resume;
  const pending = new Promise(resolve => { resume = resolve; });
  await page.route("**/teaching/page", async route => {
    await pending;
    await route.abort().catch(() => {});
  }, {times:1});
  const started = page.waitForRequest("**/teaching/page");
  await build("重新设计时间轴");
  await started;
  await click("cancelAgentBuildBtn");
  resume();
  await ready();
  assert.match(await get("agentBuildStatus").textContent(), /已取消/);
  assert.equal(await rows.count(), 1);

  await build("民法概念讲解");
  await ready();
  assert.equal(await rows.count(), 1);
  await repair("runtime.script", 3);
  await field("term").fill("意思表示");
  // Chrome can hit the parent iframe until the replacement preview is painted.
  // Verify pointer delivery in the child before sending the single real click.
  for (let i = 0; i < 10; i++) {
    await field("explain").hover({position:{x:8 + i % 2, y:8}});
    if (await field("explain").evaluate(button => button.matches(":hover"))) break;
  }
  assert.ok(await field("explain").evaluate(button => button.matches(":hover")));
  await field("explain").click();
  await frame.getByText("预览模拟", {exact:true}).waitFor();
  assert.match(await field("result").inputValue(), /预览示例/);
  await click("studioUndo");
  await field("date").waitFor();
  await click("studioRedo");
  await field("term").waitFor();
  await page.setViewportSize({width:390, height:800});
  await page.locator("#studioTabs [data-panel=preview]").click();
  assert.ok(await field("term").evaluate(input => {
    const doc = input.ownerDocument;
    return doc.documentElement.scrollWidth <= doc.defaultView.innerWidth + 1 &&
      input.getBoundingClientRect().top < doc.getElementById("result").getBoundingClientRect().top;
  }));
  const blocked = await page.evaluate(async () => {
    const workspace = structuredClone(agentEditor.workspace);
    workspace.files.find(f => f.path === "index.html").content =
      '<input id="term"><button disabled>讲解</button><textarea readonly></textarea>';
    workspace.files.find(f => f.path === "script.js").content = "void 0;";
    return checkStudioPage({spec:{workspace}}, null, new AbortController().signal, true);
  });
  assert.equal(blocked.code, "runtime.control");
  await page.setViewportSize({width:1400,height:900});
  await page.locator('#studioTabs [data-panel=preview]').click();
  await require("./studio_delivery.cjs")(page);
  const rounds = [];
  page.on("request", req => {
    if (req.url().endsWith("/teaching/page")) rounds.push(req.postDataJSON().repair_round);
  });
  await get("studioBudget").selectOption("ask");
  await build("多轮验证");
  await ready();
  assert.equal(declined,1);
  assert.deepEqual(rounds.splice(0),[0]);
  await get("studioBudget").selectOption("1");
  await build("多轮验证");
  await ready();
  assert.deepEqual(rounds.splice(0),[0,1]);
  assert.match(await get("agentBuildStatus").textContent(),/runtime.script/);
  await get("studioBudget").selectOption("3");
  await build("多轮验证");
  await ready();
  assert.deepEqual(rounds,[0,1,2,3]);
  assert.match(await get("agentBuildStatus").textContent(), /未满足/);
  assert.ok(await get("studioPublish").isDisabled());
  const board = get("deliveryBoard");
  await board.locator("article").filter({hasText:"补充轮数控件"}).getByText("移除").click();
  assert.ok(await get("studioPublish").isEnabled());
  await board.getByText("试用工作台",{exact:true}).click();
  await field("term").waitFor();
  const checks = await page.evaluate(async () => {
    const base = structuredClone(agentEditor.workspace);
    const script = base.files.find(f=>f.path==="script.js");
    const original = script.content;
    const results = [];
    for (const code of [
      original.replace("button.disabled = true;", ""),
      original.replace(".value = r.text", ".value = ''"),
      original.replace("catch {", "catch { document.getElementById('term').value='';"),
      original.replace("window.agentAction", "window.agentSDK.generate_text")
    ]) {
      script.content = code;
      const issue = await checkStudioPage({spec:{workspace:base}}, null, new AbortController().signal, true);
      results.push(issue?.probe || "ok");
    }
    return results;
  });
  assert.deepEqual(checks,["duplicate","result","retain","ok"]);
  console.log("PASS static + runtime + empty-input repair budget and interaction assertions");
  rounds.length = 0;
  await build("多轮验证，重复失败");
  await ready();
  assert.deepEqual(rounds.splice(0),[0,1,2]);
  assert.match(await get("agentBuildStatus").textContent(),/同一问题/);
  await require("./workspace_sdk.cjs")(page);
  assert.deepEqual(errors, []);
  console.log("PASS timeline, file retry, cancel, runtime recovery, civil preview, history, mobile, disabled action");
}

(async () => {
  const browser = await chromium.launch({channel:process.env.CHROME_CHANNEL || "chrome",headless:true});
  try { await run(browser); } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
