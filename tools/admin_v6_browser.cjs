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
  for(let i=1;i<=7;i++){
   step='page '+i;await page.goto(base+`/rehab/12/0${i}`,{waitUntil:'networkidle',timeout:60000});
   await page.getByText('院内服务已连接',{exact:true}).waitFor();
   assert.ok((await page.locator('body').innerText()).includes(names[i-1]));
   assert.equal(await page.locator('body').getByText('操作未完成，请核对信息后重试。',{exact:true}).count(),0);
   await page.screenshot({path:O+`/v6-admin-0${i}-1920.png`,fullPage:true});
  }
  step='refresh and navigation';await page.reload({waitUntil:'networkidle'});assert.ok(page.url().endsWith('/rehab/12/07'));
  await page.getByRole('link',{name:'组织与人员',exact:true}).click();await page.waitForURL('**/rehab/12/01');await page.goBack();await page.waitForURL('**/rehab/12/07');
  step='drawer';await page.getByRole('button',{name:'故障受理与服务渠道',exact:true}).first().click().catch(async()=>{await page.getByRole('button',{name:/新增管理记录/}).hover();await page.getByText('故障工单',{exact:true}).click();});
  await page.locator('.ant-drawer-body').waitFor();await page.screenshot({path:O+'/v6-admin-form-1920.png'});await page.getByRole('button',{name:'关闭',exact:true}).last().click();
  step='1366';await page.setViewportSize({width:1366,height:768});await page.goto(base+'/rehab/12/01',{waitUntil:'networkidle'});await page.screenshot({path:O+'/v6-admin-01-1366.png',fullPage:true});
  step='mobile';await page.setViewportSize({width:390,height:844});await page.reload({waitUntil:'networkidle'});await page.screenshot({path:O+'/v6-admin-01-mobile.png',fullPage:true});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth+2),false,'mobile page must not overflow horizontally');
  step='CSRF';assert.equal((await page.request.post(base+'/api/method/rehab.admin_api.command',{data:{module:'07',kind:'incident',action:'save',request_id:crypto.randomUUID(),data:{title:'no csrf'}}})).status(),403);
  const ordinary=await browser.newContext();assert.equal((await ordinary.request.post(base+'/api/method/login',{form:{usr:f.users.ordinary.user,pwd:f.users.ordinary.password}})).status(),200);
  assert.equal((await ordinary.request.get(base+'/api/method/rehab.admin_api.list_records?module=02')).status(),403);await ordinary.close();
  assert.deepEqual(errors,[]);assert.deepEqual(failures,[]);console.log('V6_ADMIN_BROWSER_7_ROUTES_REFRESH_BACK_DRAWER_1920_1366_MOBILE_AUTH_CSRF_OK');
 }catch(e){await page.screenshot({path:O+'/v6-admin-browser-failed.png',fullPage:true});console.error(JSON.stringify({step,error:String(e.message).slice(0,1200),errors,failures}));process.exitCode=1;}
 finally{await context.close();await browser.close();}
})();
