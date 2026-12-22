import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { readFile, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { setTimeout as wait } from 'node:timers/promises';

const [state, evidence] = process.argv.slice(2);
const fixture = JSON.parse(await readFile(join(state, 'fixture.json'), 'utf8'));
assert.match(fixture.namespace, /^a507r3_[a-f0-9]{12}$/);
assert.equal(fixture.host, '127.0.0.1');
assert(fixture.port >= 29000 && fixture.port < 29100);
const origin = `http://127.0.0.1:${fixture.port}`;
const profile = join(state, 'browser-profile');
const chrome = spawn('C:/Program Files/Google/Chrome/Application/chrome.exe', [
  '--headless=new', '--no-first-run', '--no-default-browser-check', '--disable-gpu',
  '--disable-background-networking', '--disable-component-update', '--disable-sync',
  '--metrics-recording-only', '--disable-breakpad',
  '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1',
  '--remote-debugging-address=127.0.0.1', '--remote-debugging-port=0',
  '--user-data-dir=' + profile, 'about:blank',
], { stdio: 'ignore', windowsHide: true });

async function until(fn, label, timeout=30000) {
  const end = Date.now()+timeout;
  while (Date.now()<end) {
    try { const result=await fn(); if (result) return result; } catch {}
    await wait(100);
  }
  throw new Error('timeout: '+label);
}
let socket, cdp;
const result = {checks: [], requests: []};
try {
  const devtools = await until(async () => {
    const port=(await readFile(join(profile, 'DevToolsActivePort'), 'utf8')).split(/\r?\n/)[0];
    return /^\d+$/.test(port) && `http://127.0.0.1:${port}`;
  }, 'DevTools local port');
  const targets=await (await fetch(devtools+'/json/list')).json();
  socket=new WebSocket(targets.find(t=>t.type==='page').webSocketDebuggerUrl);
  await new Promise((resolve,reject)=>{
    socket.addEventListener('open', resolve, {once:true});
    socket.addEventListener('error', reject, {once:true});
  });
  let id=0;
  const pending=new Map();
  socket.addEventListener('message',({data})=>{
    const message=JSON.parse(data);
    if(message.id && pending.has(message.id)){
      const {resolve,reject}=pending.get(message.id);
      pending.delete(message.id);
      message.error?reject(new Error(message.error.message)):resolve(message.result);
    } else if (message.method==='Network.responseReceived') {
      const url=new URL(message.params.response.url);
      if(url.origin===origin && url.pathname==='/practice/history/'){
        result.requests.push({path:url.pathname,page:url.searchParams.get('page'),section:url.searchParams.get('section'),
          status:message.params.response.status});
      }
    }
  });
  cdp=(method,params={})=>new Promise((resolve,reject)=>{
    const current=++id;
    pending.set(current,{resolve,reject});
    socket.send(JSON.stringify({id:current,method,params}));
  });
  const js=async expression=>{
    const response=await cdp('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true,userGesture:true});
    assert(!response.exceptionDetails,'browser evaluation failed');
    return response.result.value;
  };
  const rows=()=>js("Array.from(document.querySelectorAll('[data-practice-list] [data-record]'), el=>el.dataset.record)");
  const next=()=>js("(() => {const e=document.querySelector('[data-practice-list] [data-next], [data-practice-list] [data-more] a'); if(!e)return false; e.scrollIntoView({block:'end'});e.click();return true;})()");
  let navigation=0;
  const open=async()=>{
    const url=origin+'/practice/history/?probe='+ ++navigation;
    await cdp('Page.navigate',{url});
    await until(()=>js(`location.href===${JSON.stringify(url)} && document.readyState==='complete' && !!document.querySelector('[data-practice-list]')`),'history');
  };
  const shot=async name=>{
    const image=await cdp('Page.captureScreenshot',{format:'png'});
    await writeFile(join(evidence,name),Buffer.from(image.data,'base64'));
  };
  await cdp('Network.enable');
  await cdp('Page.enable');
  await cdp('Emulation.setDeviceMetricsOverride',{width:1000,height:500,deviceScaleFactor:1,mobile:false});
  await cdp('Network.setCookie',{name:'sessionid',value:fixture.actors[0].session,url:origin});
  await cdp('Network.setCookie',{name:'csrftoken',value:fixture.actors[0].csrf,url:origin});
  await open();
  const first=await rows();
  assert.equal(first.length,20);
  result.checks.push({first_page:first.length});
  await next();
  await until(async()=>(await rows()).length>=40,'scroll continuation');
  const second=await rows();
  assert(second.length===40 || second.length===46);
  assert.deepEqual(second.slice(0,20),first);
  if(second.length===40) await next();
  await until(async()=>(await rows()).length===46,'final partial page');
  const all=await rows();
  assert.equal(new Set(all).size,46);
  assert(!await js("Boolean(document.querySelector('[data-practice-list] [data-next], [data-practice-list] [data-more] a'))"));
  result.checks.push({loaded_unique:all.length});
  await shot('browser-complete.png');
  await open();
  await js("document.getElementById('main').scrollTop=0");
  assert.equal((await rows()).length,20);
  // The parent inserts one genuine completed attempt while the browser
  // holds its signed, now stale first-page boundary.
  await writeFile(join(state,'browser-insert-request'),'ready',{flag:'wx'});
  await until(async()=>await readFile(join(state,'browser-insert-done'),'utf8'),'concurrent insert');
  await next();
  await until(()=>js("Boolean(document.querySelector('[data-practice-list] [data-refresh]'))"),'stale boundary refresh');
  assert.equal((await rows()).length,20);
  result.checks.push({stale_boundary_refresh:true, rows_unchanged:true});
  await shot('browser-stale.png');
  await next();
  await until(async()=>{const current=await rows();return current.length===20 && current[0]!==first[0]},'fresh first page');
  result.checks.push({refresh_first_page:true});
  assert(result.requests.some(r=>r.section==='rows' && r.status===404),'real stale fragment 404 absent');
  result.pass=true;
} catch (error) {
  result.pass=false;
  result.error=String(error.message);
} finally {
  await writeFile(join(evidence,'browser-result.json'),JSON.stringify(result,null,2),{flag:'wx'});
  if(cdp) {
    try { await Promise.race([cdp('Browser.close'),wait(1500)]); } catch {}
  }
  socket?.close();
  if(chrome.exitCode===null) {
    await Promise.race([new Promise(resolve=>chrome.once('exit',resolve)),wait(3000)]);
    if(chrome.exitCode===null) chrome.kill();
  }
}
process.exit(result.pass?0:1);
