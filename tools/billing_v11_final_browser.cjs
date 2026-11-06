/* Read-only final-build checks. Credentials and screenshots stay outside the repository. */
const fs = require('node:fs');
const assert = require('node:assert/strict');
const {chromium} = require('C:/Users/ADMINIST/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const dir = 'D:/frappe/.codex-tmp';
const credentials = JSON.parse(fs.readFileSync(dir+'/v11-ui-credentials.json','utf8'));
const fixture = JSON.parse(fs.readFileSync(dir+'/v11-finance-ui-fixture.json','utf8'));
const output = dir+'/v11-ui/final';fs.mkdirSync(output,{recursive:true});
const base = 'http://127.0.0.1:18097';
const checks=[],errors=[];
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
 let context,page;
 async function login(role){
  if(context)await context.close();
  context=await browser.newContext({viewport:{width:1440,height:1000}});page=await context.newPage();page.setDefaultTimeout(30000);
  page.on('pageerror',e=>errors.push(e.message));
  page.on('response',r=>{if(r.status()>=400&&r.url().includes('/api/'))errors.push(r.status()+' '+new URL(r.url()).pathname);});
  const u=credentials.users[role];assert.ok(u.user.startsWith('v11_'));
  assert.equal((await context.request.post(base+'/api/method/login',{form:{usr:u.user,pwd:u.password}})).status(),200);
 }
 async function ready(menu,name){
  const response=await page.goto(base+'/rehab/08/'+menu+(name?'?record='+encodeURIComponent(name):''),{waitUntil:'networkidle',timeout:90000});
  assert.equal(response.status(),200,'Workspace HTML must render successfully');
  await page.waitForFunction(()=>document.querySelectorAll('.ant-spin-spinning,.ant-skeleton').length===0);
  assert.equal(await page.getByText('暂无访问权限',{exact:true}).count(),0);
 }
 async function capture(label){await page.screenshot({path:output+'/'+label+'.png',fullPage:true});}
 async function mobile(label){
  await page.setViewportSize({width:390,height:844});
  await page.locator('.ant-pro-layout.screen-xs').waitFor();
  await page.waitForFunction(()=>document.documentElement.scrollWidth<=innerWidth+1);
  await page.locator('.ant-drawer-open').waitFor({state:'hidden'});
  await page.locator('.ant-drawer-mask:visible').waitFor({state:'hidden'});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false,label+' horizontal overflow');
  await capture(label+'-mobile');await page.setViewportSize({width:1440,height:1000});
 }
 try{
  const modules=[['billing','01','计费工作台'],['reconcile','02','对账与退费'],['catalog','03','收费目录'],['insurance','04','医保规则']];
  for(const [role,menu,title] of modules.filter(([,menu])=>!process.argv.includes('--finance-only')||Number(menu)<=2)){
   await login(role);await ready(menu);await page.getByText(title,{exact:true}).first().waitFor();
   const body=await page.locator('body').innerText();assert.ok(!body.includes('[object Object]'));
   await capture(menu+'-desktop');await mobile(menu);checks.push(menu+' professional menu, complete render and mobile layout');
  }
  await login('billing');await ready('01',fixture.records.posted);await page.getByText('原费用已取得 HIS 入账回执',{exact:true}).waitFor();
  await capture('01-posted');await page.getByRole('button',{name:'查看原执行',exact:true}).click();
  const drawer=page.getByRole('dialog');await drawer.getByText(fixture.sources[0].execution,{exact:true}).waitFor();
  await capture('01-original-execution');checks.push('Posted original fee and financial source evidence remain readable');
  await ready('01',fixture.records.unknown);await page.getByRole('button',{name:'查询 HIS 结果',exact:true}).waitFor();
  assert.equal(await page.getByRole('button',{name:'发送费用',exact:true}).count(),0);checks.push('Unknown fee cannot be resent');
  await login('refund_review');await ready('02',fixture.records.refund);
  await page.getByRole('button',{name:'按原审批继续冲正',exact:true}).waitFor();
  assert.ok((await page.locator('body').innerText()).includes(fixture.records.posted_request),'Refund retains original HIS request identity');
  assert.equal(await page.getByText('冲正完成，原费用链及临床记录已保留',{exact:true}).count(),0);
  await capture('02-approved-refund');await mobile('02-approved-refund');checks.push('Approved refund keeps original approval and pending reservation without HIS');
  await login('reconcile');await ready('02',fixture.records.difference_review);await page.getByText('审核通过',{exact:true}).first().waitFor();
  await capture('02-reviewed-difference');checks.push('Independent difference review is retained');
  assert.deepEqual(errors,[]);console.log(JSON.stringify({checks,errors}));
 }catch(e){errors.push(e.message);console.error(e.message);if(page)await capture('failure').catch(()=>{});process.exitCode=1;}
 finally{fs.writeFileSync(output+'/result.json',JSON.stringify({checks,errors},null,2));if(context)await context.close();await browser.close();}
})();
