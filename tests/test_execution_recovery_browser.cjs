const fs=require('fs'),assert=require('assert/strict'),{chromium}=require('playwright');
(async()=>{const browser=await chromium.launch({headless:true,executablePath:process.env.REHAB_TEST_BROWSER});try{for(const width of [390,1440,1920]){
 const page=await browser.newPage({viewport:{width,height:1080}}),errors=[];page.on('pageerror',e=>errors.push(e.message));await page.setContent('<html><meta charset="utf-8"><body style="margin:0"><main id="app" class="rv-page rv-treatment-workstation"></main></body></html>');
 await page.evaluate(()=>{if(!crypto.randomUUID)crypto.randomUUID=()=>String(Math.random());window.routes=[];window.frappe={set_route:(...r)=>routes.push(r)};});
 for(const file of ['medical_ui.css','treatment_workstation.css'])await page.addStyleTag({content:fs.readFileSync('rehab/public/css/'+file,'utf8')});
 for(const file of ['clinical.js','medical_ui.js','execution_editor.js'])await page.addScriptTag({content:fs.readFileSync('rehab/public/js/'+file,'utf8')});
 await page.evaluate(()=>{
  window.run={name:'RUN1',treatment_task:'TASK1',patient:'P1',company:'C1',rehab_order:'O1',episode:'E1',encounter_key:'ip:V1',status:'Ended',actual_start:'2026-11-04 09:00:00.123456',actual_end:'2026-11-04 09:30:00.123456',actor:'therapist',modified:'v2'};
  const source={...run,execution:{...run},therapy_type:'【演示】运动治疗'};
  window.binding={source,document:{name:'DOC-ORIGINAL',version:1,fresh:true,status:'Open',can_open:true,source:structuredClone(source),parties:[{party:'Therapist',role:'执行治疗师',name:'【演示】张治疗师',status:'待本人采集',method:'待本人选择'},{party:'Patient',role:'患者确认',name:'【演示】陈某',status:'待本人采集',method:'待本人选择'}]},binding_status:'Open',native_records:[],local_bills:[],archive:{label:'尚无可核对的归档回执'},fee:{label:'费用结果待独立核对',his_receipt:null},reason:'CA尚未接入，采集保持未验证。'};
  window.calls=[];window.replyMode='good';window.make=({legacy=false,interrupted=false,readonly=false}={})=>{
   const U=RehabMedicalUI,root=document.querySelector('#app');root.replaceChildren();const title=U.E('h2'),layout=U.E('div','rv-grid'),card=U.card('登记'),actions=U.E('div','rv-actions');layout.append(card.root);root.append(title,layout,actions);
   const execution={...run,status:interrupted?'Interrupted':'Ended'},draft=legacy?null:{name:'DRAFT4',status:'Consumed',submission_id:'REQ-ORIGINAL',revision:4,recorded_at:'2026-11-04 09:30:01',content:{}};
   const data={task:{name:'TASK1'},execution_state:{execution,draft,can_query_request:!readonly},execution_document_state:interrupted?null:structuredClone(binding)};
   window.app={U,title,actions,mode:'recovery',detailData:data,busy:false,open:(id,mode)=>routes.push([id,mode]),C:{errorMessage:e=>e.message,api:async(name,args)=>{calls.push({name,args});if(name.endsWith('query_request'))return{status:'Saved',request_id:args.request_id,request_recorded_at:'2026-11-04 09:30:02.000001',execution:{...run},draft:app.detailData.execution_state.draft};if(replyMode==='denied')throw Error('当前权限已变化');if(replyMode==='deferred')return await new Promise(r=>window.resolveRead=r);const value=structuredClone(binding);if(replyMode==='wrongPatient')value.source.patient='OTHER';if(replyMode==='wrongDocument')value.document.source.encounter_key='ip:OTHER';if(replyMode==='wrongTime')value.source.execution.actual_end='2026-11-04 09:31:00';return value;}}};
   window.editor=new RehabExecutionEditor(app,data,card);app.editor=editor;
  };make();
 });
 const related=page.locator('.rv-execution-recovery-links');assert.equal(await related.locator('tbody tr').count(),4);assert((await related.innerText()).includes('DOC-ORIGINAL'));
 await page.getByRole('button',{name:'重新查询原回执',exact:true}).click();await page.getByText('2026-11-04 09:30:02.000001',{exact:true}).waitFor();assert((await page.locator('#app').innerText()).includes('2026-11-04 09:30:00.123456'));assert.equal(await page.evaluate(()=>calls.filter(c=>c.name.endsWith('query_request')).every(c=>c.args.request_id==='REQ-ORIGINAL')),true);
 await page.getByRole('button',{name:'打开原执行记录',exact:true}).click();assert.deepEqual(await page.evaluate(()=>routes.at(-1)),['TASK1','signing']);
 await page.getByRole('button',{name:'打开关联原文书',exact:true}).click();assert.deepEqual(await page.evaluate(()=>routes.at(-1)),['rehab-consents','case','DOC-ORIGINAL']);
 for(const mode of ['denied','wrongPatient','wrongDocument','wrongTime']){
  await page.evaluate(x=>replyMode=x,mode);await page.getByRole('button',{name:'重新核对关联',exact:true}).click();await related.getByRole('alert').waitFor();assert(!(await related.innerText()).includes('DOC-ORIGINAL'));assert.equal(await page.getByRole('button',{name:'打开关联原文书',exact:true}).count(),0);
  assert.equal(await page.getByRole('status').filter({hasText:'已找到原提交结果'}).count(),1);
 }
 await page.evaluate(()=>{replyMode='good';binding.binding_status='Collected';binding.document.status='Collected';for(const p of binding.document.parties){p.status='已采集，未验签';p.method='本人姓名确认';}binding.local_bills=[{name:'LOCAL-DRAFT',docstatus:0,status:'Draft'}];});
 await page.getByRole('button',{name:'重新核对关联',exact:true}).click();await related.getByText('已收齐采集，未验签',{exact:true}).waitFor();assert((await related.innerText()).includes('LOCAL-DRAFT'));assert((await related.innerText()).includes('HIS回执未核对'));assert((await related.innerText()).includes('草稿'));
 await page.screenshot({path:`D:/frappe/.codex-tmp/execution-recovery-bindings-${width}.png`,fullPage:true});
 assert.equal(await page.locator('#app').evaluate(e=>e.scrollWidth<=e.clientWidth+1),true);
 await page.evaluate(()=>{replyMode='good';binding.binding_status='Stale';binding.document.fresh=false;});await page.getByRole('button',{name:'重新核对关联',exact:true}).click();await related.getByText('来源或授权已变化',{exact:true}).waitFor();
 await page.evaluate(()=>make({legacy:true}));assert.equal(await page.getByRole('button',{name:'查询原请求',exact:true}).count(),0);assert((await page.locator('#app').innerText()).includes('原请求尚未核对'));assert.equal(await page.getByRole('status').filter({hasText:'已找到原提交结果'}).count(),0);
 await page.evaluate(()=>make({legacy:true,readonly:true}));assert((await page.locator('#app').innerText()).includes('当前岗位无原请求调阅权限'));assert.equal(await page.getByRole('button',{name:'重新查询原回执',exact:true}).count(),0);
 await page.evaluate(()=>make({interrupted:true}));assert.equal(await page.getByRole('button',{name:'重新核对关联',exact:true}).isDisabled(),true);await page.getByRole('button',{name:'打开原执行记录',exact:true}).click();assert.deepEqual(await page.evaluate(()=>routes.at(-1)),['TASK1','recorded']);
 await page.evaluate(async()=>{make();replyMode='deferred';const pending=editor.refreshBindings();app.editor=null;app.detailData=null;document.querySelector('#app').textContent='其他患者视图';resolveRead(structuredClone(binding));await pending;});assert.equal(await page.locator('#app').innerText(),'其他患者视图');assert.equal(await page.evaluate(()=>calls.filter(c=>!c.name.endsWith('get_state')&&!c.name.endsWith('query_request')).length),0);assert.deepEqual(errors,[]);
 await page.close();console.log('RECOVERY_EXACT_BINDINGS_READ_FAILURE_SCOPE_RACE_LEGACY_AND_NO_WRITES_OK',width);
}}finally{await browser.close();}})().catch(e=>{console.error(e);process.exitCode=1});
