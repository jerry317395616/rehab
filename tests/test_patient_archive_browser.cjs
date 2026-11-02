/* Browser verification with synthetic data only; no hospital network or writes. */
const http = require('node:http');
const fs = require('node:fs');
const assert = require('node:assert/strict');
const {chromium} = require('playwright');
const scripts = Object.fromEntries(['clinical','patient_center','patient_episode','treatment_hold','patient_mpi','patient_risk','patient_home','case_notes'].map(n=>[n,fs.readFileSync(`rehab/public/js/${n}.js`)]));
const html = `<!doctype html><meta charset="utf-8"><main id="root"></main>
<script>
window.callbacks={};window.frappe={boot:{user_info:{}},session:{user:'tester'},route_options:null,realtime:{on:(name,fn)=>window.callbacks[name]=fn},
 get_route:()=>window.currentRoute||[],set_route:(page,patient,tab)=>{window.lastRouted=page;if(page==='rehab-patients'&&window.app){window.app.tab=tab;window.app.renderTabs();window.app.renderTab()}},new_doc:(doctype,values)=>{window.openedOrder={doctype,values}},
 ui:{make_app_page:({parent,title})=>{let body=document.createElement('section');parent.append(body);return {body,set_secondary_action(){}}},
 form:{make_control:({parent})=>{let input=document.createElement('input');parent.append(input);return {$input:{attr:(k,v)=>input.setAttribute(k,v)},set_value:v=>input.value=v,get_value:()=>input.value}}}},
 call: async ({method,args})=>{const p=args.patient||'A';
  if(method.endsWith('get_queue')){window.lastQueueArgs=args;return {message:args.view==='history'?{patients:[{name:'B',patient_name:'演示患者B',sex:'Male',age:50,tasks:{},history_encounter:{key:'ip:OLD',discharged_at:'2026-10-30'}}],total:1,page:1,has_more:false}:{patients:[],total:0,page:1,has_more:false}};}
  if(method.endsWith('get_risk'))return {message:{allergy:{available:true,value:'演示过敏'},diagnosis:{available:true,rows:[{diagnosis:'演示诊断'}]},orders_available:true,orders:[],page:1,has_more:false,scope:'本次就诊',notice:'测试范围'}};
  if(method.endsWith('list_plans'))return {message:{rows:[{name:'HOME',title:'演示家庭训练',status:'Active',starts_on:'2026-10-31',assigned_to:'tester'}],page:1,has_more:false,can_create:false,notice:'实际反馈'}};
  if(method.endsWith('get_notes'))return {message:{rows:[],can_write:false,warning:'文书记录'}};
  if(method.endsWith('list_holds'))return {message:{rows:[],can_manage:false,can_stop:false,can_pause_task:false}};
  if(method.endsWith('get_link_status'))return {message:{is_alias:false}};
  if(method.endsWith('get_identity'))return {message:{identity:'MPI-MAIN',primary_patient:p,members:[{patient:p,patient_name:'演示患者'+p,identity:'MPI-MAIN',encounters:[{name:'OLD',key:'ip:OLD',kind:'Inpatient Record',starts_at:'2026-10-01',status:'Discharged'}]}],can_manage:false}};
  if(method.endsWith('get_workspace')&&args.encounter==='ip:OLD'){const visit={key:'ip:OLD',name:'OLD',kind:'Inpatient Record',company:'H',department:'康复科',status:'Discharged',label:'住院记录',starts_at:'2026-10-01',ends_at:'2026-10-30',bed:null};return {message:{patient:{name:p,patient_name:'演示患者'+p,sex:'Male',age:50},encounter:visit,episode:null,encounter_key:'ip:OLD',encounters:[visit],metrics:{assessment:0,review:0,therapy:0,therapy_completed:0,nursing:0},todo:[],recent:[],allergy:{state:'unverified'},date:'2026-10-31',timezone:'Asia/Shanghai',capabilities:{}}};}
  if(method.endsWith('get_financial_history'))return {message:{accessible:true,rows:[{name:'LINE',invoice:'INV',item_code:'演示费用',posting_date:'2026-10-29',docstatus:1,is_return:false,qty:'1',uom:'次',net_amount:'25',currency:'CNY',rehab_order:'ORDER'}],page:1,has_more:false}};
  if(method.endsWith('get_order_signatures'))return {message:{accessible:true,rows:[{name:'ORDER',therapy_type:'演示康复',signature_verified:false}],page:1,has_more:false}};
  if(method.endsWith('get_signature_history'))return {message:{accessible:true,rows:[{name:'CASE',title:'演示签署',issued_at:'2026-10-29',status:'Collected',signature_verified:false,fresh:true,captures:[{actor_name:'演示医生',captured_at:'2026-10-29',signature_verified:false}]}],page:1,has_more:false}};
  if(method.endsWith('get_audit_history'))return {message:{accessible:true,rows:[{actor:'tester',accessed_at:'2026-10-31 12:00:00',section:'workspace'}],page:1,has_more:false}};
  if(method.endsWith('get_workspace')){const visit={key:'pe:V',name:'V',kind:'Patient Encounter',company:'H',label:'门诊接诊',starts_at:'2026-10-31',bed:null};return {message:{patient:{name:p,patient_name:'演示患者'+p,sex:'Male',age:50},encounter:args.episode?visit:null,episode:args.episode?{name:args.episode,title:'康复过程'}:null,encounter_key:args.episode?'pe:V':'all',encounters:args.episode?[visit]:[],metrics:{assessment:0,review:0,therapy:0,therapy_completed:0,nursing:0},todo:[],recent:[],latest_assessment:args.episode?{name:'ASSESS',template_name_snapshot:'演示量表',total_score:12,stage:'Initial',submitted_at:'2026-10-31',conclusion:'演示评估结论'}:null,care_summary:args.episode?{title:'演示小结',at:'2026-10-31',goals:'演示康复目标',outcome:'演示阶段进展'}:null,allergy:{state:'unverified'},date:'2026-10-31',timezone:'Asia/Shanghai',capabilities:{}}};}
  if(method.endsWith('get_profile')){if(p==='A'&&window.holdA)await new Promise(r=>window.releaseA=r);return {message:{groups:{identity:{patient_name:'演示患者'+p,sex:'Male',dob:'1976-01-01'},contact:{email:p==='A'?'<img src=x onerror=alert(1)>':'b@example.invalid'},clinical:{allergies:null}},can_edit:false}};}
  if(method.endsWith('get_timeline'))return {message:{rows:[{kind:'assessments',name:'test',action:'AssessmentSubmitted',at:'2026-10-31 09:30:00',actor:'tester',scope:'patient',title:'演示评估'}],page:1,has_more:false,unavailable:[],scope:'患者全部记录'}};
  if(method.endsWith('list_episodes'))return {message:{episodes:[{name:'EP1',title:'康复过程',status:'Active',patient:p,company:'H',encounter_key:'pe:V',opened_at:'2026-10-31',opened_by:'tester'}],can_manage:false}};
  if(method.endsWith('get_episode'))return {message:{episode:{name:'EP1',title:'康复过程',status:'Active',encounter_key:'pe:V',opened_at:'2026-10-31',opened_by:'tester'},links:[{section:'orders',source_name:'ORDER-A',source_title:'演示医嘱',match_basis:'Matched',status:'Active',source_current:true,created_at:'2026-10-31',created_by:'tester'}],can_manage:false}};
  if(method.endsWith('get_records')){(window.recordRequests||= []).push(args);return {message:{doctype:'test',title:'演示记录',scope_label:'本次康复过程',accessible:true,rows:[],page:1,has_more:false}};}
  throw Error('unexpected '+method);
 }};
</script><script src="/clinical.js"></script><script src="/treatment_hold.js"></script><script src="/patient_episode.js"></script><script src="/patient_mpi.js"></script><script src="/patient_risk.js"></script><script src="/patient_home.js"></script><script src="/case_notes.js"></script><script src="/patient_center.js"></script>`;
const server=http.createServer((req,res)=>{if(req.url==='/'){res.setHeader('Content-Type','text/html; charset=utf-8');res.end(html);return;}
 const name=req.url.slice(1).replace(/\.js$/,'');if(scripts[name]){res.setHeader('Content-Type','application/javascript; charset=utf-8');res.end(scripts[name]);return;}res.writeHead(404).end();});
(async()=>{let browser;try{
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 browser=await chromium.launch({headless:true,executablePath:process.env.REHAB_TEST_BROWSER});
 const page=await browser.newPage({viewport:{width:1440,height:900}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto(`http://127.0.0.1:${server.address().port}/`);
 await page.evaluate(async()=>{window.app=new RehabPatients(document.querySelector('#root'));await app.selectPatient('A');});
 assert.equal(await page.evaluate(()=>app.view),'current');
 assert.equal(await page.getByRole('button',{name:'当前在治'}).count(),1);
 await page.evaluate(()=>{window.currentRoute=['rehab-patients'];window.callbacks.rehab_admission_changed()});
 await page.getByRole('button',{name:'住院状态已更新，刷新详情'}).waitFor();
 await page.getByRole('tab',{name:'患者基本信息'}).click();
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
 await page.getByRole('tab',{name:'就诊与疗程记录'}).click();
 await page.getByRole('button',{name:'创建或管理中医专项疗程'}).click();
 assert.equal(await page.evaluate(()=>window.lastRouted),'rehab-courses');
 assert.equal(await page.evaluate(()=>frappe.route_options.rehab_course_patient),'B');
 await page.evaluate(()=>frappe.route_options=null);
 await page.getByRole('button',{name:'康复过程',exact:true}).click();
 await page.getByRole('button',{name:'演示医嘱',exact:true}).waitFor();
 await page.getByText('当前康复过程：康复过程').waitFor();
 await page.getByRole('tab',{name:'诊疗总览'}).click();
 await page.getByText('演示评估结论',{exact:true}).waitFor();
 await page.getByText('演示康复目标',{exact:true}).waitFor();
 await page.getByText('演示阶段进展',{exact:true}).waitFor();
 await page.evaluate(()=>window.recordRequests=[]);
 await page.getByRole('tab',{name:'医嘱与治疗记录'}).click();
 await page.waitForFunction(()=>window.recordRequests?.length===4);
 assert((await page.evaluate(()=>window.recordRequests)).every(r=>r.episode==='EP1'));
 await page.getByRole('button',{name:'退出过程筛选'}).click();
 await page.waitForFunction(()=>!app.episode_name);
 await page.evaluate(async()=>{app.view='history';await app.loadList();app.list.querySelector('[data-patient="B"]').click();});
 await page.waitForFunction(()=>app.encounter==='ip:OLD'&&app.data?.encounter?.status==='Discharged');
 assert.equal(await page.getByText('历史住院 · 已出院',{exact:true}).count()>=1,true);
 await page.getByRole('tab',{name:'诊断与风险信息'}).click();
 await page.getByText('演示诊断').waitFor();await page.getByText('演示过敏').waitFor();
 await page.getByRole('tab',{name:'随访与家庭训练记录'}).click();await page.getByRole('button',{name:'演示家庭训练'}).waitFor();
 await page.getByRole('tab',{name:'身份与编号'}).click();
 await page.getByText('患者主索引与就诊标识').waitFor();
 await page.getByText('住院 · 2026-10-01 · OLD · 已出院').waitFor();
 await page.getByRole('tab',{name:'费用与签名'}).click();
 await page.getByText('演示费用 · INV').waitFor();
 await page.getByText('演示签署').waitFor();
 await page.getByText('演示医生 · 2026-10-29 · 未验签').waitFor();
 await page.getByRole('button',{name:'查看访问记录'}).click();
 await page.getByText('workspace',{exact:false}).waitFor();
 await page.evaluate(()=>{app.careButtons.Outpatient.click();});await page.waitForFunction(()=>window.lastQueueArgs?.care_setting==='Outpatient');
 assert.equal(await page.evaluate(()=>window.lastQueueArgs.view),'current');
 await page.getByRole('button',{name:'筛选',exact:true}).click();
 await page.getByLabel('在治治疗师（任务或医嘱）').fill('THERAPIST-1');
 await page.getByLabel('在治治疗项目').fill('THERAPY-1');
 await page.getByRole('button',{name:'查询',exact:true}).click();
 await page.waitForFunction(()=>window.lastQueueArgs?.therapist==='THERAPIST-1'&&window.lastQueueArgs?.therapy_type==='THERAPY-1');
 await page.evaluate(()=>{app.view_buttons.all.click();});await page.waitForFunction(()=>window.lastQueueArgs?.view==='all');
 assert.equal(await page.evaluate(()=>window.lastQueueArgs.care_setting),'');
 assert.equal(await page.evaluate(()=>window.lastQueueArgs.therapist),'');
 assert.equal(await page.evaluate(()=>window.lastQueueArgs.therapy_type),'');
 assert.deepEqual(errors,[]);
 console.log('PASS patient profile, text safety, timeline, patient switching and mobile layout');
 }finally{if(browser)await browser.close();await new Promise(r=>server.close(r));}})().catch(e=>{console.error(e);process.exitCode=1;});
