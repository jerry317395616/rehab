/* Real browser, synthetic patient/API only. No clinical or network services. */
const http = require('node:http');
const fs = require('node:fs');
const assert = require('node:assert/strict');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const script = fs.readFileSync('rehab/public/js/patient_portal.js');
let dashboardCalls = 0, mode = 'ok', held = null;
let current = {as_of:'2026-10-27 14:00:00', timezone:'Asia/Shanghai', profile:null,
  sources:{treatments:{available:true,count:1}}, progress:{Scheduled:1},
  today:[{kind:'treatments',record:{therapy_type:'TEST 合成安排',starts_at:'2026-10-27 14:30:00',ends_at:'2026-10-27 15:00:00',status:'Scheduled'}}]};
const patient = {name:'TEST_ACCESS',patient_name:'TEST 本人',company:'TEST 医院',status:'Active',expires_on:'2026-12-31',care_contact_name:'TEST 团队'};
const server=http.createServer((req,res)=>{
 if(req.url==='/'){res.setHeader('Content-Type','text/html');return res.end('<!doctype html><meta name="csrf-token" content="TEST"><main id="rehab-patient" data-authenticated="true"></main><script src="/fixture.js"></script>');}
 if(req.url==='/fixture.js'){res.setHeader('Content-Type','text/javascript; charset=utf-8');return res.end(script);}
 if(!req.url.startsWith('/api/method/rehab.patient_portal_api.')){res.writeHead(404);return res.end();}
 const method=req.url.split('.').pop();req.resume();req.on('end',()=>{
  const answer=(status,message)=>{if(res.destroyed)return;res.writeHead(status,{'Content-Type':'application/json'});res.end(JSON.stringify(message));};
  if(method==='get_portal')return answer(200,{message:{accesses:mode==='revoked'?[]:[patient],unavailable_accesses:[],has_more:false}});
  if(method==='get_dashboard'){dashboardCalls++;if(mode==='hold'){held=()=>answer(200,{message:current});return;}if(mode==='revoked')return answer(403,{exc_type:'PermissionError'});if(mode==='failed')return answer(500,{exc_type:'Error'});return answer(200,{message:current});}
  if(method==='get_messages')return answer(200,{message:{messages:[],has_more:false}});
  answer(404,{});
 });
});
function response(page,method){return page.waitForResponse(r=>r.url().endsWith('.'+method),{timeout:10000});}
(async()=>{let browser;try{
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 browser=await chromium.launch({executablePath:process.env.REHAB_TEST_BROWSER,headless:true,args:process.env.REHAB_TEST_NO_SANDBOX?['--no-sandbox']:[]});
 const page=await browser.newPage({viewport:{width:390,height:844},timezoneId:'America/Los_Angeles'});
 page.on('pageerror',error=>console.error('BROWSER ERROR:',error.message));
 await page.clock.install({time:new Date('2026-10-27T00:00:00Z')});
 await page.goto('http://127.0.0.1:'+server.address().port+'/');
 try{await page.getByRole('button',{name:'进入本人康复服务'}).click({timeout:5000});}catch(e){console.error('SYNTHETIC PAGE:',await page.locator('body').innerText());throw e;}
 await page.getByText('当前可读安排中有 1 项治疗将在一小时内开始',{exact:false}).waitFor();
 assert((await page.locator('body').innerText()).includes('不代表已向手机推送通知'));
 console.log('PASS hospital-time reminder independent of phone time zone');
 current={...current,as_of:'2026-10-27 14:31:00',today:[]};let r=response(page,'get_dashboard');await page.clock.fastForward(20000);await r;
 await page.getByText('当前可读资料中没有今日待办。').waitFor();assert.equal(dashboardCalls,2);
 console.log('PASS foreground automatic refresh updates current data');
 await page.evaluate(()=>{Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});document.dispatchEvent(new Event('visibilitychange'));});
 await page.clock.fastForward(60000);assert.equal(dashboardCalls,2);
 r=response(page,'get_dashboard');await page.evaluate(()=>{Object.defineProperty(document,'hidden',{configurable:true,get:()=>false});document.dispatchEvent(new Event('visibilitychange'));});await r;
 console.log('PASS hidden page pauses and visibility resumes');
 mode='failed';r=response(page,'get_dashboard');await page.getByRole('button',{name:'立即刷新待办'}).click();await r;await page.getByText('暂时无法更新今日待办',{exact:false}).waitFor();
 assert.equal(await page.getByText('当前可读资料中没有今日待办。').count(),0);const failedCalls=dashboardCalls;await page.clock.fastForward(39999);assert.equal(dashboardCalls,failedCalls);r=response(page,'get_dashboard');await page.clock.fastForward(1);await r;assert.equal(dashboardCalls,failedCalls+1);
 mode='ok';r=response(page,'get_dashboard');await page.getByRole('button',{name:'立即重试'}).click();await r;await page.getByText('当前可读资料中没有今日待办。').waitFor();
 console.log('PASS failure hides stale data, backs off and retries recover');
 mode='hold';await page.getByRole('button',{name:'立即刷新待办'}).click();await new Promise(resolve=>{const t=setInterval(()=>{if(held){clearInterval(t);resolve();}},5);});
 await page.getByRole('button',{name:'团队留言'}).click();await page.getByLabel('给康复团队的留言').fill('TEST 未发送草稿');held();await page.waitForTimeout(20);
 assert.equal(await page.getByLabel('给康复团队的留言').inputValue(),'TEST 未发送草稿');
 console.log('PASS leaving home aborts refresh and preserves another view draft');
 mode='ok';await page.getByRole('button',{name:'今日与进度'}).click();await page.getByRole('button',{name:'立即刷新待办'}).waitFor();
 mode='revoked';r=response(page,'get_dashboard');await page.getByRole('button',{name:'立即刷新待办'}).click();await r;await page.getByText('当前没有可用授权',{exact:false}).waitFor();
 assert.equal(await page.getByText('TEST 本人',{exact:false}).count(),0);assert.equal(await page.getByText('TEST 合成安排',{exact:false}).count(),0);
 console.log('PASS lost authorization clears patient data');
 await page.close();
}finally{if(browser)await browser.close();await new Promise(r=>server.close(r));}})().catch(e=>{console.error(e);process.exitCode=1;});
