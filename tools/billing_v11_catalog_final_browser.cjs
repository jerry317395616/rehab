const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require('C:/Users/ADMINIST/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const credentials=JSON.parse(fs.readFileSync('D:/frappe/.codex-tmp/v11-ui-credentials.json','utf8'));
const seed=JSON.parse(fs.readFileSync('D:/frappe/.codex-tmp/v11-catalog-ui-seed.json','utf8'));
const initial=JSON.parse(fs.readFileSync('D:/frappe/.codex-tmp/v11-catalog-result.json','utf8'));
const root='D:/frappe/.codex-tmp/v11-ui/catalog',base='http://127.0.0.1:18097';
const tcmOnly=process.argv.includes('--tcm');
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
 const context=await browser.newContext({viewport:{width:1440,height:1000}}),page=await context.newPage();
 const result={checks:[],errors:[],screenshots:[]};let serverNow='';
 const ok=(label,value)=>{assert(value,label);result.checks.push(label);console.log(JSON.stringify({passed:label}));};
 const shot=async name=>{await page.screenshot({path:root+'/'+name+'.png',fullPage:false,animations:'disabled'});result.screenshots.push(name);};
 const tab=async label=>{await page.getByRole('tab',{name:label,exact:true}).click();await page.waitForLoadState('networkidle');};
 const pick=async id=>{
  const row=page.locator(`[data-row-key="${id}"]`),paging=page.locator('.billing-catalog .ant-pagination').first();
  if(!await row.count() && await paging.locator('.ant-pagination-item-1').count()){await paging.locator('.ant-pagination-item-1').click();await page.waitForLoadState('networkidle');}
  for(let index=0;index<10 && !await row.count();index++){
   const next=paging.locator('.ant-pagination-next:not(.ant-pagination-disabled)');if(!await next.count())break;
   await next.click();await page.waitForLoadState('networkidle');
  }
  await row.getByRole('button').first().click();await page.waitForLoadState('networkidle');
 };
 page.on('pageerror',e=>result.errors.push(e.message));
 page.on('response',async response=>{if(response.url().includes('billing_v11_api.queue')){const value=await response.json().catch(()=>({}));if(value.message?.server_now)serverNow=value.message.server_now;}});
 try{
  const user=credentials.users.catalog;assert.equal((await context.request.post(base+'/api/method/login',{form:{usr:user.user,pwd:user.password}})).status(),200);
  await page.goto(base+'/rehab/08/03',{waitUntil:'networkidle',timeout:90000});
  await page.getByRole('heading',{name:'收费目录与有效版本',exact:true}).waitFor();
  await page.waitForFunction(()=>!!document.querySelector('.billing-catalog .ant-picker input')?.value);
  const visibleTime=await page.locator('.billing-catalog .ant-picker input').inputValue();
  ok('Default effective time uses hospital server clock',!!serverNow && Math.abs(new Date(visibleTime)-new Date(serverNow))<65000);
  if(!tcmOnly){
  await tab('同步记录');await pick(initial.created.sync);await page.getByText('目录同步完成，异常行保留并隔离',{exact:true}).waitFor();await shot('03-partial-success-exceptions');
  ok('Partial import preserves isolated row failure and original batch',await page.getByText('缺少该行原生项目、单位或币种权限。',{exact:true}).isVisible());
  await pick(seed.prepared);await page.getByRole('button',{name:'查看接口日志',exact:true}).click();
  const log=page.getByRole('dialog',{name:'本次目录同步回执',exact:true});await log.waitFor();await shot('03-authorized-sync-receipt');
  ok('Sync log retains original receipt without technical-menu navigation',page.url().endsWith('/rehab/08/03') && await log.getByText('原始回执标识',{exact:true}).isVisible());
  await log.getByRole('button',{name:'关闭',exact:true}).click();await log.waitFor({state:'hidden'});
  await page.setViewportSize({width:390,height:844});await page.evaluate(()=>window.scrollTo(0,0));await shot('01-mobile-final');
  const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1);
  if(overflow)result.overflow=await page.evaluate(()=>[...document.querySelectorAll('body *')].map(e=>({tag:e.tagName,cls:e.className,text:e.textContent?.slice(0,80),left:e.getBoundingClientRect().left,right:e.getBoundingClientRect().right})).filter(e=>e.left>=0 && e.right>innerWidth+1).slice(-15));
  ok('Mobile catalogue and long receipt links fit the viewport',!overflow);
  }
  await page.setViewportSize({width:1440,height:1000});await tab('中医映射');await pick(seed.tcm);await page.getByRole('button',{name:'创建下一版本',exact:true}).click();
  const edit=page.getByRole('dialog',{name:'中医项目实际量与收费映射',exact:true});await edit.getByText('来源目录与本次映射核对',{exact:true}).waitFor();await shot('05-tcm-actual-mapping');
  ok('TCM next version retains separate actual-unit and charge-unit fields',await edit.getByLabel('实际记录量单位',{exact:true}).isVisible() && await edit.getByLabel('每1个计费单位对应的实际量',{exact:true}).isVisible());
  await edit.getByRole('button',{name:'预览计费量',exact:true}).click();
  const trial=page.getByRole('dialog',{name:'映射换算预览与单位核对',exact:true});await trial.getByLabel('试算实际量',{exact:true}).fill('2');await trial.getByRole('button',{name:'核对单位并重算',exact:true}).click();await trial.getByText('实际量与收费量对应',{exact:true}).waitFor();await shot('05-tcm-field-verification');
  ok('TCM trial remains explicit and creates no clinical or billing fact',await trial.getByText('未生成，仍需真实执行和费用前置核验',{exact:true}).isVisible());
  ok('No browser runtime errors',result.errors.length===0);
 }catch(e){result.failure=e.stack;process.exitCode=1;await shot('final-failure');result.body=(await page.locator('body').innerText()).slice(-7000);}
 finally{fs.writeFileSync(root+(tcmOnly?'/tcm-results.json':'/final-results.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result));await context.close();await browser.close();}
})();
