/* Read-only clinical detail/form acceptance; real source facts, no clinical writes. */
const fs=require('node:fs'), path=require('node:path'), assert=require('node:assert/strict');
const {chromium}=require('playwright');
const O='/home/zyd/frappe/operations/rehab-discharge-20261102', base='http://127.0.0.1:18095';
const f=JSON.parse(fs.readFileSync(O+'/v9-treatment-fixture.json','utf8'));
const transfer=JSON.parse(fs.readFileSync(O+'/v9-transfer-fixture.json','utf8'));
assert(f.v9_ended_task&&f.v9_interrupted_task&&f.v9_record_amendment&&transfer.tasks?.length===3);
const out=O+'/v9-ui';fs.mkdirSync(out,{recursive:true,mode:0o700});
const result={checked:[],errors:[],http_errors:[],screenshots:[]};let browser,page,step='login';const contexts=[];
const pass=(s)=>{result.checked.push(s);console.log('PASS',s);};
async function login(key){
 const context=await browser.newContext({viewport:{width:1920,height:1080},locale:'zh-CN'});contexts.push(context);
 const p=await context.newPage();assert.equal((await p.request.post(base+'/api/method/login',{form:{usr:f.users[key].user,pwd:f.users[key].password}})).status(),200);
 p.on('pageerror',e=>result.errors.push(e.message));p.on('response',r=>{if(r.status()>=500||r.status()===403||r.status()>=400&&r.url().includes('/assets/rehab/frontend/'))result.http_errors.push({status:r.status(),path:new URL(r.url()).pathname});});return p;
}
async function rpc(p,method,data){
 const value=await p.evaluate(async({method,data})=>{const r=await fetch('/api/method/rehab.treatment_v9_api.'+method,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Frappe-CSRF-Token':document.querySelector('meta[name="frappe-csrf-token"]')?.content||''},body:JSON.stringify(data)});return {status:r.status,body:await r.json()};},{method,data});
 assert.equal(value.status,200,'real '+method);assert(!value.body.exc);return value.body.message;
}
async function go(p,menu,name,context=f){
 page=p;step=menu+' detail';const q=new URLSearchParams({p:context.patient,enc:context.encounter,ep:context.episode,task:name});
 await p.goto(base+'/rehab/04/'+menu+'?'+q,{waitUntil:'networkidle',timeout:60000});
 await p.getByTestId({'03':'treatment-workstation','04':'treatment-handover','06':'treatment-records'}[menu]).waitFor();
 assert.equal(await p.getByText('操作未完成，请核对信息后重试。',{exact:true}).count(),0);
}
async function capture(p,label){const file='clinical-'+label+'.png';await p.screenshot({path:path.join(out,file),animations:'disabled',fullPage:false});result.screenshots.push(file);}
async function clinicalSource(p,menu,actual,checkUI=true){
 const name=actual.task?.assigned_to_name;
 assert.equal(typeof name,'string',menu+' actual responsible staff name');
 assert(name.trim()&&!name.includes('@')&&!['姓名待核对','姓名未登记'].includes(name),menu+' responsibility must show an actual name');
 assert.notEqual(name,actual.task.assigned_to,menu+' responsibility must not expose an account ID');
 assert.equal(name,f.users.therapist.label,menu+' exact source staff identity');
 assert.equal(actual.order?.name,actual.task.rehab_order,menu+' exact original medical order');
 assert.equal(typeof actual.order.status,'string',menu+' readable native order status');assert(actual.order.status.trim());
 assert.equal(typeof actual.order.modified,'string',menu+' readable native order version');
 assert(/^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}/.test(actual.order.modified),menu+' valid order version timestamp');
 if(!checkUI)return;
 const ownerLabel=menu==='03'?'责任治疗师':'原责任人';
 const facts=p.locator('.ant-descriptions').filter({has:p.getByText(ownerLabel,{exact:true})}).first();
 const visibleFacts=await facts.innerText();
 assert(visibleFacts.includes(name),menu+' actual staff name rendered');
 assert(!visibleFacts.includes('@')&&!visibleFacts.includes('姓名待核对'),menu+' responsibility card has no account placeholder');
 assert(visibleFacts.includes(actual.order.name)&&visibleFacts.includes('版本更新'),menu+' original order version rendered');
 assert(visibleFacts.includes(actual.order.modified.replace('T',' ').slice(0,16)),menu+' displayed version matches original source');
 assert(await facts.locator('.ant-tag').count()>0,menu+' native order status rendered');
}
const drawer=p=>p.locator('.ant-drawer:visible').filter({has:p.locator('.patient-drawer-footer')});
async function close(p){await drawer(p).getByRole('button',{name:'关闭',exact:true}).first().click();const discard=p.getByRole('button',{name:'放弃修改',exact:true});const state=await Promise.race([drawer(p).waitFor({state:'hidden'}).then(()=> 'closed'),discard.waitFor({state:'visible'}).then(()=> 'discard')]);if(state==='discard')await discard.click();await drawer(p).waitFor({state:'hidden'});}
async function select(p,label,choice){const input=drawer(p).getByLabel(label,{exact:true});await input.click();const id=await input.getAttribute('aria-controls');const popup=id?p.locator('.ant-select-dropdown:visible').filter({has:p.locator('[id="'+id+'"]')}).last():p.locator('.ant-select-dropdown:visible').last();await popup.locator('.ant-select-item-option-content').filter({hasText:choice}).last().click();}
async function run(){
 browser=await chromium.launch({headless:true,executablePath:'/home/zyd/.cache/ms-playwright/chromium-1228/chrome-linux/chrome',args:['--no-sandbox']});
 const therapist=await login('therapist'),doctor=await login('doctor');
 await go(therapist,'03',f.v9_ended_task);
 const execution=await rpc(therapist,'detail',{menu:'03',name:f.v9_ended_task,episode:f.episode});
 await clinicalSource(therapist,'03',execution);
 assert.equal(execution.run.execution.status,'Ended');
 const original={task:execution.task.modified,execution:execution.run.execution.modified};
 for(const width of [1920,1366]){
  await therapist.setViewportSize({width,height:width===1920?1080:768});
  for(const [menu,name] of [['03',f.v9_ended_task],['04',f.v9_interrupted_task],['06',f.v9_ended_task]]){
   await go(therapist,menu,name);const actual=await rpc(therapist,'detail',{menu,name,episode:f.episode});
   await clinicalSource(therapist,menu,actual);
   assert.equal(actual.task.name,name);assert.equal(await therapist.evaluate(()=>document.documentElement.scrollWidth>innerWidth+2),false,'detail page overflow '+menu);
   await capture(therapist,menu+'-'+width);pass(menu+' actual source detail and layout '+width);
   if(menu==='03'||menu==='06'){
    await therapist.locator('.ant-descriptions').filter({has:therapist.getByText(menu==='03'?'责任治疗师':'原责任人',{exact:true})}).first().scrollIntoViewIfNeeded();
    await capture(therapist,menu+'-order-responsibility-'+width);
   }
  }
 }
 await therapist.setViewportSize({width:1920,height:1080});
 await go(therapist,'03',f.v9_ended_task);
 assert.equal(await therapist.getByRole('button',{name:'开始治疗',exact:true}).isDisabled(),true,'ended task cannot restart');
 await therapist.getByRole('button',{name:'患者确认及无法确认说明',exact:true}).click();
 await drawer(therapist).getByLabel('患者确认处理',{exact:true}).waitFor();
 await drawer(therapist).getByLabel('实际情况与无法确认原因',{exact:true}).waitFor();
 await capture(therapist,'03-patient-confirmation-form');await close(therapist);
 pass('03 actual ended source and patient-confirmation form do not restart or fabricate treatment');
 await go(therapist,'04',f.v9_interrupted_task);
 const interrupted=await rpc(therapist,'detail',{menu:'04',name:f.v9_interrupted_task});
 await clinicalSource(therapist,'04',interrupted);
 assert.equal(interrupted.interruption.execution.status,'Interrupted');
 for(const [index,label] of ['交接申请与接收','中断复核与后续安排','责任时间轴'].entries()){
  await therapist.getByRole('tab',{name:label,exact:true}).click();await capture(therapist,'04-interruption-tab-'+index);
 }
 pass('04 actual interrupted quantity, review and responsibility history remain queryable');
 await go(doctor,'04',transfer.tasks[2],transfer);
 await doctor.getByRole('button',{name:'发起单次转派',exact:true}).click();await drawer(doctor).getByLabel('接收治疗师',{exact:true}).waitFor();
 await capture(doctor,'04-single-transfer-form');await close(doctor);
 await doctor.getByRole('button',{name:'长期转派',exact:true}).click();
 await select(doctor,'接收治疗师',transfer.receiver.label);
 await drawer(doctor).getByLabel('转派原因',{exact:true}).fill('【演示】只读预览验证，不提交转派');
 await drawer(doctor).getByLabel('风险与交接事项',{exact:true}).fill('【演示】核对实际无班次诊断；保持原责任不变');
 const pending=doctor.waitForResponse(r=>r.url().includes('/rehab.treatment_v9_api.preview')&&r.request().postDataJSON()?.action==='transfer');
 await drawer(doctor).getByRole('button',{name:'预览未来任务与冲突',exact:true}).click();
 const response=await pending;assert.equal(response.status(),200);const preview=(await response.json()).message;
 assert.equal(preview.can_request,false);assert(preview.diagnostics.blocked_count>=1);
 assert.equal(await drawer(doctor).getByRole('button',{name:'确认提交',exact:true}).isDisabled(),true);
 await capture(doctor,'04-future-actual-blocked-preview');await close(doctor);
 pass('04 UI future-scope preview returns actual missing-shift diagnostics and prevents submission');
 await go(therapist,'06',f.v9_ended_task);
 const ledger=await rpc(therapist,'detail',{menu:'06',name:f.v9_ended_task});
 await clinicalSource(therapist,'06',ledger);
 assert.equal(ledger.execution.status,'Ended');assert(ledger.timeline.length>=4&&ledger.receipts.length>=4);
 const amendment=ledger.revisions.find(r=>r.name===f.v9_record_amendment);assert(amendment&&amendment.status==='Pending Signature');
 for(const [index,label] of ['单次执行详情','全流程时间','补记与版本链','签署归档与费用证据'].entries()){
  await therapist.getByRole('tab',{name:label,exact:true}).click();
  if(index===2){const row=therapist.getByRole('row').filter({hasText:amendment.name});await row.locator('.ant-table-row-expand-icon').click();}
  await capture(therapist,'06-ledger-tab-'+index);
 }
 const revisionPreview=await rpc(therapist,'preview',{menu:'06',action:'revision',data:{name:amendment.name,task:f.v9_ended_task}});
 assert(revisionPreview.token&&revisionPreview.rows[0].name===f.v9_ended_task);
 await therapist.getByRole('button',{name:'申请补记修订',exact:true}).click();
 for(const label of ['具体补记原因','原始事实与依据','事实发生时间','补记内容'])await drawer(therapist).getByLabel(label,{exact:true}).waitFor();
 assert.equal(await drawer(therapist).getByRole('button',{name:'提交补记复核',exact:true}).isDisabled(),true);
 await capture(therapist,'06-new-revision-form');await close(therapist);
 pass('06 native facts, actual timestamps, existing immutable amendment and real version-bound revision preview are available');
 await therapist.setViewportSize({width:390,height:844});
 await go(therapist,'03',f.v9_ended_task);await therapist.getByRole('checkbox',{name:'床旁移动视图',exact:true}).check();
 await therapist.locator('.v9-mobile-execution').waitFor();
 assert.equal(await therapist.evaluate(()=>document.documentElement.scrollWidth>innerWidth+2),false,'390 bedside full page overflow');
 await capture(therapist,'03-bedside-390');
 await therapist.getByText('实际执行与观察',{exact:true}).scrollIntoViewIfNeeded();
 await capture(therapist,'03-bedside-actual-390');
 await therapist.getByRole('button',{name:'结束并登记实际量',exact:true}).scrollIntoViewIfNeeded();
 await capture(therapist,'03-bedside-actions-390');
 await therapist.getByText('实际结束',{exact:true}).evaluate(e=>e.scrollIntoView({block:'center'}));
 await capture(therapist,'03-bedside-actual-quantity-390');
 await therapist.getByRole('button',{name:'患者确认及无法确认说明',exact:true}).click();
 assert.equal(await therapist.evaluate(()=>document.documentElement.scrollWidth>innerWidth+2),false,'390 bedside drawer overflow');
 await capture(therapist,'03-bedside-confirmation-390');await close(therapist);
 pass('03 390-pixel bedside detail and actual form fit viewport');
 const after=await rpc(therapist,'detail',{menu:'03',name:f.v9_ended_task,episode:f.episode});
 await clinicalSource(therapist,'03',after,false);
 assert.equal(after.task.modified,original.task);assert.equal(after.run.execution.modified,original.execution);
 const afterLedger=await rpc(therapist,'detail',{menu:'06',name:f.v9_ended_task});await clinicalSource(therapist,'06',afterLedger,false);assert.equal(afterLedger.revisions.find(r=>r.name===amendment.name).modified,amendment.modified);
 pass('all clinical screenshot and preview checks leave task/execution/approved amendment unchanged');
 assert.deepEqual(result.errors,[]);assert.deepEqual(result.http_errors,[]);
}
(async()=>{try{await run();console.log('V9_CLINICAL_BROWSER_OK',result.checked.length);}catch(e){result.failure={step,message:e.message};console.error('V9_CLINICAL_BROWSER_FAILED',step,e.message);if(page&&!page.isClosed())await capture(page,'failed').catch(()=>{});process.exitCode=1;}finally{fs.writeFileSync(out+'/clinical-results.json',JSON.stringify(result,null,2),{mode:0o600});for(const c of contexts)await c.close().catch(()=>{});if(browser)await browser.close();}})();
