const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('C:/Users/ADMINIST/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const root='D:/frappe/.codex-tmp/menu-data-verification',privateRoot='C:/Users/ADMINIST/.codex/private/rehab-20261022';
const actors=[1,2].map(number=>JSON.parse(fs.readFileSync(path.join(privateRoot,`education-portal${number===1?'':'2'}-formal.json`),'utf8')));
const fields=fs.readFileSync(path.join(privateRoot,'康复系统登录资料.txt'),'utf8').split(/\r?\n/).flatMap(line=>{const m=line.match(/^\s*(?:[-*]\s+)?([^:：=]+?)\s*[:：=]\s*(.+?)\s*$/);return m?[{key:m[1],value:m[2].replace(/^`([^`]+)`$/,'$1')}]:[];});
const administrator={user:fields.find(row=>/账号|帐号|用户名|username|admin_user/i.test(row.key))?.value,password:fields.find(row=>/密码|password|admin_password/i.test(row.key))?.value};
const safe=value=>[...actors,administrator].reduce((text,actor)=>text.replaceAll(actor.password||'__unused__','[SECRET]').replaceAll(actor.user||'__unused__','[ACCOUNT]'),String(value)).split('Call log:')[0].slice(0,800);
const phase=process.env.EDUCATION_PHASE||'enroll',report={passed:false,phase,stage:'login',checks:[],created:[],errors:[]};fs.mkdirSync(root,{recursive:true}); const progress=setInterval(()=>fs.writeFileSync(path.join(root,"education-delivery-progress.json"),JSON.stringify({phase,stage:report.stage,checks:report.checks})),5000); progress.unref();
(async()=>{
 let browser;const contexts=[];
 try{
  browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
  const session=async(actor)=>{
   const context=await browser.newContext({baseURL:'https://rehab.myyr.top',viewport:{width:1700,height:1150},locale:'zh-CN'});contexts.push(context);
   assert.ok((await context.request.post('/api/method/login',{form:{usr:actor.user,pwd:actor.password}})).ok());
   const page=await context.newPage();page.setDefaultTimeout(40000);page.on('pageerror',error=>report.errors.push(safe(error.message)));return{context,page};
  };
  const popup=page=>page.locator('.ant-modal:visible').last();
  const drawer=page=>page.locator('.ant-drawer-open').last();
  const choose=async(page,scope,name,label)=>{
   const input=scope.locator(`input[id="${name}"],input[id$="_${name}"]`);await input.click();if(await input.isEditable())await input.fill(label);
   const owner=await input.getAttribute('aria-controls');assert.ok(owner);
   const menu=page.locator('.ant-select-dropdown:visible').filter({has:page.locator(`[id=${JSON.stringify(owner)}]`)});
   await menu.locator('.ant-select-item-option-content').getByText(label,{exact:true}).click();await input.press('Tab');
  };
  const request=async(context,page,method,args={})=>{
   const token=await page.locator('meta[name="frappe-csrf-token"]').getAttribute('content');
   const response=await context.request.post('/api/method/rehab.'+method,{headers:{'X-Frappe-CSRF-Token':token},data:args});
   const data=await response.json();assert.ok(response.ok()&&!data.exc,`Native ${method} HTTP ${response.status()}`);return data.message;
  };
  const consent=async(index)=>{
   const current=await session(actors[index]);const {page,context}=current;
   await page.goto('/rehab/my-education',{waitUntil:'domcontentloaded'});
   await page.getByText(/【演示】宣教闭环专用患者/).first().waitFor();
   const initial=await request(context,page,'education_api.get_patient_portal');
   if(initial.accesses[0].status!=='Active'){
    await page.getByRole('button',{name:'阅读患者服务范围',exact:true}).waitFor();
    await page.getByRole('button',{name:'阅读患者服务范围',exact:true}).click();
    await popup(page).getByText('本人已阅读，并同意上述服务范围',{exact:true}).click();
    const response=page.waitForResponse(r=>r.url().includes('patient_portal_api.accept_consent')&&r.request().method()==='POST');
    await popup(page).getByRole('button',{name:/确\s*[认定]/}).click();assert.equal((await(await response).json()).message.status,'Active');
    await page.locator('.ant-modal:visible').waitFor({state:'hidden'});
   }
   if(!initial.accesses[0].education){
    await page.getByRole('button',{name:'阅读并开启宣教服务',exact:true}).waitFor();
    await page.getByRole('button',{name:'阅读并开启宣教服务',exact:true}).click();
    await popup(page).getByText('本人已阅读，并同意上述服务范围',{exact:true}).click();
    const response=page.waitForResponse(r=>r.url().includes('education_api.enroll')&&r.request().method()==='POST');
    await popup(page).getByRole('button',{name:/确\s*[认定]/}).click();assert.equal((await(await response).json()).message.status,'Active');
    await page.locator('.ant-modal:visible').waitFor({state:'hidden'});
   }
   await page.locator('.ant-table-wrapper').waitFor();
   const portal=await request(context,page,'education_api.get_patient_portal');assert.equal(portal.accesses.length,1);assert.equal(portal.accesses[0].status,'Active');assert.ok(portal.accesses[0].education);
   report.checks.push({actor:index+1,actual_patient_ui_confirmation:true});return{...current,grant:portal.accesses[0]};
  };
  if(phase==='enroll'){
   for(let index=0;index<actors.length;index++){report.stage='consent_'+(index+1);const actor=await consent(index);await actor.page.getByRole('tab',{name:'服务授权',exact:true}).click();await actor.page.screenshot({path:path.join(root,`education-patient-${index+1}-consent.png`),fullPage:false});}
  }else if(phase==='renewal'){
   report.stage='receipt_close_and_renewal';const patient=await consent(0);const {page,context,grant}=patient;
   const initial=await request(context,page,'education_api.get_patient_queue',{name:grant.name,state:'Acknowledged'});assert.ok(initial.total>=60);
   await page.locator('.ant-table-tbody .ant-table-row').first().getByRole('button',{name:'查看资料',exact:true}).click();
   const received=drawer(page).getByRole('button',{name:'确认收到资料',exact:true});
   if(await received.isVisible()){
    await received.click();await popup(page).getByText('本人已收到这份宣教资料',{exact:true}).click();
    const receipt=page.waitForResponse(r=>r.url().includes('education_api.acknowledge')&&r.request().method()==='POST');
    await popup(page).getByRole('button',{name:/确\s*[认定]/}).click();assert.ok((await(await receipt).json()).message.record.acknowledged_at);
    await page.locator('.ant-modal:visible').waitFor({state:'hidden'});
   }
   await drawer(page).getByRole('button',{name:/Close|关闭/}).click();await page.locator('.ant-drawer-open').waitFor({state:'hidden'});
   const queue=await request(context,page,'education_api.get_patient_queue',{name:grant.name,search:'审核版'});
   const body=await request(context,page,'education_api.open_patient_assignment',{name:queue.rows[0].name});const url=body.media[0].url;
   assert.equal((await context.request.get(url,{headers:{Range:'bytes=0-31'}})).status(),206);
   await page.getByRole('tab',{name:'服务授权',exact:true}).click();await page.getByRole('button',{name:'关闭宣教服务',exact:true}).click();
   await popup(page).locator('#patient_education_operation_reason').fill('【演示】本人实际关闭，核验停止访问及历史保留。');
   let response=page.waitForResponse(r=>r.url().includes('education_api.unenroll')&&r.request().method()==='POST');
   await popup(page).getByRole('button',{name:/确\s*[认定]/}).click();assert.equal((await(await response).json()).message.status,'Revoked');
   await page.locator('.ant-modal:visible').waitFor({state:'hidden'});
   assert.ok([400,403].includes((await context.request.get(url)).status()));
   await page.getByRole('button',{name:'开启宣教服务',exact:true}).waitFor();await page.getByRole('button',{name:'开启宣教服务',exact:true}).click();
   await popup(page).getByText('本人已阅读，并同意上述服务范围',{exact:true}).click();response=page.waitForResponse(r=>r.url().includes('education_api.enroll')&&r.request().method()==='POST');
   await popup(page).getByRole('button',{name:/确\s*[认定]/}).click();assert.equal((await(await response).json()).message.status,'Active');await page.locator('.ant-modal:visible').waitFor({state:'hidden'});
   const restored=await request(context,page,'education_api.get_patient_queue',{name:grant.name,state:'Acknowledged'});assert.ok(restored.total>=60);
   await page.screenshot({path:path.join(root,'education-patient-renewal.png'),fullPage:false});
   report.checks.push({receipt_save_then_close:true,patient_revoke_blocks_bytes:true,renewal_preserves_history:true,persisted_received_receipts:restored.total});
  }else{
   report.stage='staff_list';const staff=await session(administrator);const {page,context}=staff;
   await page.goto('/rehab/06/03',{waitUntil:'domcontentloaded'});await page.getByRole('tab',{name:'患者宣教与回执',exact:true}).click();
   await page.locator('.ant-table-tbody .ant-table-row:visible').first().waitFor();
   await choose(page,page,'education_assignment_query_company','【演示】康复业务中心');await page.getByRole('button',{name:/查\s*询/}).last().click();
   await page.locator('.ant-pagination-item[title="3"]:visible').click();await page.locator('.ant-pagination-item-active[title="3"]').waitFor();
   await page.screenshot({path:path.join(root,'education-staff-assignments.png'),fullPage:false});
   const options=await request(context,page,'education_api.get_options',{company:'【演示】康复业务中心',search:'宣教闭环专用患者'});assert.equal(options.recipients.filter(row=>row.ready).length,2);
   const sources=await request(context,page,'education_api.get_articles',{company:'【演示】康复业务中心',search:'审核版'});assert.ok(sources.articles.length);
   report.stage='staff_crud';
   const create=async()=>{
    await page.getByRole('button',{name:/新建患者宣教/}).click();await choose(page,popup(page),'company','【演示】康复业务中心');
    await choose(page,popup(page),'access_name','【演示】宣教闭环专用患者2');await choose(page,popup(page),'article',sources.articles[0].title);
    await popup(page).locator('#education_editor_staff_note').fill('【演示】原生界面新增、编辑和回执操作核验。');
    const response=page.waitForResponse(r=>r.url().includes('education_api.create_assignment')&&r.request().method()==='POST');
    await popup(page).getByRole('button',{name:'保存宣教草稿',exact:true}).click();const value=(await(await response).json()).message;assert.ok(value?.record?.name);report.created.push(value.record.name);
    await page.locator('.ant-modal:visible').waitFor({state:'hidden'});return value;
   };
   await create();await drawer(page).getByRole('button',{name:'编辑草稿',exact:true}).click();await popup(page).locator('#education_editor_staff_note').fill('【演示】真实编辑后的患者可见说明。');
   let response=page.waitForResponse(r=>r.url().includes('education_api.update_assignment')&&r.request().method()==='POST');await popup(page).getByRole('button',{name:'保存宣教草稿',exact:true}).click();assert.equal((await(await response).json()).message.record.staff_note,'【演示】真实编辑后的患者可见说明。');
   await page.locator('.ant-modal:visible').waitFor({state:'hidden'});await drawer(page).getByRole('button',{name:'发送到患者服务',exact:true}).click();
   await popup(page).getByText('已核对患者、宣教资料及患者可见说明',{exact:true}).click();await popup(page).locator('#education_operation_reason').fill('【演示】核对专用虚构患者后实际发送。');
   response=page.waitForResponse(r=>r.url().includes('education_api.change_assignment')&&r.request().method()==='POST');await popup(page).getByRole('button',{name:/确\s*[认定]/}).click();assert.equal((await(await response).json()).message.record.status,'Available');
   await page.locator('.ant-modal:visible').waitFor({state:'hidden'});await drawer(page).getByRole('button',{name:'撤回发送',exact:true}).click();await popup(page).locator('#education_operation_reason').fill('【演示】核验撤回，保留原发送历史。');
   response=page.waitForResponse(r=>r.url().includes('education_api.change_assignment')&&r.request().method()==='POST');await popup(page).getByRole('button',{name:/确\s*[认定]/}).click();assert.equal((await(await response).json()).message.record.status,'Withdrawn');await page.locator('.ant-modal:visible').waitFor({state:'hidden'});
   await drawer(page).getByRole('button',{name:/Close|关闭/}).click();await page.locator('.ant-drawer-open').waitFor({state:'hidden'});
   await create();await drawer(page).getByRole('button',{name:'删除草稿',exact:true}).click();await popup(page).locator('#education_operation_reason').fill('【演示】结束草稿操作核验，保留历史。');
   response=page.waitForResponse(r=>r.url().includes('education_api.change_assignment')&&r.request().method()==='POST');await popup(page).getByRole('button',{name:/确\s*[认定]/}).click();assert.equal((await(await response).json()).message.record.status,'Deleted');await page.locator('.ant-modal:visible').waitFor({state:'hidden'});await drawer(page).getByRole('button',{name:/Close|关闭/}).click();await page.locator('.ant-drawer-open').waitFor({state:'hidden'});
   report.checks.push({staff_native_create_edit_send_withdraw_delete:true});
   report.stage='batch';await page.getByRole('button',{name:/批量创建并发送/}).click();await choose(page,popup(page),'company','【演示】康复业务中心');
   await choose(page,popup(page),'accesses','【演示】宣教闭环专用患者');await choose(page,popup(page),'accesses','【演示】宣教闭环专用患者2');await choose(page,popup(page),'article','【演示】批量宣教发送交互核验');
   await popup(page).locator('#education_editor_staff_note').fill('【演示】实际批量发送到两位虚构患者的站内入口。');await popup(page).getByText('已核对所选患者、资料内容及本人宣教服务状态',{exact:true}).click();
   response=page.waitForResponse(r=>r.url().includes('education_api.batch_send')&&r.request().method()==='POST');await popup(page).getByRole('button',{name:'确认批量发送',exact:true}).click();const batch=(await(await response).json()).message;assert.equal(batch.count,2);report.checks.push({actual_batch_count:2});
   report.stage='patient_received';const patient=await session(actors[0]);await patient.page.goto('/rehab/my-education',{waitUntil:'domcontentloaded'});await patient.page.locator('.ant-table-tbody .ant-table-row').first().waitFor();
   const portal=await request(patient.context,patient.page,'education_api.get_patient_portal');const grant=portal.accesses[0];
   const queue=await request(patient.context,patient.page,'education_api.get_patient_queue',{name:grant.name,search:'审核版'});assert.ok(queue.total>=60);
   await patient.page.locator('#patient_education_query_search').fill('审核版');await patient.page.getByRole('button',{name:/查\s*询/}).click();await patient.page.locator('.ant-pagination-item[title="3"]').click();
   await patient.page.screenshot({path:path.join(root,'education-patient-received.png'),fullPage:false});
   await patient.page.locator('.ant-table-tbody .ant-table-row').first().getByRole('button',{name:'查看资料',exact:true}).click();await drawer(patient.page).locator('video').waitFor();
   await patient.page.waitForFunction(()=>[...document.querySelectorAll('.ant-drawer-open img')].some(image=>image.complete&&image.naturalWidth>0));
   await drawer(patient.page).locator('video').evaluate(async video=>{await video.play();});await patient.page.waitForFunction(()=>[...document.querySelectorAll('video')].some(video=>video.currentTime>0));
   await drawer(patient.page).locator('video').evaluate(video=>video.pause());await drawer(patient.page).getByRole('button',{name:'确认收到资料',exact:true}).click();await popup(patient.page).getByText('本人已收到这份宣教资料',{exact:true}).click();
   response=patient.page.waitForResponse(r=>r.url().includes('education_api.acknowledge')&&r.request().method()==='POST');await popup(patient.page).getByRole('button',{name:/确\s*[认定]/}).click();assert.ok((await(await response).json()).message.record.acknowledged_at);await patient.page.locator('.ant-modal:visible').waitFor({state:'hidden'});
   await patient.page.screenshot({path:path.join(root,'education-patient-detail.png'),fullPage:false});await drawer(patient.page).getByRole('button',{name:/Close|关闭/}).click();
   // Authenticated fictitious software-client receipts; these do not claim human comprehension or treatment.
   report.stage='sixty_receipts';let material;
   for(let number=1;number<=3;number++){
    const list=await request(patient.context,patient.page,'education_api.get_patient_queue',{name:grant.name,search:'审核版',page:number});
    for(const item of list.rows){const opened=await request(patient.context,patient.page,'education_api.open_patient_assignment',{name:item.name});material=opened.media[0];if(!opened.record.acknowledged_at)await request(patient.context,patient.page,'education_api.acknowledge',{name:item.name,expected_modified:opened.record.modified,confirmed:true});}
   }
   const receipts=await request(patient.context,patient.page,'education_api.get_patient_queue',{name:grant.name,state:'Acknowledged'});assert.ok(receipts.total>=60);
   const second=await session(actors[1]);await second.page.goto('/rehab/my-education',{waitUntil:'domcontentloaded'});
   const token=await second.page.locator('meta[name="frappe-csrf-token"]').getAttribute('content');
   const foreign=await second.context.request.post('/api/method/rehab.education_api.open_patient_assignment',{headers:{'X-Frappe-CSRF-Token':token},data:{name:receipts.rows[0].name}});assert.ok([400,403].includes(foreign.status()));
   const before=await patient.context.request.get(material.url,{headers:{Range:'bytes=0-31'}});assert.equal(before.status(),206);
   report.checks.push({patient_paging:true,protected_image_video:true,actual_open_and_received_receipts:receipts.total,foreign_patient_denied:true,range_stream:true});
   report.stage='revoke_and_renew';await patient.page.getByRole('tab',{name:'服务授权',exact:true}).click();await patient.page.getByRole('button',{name:'关闭宣教服务',exact:true}).click();await popup(patient.page).locator('#patient_education_operation_reason').fill('【演示】核验关闭后停止访问，保留发送和回执历史。');
   response=patient.page.waitForResponse(r=>r.url().includes('education_api.unenroll')&&r.request().method()==='POST');await popup(patient.page).getByRole('button',{name:/确\s*[认定]/}).click();assert.equal((await(await response).json()).message.status,'Revoked');await patient.page.locator('.ant-modal:visible').waitFor({state:'hidden'});
   const blocked=await patient.context.request.get(material.url);assert.ok([400,403].includes(blocked.status()));
   await patient.page.getByRole('button',{name:'开启宣教服务',exact:true}).click();await popup(patient.page).getByText('本人已阅读，并同意上述服务范围',{exact:true}).click();response=patient.page.waitForResponse(r=>r.url().includes('education_api.enroll')&&r.request().method()==='POST');await popup(patient.page).getByRole('button',{name:/确\s*[认定]/}).click();assert.equal((await(await response).json()).message.status,'Active');
   const restored=await request(patient.context,patient.page,'education_api.get_patient_queue',{name:grant.name,state:'Acknowledged'});assert.ok(restored.total>=60);report.checks.push({patient_revoke_blocks_bytes:true,renewal_preserves_history:true});
  }
  assert.deepEqual(report.errors,[]);report.passed=true;
 }catch(error){report.failure=safe(error.message);for(const context of contexts){const pages=context.pages();if(pages.length)await pages[0].screenshot({path:path.join(root,`education-${phase}-failure-${contexts.indexOf(context)}.png`),fullPage:false}).catch(()=>{});}}
 finally{for(const context of contexts)await context.request.get('/api/method/logout').catch(()=>{});if(browser)await browser.close();fs.writeFileSync(path.join(root,`education-delivery-${phase}.json`),JSON.stringify(report,null,2));process.stdout.write(JSON.stringify(report,null,2)+'\n');if(!report.passed)process.exitCode=1;}
})();
