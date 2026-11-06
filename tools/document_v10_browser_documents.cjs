/* Historical 35b3cb4 document UI and anonymous handwriting acceptance.
 * The redesigned 07-01 interface is verified by document_v10_reference_browser.cjs.
 * Keep this script with its original result evidence; its old form locators are not the current UI contract.
 */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright');
const O='/home/zyd/frappe/operations/rehab-v10-20261106',base='http://127.0.0.1:18096';
const f=JSON.parse(fs.readFileSync('/home/zyd/frappe/operations/rehab-discharge-20261102/v9-treatment-fixture.json','utf8'));
assert(f.prefix.startsWith('QA-V9-TREATMENT-'));
const out=O+'/v10-ui-documents';fs.mkdirSync(out,{recursive:true,mode:0o700});
const report={checked:[],errors:[],failures:[],screenshots:[],created:{}};
let browser,staff,patient,page,terminal,step='start';
const query=new URLSearchParams({p:f.patient,enc:f.encounter,ep:f.episode}).toString();
const args=r=>{try{return r.request().postDataJSON()||{};}catch{return {};}};
const pass=s=>{report.checked.push(s);console.log('PASS',s);};
const shot=async(label,target=page)=>{await target.screenshot({path:path.join(out,label+'.png'),animations:'disabled',fullPage:false});report.screenshots.push(label+'.png');};
const rpc=async(method,data={})=>{
 const r=await page.evaluate(async({method,data})=>{const r=await fetch('/api/method/rehab.document_v10_api.'+method,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Frappe-CSRF-Token':document.querySelector('meta[name="frappe-csrf-token"]')?.content||''},body:JSON.stringify(data)});return {status:r.status,body:await r.json()};},{method,data});
 assert.equal(r.status,200,'RPC '+method+' '+JSON.stringify(r.body._server_messages||''));assert(!r.body.exc);return r.body.message;
};
async function go(menu,name=''){
 step='load '+menu;await page.goto(base+'/rehab/07/'+menu+'?'+query+(name?'&record='+encodeURIComponent(name):''),{waitUntil:'networkidle',timeout:60000});
 await page.locator('.document-workspace').waitFor();assert.equal(await page.getByText('操作未完成，请核对信息后重试。',{exact:true}).count(),0);
}
async function command(action,click){
 const pending=page.waitForResponse(r=>r.url().includes('/rehab.document_v10_api.command')&&args(r).action===action,{timeout:30000});await click();const r=await pending,body=await r.json();
 assert.equal(r.status(),200,action+' '+JSON.stringify(body._server_messages||''));assert(body.message?.found&&body.message?.request_id);return body.message;
}
async function select(label,choice,root=page){const el=root.getByLabel(label,{exact:true});await el.click();await page.locator('.ant-select-dropdown:visible .ant-select-item-option-content').filter({hasText:choice}).first().click();}
async function date(label,value,root=page){const el=root.getByLabel(label,{exact:true});await el.fill(value);await el.press('Enter');const ok=page.locator('.ant-picker-dropdown:visible .ant-picker-ok button');if(await ok.count())await ok.click();await el.press('Tab');}
async function main(){
 browser=await chromium.launch({headless:true,executablePath:'/home/zyd/.cache/ms-playwright/chromium-1228/chrome-linux/chrome',args:['--no-sandbox']});
 staff=await browser.newContext({viewport:{width:1920,height:1080},locale:'zh-CN'});page=await staff.newPage();
 page.on('pageerror',e=>report.errors.push(e.message));page.on('response',r=>{if(r.status()>=500||r.status()===403||r.status()>=400&&r.url().includes('/assets/rehab/frontend/'))report.failures.push({status:r.status(),path:new URL(r.url()).pathname});});
 assert.equal((await page.request.post(base+'/api/method/login',{form:{usr:f.users.doctor.user,pwd:f.users.doctor.password}})).status(),200);
 for(const width of (process.env.V10_DOC_QUICK==='1'?[1920]:[1920,1440,390])){await page.setViewportSize({width,height:width===390?844:1080});for(const menu of ['01','02']){await go(menu);assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+2),false,'Queue overflow '+menu);await shot(menu+'-queue-'+width);pass(menu+' real queue '+width);}}
 if(process.env.V10_DOC_LAYOUT_ONLY==='1'){
  await go('01');assert.deepEqual(await page.locator('.document-workspace [role="tab"]').allTextContents(),['全部文书','评估报告','治疗记录','知情同意','沟通与小结']);pass('document categories match the five V10 reference tabs');
  const prior=JSON.parse(fs.readFileSync(out+'/results.json','utf8'));assert(prior.created.document);report.created=prior.created;
  const scope={patient:f.patient,encounter:f.encounter,episode:f.episode};
  const rawSources=await rpc('source_options',scope),documentSources=await rpc('preview',{menu:'01',action:'sources',data:scope});assert(rawSources.some(r=>r.type==='Order'));assert(documentSources.rows.length>0);assert(documentSources.rows.every(r=>!['Order','CareCourse'].includes(r.type)));pass('document discovery excludes clinical activities while consent and quality sources remain available');
  const grouped=await rpc('queue',{menu:'01',filters:{patient:f.patient,encounter:f.encounter,patient_episode:f.episode,type:'CommunicationSummary'},page:1});assert(grouped.rows.length>0);assert(grouped.rows.every(r=>['Communication','Summary'].includes(r.type)));assert(grouped.rows.some(r=>r.name===prior.created.document));pass('combined communication and summary tab filters actual persisted documents');
  for(const menu of ['01','02']){await go(menu,prior.created.document);const identity=await page.locator('.document-identity').first().innerText();assert(!identity.includes('Pending Signature')&&!identity.includes('Not Archived'));await shot(menu+'-detail-390-final');}pass('document and signing identity use Chinese status labels');
  assert.deepEqual(report.errors,[]);assert.deepEqual(report.failures,[]);pass('final document browser console and HTTP checks clean');return;
 }
 await page.setViewportSize({width:1920,height:1080});await go('01');
 const opt=await rpc('options',{patient:f.patient,encounter:f.encounter,episode:f.episode});
 step='communication draft';await page.getByRole('button',{name:'沟通记录',exact:true}).click();const drawer=page.locator('.ant-drawer:visible');
 await date('实际沟通时间',opt.date+' 00:01',drawer);await drawer.getByLabel('实际参与人',{exact:true}).fill('【演示】V10浏览器验收医护与患者');
 const body='【演示】本记录仅用于软件界面验收，验证正文唯一来源和独立签署。';
 await drawer.getByLabel('沟通事项与实际内容',{exact:true}).fill(body);await drawer.getByLabel('沟通结论与后续安排',{exact:true}).fill('【演示】继续软件验收，不代表临床诊疗事实。');await drawer.getByLabel('补记原因与依据（补记时填写）',{exact:true}).fill('【演示】测试补记留痕。');await shot('01-communication-form-1920');
 await drawer.getByRole('button',{name:/^关\s*闭$/}).last().click();await page.locator('.ant-modal:visible .ant-modal-confirm-title').waitFor();await page.locator('.ant-modal:visible').getByRole('button',{name:'继续填写',exact:true}).click();assert.equal(await drawer.getByLabel('沟通事项与实际内容',{exact:true}).inputValue(),body);pass('unsaved source remains protected when closing its form');
 const saved=await command('document_save',()=>drawer.getByRole('button',{name:'保存草稿并预览',exact:true}).click());report.created.document=saved.name;
 await page.waitForURL('**record='+saved.name);await page.getByRole('article').waitFor();assert.equal((await rpc('detail',{menu:'01',name:saved.name})).content.body,body);pass('communication form saves exact source and navigates to actual draft');await shot('01-draft-1920');
 step='freeze responsible signers';await page.getByRole('button',{name:'核对并提交待签',exact:true}).click();await drawer.getByRole('checkbox',{name:'本版本须患者本人或合法代理确认',exact:true}).check();await drawer.getByRole('checkbox',{name:'已核对正文、患者、来源及签署责任，提交当前版本',exact:true}).check();await shot('01-submit-responsibilities-1920');await command('document_submit',()=>drawer.getByRole('button',{name:'确认当前版本并提交待签',exact:true}).click());
 await page.waitForURL('**/07/02?**');await page.getByRole('heading',{name:'签署前文书核对',exact:true}).waitFor();assert.equal((await rpc('detail',{menu:'02',name:saved.name})).status,'Pending Signature');pass('exact source version freezes and opens signing workspace');await shot('02-preview-1920');
 await page.getByRole('button',{name:'多人签署进度',exact:true}).click();await shot('02-chain-1920');await page.getByRole('button',{name:'签名前核对',exact:true}).count();
 step='open patient terminal';await page.getByRole('button',{name:'开启患者确认终端',exact:true}).click();await select('当前签署人身份核验方式','有效身份资料核对',drawer);await drawer.getByLabel('身份核验记录与依据',{exact:true}).fill('【演示】独立匿名浏览器确认当前测试患者及文书。');await drawer.getByRole('checkbox').check();await shot('02-identity-1920');
 const opened=await command('terminal_open',()=>drawer.getByRole('button',{name:'确认核验并开启专用终端',exact:true}).click());assert(opened.terminal_url&&!opened.terminal_url.includes('password'));report.created.session=opened.session;pass('actual identity verification creates scoped terminal');
 patient=await browser.newContext({viewport:{width:1440,height:1000},locale:'zh-CN'});terminal=await patient.newPage();terminal.on('pageerror',e=>report.errors.push(e.message));
 await terminal.goto(base+opened.terminal_url,{waitUntil:'networkidle'});await terminal.getByRole('checkbox',{name:'我已阅读本次文书，确认由我本人签署',exact:true}).waitFor();assert.equal(new URL(terminal.url()).hash,'');assert.equal(await terminal.locator('.ant-layout-sider').count(),0);assert.equal(await terminal.getByRole('button',{name:'保存本人确认',exact:true}).isDisabled(),true);await shot('02-patient-terminal-1440',terminal);pass('anonymous terminal has no staff shell and no preselected intention');
 step='real handwritten capture';await terminal.getByRole('checkbox').check();const box=await terminal.locator('canvas').boundingBox();assert(box);await terminal.mouse.move(box.x+box.width*.15,box.y+box.height*.3);await terminal.mouse.down();for(const [x,y] of [[.25,.65],[.4,.2],[.5,.6],[.7,.4],[.85,.65]])await terminal.mouse.move(box.x+box.width*x,box.y+box.height*y,{steps:5});await terminal.mouse.up();
 const captured=terminal.waitForResponse(r=>r.url().includes('/rehab.document_v10_terminal.capture'));await terminal.getByRole('button',{name:'保存本人确认',exact:true}).click();const cap=await captured;assert.equal(cap.status(),200,await cap.text());await terminal.getByText('本次手写确认已保存，属于非CA确认记录',{exact:true}).waitFor();await shot('02-patient-receipt-1440',terminal);pass('real canvas strokes persist as non-CA evidence');
 const d=await rpc('detail',{menu:'02',name:saved.name});assert(d.chain.find(r=>r.role==='Patient')?.status==='Captured');assert.notEqual(d.signature_status,'Complete');pass('patient evidence does not fabricate medical certificate signature');
 await terminal.getByRole('button',{name:'结束本次签署',exact:true}).click();await terminal.getByText('当前患者与文书内容已清除。下一位患者须由工作人员重新核验。',{exact:true}).waitFor();await terminal.reload({waitUntil:'networkidle'});assert.equal(await terminal.getByRole('article').count(),0);pass('ending session clears document and reload cannot recover it');await shot('02-terminal-cleared',terminal);
 for(const menu of ['01','02']){await page.setViewportSize({width:390,height:844});await go(menu,saved.name);assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+2),false,'Detail overflow '+menu);await shot(menu+'-detail-390');}
 assert.deepEqual(report.errors,[]);assert.deepEqual(report.failures,[]);pass('document browser console and HTTP checks clean');
}
main().catch(async e=>{report.error={step,message:e.message};if(page){await shot('failure');report.visible=(await page.locator('body').innerText()).slice(-4500);}console.error(JSON.stringify(report.error));process.exitCode=1;}).finally(async()=>{fs.writeFileSync(out+(process.env.V10_DOC_LAYOUT_ONLY==='1'?'/layout-results.json':'/results.json'),JSON.stringify(report,null,2),{mode:0o600});if(staff)await staff.close();if(patient)await patient.close();if(browser)await browser.close();console.log('V10_BROWSER_DOCUMENT_CHECKS',report.checked.length);});
