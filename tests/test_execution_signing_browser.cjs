const fs=require('fs'),assert=require('assert/strict'),{chromium}=require('playwright');
(async()=>{const browser=await chromium.launch({headless:true,executablePath:process.env.REHAB_TEST_BROWSER});
try{for(const width of [390,1440,1920]){
 const page=await browser.newPage({viewport:{width,height:1080}}),errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.setContent('<html><meta charset="utf-8"><body style="margin:0"><main id="app" class="rv-page rv-treatment-workstation"><section class="rv-ws-detail"></section><footer class="rv-footer"><div class="rv-actions"></div></footer></main></body></html>');
 await page.evaluate(()=>{if(!crypto.randomUUID)crypto.randomUUID=()=>String(Math.random());window.routes=[];window.frappe={set_route:(...r)=>routes.push(r)};});
 for(const file of ['medical_ui.css','treatment_workstation.css'])await page.addStyleTag({content:fs.readFileSync('rehab/public/css/'+file,'utf8')});
 for(const file of ['clinical.js','medical_ui.js','execution_signing.js'])await page.addScriptTag({content:fs.readFileSync('rehab/public/js/'+file,'utf8')});
 await page.evaluate(()=>{
  const source={name:'RUN1',treatment_task:'TASK1',company:'【演示】测试医院',patient:'P1',therapy_type:'运动治疗',rehab_order:'ORDER1',episode:'E1',encounter_key:'ip:V1',execution:{actual_start:'2026-11-04 09:00:00',actual_end:'2026-11-04 09:35:37',actual_location:'【演示】12床旁',amount:'2',unit:'组',result:'【演示】实际完成两组，保存真实结果',reaction:'【演示】未诉新增不适'},observations:[{observed_at:'2026-11-04 09:10:00',content:'【演示】过程观察'}]};
  window.data={task:{name:'TASK1'},identity:{patient_name:'【演示】陈某'},execution_state:{execution:{name:'RUN1',status:'Ended'}},execution_document_state:{source,actor_name:'【演示】张治疗师',can_create:true,can_result:false,reason:'CA尚未接入；采集保持未验证。',archive:{label:'尚无可核对的归档回执'},fee:{label:'费用结果待独立核对'}}};
  window.app={U:RehabMedicalUI,detail:document.querySelector('section'),actions:document.querySelector('.rv-actions'),open:(id,mode)=>routes.push([id,mode]),back:()=>routes.push(['queue'])};
  window.signing=new RehabExecutionSigning(app,data);signing.render();signing.renderActions();
 });
 assert.equal(await page.getByRole('button',{name:'进入本人签署',exact:true}).isDisabled(),true);assert.equal(await page.getByRole('button',{name:'签署后查看结果',exact:true}).isDisabled(),true);
 await page.getByRole('button',{name:'绑定待签文书',exact:true}).click();assert.deepEqual(await page.evaluate(()=>routes.at(-1)),['rehab-consents','execution','RUN1']);
 await page.evaluate(()=>{data.execution_document_state.document={name:'DOC1',title:'【演示】单次执行记录',version:1,status:'Open',fresh:true,can_open:true,current_party:'Therapist',source:data.execution_document_state.source,snapshot_digest:'a'.repeat(64),body:'【演示】医院审核的固定正文\n第二段正文',parties:[{party:'Therapist',role:'执行治疗师',name:'【演示】张治疗师',method:'本人姓名确认',status:'已采集，未验签',own:true},{party:'Patient',role:'患者确认',name:'【演示】陈某',method:'待本人选择',status:'待本人采集',own:false}]};data.execution_document_state.can_create=false;app.detail.replaceChildren();app.actions.replaceChildren();signing=new RehabExecutionSigning(app,data);signing.render();signing.renderActions();});
 await page.getByRole('button',{name:'进入本人签署',exact:true}).click();assert.deepEqual(await page.evaluate(()=>routes.at(-1)),['rehab-consents','case','DOC1']);
 await page.getByRole('button',{name:'本人确认要求',exact:true}).click();await page.getByRole('dialog').waitFor();assert((await page.getByRole('dialog').innerText()).includes('工作人员不能代患者签名'));await page.getByRole('button',{name:'已了解',exact:true}).click();
 assert.equal(await page.getByRole('button',{name:'签署后查看结果',exact:true}).isDisabled(),true);assert((await page.locator('.rv-ws-document').innerText()).includes('09:35:37'));
 assert.equal(await page.locator('#app').evaluate(e=>e.scrollWidth<=e.clientWidth+1),true);assert.deepEqual(errors,[]);
 await page.screenshot({path:`D:/frappe/.codex-tmp/execution-signing-${width}.png`,fullPage:true});await page.close();console.log('EXECUTION_DOCUMENT_DISTINCT_PARTIES_AND_UNVERIFIED_GATE_OK',width);
}}finally{await browser.close();}})().catch(e=>{console.error(e);process.exitCode=1});
