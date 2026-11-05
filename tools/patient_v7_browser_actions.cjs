const fs=require('node:fs');const assert=require('node:assert/strict');const {chromium}=require('playwright');
const O='/home/zyd/frappe/operations/rehab-discharge-20261102';const f=JSON.parse(fs.readFileSync(O+'/v7-patient-fixture.json','utf8'));const base='http://127.0.0.1:18095';
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:'/home/zyd/.cache/ms-playwright/chromium-1228/chrome-linux/chrome',args:['--no-sandbox']});const context=await browser.newContext({viewport:{width:1366,height:900}});const page=await context.newPage();const errors=[];let step='login';const checked=[];
 page.on('pageerror',e=>errors.push(e.message));
 try{
  assert.equal((await page.request.post(base+'/api/method/login',{form:{usr:f.users.doctor.user,pwd:f.users.doctor.password}})).status(),200);
  const q=`?p=${encodeURIComponent(f.patient)}&enc=${encodeURIComponent(f.encounter)}&ep=${encodeURIComponent(f.episode)}`;
  await page.goto(base+'/rehab/02/02'+q,{waitUntil:'networkidle'});await page.getByTestId('patient-panorama').waitFor();
  await page.getByRole('link',{name:'临床转介',exact:true}).click();await page.waitForURL('**/rehab/02/05');
  await page.goto(base+'/rehab/02/05'+q,{waitUntil:'networkidle'});await page.getByRole('button',{name:'发起转介',exact:true}).click();
  const nonce='【演示】界面回执丢失核验-'+Date.now();await page.getByLabel('临床问题',{exact:true}).fill(nonce);
  step='real save with lost response';let lost;let resolve;const committed=new Promise(r=>{resolve=r;});
  await page.route('**/api/method/rehab.patient_v7_api.command',async route=>{lost=route.request().postDataJSON();const response=await route.fetch();assert.equal(response.status(),200);await route.abort('failed');resolve();});
  await page.getByRole('button',{name:'保存草稿',exact:true}).click();await committed;await page.getByText('本次操作回执待确认',{exact:true}).waitFor();
  assert.equal(lost.action,'referral_draft');assert.ok(lost.request);
  const metadata=await page.evaluate(()=>JSON.parse(sessionStorage.getItem('rehab-v7-pending-request')));assert.deepEqual(Object.keys(metadata).sort(),['action','request','time']);assert.ok(!JSON.stringify(metadata).includes(nonce));checked.push('lost response keeps only request metadata');
  await page.unroute('**/api/method/rehab.patient_v7_api.command');
  page.once('dialog',d=>d.accept());await page.reload({waitUntil:'networkidle'});await page.getByRole('button',{name:'查询原请求',exact:true}).click();await page.getByText('原请求回执已确认',{exact:true}).last().waitFor();await page.locator('.ant-modal:visible').getByRole('button').last().click();checked.push('refresh recovers original server receipt without resubmission');
  step='server draft restore';await page.getByRole('button',{name:'我的草稿',exact:true}).click();await page.locator('.ant-drawer:visible').waitFor();await page.getByRole('button',{name:'继续填写',exact:true}).first().click();assert.equal(await page.getByLabel('临床问题',{exact:true}).inputValue(),nonce);checked.push('own draft restored from original patient visit');
  await page.screenshot({path:O+'/v7-referral-draft-restored.png',animations:'disabled'});
  step='dirty navigation guard';await page.getByLabel('临床问题',{exact:true}).fill(nonce+' 修订');
  await page.locator('.ant-drawer:visible').getByRole('button',{name:'关闭',exact:true}).last().click();await page.getByText('有尚未保存的内容',{exact:true}).last().waitFor();await page.getByRole('button',{name:'继续填写',exact:true}).last().click();assert.equal(await page.getByLabel('临床问题',{exact:true}).inputValue(),nonce+' 修订');checked.push('unsaved clinical drawer preserves original input');
  await page.locator('.ant-drawer:visible').getByRole('button',{name:'关闭',exact:true}).last().click();await page.getByRole('button',{name:'放弃修改',exact:true}).last().click();await page.locator('.ant-drawer:visible').waitFor({state:'hidden'});await page.getByRole('link',{name:'患者列表',exact:true}).click();await page.waitForURL('**/rehab/02/01');checked.push('explicit discard permits context change');
  step='browser back guard';await page.getByRole('button',{name:/高级筛选/}).click();await page.getByLabel('保存为个人视图',{exact:true}).fill('【演示】返回保护核验');
  await page.goBack({timeout:1200}).catch(()=>{});await page.getByText('离开前处理未保存内容',{exact:true}).last().waitFor();await page.getByRole('button',{name:'继续填写',exact:true}).last().click();assert.ok(page.url().includes('/02/01'));checked.push('browser back also protects unsaved clinical work');
  assert.deepEqual(errors,[]);fs.writeFileSync(O+'/v7-browser-actions-results.json',JSON.stringify({checked,errors}));console.log('V7_BROWSER_ACTIONS_OK',checked.length);
 }catch(e){await page.screenshot({path:O+'/v7-browser-actions-failed.png',animations:'disabled'});console.error(JSON.stringify({step,error:e.message,errors,visible:(await page.locator('body').innerText()).slice(-1600)}));process.exitCode=1;}
 finally{await context.close();await browser.close();}
})();
