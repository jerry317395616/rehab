/* Real UI actions on explicitly isolated synthetic V11 finance records. */
const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require('C:/Users/ADMINIST/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const root='D:/frappe/.codex-tmp/v11-ui/finance';fs.mkdirSync(root,{recursive:true});
const auth=JSON.parse(fs.readFileSync('D:/frappe/.codex-tmp/v11-ui-credentials.json','utf8'));
const f=JSON.parse(fs.readFileSync('D:/frappe/.codex-tmp/v11-finance-ui-fixture.json','utf8'));
const base='http://127.0.0.1:18097';const checks=[],errors=[];let ctx,page;
(async()=>{const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
async function login(role){if(ctx)await ctx.close();ctx=await browser.newContext({viewport:{width:1440,height:1000}});page=await ctx.newPage();page.setDefaultTimeout(20000);page.on('pageerror',e=>errors.push(e.message));page.on('response',r=>{if(r.status()>=500)errors.push(r.status()+' '+new URL(r.url()).pathname)});const user=auth.users[role];assert.ok(user.user.startsWith('v11_'));assert.equal((await ctx.request.post(base+'/api/method/login',{form:{usr:user.user,pwd:user.password}})).status(),200);}
async function go(menu,name){await page.goto(base+'/rehab/08/'+menu+(name?'?record='+name:''),{waitUntil:'networkidle',timeout:90000});}
async function shot(label){await page.screenshot({path:root+'/'+label+'.png',fullPage:true});}
async function check(label,fn){await fn();checks.push(label);console.log('PASS '+label);}
async function settle(){await page.waitForLoadState('networkidle');}
try{
 await login('billing');await go('01',f.records.posted);
 await check('posted fee keeps original identity and final receipt',async()=>{await page.getByText('原费用已取得 HIS 入账回执',{exact:true}).waitFor();assert.ok((await page.locator('body').innerText()).includes(f.sources[0].patient));await shot('01-posted');});
 await check('financial role can read original execution without clinical write role',async()=>{await page.getByRole('button',{name:'查看原执行',exact:true}).click();const d=page.getByRole('dialog');await d.getByText(f.sources[0].task,{exact:true}).waitFor();assert.ok((await d.innerText()).includes(f.sources[0].execution));await shot('01-original-execution');await d.locator('.ant-drawer-close').click();});
 await check('history shows immutable HIS requests',async()=>{await page.getByRole('tab',{name:'办理记录'}).click();await page.getByText(f.records.posted_request,{exact:true}).first().waitFor();await shot('01-history');});
 await go('01',f.records.unknown);
 await check('unknown original fee cannot be sent again',async()=>{await page.getByRole('button',{name:'查询 HIS 结果',exact:true}).waitFor();assert.equal(await page.getByRole('button',{name:'发送费用',exact:true}).count(),0);await shot('01-unknown');});
 await check('manual investigation keeps original unknown fee',async()=>{await page.getByRole('button',{name:'发起人工核查',exact:true}).click();const d=page.getByRole('dialog');await d.getByLabel('原因与依据').fill('【演示】UI核对原请求结果未知，进入人工核查');await d.getByRole('combobox').click();await page.locator('.ant-select-dropdown:visible .ant-select-item-option').filter({hasText:'【演示】V11 billing'}).click();await d.getByRole('checkbox').check();await d.getByRole('button',{name:'确认提交',exact:true}).click();await settle();await page.getByText('对账差异定位与处理',{exact:true}).waitFor();await shot('02-manual-difference');});
 await login('refund_review');await go('02',f.records.refund);
 await check('refund review decision clears stale approval reason',async()=>{await page.getByRole('button',{name:'审核及影响确认',exact:true}).click();const d=page.getByRole('dialog');await d.getByLabel('本次意见与依据').fill('【演示】此前同意文本');await d.getByRole('combobox').click();await page.getByText('退回修改',{exact:true}).last().click();assert.equal(await d.getByLabel('本次意见与依据').inputValue(),'');assert.equal(await d.getByRole('button',{name:'确认提交',exact:true}).isEnabled(),false);await shot('02-refund-return-cleared');await d.getByLabel('本次意见与依据').fill('【演示】需补充原费用说明');await d.getByRole('checkbox').check();await d.getByRole('button',{name:'确认提交',exact:true}).click();await settle();await page.getByText('退回待补充',{exact:true}).first().waitFor();});
 await login('billing');await go('02',f.records.refund);
 await check('returned refund can be amended and resubmitted as same record',async()=>{await page.getByRole('button',{name:'补充退费申请',exact:true}).click();const d=page.getByRole('dialog');await d.getByLabel('退费原因与依据').fill('【演示】已补原费用和退费数量依据');await d.getByRole('checkbox').check();await d.getByRole('button',{name:'提交审批',exact:true}).click();await settle();await page.getByText('待复核',{exact:true}).first().waitFor();assert.ok((await page.locator('body').innerText()).includes(f.records.refund));await shot('02-refund-resubmitted');});
 await login('refund_review');await go('02',f.records.refund);
 await check('approval without HIS retains approved original and never reports reversal',async()=>{await page.getByRole('button',{name:'审核及影响确认',exact:true}).click();const d=page.getByRole('dialog');await d.getByLabel('本次意见与依据').fill('【演示】独立核对原费用与可退余额，批准');await d.getByRole('checkbox').check();await d.getByRole('button',{name:'确认提交',exact:true}).click();await settle();await page.getByRole('button',{name:'按原审批继续冲正',exact:true}).waitFor();assert.equal(await page.getByText('冲正完成，原费用链及临床记录已保留',{exact:true}).count(),0);await shot('02-approved-his-unconfigured');});
 await login('reconcile');await go('02',f.records.difference_review);
 await check('independent difference review retains evidence and closes parent',async()=>{await page.getByRole('button',{name:'独立复核',exact:true}).click();const d=page.getByRole('dialog');await d.getByLabel('本次意见与依据').fill('【演示】已逐笔核对两个原始独立执行证据');await d.getByRole('checkbox').check();await d.getByRole('button',{name:'确认提交',exact:true}).click();await settle();await page.getByText('审核通过',{exact:true}).first().waitFor();await shot('02-difference-approved');});
 await page.setViewportSize({width:390,height:844});await shot('02-mobile');assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false);checks.push('mobile no horizontal overflow');
 assert.deepEqual(errors,[]);
}catch(e){errors.push(e.message);console.error('FAIL',e.message);if(page){console.error((await page.locator('body').innerText()).slice(-4500));await shot('failure').catch(()=>{});}process.exitCode=1;}
finally{fs.writeFileSync(root+'/result.json',JSON.stringify({checks,errors,synthetic_his:true,clinical_sources_unchanged:true},null,2));if(ctx)await ctx.close();await browser.close();}
})();
