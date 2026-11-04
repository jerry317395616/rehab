const fs=require('fs'),assert=require('assert/strict'),{chromium}=require('playwright');
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.REHAB_TEST_BROWSER});
 try{for(const width of [390,1440,1920]){
  const page=await browser.newPage({viewport:{width,height:1080}}),errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.setContent('<html><meta charset="utf-8"><body style="margin:0"><main id="app"></main></body></html>');
  await page.evaluate(()=>{
   if(!crypto.randomUUID)crypto.randomUUID=()=>String(Math.random());window.route=['rehab-treatment-workstation','T1','verify'];window.calls=[];
   window.frappe={get_route:()=>route,set_route:(...args)=>{route=args;},router:{on(){}},ui:{make_app_page:({parent})=>({main:parent,set_secondary_action(){}})}};
   frappe.ui.form={make_control:({parent,df})=>{const root=document.createElement('label'),input=document.createElement('input');root.className='rv-field';root.textContent=df.label;input.setAttribute('aria-label',df.label);root.append(input);parent.append(root);return{$input:{attr:(k,v)=>input.setAttribute(k,v)},set_value:v=>input.value=v,get_value:()=>input.value};}};
   window.identity=null;window.riskCheck=null;window.checkHistory=[];window.runRecord=null;window.observations=[];window.endDraft=null;window.draftRevision=0;
   window.backend=async(name,args)=>{calls.push({name,args});
    if(name.endsWith('get_task'))return{task:{name:'T1',patient:'P1',status:'Accepted',starts_at:'2026-11-04 09:00:00',ends_at:'2026-11-04 09:30:00',therapy_type:'床旁运动治疗',rehab_order:'O1',modified:'v1',execution:{order_ready:true},tcm:{state:'none'}},identity:{patient:'P1',patient_name:'【演示】陈某'},visit:{key:'ip:IP1',name:'IP1',department:'神经内科',bed:'12床'},episodes:[{name:'E1',status:'Active'}],episode:'E1',responsible_name:'张治疗师',current_user_name:'张治疗师',qualification:{available:true,passed:true},capabilities:{can_accept:false}};
    if(name==='rehab.execution_document_api.get_state'){const r=runRecord;return{source:{name:r.name,treatment_task:r.treatment_task,patient:r.patient,company:r.company,rehab_order:r.rehab_order,episode:r.episode,encounter_key:r.encounter_key,therapy_type:'床旁运动治疗',execution:{...r}},actor_name:r.actor_name,document:null,binding_status:'Missing',can_create:true,can_result:false,native_records:[],local_bills:[],archive:{label:'尚无可核对归档回执'},fee:{label:'费用结果待独立核对',his_receipt:null},reason:'CA尚未接入，采集保持未验证。'};}
    if(name.endsWith('get_state'))return{can_verify:true,clinical_ready:true,identity,history:checkHistory,risk_check:riskCheck,risk:identity?{assessed_at:'2026-11-04 08:00:00',allergies:'来源未记录过敏信息，仍须现场核实',disposition:'Precautions',precautions:'治疗时观察患者耐受情况',checks:[{key:'fall',label:'跌倒风险',result:'Precaution',finding:'须现场核对'}]}:null};
    if(name.endsWith('get_execution'))return{execution:runRecord,observations,draft:endDraft,can_query_request:true,can_record:runRecord?.status==='Running',can_save_draft:runRecord?.status==='Running',can_complete:runRecord?.status==='Ended',units:['次','组','分钟'],time_zone:'Asia/Shanghai',server_now:'2026-11-04 09:09:00'};
    if(name.endsWith('save_draft')||name.endsWith('prepare_finish')){
     if((endDraft?.name||'')!==(args.draft_revision||''))throw Error('本人草稿已有其他版本，请先核对服务器草稿');
     const raw=JSON.parse(args.content_json),preparing=name.endsWith('prepare_finish');
     if(preparing){const errors=[];for(const [field,message]of [['amount','请填写实际完成量'],['unit','请选择有效单位'],['result','请填写本次结果'],['reaction','请填写患者反应']])if(!raw[field])errors.push({field,message});if(raw.time_mode==='Recorded'){if(!raw.entry_reason)errors.push({field:'entry_reason',message:'补录须填写说明'});if(!raw.actual_end||Date.parse(raw.actual_end)<=Date.parse(runRecord.actual_start))errors.push({field:'actual_end',message:'实际结束须晚于本次实际开始'});}if(errors.length)return{validation_errors:errors,draft:endDraft};}
     endDraft={name:'DR'+(++draftRevision),status:preparing?'Prepared':'Saved',form_kind:args.form_kind,revision:draftRevision,content:raw,based_on:runRecord.modified,recorded_at:'2026-11-04 09:08:00',submission_id:preparing?args.request_id:null};return{draft:endDraft,current_draft:endDraft,is_current:true,prepared:preparing};
    }
    if(name.endsWith('query_request'))return{status:runRecord.status==='Ended'?'Saved':'Prepared',execution:runRecord,draft:endDraft,request_id:args.request_id,can_retry:runRecord.status==='Running'};
    if(name.endsWith('.start')){if(!args.actual_location||!args.location_confirmed)throw Object.assign(Error('请核实并确认本次实际执行地点。'),{exc_type:'ValidationError'});runRecord={name:'RUN1',patient:'P1',company:'医院',rehab_order:'O1',treatment_task:'T1',episode:'E1',encounter_key:'ip:IP1',status:'Running',actor_name:'张治疗师',actual_location:args.actual_location,actual_start:'2026-11-04 09:03:00.123456',modified:'run-v1'};return{execution:runRecord};}
    if(name.endsWith('.observe')){observations.unshift({content:args.content,observed_at:'2026-11-04 09:04:00',actor_name:'张治疗师'});return{observation:'OBS1'};}
    if(name.endsWith('.finish')){if(args.draft_revision!==endDraft?.name||endDraft.status!=='Prepared'||args.request_id!==endDraft.submission_id)throw Error('须核对原待提交版本');Object.assign(runRecord,{status:'Ended',actual_end:args.time_mode==='Recorded'?args.actual_end.replace('T',' '):'2026-11-04 09:08:37.358023',ended_recorded_at:'2026-11-04 09:09:00',end_time_source:args.time_mode,end_entry_reason:args.entry_reason,amount:args.amount,unit:args.unit,result:args.result,reaction:args.reaction,modified:'run-v2'});endDraft={...endDraft,status:'Consumed',name:'DR'+(++draftRevision),revision:draftRevision};if(window.loseFinishResponse){window.loseFinishResponse=false;throw Error('模拟响应丢失，结果尚未确认');}return{execution:runRecord};}
    if(name.endsWith('verify_identity')){const matched=args.patient_id==='P1'&&args.episode_id==='E1';const row={name:matched?'ID1':'M1',kind:matched?'Identity':'Mismatch',actor_name:'张治疗师',checked_at:'2026-11-04 09:01:00',expires_at:'2026-11-04 09:16:00',note:matched?'人工核验依据':'核验不一致，已阻断'};checkHistory.unshift(row);identity=matched?row:null;return{matched,check:row,treatment_started:false};}
    if(name.endsWith('confirm_risk')){if(!args.onsite_clear||args.keys.length!==1)throw Error('请逐项核对全部风险及注意事项。');riskCheck={name:'R1',kind:'Risk',actor_name:'张治疗师',checked_at:'2026-11-04 09:02:00',note:'已核对'};checkHistory.unshift(riskCheck);return{matched:true,check:riskCheck,treatment_started:false};}
    throw Error(name);
   };
  });
  for(const file of ['medical_ui.css','treatment_workstation.css'])await page.addStyleTag({content:fs.readFileSync('rehab/public/css/'+file,'utf8')});
  for(const file of ['clinical.js','medical_ui.js','execution_editor.js','execution_signing.js','treatment_workstation.js'])await page.addScriptTag({content:fs.readFileSync('rehab/public/js/'+file,'utf8')});
  await page.evaluate(async()=>{rehab_clinical.api=backend;window.app=new RehabTreatmentWorkstation(document.querySelector('#app'));await app.show();});
  assert.equal(await page.getByRole('button',{name:'继续风险核验',exact:true}).count(),1,await page.locator('.rv-ws-detail').innerText());
  assert.equal(await page.getByRole('button',{name:'继续风险核验',exact:true}).isDisabled(),true);
  await page.getByLabel('患者编号',{exact:true}).fill('WRONG-PATIENT');await page.getByLabel('人工核验依据（人工方式必填，请勿填写他人资料）',{exact:true}).fill('核对纸质资料');
  await page.getByRole('button',{name:'保存身份核验',exact:true}).click();await page.getByRole('heading',{name:'现场身份不一致，已阻断',exact:true}).waitFor();
  assert(!(await page.locator('.rv-ws-detail').innerText()).includes('WRONG-PATIENT'));await page.getByRole('button',{name:'记录后重新核验',exact:true}).click();
  const values={'患者编号':'P1','患者姓名':'【演示】陈某','本次就诊标识（含 ip: 或 pe:）':'ip:IP1','治疗任务编号':'T1','康复疗程编号':'E1','人工核验依据（人工方式必填，请勿填写他人资料）':'纸质腕带与当面姓名编号核对'};
  for(const [label,value]of Object.entries(values))await page.getByLabel(label,{exact:true}).fill(value);
  await page.getByLabel('已当面核实患者身份及本次治疗项目',{exact:true}).check();
  await page.getByRole('button',{name:'取消',exact:true}).click();await page.getByRole('button',{name:'继续编辑',exact:true}).click();assert.equal(await page.getByLabel('患者编号',{exact:true}).inputValue(),'P1');
  await page.getByRole('button',{name:'保存身份核验',exact:true}).click();await page.getByRole('heading',{name:'风险注意事项与授权确认',exact:true}).waitFor();
  await page.getByRole('button',{name:'确认并准备开始',exact:true}).click();await page.getByRole('alert').filter({hasText:'请逐项核对全部风险'}).waitFor();
  await page.getByLabel('跌倒风险 · 需注意',{exact:true}).check();await page.getByLabel('已当面核实过敏及注意事项，现场无新增未处理风险',{exact:true}).check();
  await page.getByRole('button',{name:'确认并准备开始',exact:true}).click();await page.getByRole('heading',{name:'开始治疗与实际开始时间',exact:true}).waitFor();
  await page.getByRole('button',{name:'确认开始治疗',exact:true}).click();await page.getByRole('alert').filter({hasText:'请核实并确认本次实际执行地点'}).waitFor();
  await page.getByLabel('实际执行地点',{exact:true}).fill('【演示】神经内科12床旁');await page.getByLabel('已确认患者、项目及实际执行地点，可以开始本次治疗',{exact:true}).check();await page.getByRole('button',{name:'确认开始治疗',exact:true}).click();
  await page.getByRole('heading',{name:'治疗进行中与观察记录',exact:true}).waitFor();await page.getByLabel('本次过程观察',{exact:true}).fill('【演示】已观察患者耐受情况');await page.getByRole('button',{name:'暂存观察',exact:true}).click();await page.getByRole('heading',{name:'过程观察留痕',exact:true}).waitFor();
  await page.getByRole('button',{name:'结束并登记',exact:true}).click();await page.getByRole('heading',{name:'实际结束执行量与患者反应',exact:true}).waitFor();await page.getByRole('button',{name:'提交执行记录',exact:true}).click();await page.getByRole('alert').filter({hasText:'请填写实际完成量'}).waitFor();
  assert.equal(await page.locator('[aria-invalid="true"]').count(),4);await page.screenshot({path:`D:/frappe/.codex-tmp/v3-end-errors-${width}.png`,fullPage:true});
  await page.getByLabel('实际完成量',{exact:true}).fill('2');await page.getByLabel('实际量单位',{exact:true}).selectOption('组');await page.getByLabel('本次实际执行结果',{exact:true}).fill('【演示】实际完成两组');
  await page.getByRole('button',{name:'保存草稿',exact:true}).click();await page.getByRole('status').filter({hasText:'本人草稿 V1 已保存'}).waitFor();
  await page.evaluate(async()=>{app.executionDraftMemory?.clear();await app.open('T1','end');});assert.equal(await page.getByLabel('实际完成量',{exact:true}).inputValue(),'2');assert.equal(await page.getByLabel('患者反应',{exact:true}).inputValue(),'');
  await page.getByLabel('结束登记方式',{exact:true}).selectOption('Recorded');await page.getByLabel('实际结束',{exact:true}).fill('2026-11-04T09:02');await page.getByRole('button',{name:'提交执行记录',exact:true}).click();await page.getByRole('alert').filter({hasText:'实际结束须晚于本次实际开始'}).waitFor();assert.equal(await page.getByLabel('实际结束',{exact:true}).inputValue(),'2026-11-04T09:02');
  await page.getByLabel('实际结束',{exact:true}).fill('2026-11-04T09:08:37');await page.getByLabel('补录说明',{exact:true}).fill('【演示】患者转运后本人补录，保留原始发生时间');
  await page.getByLabel('患者反应',{exact:true}).fill('【演示】治疗后无新增不适');await page.evaluate(()=>{loseFinishResponse=true;});await page.getByRole('button',{name:'修正后提交',exact:true}).click();
  await page.getByRole('heading',{name:'重复提交与网络恢复结果核对',exact:true}).waitFor();await page.getByRole('button',{name:'查询原请求',exact:true}).click();await page.getByRole('status').filter({hasText:'已找到原提交结果'}).waitFor();
  await page.screenshot({path:`D:/frappe/.codex-tmp/v3-end-recovered-${width}.png`,fullPage:true});
  assert.equal(await page.evaluate(()=>calls.filter(c=>c.name.endsWith('.finish')).length),1);await page.getByRole('button',{name:'打开原执行记录',exact:true}).click();await page.getByRole('heading',{name:'治疗师签名与患者确认',exact:true}).waitFor();
  assert.equal(await page.getByRole('button',{name:'签署后查看结果',exact:true}).isDisabled(),true);assert.equal(await page.getByRole('button',{name:'暂存观察',exact:true}).count(),0);
  assert.equal(await page.locator('.rv-ws-detail').evaluate(el=>el.scrollWidth<=el.clientWidth+1),true);assert.deepEqual(errors,[]);
  await page.screenshot({path:`D:/frappe/.codex-tmp/onsite-checks-${width}.png`});await page.close();console.log('ONSITE_IDENTITY_MISMATCH_RISK_OK',width);
 }}finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1});
