const fs=require('node:fs');const assert=require('node:assert/strict');const {chromium}=require('playwright');
const O='/home/zyd/frappe/operations/rehab-discharge-20261102';const f=JSON.parse(fs.readFileSync(O+'/v8-clinical-fixture.json','utf8'));const base='http://127.0.0.1:18095';
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:'/home/zyd/.cache/ms-playwright/chromium-1228/chrome-linux/chrome',args:['--no-sandbox']});const context=await browser.newContext();const page=await context.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));const checks=[];
 try{
  assert.equal((await page.request.post(base+'/api/method/login',{form:{usr:f.users.doctor.user,pwd:f.users.doctor.password}})).status(),200);
  const download=await page.request.get(base+f.v8_pdf_url);assert.equal(download.status(),200);assert((await download.body()).subarray(0,5).toString()==='%PDF-');assert.match(download.headers()['content-disposition'],/attachment/);checks.push('actual PDF controlled HTTP download');
  const raw=await page.request.get(base+f.v8_pdf_file_url);assert([403,404].includes(raw.status()));checks.push('raw private file URL cannot bypass source authorization');
  const ordinary=await browser.newContext();for(const m of ['01','02','03','04','05','06']){const r=await ordinary.request.post(base+'/api/method/rehab.clinical_v8_api.queue',{data:{menu:m}});assert([400,401,403].includes(r.status()));}await ordinary.close();checks.push('guest cannot read any of six clinical queues');
  await context.clearCookies();const admin=JSON.parse(fs.readFileSync(O+'/v6-admin-fixture.json','utf8'));assert.equal((await page.request.post(base+'/api/method/login',{form:{usr:admin.users.admin.user,pwd:admin.users.admin.password}})).status(),200);
  const names=['组织与人员','角色与权限','基础字典','流程与排程规则','接口与数据','安全与审计','运行维护'];for(let i=1;i<=7;i++){await page.goto(base+`/rehab/12/0${i}`,{waitUntil:'networkidle',timeout:60000});await page.getByText('院内服务已连接',{exact:true}).waitFor();assert((await page.locator('body').innerText()).includes(names[i-1]));assert.equal(await page.getByText('操作未完成，请核对信息后重试。',{exact:true}).count(),0);checks.push('administration '+i);}
  const evidence=await page.request.get(base+'/api/method/rehab.admin_evidence.download?name='+encodeURIComponent(admin.incident)+'&file='+encodeURIComponent(admin.evidence_file));assert.equal(evidence.status(),200);assert((await evidence.body()).subarray(0,5).toString()==='%PDF-');checks.push('existing administration evidence remains accessible through own API');
  assert.deepEqual(errors,[]);fs.writeFileSync(O+'/v8-regression-results.json',JSON.stringify({checks,errors}));console.log('V8_REGRESSION_BROWSER_OK',checks.length);
 }catch(e){console.error(JSON.stringify({error:e.message,errors}));process.exitCode=1;}finally{await context.close();await browser.close();}
})();
