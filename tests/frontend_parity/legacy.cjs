// Replay re-exported workspace bytes with the original v1.5.1 renderer.
const {chromium} = require("playwright");
const assert = require('node:assert/strict');
const fs = require("node:fs");
(async()=>{
  const browser = await chromium.launch({channel:'chrome'});
  try {
    for(const [platform, root] of Object.entries(JSON.parse(process.env.LEGACY_ROOTS))) {
      const page = await browser.newPage({viewport:{width:390,height:780}});
      page.on("pageerror", e=>console.error(e.message));
      await page.route('http://127.0.0.1/**', async route=>{
        const path = new URL(route.request().url()).pathname;
        if(path.startsWith('/api/')) return route.fulfill({status:401,body:'{}'});
        if(path.includes('..'))return route.abort();
        const file=root+(path==='/'?'/index.html':path);
        if(!fs.existsSync(file))return route.abort();
        await route.fulfill({path:file});
      });
      await page.goto('http://127.0.0.1/');
      await page.evaluate(async page=>{
        const el=document.createElement('iframe');
        el.id='fixture'; el.sandbox='allow-scripts'; el.bridgeToken=crypto.randomUUID();
        el.style='position:fixed;inset:0;width:390px;height:780px;z-index:999999;border:0';
        document.body.append(el);
        await loadWorkspaceFrame(el,page,'live');
      }, JSON.parse(fs.readFileSync(process.env.LAD_LAB)).pages.received.page);
      const frame=page.frameLocator('#fixture');
      await frame.locator("#material-card").filter({hasText:/材料一/}).waitFor({timeout:3000});
      const click=id=>frame.locator('#btn-'+id).click({timeout:4000});
      for(const expected of [3,0]){
        for(const opt of ['direct','indirect','direct']){
          await click(expected ? opt : opt==='direct'?'indirect':'direct');
          await click('next');
        }
        assert.match(await frame.locator('#score-display').innerText(),new RegExp(expected+' / 3'));
        await click('retry');
        assert.equal(await frame.locator('#current-step-num').innerText(),'1');
      }
      console.log('PASS Chrome / '+platform+' frontend: 390px, 3/3, 0/3, retry');
      await page.close();
    }
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
