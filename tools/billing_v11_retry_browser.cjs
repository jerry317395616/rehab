/* Inject only the first HTTP conflict; recovery uses the actual isolated API. */
const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require('C:/Users/ADMINIST/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const root='D:/frappe/.codex-tmp',base='http://127.0.0.1:18097';
const auth=JSON.parse(fs.readFileSync(root+'/v11-ui-credentials.json','utf8'));
const fixture=JSON.parse(fs.readFileSync(root+'/v11-finance-ui-fixture.json','utf8'));
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
 const context=await browser.newContext({viewport:{width:1440,height:1000}}),page=await context.newPage();
 const sent=[],errors=[];page.on('pageerror',e=>errors.push(e.message));page.setDefaultTimeout(30000);
 try{
  const user=auth.users.billing;assert.equal((await context.request.post(base+'/api/method/login',{form:{usr:user.user,pwd:user.password}})).status(),200);
  await page.goto(base+'/rehab/08/01?record='+fixture.records.unknown,{waitUntil:'networkidle',timeout:90000});
  await page.waitForFunction(()=>!document.querySelector('.ant-spin-spinning,.ant-skeleton'));
  await page.route('**/api/method/rehab.billing_v11_api.command',async route=>{
   const data=route.request().postDataJSON();sent.push(data);
   if(sent.length===1){
    assert.equal(data.action,'billing.query');
    await route.fulfill({status:409,contentType:'application/json',body:JSON.stringify({exc_type:'BillingRetryError',_server_messages:JSON.stringify([JSON.stringify({message:'当前记录正被其他操作处理，本次事务已回滚。请先查原请求回执，再沿同一请求和内容重试。'})])})});
   }else if(sent.length===3)
    await route.fulfill({status:417,contentType:'application/json',body:JSON.stringify({exc_type:'ValidationError',_server_messages:JSON.stringify([JSON.stringify({message:'【演示】普通业务校验未通过'})])})});
   else await route.continue();
  });
  await page.getByRole('button',{name:'查询 HIS 结果',exact:true}).click();
  await page.getByText('本次操作回执待确认',{exact:true}).waitFor();
  const metadata=await page.evaluate(()=>JSON.parse(sessionStorage.getItem('rehab-v11-pending-request')));
  assert.equal(metadata.retryable,true);assert.equal(metadata.request,sent[0].request);assert.equal(metadata.data,undefined);
  await page.getByRole('button',{name:'查询原请求',exact:true}).click();
  await page.locator('.ant-modal-confirm-title').filter({hasText:'并发办理已回滚，未找到完成回执'}).waitFor();assert.equal(sent.length,1,'No automatic retry');
  await page.getByRole('button',{name:'按原内容重试',exact:true}).click();
  await page.locator('.ant-modal-confirm-title').filter({hasText:'原请求回执已确认'}).waitFor();
  assert.equal(sent.length,2);assert.deepEqual(sent[1],sent[0]);
  assert.equal(await page.evaluate(()=>sessionStorage.getItem('rehab-v11-pending-request')),null);
  assert.ok((await page.getByRole('dialog').last().innerText()).includes(fixture.records.unknown));assert.deepEqual(errors,[]);
  fs.mkdirSync(root+'/v11-ui/final',{recursive:true});await page.screenshot({path:root+'/v11-ui/final/01-original-request-retry.png',fullPage:true});
  await page.reload({waitUntil:'networkidle',timeout:90000});await page.waitForFunction(()=>!document.querySelector('.ant-spin-spinning,.ant-skeleton'));
  await page.getByRole('button',{name:'查询 HIS 结果',exact:true}).click();await page.getByText('【演示】普通业务校验未通过',{exact:true}).first().waitFor();
  assert.equal(await page.evaluate(()=>sessionStorage.getItem('rehab-v11-pending-request')),null);assert.equal(sent.length,3);assert.deepEqual(errors,[]);
  const result={checks:['Only explicit BillingRetryError retains original request','Business payload remains in memory, absent from storage','Receipt lookup precedes explicit retry','Retry preserves UUID, action and exact payload','Actual backend recovery receipt clears pending state','Ordinary validation does not offer or trigger automatic retry'],errors,injected_first_conflict:true,actual_recovery_api:true};
  fs.writeFileSync(root+'/v11-ui/final/retry-result.json',JSON.stringify(result,null,2));console.log(JSON.stringify(result));
 }catch(e){console.error(e.message);process.exitCode=1;}
 finally{await context.close();await browser.close();}
})();
