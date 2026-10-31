/* Browser verification with synthetic data only; no hospital network or writes. */
const http = require('node:http');
const fs = require('node:fs');
const assert = require('node:assert/strict');
const {chromium} = require('playwright');
const scripts = Object.fromEntries(['clinical','patient_center'].map(n=>[n,fs.readFileSync(`rehab/public/js/${n}.js`)]));
const html = `<!doctype html><meta charset="utf-8"><main id="root"></main>
<script>
window.frappe={boot:{user_info:{}},session:{user:'tester'},route_options:null,
 get_route:()=>[],set_route:(page,patient,tab)=>{if(page==='rehab-patients'&&window.app){window.app.tab=tab;window.app.renderTabs();window.app.renderTab()}},new_doc:(doctype,values)=>{window.openedOrder={doctype,values}},
 ui:{make_app_page:({parent,title})=>{let body=document.createElement('section');parent.append(body);return {body,set_secondary_action(){}}},
 form:{make_control:({parent})=>{let input=document.createElement('input');parent.append(input);return {$input:{attr:(k,v)=>input.setAttribute(k,v)},set_value:v=>input.value=v,get_value:()=>input.value}}}},
 call: async ({method,args})=>{const p=args.patient||'A';
  if(method.endsWith('get_queue'))return {message:{patients:[],total:0,page:1,has_more:false}};
  if(method.endsWith('get_workspace'))return {message:{patient:{name:p,patient_name:'演示患者'+p,sex:'Male',age:50},encounter:null,encounter_key:'all',encounters:[],metrics:{assessment:0,review:0,therapy:0,therapy_completed:0,nursing:0},todo:[],recent:[],latest_assessment:null,allergy:{state:'unverified'},date:'2026-10-31',timezone:'Asia/Shanghai',capabilities:{}}};
  if(method.endsWith('get_profile')){if(p==='A'&&window.holdA)await new Promise(r=>window.releaseA=r);return {message:{groups:{identity:{patient_name:'演示患者'+p,sex:'Male',dob:'1976-01-01'},contact:{email:p==='A'?'<img src=x onerror=alert(1)>':'b@example.invalid'},clinical:{allergies:null}},can_edit:false}};}
  if(method.endsWith('get_timeline'))return {message:{rows:[{kind:'assessments',name:'test',action:'AssessmentSubmitted',at:'2026-10-31 09:30:00',actor:'tester',scope:'patient',title:'演示评估'}],page:1,has_more:false,unavailable:[],scope:'患者全部记录'}};
  throw Error('unexpected '+method);
 }};
</script><script src="/clinical.js"></script><script src="/patient_center.js"></script>`;
const server=http.createServer((req,res)=>{if(req.url==='/'){res.setHeader('Content-Type','text/html; charset=utf-8');res.end(html);return;}
 const name=req.url.slice(1).replace(/\.js$/,'');if(scripts[name]){res.setHeader('Content-Type','application/javascript; charset=utf-8');res.end(scripts[name]);return;}res.writeHead(404).end();});
(async()=>{let browser;try{
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 browser=await chromium.launch({headless:true,executablePath:process.env.REHAB_TEST_BROWSER});
 const page=await browser.newPage({viewport:{width:1440,height:900}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto(`http://127.0.0.1:${server.address().port}/`);
 await page.evaluate(async()=>{window.app=new RehabPatients(document.querySelector('#root'));await app.selectPatient('A');});
 await page.getByRole('tab',{name:'基本资料'}).click();
 await page.getByText('1976-01-01').waitFor();
 assert.equal(await page.locator('img').count(),0);
 assert.equal(await page.getByText('<img src=x onerror=alert(1)>',{exact:true}).count(),1);
 await page.getByRole('tab',{name:'诊疗时间线'}).click();
 await page.getByText('演示评估 · 评估归档').waitFor();
 await page.getByText('患者级记录',{exact:false}).first().waitFor();
 await page.evaluate(()=>{app.data.encounter={kind:'Patient Encounter',name:'TEST-VISIT',company:'TEST-HOSPITAL',department:'TEST-DEPT'};app.newOrder();});
 assert.deepEqual(await page.evaluate(()=>window.openedOrder),{doctype:'Rehab Order',values:{patient:'A',company:'TEST-HOSPITAL',clinical_department:'TEST-DEPT',care_setting:'Outpatient',patient_encounter:'TEST-VISIT'}});
 await page.evaluate(()=>{app.data.encounter=null;});
 await page.evaluate(()=>{window.holdA=true;app.setTab=function(value){this.tab=value;this.renderTabs();this.renderTab()};app.setTab('profile');});
 await page.waitForFunction(()=>typeof window.releaseA==='function');
 await page.evaluate(async()=>{await app.selectPatient('B');window.releaseA();});
 await page.getByText('b@example.invalid').waitFor();
 assert.equal(await page.getByText('<img src=x onerror=alert(1)>',{exact:true}).count(),0);
 await page.setViewportSize({width:390,height:844});
 assert.equal(await page.locator('.pc-workspace').isVisible(),true);
 assert.deepEqual(errors,[]);
 console.log('PASS patient profile, text safety, timeline, patient switching and mobile layout');
 }finally{if(browser)await browser.close();await new Promise(r=>server.close(r));}})().catch(e=>{console.error(e);process.exitCode=1;});
