const fs=require('fs'),assert=require('assert/strict'),{chromium}=require('playwright');
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.REHAB_TEST_BROWSER});
 try{for(const width of [390,1440,1920]){
  const page=await browser.newPage({viewport:{width,height:1080}}),errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.setContent('<html><meta charset="utf-8"><body style="margin:0"><main id="app"></main></body></html>');
  await page.evaluate(()=>{
   if(!crypto.randomUUID)crypto.randomUUID=()=>String(Math.random());window.route=['rehab-treatment-workstation'];window.calls=[];
   window.frappe={get_route:()=>route,set_route:(...args)=>{route=args;},router:{on(){}},ui:{make_app_page:({parent})=>({main:parent,set_secondary_action(){}}),form:{make_control:({parent,df})=>{const root=document.createElement('label'),input=document.createElement('input');root.className='rv-field';root.textContent=df.label;input.setAttribute('aria-label',df.label);root.append(input);parent.append(root);return{$input:{attr:(k,v)=>input.setAttribute(k,v)},set_value:v=>input.value=v,get_value:()=>input.value};}}}};
   window.row={name:'T1',patient:'P1',patient_name:'【演示】陈某',starts_at:'2026-11-04 09:00:00',ends_at:'2026-11-04 09:30:00',therapy_type:'床旁运动治疗',rehab_order:'O1',assigned_to_name:'张治疗师',state:'pending',state_label:'待领取',status:'Scheduled',care_setting:'Bedside',modified:'v1',execution:{order_ready:false,label:'待CA签章',reason:'医嘱签章尚未验证'},own:true,tcm:{state:'none'}};
   window.claimed=false;window.ready=false;window.backend=async(name,args)=>{calls.push({name,args});
    if(name.endsWith('get_tasks'))return{rows:args.tab==='running'?[]:[row],total:args.tab==='running'?0:1,page:1,has_more:false,date:'2026-11-04',scope:'mine',timezone:'Asia/Shanghai',now:'2026-11-04 09:00:00',current_user_name:'张治疗师',can_execute:true};
    if(name.endsWith('get_task'))return{task:{...row,status:window.historical?'Completed':claimed?'Accepted':'Scheduled',therapy_session:window.historical?'SESSION-OLD':null,execution:{...row.execution,order_ready:ready},tcm:{state:'none'}},identity:{patient:'P1',patient_name:'【演示】陈某'},visit:{key:'ip:IP1',name:'IP1',department:'神经内科',bed:'12床'},episodes:[{name:'C1'}],episode:'C1',responsible_name:'张治疗师',current_user_name:'张治疗师',qualification:{available:true,passed:ready,reason:ready?'当前资质通过':'资质需核对'},capabilities:{can_accept:ready&&!claimed},preflight_notice:'签到不能替代现场身份核验。'};
    if(name.endsWith('claim')){claimed=true;return{treatment_started:false,billing_created:false};}throw Error(name);
   };
  });
  await page.addStyleTag({content:fs.readFileSync('rehab/public/css/medical_ui.css','utf8')});await page.addStyleTag({content:fs.readFileSync('rehab/public/css/treatment_workstation.css','utf8')});
  for(const name of ['clinical.js','medical_ui.js','treatment_workstation.js'])await page.addScriptTag({content:fs.readFileSync('rehab/public/js/'+name,'utf8')});
  await page.evaluate(async()=>{rehab_clinical.api=backend;window.app=new RehabTreatmentWorkstation(document.querySelector('#app'));await app.show();});
  assert.equal(await page.locator('.rv-table tbody tr').count(),1);assert.deepEqual(await page.locator('.rv-table th').allTextContents(),['任务','患者','时间 / 项目','医嘱','状态','操作']);
  await page.getByRole('tab',{name:'执行中',exact:true}).click();await page.getByRole('heading',{name:'当前条件下暂无治疗任务'}).waitFor();assert((await page.locator('.rv-empty').innerText()).includes('实际开始'));
  await page.getByRole('tab',{name:'全部任务',exact:true}).click();await page.locator('.rv-table tbody tr').waitFor();
  await page.evaluate(async()=>{route=['rehab-treatment-workstation','T1','claim'];await app.show();});
  assert.equal(await page.getByRole('button',{name:'确认领取',exact:true}).isDisabled(),true);assert((await page.locator('.rv-ws-detail').innerText()).includes('医嘱签章尚未验证'));
  await page.evaluate(async()=>{ready=true;await app.show();});await page.getByLabel('交接说明',{exact:true}).fill('已核对本次任务，保留领取说明');
  await page.getByRole('button',{name:'取消',exact:true}).click();await page.getByRole('button',{name:'继续编辑',exact:true}).click();assert.equal(await page.getByLabel('交接说明',{exact:true}).inputValue(),'已核对本次任务，保留领取说明');
  await page.getByRole('button',{name:'确认领取',exact:true}).click();await page.getByRole('heading',{name:'治疗前患者任务二次核对'}).waitFor();assert((await page.locator('.rv-ws-detail').innerText()).includes('已接单，实际开始尚须另行登记'));assert.equal(await page.evaluate(()=>calls.filter(x=>x.name.endsWith('.claim')).length),1);
  await page.evaluate(async()=>{route=['rehab-treatment-workstation','T1','bedside'];await app.show();});
  await page.getByRole('heading',{name:'移动床旁执行核验'}).waitFor();assert((await page.locator('.rv-ws-detail').innerText()).includes('12床'));assert.equal(await page.getByRole('button',{name:'开始床旁治疗',exact:true}).count(),0);
  assert.equal(await page.locator('.rv-ws-detail').evaluate(el=>el.scrollWidth<=el.clientWidth+1),true);await page.screenshot({path:`D:/frappe/.codex-tmp/treatment-workstation-${width}.png`});await page.evaluate(async()=>{historical=true;route=['rehab-treatment-workstation','T1','verify'];await app.show();});await page.getByRole('heading',{name:'治疗任务历史详情',exact:true}).waitFor();assert((await page.locator('.rv-ws-detail').innerText()).includes('SESSION-OLD'));assert.equal(await page.getByRole('heading',{name:'现场二次核对',exact:true}).count(),0);assert((await page.locator('.rv-ws-detail').innerText()).includes('历史任务只读查看'));assert.deepEqual(errors,[]);
  await page.close();console.log('TREATMENT_WORKSPACE_RECEIPT_PREFLIGHT_OK',width);
 }}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
