const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { chromium } = require('C:/Users/ADMINIST/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const base = 'https://rehab.myyr.top';
const company = '【演示】康复业务中心';
const output = 'D:/frappe/.codex-tmp/menu-data-verification';
fs.mkdirSync(output, { recursive: true });
const fields = fs.readFileSync('C:/Users/ADMINIST/.codex/private/rehab-20261022/康复系统登录资料.txt', 'utf8')
  .split(/\r?\n/).flatMap(line => {
    const match = line.match(/^\s*(?:[-*]\s+)?([^:：=]+?)\s*[:：=]\s*(.+?)\s*$/);
    return match ? [{ label: match[1], value: match[2].replace(/^`([^`]+)`$/, '$1') }] : [];
  });
const user = fields.find(row => /账号|帐号|用户名|username|admin_user/i.test(row.label))?.value;
const password = fields.find(row => /密码|password|admin_password/i.test(row.label))?.value;
assert.ok(user && password);
const report={pages:[],errors:[],passed:false};
const safe=text=>String(text).replaceAll(password,'[SECRET]').replaceAll(user,'[USER]').split('Call log:')[0].slice(0,500);
(async()=>{
 let browser,context,page;
 try{
  browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
  context=await browser.newContext({baseURL:base,viewport:{width:1600,height:1100},locale:'zh-CN',userAgent:'Mozilla/5.0 Chrome/155.0.0.0 RehabMenuDataVerification/20261107'});
  assert.ok((await context.request.post('/api/method/login',{form:{usr:user,pwd:password}})).ok());
  page=await context.newPage();page.setDefaultTimeout(60000);
  page.on('pageerror',error=>report.errors.push(safe(error.message)));
  for(const route of ['rehab-followups','rehab-patient-services','rehab-assessment-library','rehab-knowledge','rehab-assistant']){
   if(process.env.DESK_ONLY&&!process.env.DESK_ONLY.split(',').includes(route))continue;
   await page.goto('/desk/'+route,{waitUntil:'domcontentloaded',timeout:60000});
   if(route==='rehab-assistant'){
    await page.waitForFunction(()=>{const app=[...document.querySelectorAll('div')].find(node=>node.rehab_assistant)?.rehab_assistant;return !!app?.options&&!app.busy;});
    const scope=page.locator('input[aria-label="助手机构"]');
    await scope.fill(company);await scope.press('Tab');
    await page.waitForFunction(company=>{const app=[...document.querySelectorAll('div')].find(node=>node.rehab_assistant)?.rehab_assistant;return !!app?.options&&!app.busy&&app.company.get_value()===company;},company);
    await page.getByRole('button',{name:'我的会话',exact:true}).click();
    const rows=page.locator('.layout-main-section:visible button').filter({hasText:'【演示】全菜单业务样例病例'});
    await rows.first().waitFor();report.pages.push({route,visible_demo_records:await rows.count()});
   }else if(route==='rehab-followups'){
    const rows=page.locator('.layout-main-section:visible .rc-panel-head h3').filter({hasText:'【演示】全菜单业务样例出院随访草稿'});
    await rows.first().waitFor();report.pages.push({route,visible_demo_records:await rows.count()});
   }else{
    const rows=page.locator('.layout-main-section:visible table tr').filter({hasText:'【演示】'});
    await rows.first().waitFor();report.pages.push({route,visible_demo_records:await rows.count()});
   }
   await page.screenshot({path:path.join(output,route+'.png'),fullPage:false});
   console.log('DESK_MENU_DATA',route,report.pages.at(-1).visible_demo_records);
  }
  report.passed=report.pages.length===(process.env.DESK_ONLY?process.env.DESK_ONLY.split(',').length:5)&&report.pages.every(row=>row.visible_demo_records>0)&&report.errors.length===0;
 }catch(error){report.errors.push(safe(error.message));if(page){await page.screenshot({path:path.join(output,'desk-browser-error.png'),fullPage:false}).catch(()=>{});report.feedback=safe((await page.locator('body').innerText()).slice(-2200));}}
 finally{if(context){await context.request.post('/api/method/logout').catch(()=>{});await context.close();}if(browser)await browser.close();fs.writeFileSync(path.join(output,'desk-results.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report));if(!report.passed)process.exitCode=1;}
})();
