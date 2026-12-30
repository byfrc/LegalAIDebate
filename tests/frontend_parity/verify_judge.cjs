// Simulate the host actions in a blank Chromium page. No external provider.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const folder = path.resolve(__dirname,'../../dist/m47');
const spec = require('../../app/frontend/examples/debate-judge.json');
const files = Object.fromEntries(spec.workspace.files.map(f=>[f.path, f.content]));

async function exercise(browser) {
  const page=await browser.newPage({viewport:{width:1040,height:805}});
  const errors=[];
  page.on('pageerror', error=>errors.push(error.message));
  await page.route('**/*', route=>route.abort());
  await page.setContent(files['index.html']);
  await page.addStyleTag({content:files['styles.css']});
  await page.evaluate(()=>{
    window.calls=[];
    window.agentAction=async(id,payload)=>{
      calls.push({id,payload});
      if(id==='analyze'){
        await new Promise(resolve=>setTimeout(resolve,120));
        if(window.rejectNext)throw Error('服务暂不可用');
        return {preview:true,text:'正方更好。正方提出了可核查的成本比较，反方尚未解释如何弥补差额。'};
      }
      if(id==='save') return {record:window.saved={record_id:'1',data:payload.data}};
      if(id==='list') return {records:[window.saved]};
      if(id==='search')return {evidence:[{text:'资料片段'}]};
      if(id==='export')return {preview:true};
      throw Error('unexpected action');
    };
  });
  await page.addScriptTag({content:files['script.js']});
  const el=id=>page.locator('#'+id), click=id=>el(id).click();
  const [a,b,c,d]=await Promise.all(['pro','topic','con','analysis'].map(id=>el(id).boundingBox()));
  assert(a.x+a.width<=b.x && b.x+b.width<=c.x && d.y>a.y+a.height && d.y>c.y+c.height);
  assert(await page.locator('.side,.middle,.result').evaluateAll(panels =>
    panels.every(panel => getComputedStyle(panel).borderTopWidth === '0px')));
  const buttonBackground = () => el('analyze').evaluate(node => getComputedStyle(node).backgroundColor);
  const idle = await buttonBackground();
  await el('analyze').hover();
  assert.notEqual(await buttonBackground(), idle);
  await page.mouse.move(0,0);
  assert.equal(await buttonBackground(), idle);
  await click('analyze');
  assert.equal(await page.evaluate(()=>calls.length),0);
  assert.match(await el('status').innerText(),/填写/);
  await el('topic').fill('是否应推广公共自行车？');
  await el('pro').fill('正方论据甲');
  await el('con').fill('反方论据乙');
  await click('analyze');
  await el('con').fill('内容已变');
  await page.waitForFunction(()=>!document.querySelector('#analyze').disabled);
  assert.equal(await el('analysis').inputValue(),'');
  await page.evaluate(()=>window.rejectNext=true);
  await click('analyze');
  await page.waitForFunction(()=>!document.querySelector('#analyze').disabled);
  assert.match(await el('status').innerText(),/重试/);
  await page.evaluate(()=>window.rejectNext=false);
  await click('analyze');
  await page.waitForFunction(()=>!document.querySelector('#analyze').disabled);
  const request=await page.evaluate(()=>calls.at(-1).payload);
  assert.match(request.context,/公共自行车.*\n.*甲.*\n.*内容已变/);
  assert.match(request.prompt,/第一行.*正方更好.*反方更好.*双方相当.*原因/);
  assert.match(await el('analysis').inputValue(),/正方更好。.*成本比较/);
  fs.mkdirSync(folder,{recursive:true});
  await page.screenshot({path:path.join(folder,'judge-simulation.png'),fullPage:true});
  await page.locator('summary').click();
  await click('save');
  await el('pro').fill('另写');
  await click('load');
  await el('records').selectOption('1');
  assert.equal(await el('pro').inputValue(),'正方论据甲');
  await click('search');
  assert.match(await el('evidence').innerText(),/资料片段/);
  await click('export');
  assert.match(await page.evaluate(()=>calls.at(-1).payload.content),/正方更好/);
  for(const width of [320,390,620,660,830]){
    await page.setViewportSize({width,height:760});
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),width+'px overflow');
  }
  assert.deepEqual(errors,[]);
  console.log('PASS three columns, verdict below, empty and stale inputs, retry, request, result, save/load, search, export and narrow layout');
}
(async()=>{
  const browser=await chromium.launch(process.env.CHROME_BIN?{executablePath:process.env.CHROME_BIN}:{});
  try{await exercise(browser);}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
