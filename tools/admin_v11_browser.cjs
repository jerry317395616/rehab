/* Full documented state/view coverage. Writes only marked drafts in private QA. */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright');
const O='/home/zyd/frappe/operations/rehab-discharge-20261102';
const base='http://127.0.0.1:18115';
const f=JSON.parse(fs.readFileSync(O+'/admin-v11-fixture.json','utf8'));
const ui=JSON.parse(fs.readFileSync(O+'/admin-v11-ui-fixture.json','utf8'));
const screens=JSON.parse(fs.readFileSync(O+'/admin-v11-manifest.json','utf8'));
assert.equal(screens.length,72);
const affected=process.env.ADMIN_V11_AFFECTED?.split(',');
const selectedScreens=affected?screens.filter(screen=>affected.includes(screen.id)):screens;
const out=O+'/admin-v11-ui';fs.mkdirSync(out,{recursive:true,mode:0o700});
const report={views:[],workflows:[],errors:[],screenshots:[]};
const captures=new Set(['12-01-01','12-01-03','12-02-03','12-02-04','12-03-06','12-04-05','12-04-08','12-05-04','12-06-02','12-06-06','12-07-08','12-07-10']);
let browser,context,page,step='login';
function route(screen,view){
 const q=new URLSearchParams({view:screen.id,tab:view.key});
 if(screen.layout!=='list'&&screen.layout!=='login'){
  if(screen.source&&ui.sources[screen.source]){q.set('native',ui.sources[screen.source]);q.set('source',screen.source);}
  else if(ui.records[screen.kind])q.set('record',ui.records[screen.kind]);
 }
 return base+'/rehab/12/'+screen.id.slice(3,5)+'?'+q;
}
async function loaded(){
 await page.getByTestId('admin-v11-workspace').waitFor({timeout:30000});
 await page.waitForFunction(()=>!document.querySelector('.ant-spin-spinning'),{timeout:30000});
 const errors=await page.locator('.ant-alert-error').allTextContents();
 assert.deepEqual(errors,[],errors.join(' | '));
}
async function saveShot(name){const filename=name+'.png';await page.screenshot({path:path.join(out,filename),animations:'disabled',fullPage:true});report.screenshots.push(filename);}
(async()=>{
 browser=await chromium.launch({headless:true,executablePath:'/home/zyd/.cache/ms-playwright/chromium-1228/chrome-linux/chrome',args:['--no-sandbox']});
 context=await browser.newContext({viewport:{width:1366,height:900}});page=await context.newPage();
 page.on('pageerror',error=>report.errors.push({step,message:error.message}));
 page.on('response',response=>{if(response.status()>=500)report.errors.push({step,status:response.status(),path:new URL(response.url()).pathname});});
 try{
  assert.equal((await context.request.post(base+'/api/method/login',{form:{usr:f.users.admin.user,pwd:f.users.admin.password}})).status(),200);
  if(!process.env.ADMIN_V11_WORKFLOWS_ONLY){
  for(const screen of selectedScreens)for(const view of screen.views){
   step=screen.id+'/'+view.key;
   await page.goto(route(screen,view),{waitUntil:'networkidle',timeout:60000});await loaded();
   const body=await page.locator('body').innerText();assert(body.includes(screen.title),step+' title');
   if(screen.layout!=='login')assert(body.includes(view.main.title)||body.includes('选择本次办理对象'),step+' main panel');
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+2),false,step+' horizontal overflow');
   if(captures.has(screen.id)&&screen.views[0].key===view.key)await saveShot(screen.id+'-1366');
   report.views.push(step);console.log('PASS view '+step);
  }
  assert.equal(report.views.length,affected?selectedScreens.reduce((sum,screen)=>sum+screen.views.length,0):114);
  }
  if(process.env.ADMIN_V11_LAYOUT_ONLY){assert.equal(report.views.length,114);assert.deepEqual(report.errors,[]);console.log('ADMIN_V11_LAYOUT_PASS 114 views');return;}
  step='draft tabs and staged role navigation';
  await page.goto(base+'/rehab/12/02?view=12-02-02',{waitUntil:'networkidle'});await loaded();
  await page.locator('input[id="company"]').fill(f.company);await page.getByText(f.company,{exact:true}).and(page.locator('.ant-select-dropdown:visible .ant-select-item-option-content')).click();
  const input=page.locator('input[id$="role_name"]');await input.fill('【演示】浏览器分阶段岗位 '+Date.now());
  await page.locator('input[id="role_code"]').fill('QAUI'+Date.now());
  await page.getByRole('button',{name:'配置功能权限',exact:true}).click();
  await page.waitForURL(/view=12-02-03/);await loaded();assert(new URL(page.url()).searchParams.get('record'));
  const roleRecord=new URL(page.url()).searchParams.get('record');
  await page.getByRole('button',{name:'配置数据范围',exact:true}).click();await page.waitForURL(/view=12-02-04/);await loaded();
  assert.equal(new URL(page.url()).searchParams.get('record'),roleRecord);report.workflows.push('staged role preserves one draft');
  console.log('PASS workflow staged role');
  step='dirty tabs preserve the selected object';
  await page.goto(base+'/rehab/12/01?view=12-01-02&record='+ui.records.organization,{waitUntil:'networkidle'});await loaded();
  const tabValue='【演示】标签页保留内容 '+Date.now();await page.locator('input[id="label"]').fill(tabValue);
  await page.getByRole('tab',{name:'成员与生效范围',exact:true}).click();await page.waitForURL(/tab=members/);await loaded();
  assert.equal(await page.getByRole('dialog').count(),0);assert.equal(new URL(page.url()).searchParams.get('record'),ui.records.organization);
  await page.getByRole('tab',{name:'业务分组',exact:true}).click();await page.waitForURL(/tab=group/);assert.equal(await page.locator('input[id="label"]').inputValue(),tabValue);
  report.workflows.push('same-object tabs retain unsaved fields without a leave prompt');
  await page.getByRole('button',{name:'组织与人员',exact:true}).click();await page.getByRole('dialog').waitFor();
  await page.getByRole('button',{name:'放弃修改',exact:true}).click();await page.waitForURL(/view=12-01-01/);await loaded();
  console.log('PASS workflow tabs');
  step='browser history back guard';
  await page.getByRole('button',{name:'维护组织与治疗组',exact:true}).click();await loaded();
  await page.locator('input[id="label"]').fill('【演示】键盘返回尚未保存');
  await page.goBack({waitUntil:'domcontentloaded'});
  await page.getByRole('dialog').waitFor({timeout:10000});
  await page.getByRole('button',{name:'继续填写',exact:true}).click();
  await page.getByRole('dialog').waitFor({state:'hidden'});
  assert.equal(await page.locator('input[id="label"]').inputValue(),'【演示】键盘返回尚未保存');
  await page.goBack({waitUntil:'domcontentloaded'});await page.getByRole('dialog').waitFor();await page.getByRole('button',{name:'放弃修改',exact:true}).click();
  await page.waitForURL(/view=12-01-01/);await loaded();report.workflows.push('browser history back prompts once and honors stay/discard');
  console.log('PASS workflow browser back');
  step='original source switch clears compensation context';
  const originalSource=ui.sources.integration_logs?'integration_logs':'orders';assert(ui.sources[originalSource]);
  await page.goto(base+'/rehab/12/05?view=12-05-05&source='+originalSource+'&native='+encodeURIComponent(ui.sources[originalSource]),{waitUntil:'networkidle'});await loaded();
  await page.locator('.admin11-source-picker .ant-select').click();await page.getByText('原临床文书',{exact:true}).and(page.locator('.ant-select-dropdown:visible .ant-select-item-option-content')).click();await page.waitForURL(/source=clinical_records/);await loaded();
  const changedSource=new URL(page.url());assert.equal(changedSource.searchParams.get('native'),null);assert.equal(changedSource.searchParams.get('record'),null);
  assert((await page.locator('body').innerText()).includes('选择本次办理对象'));assert.equal(await page.getByRole('dialog').count(),0);
  assert.equal(await page.getByRole('button',{name:'确认补传所选报文',exact:true}).isDisabled(),true);
  report.workflows.push('source switch removes old native version and disables compensation until selection');
  console.log('PASS workflow original source switch');
  step='lost save response recovers its actual committed request';
  await page.goto(base+'/rehab/12/02?view=12-02-04&record='+roleRecord,{waitUntil:'networkidle'});await loaded();
  const retained='【演示】实际写入后丢失响应 '+Date.now();await page.locator('textarea[id="scope"]').fill(retained);
  let savedRequest,committed,attempts=0;
  const endpoint='**/api/method/rehab.admin_api.command';
  await page.route(endpoint,async route=>{const payload=route.request().postDataJSON();if(payload.action==='save'&&payload.name===roleRecord){attempts++;savedRequest=payload;const response=await route.fetch();assert.equal(response.status(),200);committed=(await response.json()).message;assert.equal(committed.result.data.scope,retained);await route.abort('connectionfailed');}else await route.continue();});
  await page.getByRole('button',{name:'保存本阶段草稿',exact:true}).click();
  await page.getByRole('button',{name:'查询原请求',exact:true}).waitFor();assert(savedRequest?.request_id);assert.equal(attempts,1);
  await page.unroute(endpoint);await page.getByRole('button',{name:'查询原请求',exact:true}).click();await loaded();
  assert.equal(await page.getByRole('button',{name:'查询原请求',exact:true}).count(),0);assert.equal(await page.locator('textarea[id="scope"]').inputValue(),retained);
  const detail=await context.request.get(base+'/api/method/rehab.admin_api.detail',{params:{module:'02',name:roleRecord}});assert.equal(detail.status(),200);
  assert.equal((await detail.json()).message.version,committed.version);assert.equal(attempts,1);
  report.workflows.push('committed save with lost response recovered once without a duplicate write');
  console.log('PASS workflow lost save recovery');
  step='self-review is disabled and independent review requires a fresh reason';
  const csrf=await page.locator('meta[name="frappe-csrf-token"]').getAttribute('content');
  let current=(await detail.json()).message;
  async function cmd(action,data={},extra={}){const response=await context.request.post(base+'/api/method/rehab.admin_api.command',{headers:{'X-Frappe-CSRF-Token':csrf},data:{module:'02',kind:'role_profile',action,name:current.name,expected_version:current.version,request_id:crypto.randomUUID(),data,extra}});assert.equal(response.status(),200);const body=(await response.json()).message;current=body.result;return body;}
  await cmd('save',{...current.data,reviewer:f.users.reviewer.user,scope_mode:'existing_native',matrix:[{doctype:'Rehab Order',read:true,write:false,create:false,print:false,export:false,if_owner:true}]});await cmd('submit');
  await page.goto(base+'/rehab/12/02?view=12-02-10&record='+roleRecord,{waitUntil:'networkidle'});await loaded();
  assert.equal(await page.getByRole('button',{name:'发布角色配置',exact:true}).isDisabled(),true);assert.equal(await page.getByRole('button',{name:'退回角色修改',exact:true}).isDisabled(),true);
  const reviewer=await browser.newContext({viewport:{width:1366,height:900}});assert.equal((await reviewer.request.post(base+'/api/method/login',{form:{usr:f.users.reviewer.user,pwd:f.users.reviewer.password}})).status(),200);
  const reviewPage=await reviewer.newPage();await reviewPage.goto(base+'/rehab/12/02?view=12-02-10&record='+roleRecord,{waitUntil:'networkidle'});await reviewPage.getByTestId('admin-v11-workspace').waitFor();
  await reviewPage.getByLabel('同意限定范围发布角色',{exact:true}).check();await reviewPage.locator('textarea[id="review_comment"]').fill('【演示】切换前尚未提交意见');
  await reviewPage.getByLabel('退回修改',{exact:true}).check();assert.equal(await reviewPage.locator('textarea[id="review_comment"]').inputValue(),'');
  assert.equal(await reviewPage.getByRole('button',{name:'退回角色修改',exact:true}).isDisabled(),true);
  await reviewPage.locator('textarea[id="review_comment"]').fill('【演示】明确退回补充依据');assert.equal(await reviewPage.getByRole('button',{name:'发布角色配置',exact:true}).isDisabled(),true);
  await reviewPage.getByLabel('同意限定范围发布角色',{exact:true}).check();assert.equal(await reviewPage.locator('textarea[id="review_comment"]').inputValue(),'');
  await reviewer.close();report.workflows.push('self-review blocked; changing independent review decision clears the unsent reason');
  step='ordinary clinical account has no administrative controls';
  const ordinary=await browser.newContext();assert.equal((await ordinary.request.post(base+'/api/method/login',{form:{usr:f.users.ordinary.user,pwd:f.users.ordinary.password}})).status(),200);
  const deniedPage=await ordinary.newPage();await deniedPage.goto(base+'/rehab/12/01?view=12-01-01',{waitUntil:'networkidle'});
  assert((await deniedPage.locator('body').innerText()).includes('当前岗位未获此管理功能授权'));assert.equal(await deniedPage.getByRole('button',{name:'新增人员账号',exact:true}).count(),0);
  assert.equal((await ordinary.request.get(base+'/api/method/rehab.admin_v11_api.workspace?module=01&view=12-01-01')).status(),403);
  await ordinary.close();report.workflows.push('ordinary clinician cannot load administrative records or actions');
  step='audit authorization remains an immutable original-event snapshot';
  const auditList=await context.request.get(base+'/api/method/rehab.admin_v11_api.workspace',{params:{module:'06',view:'12-06-01',source:'admin_events',dataset:'admin_events',mode:'native',company:f.company}});
  assert.equal(auditList.status(),200);const auditEvent=(await auditList.json()).message.datasets.rows[0];assert(auditEvent?.name);
  await page.goto(base+'/rehab/12/06?view=12-06-02&source=admin_events&native='+encodeURIComponent(auditEvent.name),{waitUntil:'networkidle'});await loaded();
  await page.getByRole('button',{name:'查看关联授权',exact:true}).click();await page.waitForURL(/view=12-06-08/);await loaded();
  assert.equal(new URL(page.url()).searchParams.get('native'),auditEvent.name);assert.equal(new URL(page.url()).searchParams.get('source'),'admin_events');assert.equal(new URL(page.url()).searchParams.get('tab'),'snapshot');
  assert.equal(await page.getByRole('button',{name:'确认撤销所选授权',exact:true}).count(),0);assert.equal(await page.locator('textarea').count(),0);
  assert((await page.locator('.admin11-footer').innerText()).includes(auditEvent.name));await saveShot('audit-immutable-snapshot');
  report.workflows.push('audit authorization uses the original event in an immutable snapshot without grant controls');
  step='viewport 1920';await page.setViewportSize({width:1920,height:1080});
  await page.goto(route(screens.find(s=>s.id==='12-07-08'),screens.find(s=>s.id==='12-07-08').views[0]),{waitUntil:'networkidle'});await loaded();await saveShot('release-1920');
  step='tablet';await page.setViewportSize({width:1024,height:768});await page.reload({waitUntil:'networkidle'});await loaded();
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+2),false);await saveShot('release-tablet');report.workflows.push('desktop and tablet no page overflow');
  step='public authentication help';const guest=await browser.newContext();const help=await guest.newPage();
  await help.goto(base+'/rehab-login-help',{waitUntil:'networkidle'});assert((await help.locator('body').innerText()).includes('查看核实指引'));
  const guestResponse=await guest.request.get(base+'/api/method/rehab.admin_v11_api.workspace?module=01&view=12-01-01');
  assert.equal(guestResponse.status(),403);assert.equal((await guestResponse.json()).exc_type,'PermissionError');
  report.workflows.push('public help contains no administrative access');await guest.close();
  assert.deepEqual(report.errors,[]);console.log('ADMIN_V11_BROWSER_PASS '+report.views.length+' views / '+report.workflows.length+' workflows');
 }catch(error){report.failure={step,message:String(error.message).slice(0,1800)};console.error('ADMIN_V11_BROWSER_FAILED',JSON.stringify(report.failure));await saveShot('failed');process.exitCode=1;}
 finally{fs.writeFileSync(path.join(out,process.env.ADMIN_V11_LAYOUT_ONLY?'layout-results.json':process.env.ADMIN_V11_WORKFLOWS_ONLY?'workflow-results.json':affected?'affected-results.json':'results.json'),JSON.stringify(report,null,2));await context?.close();await browser?.close();}
})();
