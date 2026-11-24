// File: browser_smoke.cjs
// Directory: specflow-reference/tests/
// Optional development test: needs Playwright + Chromium, Python, and Git.
const { chromium } = require('playwright');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const net = require('node:net');
const { spawn, execFileSync } = require('node:child_process');

(async () => {
  const here = path.resolve(__dirname, '..');
  const repo = fs.mkdtempSync(path.join(os.tmpdir(), 'specflow-browser-'));
  fs.cpSync(path.join(here, 'demo'), repo, { recursive: true });
  for (const args of [['init'], ['add', '.'], ['-c','user.name=Browser Test',
    '-c','user.email=test@invalid','-c','commit.gpgsign=false','commit','-m','baseline']]) {
    execFileSync('git', ['-c','core.hooksPath='+path.join(repo,'no-hooks'),...args], {cwd:repo,stdio:'pipe'});
  }
  const port = await new Promise(resolve => {
    const s=net.createServer();s.listen(0,'127.0.0.1',()=>{const p=s.address().port;s.close(()=>resolve(p));});
  });
  const child = spawn(process.env.PYTHON || 'python3', [path.join(here,'studio.py'),
    '--repo',repo,'--port',String(port)], {stdio:'pipe',detached:process.platform!=='win32'});
  let browser;
  try {
    browser=await chromium.launch({headless:true});
    const page=await browser.newPage({viewport:{width:1280,height:900}});
    const errors=[];page.on('pageerror',e=>errors.push(e.message));
    let reached=false;
    for(let i=0;i<50;i++){try{await page.goto('http://127.0.0.1:'+port+'/');reached=true;break;}
      catch{await new Promise(r=>setTimeout(r,100));}}
    if(!reached)throw Error('Demo server did not start');
    await page.waitForFunction(()=>document.getElementById('tasks').textContent.includes('No tasks'));
    await page.locator('#note').fill('<img src=x onerror="window.injected=1">A harmless test note');
    await page.locator('#save-note').click();
    await page.waitForFunction(()=>document.getElementById('inbox').textContent.includes('test note'));
    if(await page.locator('#inbox img').count())throw Error('Note rendered as HTML');
    await page.locator('#import').click();
    await page.getByRole('button',{name:'Generate packet',exact:true}).click();
    await page.waitForFunction(()=>document.getElementById('packet').value.includes('base_commit'));
    const raw=await page.locator('#packet').inputValue();
    const p=JSON.parse(raw.slice(raw.indexOf('\n\n')+2));
    const reply={task_id:p.task_id,revision:p.revision,base_commit:p.base_commit,changes:[{
      path:'greeting.py',expected_sha256:p.files['greeting.py'].sha256,
      content:'def greeting(name="friend"):\n    return f"Hello, {name.strip()}!"\n'}]};
    await page.locator('#reply').fill(JSON.stringify(reply));await page.locator('#submit').click();
    await page.waitForFunction(()=>document.getElementById('selected').textContent.includes('REVIEW'),null,{timeout:30000});
    await page.locator('#diff').click();
    await page.waitForFunction(()=>document.getElementById('review-diff').value.includes('name.strip()'));
    await page.locator('#accept').click();
    await page.waitForFunction(()=>document.getElementById('selected').textContent.includes('ACCEPTED'));
    await page.getByRole('button',{name:'Copy this version',exact:true}).click();
    await page.waitForFunction(()=>document.getElementById('message').textContent.includes('Recovery copy'));
    await page.setViewportSize({width:390,height:844});
    if(await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth))throw Error('Mobile horizontal overflow');
    if(errors.length)throw Error(errors.join('\n'));
    console.log('Browser smoke passed: task import, packet, verification, review, acceptance, readable recovery, inert text, mobile width.');
  } finally {
    if(browser)await browser.close();
    if(process.platform==='win32')execFileSync('taskkill',['/PID',String(child.pid),'/T','/F']);
    else {try{process.kill(-child.pid,'SIGTERM');}catch{}}
    // Retain the disposable directory for failure diagnosis; no source cleanup.
    console.log('Disposable test repository:',repo);
  }
})().catch(e=>{console.error(e);process.exitCode=1;});
