/* Read-only UI checks for proven never-sent synthetic QA requests. */
const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require('C:/Users/ADMINIST/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const root='D:/frappe/.codex-tmp',base='http://127.0.0.1:18097';
const auth=JSON.parse(fs.readFileSync(root+'/v11-ui-credentials.json','utf8'));
const fixture=JSON.parse(fs.readFileSync(root+'/v11-blocked-recovery-result.json','utf8')).ui;
const checks=[],errors=[];let context,page;
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
 async function visit(role,menu,name){
  if(context)await context.close();context=await browser.newContext({viewport:{width:1440,height:1000}});page=await context.newPage();page.setDefaultTimeout(30000);
  page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(r.url().includes('/api/method/rehab.billing_v11_api.command'))errors.push('Unexpected business write');});
  const u=auth.users[role];assert.equal((await context.request.post(base+'/api/method/login',{form:{usr:u.user,pwd:u.password}})).status(),200);
  const response=await page.goto(base+'/rehab/08/'+menu+'?record='+name,{waitUntil:'networkidle',timeout:90000});
  assert.equal(response.status(),200,'Workspace HTML must render successfully');
  await page.waitForFunction(()=>!document.querySelector('.ant-spin-spinning,.ant-skeleton'));
 }
 async function shot(label){fs.mkdirSync(root+'/v11-ui/final',{recursive:true});await page.screenshot({path:root+'/v11-ui/final/'+label+'.png'});}
 try{
  await visit('billing','01',fixture.fee);
  await page.getByText('原请求尚未发送，须重新核对前置条件',{exact:true}).waitFor();
  assert.ok((await page.locator('body').innerText()).includes(fixture.fee_request));checks.push('Blocked fee shows proof and original request identity');
  await page.getByRole('checkbox',{name:'已核对本次原执行、数量和有效版本'}).check();
  assert.equal(await page.getByRole('button',{name:'重新核对并恢复原请求',exact:true}).isEnabled(),false);checks.push('Unavailable actual CA/HIS cannot enable original request recovery');
  assert.equal(await page.getByRole('button',{name:'查询 HIS 结果',exact:true}).count(),0);assert.equal(await page.getByRole('button',{name:'提交修正复核',exact:true}).count(),0);checks.push('Never-sent blocker is distinct from unknown and final failed fee');await shot('01-blocked-never-sent');
  await visit('refund_review','02',fixture.refund);
  await page.getByText('原冲正请求尚未发送，须核对原审批及余额',{exact:true}).waitFor();
  await page.getByText(fixture.review_note,{exact:true}).waitFor();checks.push('Blocked refund preserves and displays original independent approval');
  assert.equal(await page.getByRole('button',{name:'核对后恢复原冲正',exact:true}).isEnabled(),false);assert.equal(await page.getByRole('button',{name:'查询冲正结果',exact:true}).count(),0);checks.push('No connected HIS means no reversal recovery or external-query action');await shot('02-blocked-never-sent');
  await page.setViewportSize({width:390,height:844});await page.locator('.ant-pro-layout.screen-xs').waitFor();await page.waitForFunction(()=>document.documentElement.scrollWidth<=innerWidth+1);await page.locator('.ant-drawer-open').waitFor({state:'hidden'});await page.locator('.ant-drawer-mask:visible').waitFor({state:'hidden'});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false);await shot('02-blocked-mobile');checks.push('Recovery evidence remains readable on mobile');
  assert.deepEqual(errors,[]);console.log(JSON.stringify({checks,errors}));
 }catch(e){errors.push(e.message);console.error(e.message);if(page)await shot('blocked-failure').catch(()=>{});process.exitCode=1;}
 finally{fs.writeFileSync(root+'/v11-ui/final/blocked-results.json',JSON.stringify({checks,errors},null,2));if(context)await context.close();await browser.close();}
})();
