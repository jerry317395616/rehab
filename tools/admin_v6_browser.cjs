const fs=require('node:fs');
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const O='/home/zyd/frappe/operations/rehab-discharge-20261102';
const f=JSON.parse(fs.readFileSync(O+'/v6-admin-fixture.json','utf8'));
const base='http://127.0.0.1:18095';
const names=['组织与人员','角色与权限','基础字典','流程与排程规则','接口与数据','安全与审计','运行维护'];
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:'/home/zyd/.cache/ms-playwright/chromium-1228/chrome-linux/chrome',args:['--no-sandbox']});
 const context=await browser.newContext({viewport:{width:1920,height:1080}});const page=await context.newPage();const errors=[];const failures=[];let step='login';
 page.on('pageerror',e=>errors.push(e.message));page.on('response',r=>{if(r.status()>=400&&r.url().includes('/assets/rehab/frontend/'))failures.push([r.status(),r.url()]);});
 try{
  assert.equal((await page.request.post(base+'/api/method/login',{form:{usr:f.users.admin.user,pwd:f.users.admin.password}})).status(),200);
  step='Frappe Desk application entry';await page.goto(base+'/desk',{waitUntil:'networkidle',timeout:60000});
  const entry=page.getByText('康复系统',{exact:true});
  await entry.first().click();await page.waitForURL('**/rehab/12/01');
  for(let i=1;i<=7;i++){
   step='page '+i;await page.goto(base+`/rehab/12/0${i}`,{waitUntil:'networkidle',timeout:60000});
   await page.getByText('院内服务已连接',{exact:true}).waitFor();
   assert.ok((await page.locator('body').innerText()).includes(names[i-1]));
   assert.equal(await page.locator('body').getByText('操作未完成，请核对信息后重试。',{exact:true}).count(),0);
   await page.screenshot({animations:'disabled',path:O+`/v6-admin-0${i}-1920.png`,fullPage:true});
  }
  step='refresh and navigation';await page.reload({waitUntil:'networkidle'});assert.ok(page.url().endsWith('/rehab/12/07'));
  await page.getByRole('link',{name:/组织与人员/}).click();await page.waitForURL('**/rehab/12/01');await page.goBack();await page.waitForURL('**/rehab/12/07');
  step='drawer';await page.getByRole('button',{name:'故障受理与服务渠道',exact:true}).first().click().catch(async()=>{await page.getByRole('button',{name:/新增管理记录/}).hover();await page.getByText('故障工单',{exact:true}).click();});
  await page.locator('.ant-drawer-body').waitFor();await page.screenshot({animations:'disabled',path:O+'/v6-admin-form-1920.png'});
  step='form and uncertain receipt recovery';const title=f.prefix+'界面工单-'+Date.now();
  const field=label=>page.locator('.ant-drawer').getByLabel(label,{exact:true});
  const choose=async(label,search,value=search)=>{await field(label).fill(search);await page.locator('.ant-select-dropdown:visible .ant-select-item-option-content').filter({hasText:value}).last().click();};
  await field('名称 / 主题').fill(title);await choose('所属机构',f.company);await choose('指定审核人',f.users.reviewer.label);
  await choose('受理渠道','现场登记');await choose('故障级别','中');await choose('实际处理人',f.users.admin.label);
  await field('实际发生时间').fill('2026-11-05 11:30:00');await field('实际发生时间').press('Enter');
  await field('影响范围').fill('【演示】隔离环境界面测试');await field('故障现象与处理说明').fill('【演示】核对真实保存、回执恢复及附件权限。');
  let lostRequest,finishLoss,failLoss;const lossHandled=new Promise((resolve,reject)=>{finishLoss=resolve;failLoss=reject;});
  await page.route('**/api/method/rehab.admin_api.command',async route=>{try{lostRequest=route.request().postDataJSON();const response=await route.fetch();assert.equal(response.status(),200);await route.abort('failed');finishLoss();}catch(error){failLoss(error);}});
  await page.getByRole('button',{name:'保存草稿',exact:true}).click();await lossHandled;await page.getByText('本次操作回执待确认',{exact:true}).waitFor();
  assert.ok(lostRequest?.request_id);await page.unroute('**/api/method/rehab.admin_api.command');
  page.once('dialog',d=>d.accept());await page.reload({waitUntil:'networkidle'});
  await page.getByRole('button',{name:'查询原请求',exact:true}).click();await page.getByRole('button',{name:'查询回执',exact:true}).click();
  await page.getByText('服务器回执已确认',{exact:true}).waitFor();assert.equal(await field('名称 / 主题').inputValue(),title);
  const rows=await (await page.request.get(base+'/api/method/rehab.admin_api.list_records?module=07&mode=records&search='+encodeURIComponent(title))).json();assert.equal(rows.message.total,1);
  f.browser_incident=rows.message.rows[0].name;f.browser_request=lostRequest.request_id;
  step='private PDF upload and authorized download';
  const report=await page.request.get(base+'/api/method/rehab.admin_evidence.download?name='+encodeURIComponent(f.incident)+'&file='+encodeURIComponent(f.evidence_file));assert.equal(report.status(),200);assert.match(report.headers()['content-disposition'],/attachment/);
  const uploadResponse=page.waitForResponse(r=>r.url().includes('/api/method/rehab.admin_evidence.upload'));
  await page.locator('.ant-drawer input[type=file]').setInputFiles({name:'QA-V6-ADMIN-DEMONSTRATION.pdf',mimeType:'application/pdf',buffer:await report.body()});
  assert.equal((await uploadResponse).status(),200);await page.getByRole('link',{name:'QA-V6-ADMIN-DEMONSTRATION.pdf',exact:true}).waitFor();
  fs.writeFileSync(O+'/v6-admin-fixture.json',JSON.stringify(f));
  await page.getByRole('button',{name:'关闭',exact:true}).last().click();
  step='1366';await page.setViewportSize({width:1366,height:768});await page.goto(base+'/rehab/12/01',{waitUntil:'networkidle'});await page.screenshot({animations:'disabled',path:O+'/v6-admin-01-1366.png',fullPage:true});
  step='mobile';await page.setViewportSize({width:390,height:844});await page.reload({waitUntil:'networkidle'});await page.screenshot({animations:'disabled',path:O+'/v6-admin-01-mobile.png',fullPage:true});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth+2),false,'mobile page must not overflow horizontally');
  await page.getByRole('button',{name:'打开功能菜单',exact:true}).click();await page.getByRole('button',{name:/角色与权限/}).click();await page.waitForURL('**/rehab/12/02');
  step='CSRF';const csrfDenied=await page.request.post(base+'/api/method/rehab.admin_api.command',{data:{module:'07',kind:'incident',action:'save',request_id:crypto.randomUUID(),data:{title:'no csrf'}}});assert.ok([400,403].includes(csrfDenied.status()));assert.match(JSON.stringify(await csrfDenied.json()),/CSRF/i);
  const ordinary=await browser.newContext();assert.equal((await ordinary.request.post(base+'/api/method/login',{form:{usr:f.users.ordinary.user,pwd:f.users.ordinary.password}})).status(),200);
  assert.equal((await ordinary.request.get(base+'/api/method/rehab.admin_api.list_records?module=02')).status(),403);await ordinary.close();
  assert.deepEqual(errors,[]);assert.deepEqual(failures,[]);console.log('V6_ADMIN_BROWSER_7_ROUTES_REFRESH_BACK_DRAWER_1920_1366_MOBILE_AUTH_CSRF_OK');
 }catch(e){await page.screenshot({animations:'disabled',path:O+'/v6-admin-browser-failed.png',fullPage:true});console.error(JSON.stringify({step,error:String(e.message).slice(0,1200),errors,failures}));process.exitCode=1;}
 finally{await context.close();await browser.close();}
})();
