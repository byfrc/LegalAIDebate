// Replay the same pages in the installed or working-tree runtime using Chrome.
const {chromium} = require("playwright");
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");

(async()=>{
  const browser = await chromium.launch({channel:"chrome"});
  const candidate = process.argv.includes("--candidate");
  const root = path.resolve(candidate ? "app/frontend" :
    process.env.LEGACY_FRONTEND || path.join(process.env.HOME, "Applications/LegalAIDebate.app/Contents/Resources/frontend"));
  const rows = [];
  const folder = process.env.LAD_REPLAY === "1" ? "dist/m13/" : "dist/m12/";
  try {
    const tab = await browser.newPage({viewport:{width:1120,height:800}});
    await tab.route("**/*", async route=>{
      const url = new URL(route.request().url());
      if (url.origin !== "http://127.0.0.1") return route.abort();
      if(url.pathname.startsWith("/api/"))return route.fulfill({status:401,body:"{}"});
      const file=path.resolve(root, "."+(url.pathname==="/"?"/index.html":url.pathname));
      if (!file.startsWith(root+path.sep) || !fs.existsSync(file))return route.abort();
      await route.fulfill({path:file});
    });
    await tab.goto("http://127.0.0.1/");
    assert.match(await tab.title(),/v1\.5\.1/);
    await tab.addScriptTag({path:path.join(__dirname,'audit.js')});
    const files=fs.readdirSync(folder+"model").filter(f=>/^[a-z_0-9]+\.json$/.test(f)).sort();
    assert(files.length);
    for (const f of files) {
      const name=f.slice(0,-5);
      const spec=JSON.parse(fs.readFileSync(folder+"model/"+f));
      const value=await tab.evaluate(([page,key])=>auditWorkspace(page,key),[spec,name]);
      rows.push(name+" "+value);
      console.log(rows.at(-1));
    }
    const output = candidate ? 'preview-candidate.txt' : 'preview-chrome.txt';
    fs.writeFileSync(folder+output,rows.join('\n')+'\n');
    if(process.argv.includes('--compare')){
      if(candidate) assert.deepEqual(rows,fs.readFileSync(folder+'preview-chrome.txt','utf8').trim().split(/\r?\n/));
      const other=fs.readFileSync(folder+'preview-macos.txt','utf8').trim().split(/\r?\n/);
      assert.deepEqual(rows,other);
    }
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1});
