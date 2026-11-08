/* Native ProTable, actual forms, and durable request recovery through UI only. */
const fs = require('node:fs');
const assert = require('node:assert/strict');
const { chromium } = require('C:/Users/ADMINIST/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const base = process.env.REHAB_BILLING_BASE || 'http://127.0.0.1:18124';
const credentials = JSON.parse(fs.readFileSync(process.env.REHAB_BILLING_CREDENTIALS || 'C:/Users/ADMINIST/.codex/private/rehab-20261022/demo-billing-qa.json'));
const state = JSON.parse(fs.readFileSync(process.env.REHAB_BILLING_STATE || 'D:/frappe/.codex-tmp/menu-data-verification/demo-billing-qa-state.json'));
const output = 'D:/frappe/.codex-tmp/menu-data-verification';
const suffix = base.startsWith('https') ? 'formal' : 'qa';
const resumeCancel=process.argv.includes('--resume-cancel');
const previous=(process.argv.includes('--refund-only') || resumeCancel) && fs.existsSync(`${output}/demo-billing-browser-${suffix}.json`) ? JSON.parse(fs.readFileSync(`${output}/demo-billing-browser-${suffix}.json`)) : undefined;
const report = { passed: false, checks: previous?.checks?.slice(0,resumeCancel ? 7 : 4) || [], created: previous?.created || [], errors: [] };
const company = '【演示】康复业务中心';
const name = key => state.objects[key].name;
const record = `${output}/demo-billing-browser-${suffix}.json`;
const safe = value => Object.values(credentials).reduce((text,u) => text.replaceAll(u.password,'[SECRET]'),String(value)).slice(0,1600);
let browser,context,page,activeRole;
const progress = setInterval(() => fs.writeFileSync(record.replace('.json','-progress.json'),JSON.stringify(report)),3000);
(async () => {
  try {
    browser = await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
    const check = text => { report.checks.push(text); console.log('PASS',text); };
    const wait = (method,action) => {
      const pending=page.waitForResponse(response => response.url().includes('billing_v11_api.'+method) && (!action || response.request().postData()?.includes(action)),{timeout:180000});pending.catch(()=>{});return pending;
    };
    const result = async pending => { const response=await pending;const body=await response.json();assert.ok(response.ok() && !body.exc,'API: '+response.status()+' '+safe(body.exception || body._server_messages || ''));return body.message; };
    const drawer = () => page.locator('.ant-drawer-open').last();
    const modal = () => page.locator('.ant-modal:visible').last();
    const choose = async(scope,label,text) => {
      const input=scope.getByRole('combobox',{name:new RegExp(label)});await input.click();await input.fill(text);
      const popup=page.locator('.ant-select-dropdown:visible').last();await popup.locator('.ant-select-item-option-content').filter({hasText:text}).first().click();await input.press('Escape');
    };
    const open = async(role,menu='01',item='') => {
      report.stage='opening '+role+' '+menu;
      if(!context || activeRole!==role){if(context)await context.close();context=await browser.newContext({baseURL:base,viewport:{width:1680,height:1080},locale:'zh-CN',acceptDownloads:true});const user=credentials[role];assert.equal((await context.request.post('/api/method/login',{form:{usr:user.user,pwd:user.password}})).status(),200);activeRole=role;}else if(page)await page.close();
      page=await context.newPage();page.setDefaultTimeout(90000);page.on('pageerror',error=>report.errors.push(safe(error.message)));
      const pending=wait(item?'detail':'queue');
      await page.goto('/rehab/08/'+menu+'?'+new URLSearchParams({company,...(item?{record:item}:{})}),{waitUntil:'domcontentloaded',timeout:180000});
      return result(pending);
    };
    const click = async(button,method='command',action) => {const pending=wait(method,action);await button.click();return result(pending);};
    if(!process.argv.includes('--refund-only') && !resumeCancel){
    let queue=await open('clerk');assert.ok(queue.total>=50);assert.equal(queue.rows.length,20);
    assert.ok(await page.locator('.ant-pro-table-search').isVisible());
    check('计费工作台使用原生 ProTable 查询、分页和列设置，实际数据不少于 50 条');
    const first=queue.rows[0].name;queue=await click(page.locator('.ant-pagination-item-2').first(),'queue');assert.notEqual(queue.rows[0].name,first);
    check('原生分页实际读取另一页业务数据');
    await page.getByPlaceholder('患者姓名 / 流水 / 执行号').fill(name('fee-0'));
    queue=await click(page.getByRole('button',{name:/查\s*询/,exact:true}).first(),'queue');assert.equal(queue.total,1);assert.equal(queue.rows[0].name,name('fee-0'));
    await click(page.getByRole('button',{name:'查看与办理',exact:true}).first(),'detail');
    await drawer().getByText('【演示】本地软件验证与沙盒账本',{exact:true}).waitFor();
    await drawer().getByRole('tab',{name:'办理记录',exact:true}).click();assert.ok((await drawer().locator('.ant-table-row').count())>0);
    check('按原费用检索并查看实际办理人、时间、原请求及演示回执');
    await click(drawer().getByRole('button',{name:'查看原执行及签署依据',exact:true}),'preview');
    await drawer().getByText('【演示】软件验证',{exact:true}).waitFor();
    check('原执行只读抽屉返回当前原文及真实的软件签署验证状态');
    }
    let saved;
    if(!resumeCancel){
    await open('clerk','02');
    await page.getByRole('button',{name:/新建退费申请/}).click();
    await choose(drawer(),'原已入账费用',name('fee-0'));
    report.stage='refund validation';
    await drawer().getByRole('spinbutton',{name:/本次退费数量/}).fill('999999');
    const denied=wait('preview','refund.check');await drawer().getByRole('button',{name:'核对可退余额',exact:true}).click();assert.ok((await denied).status()>=400);
    await page.getByText(/退费量超过剩余可退数量/).first().waitFor();
    check('超额退费显示后端校验反馈，不能伪造成功');
    await drawer().getByRole('spinbutton',{name:/本次退费数量/}).fill('1');
    await choose(drawer(),'独立退费审批人','【演示】宋文昭');
    await drawer().getByRole('textbox',{name:/退费原因与依据/}).fill('【演示】原生表单新增、编辑与作废测试，保留原收费及部分冲正。');
    saved=await click(drawer().getByRole('button',{name:'暂存申请',exact:true}));report.created.push(saved.name);assert.equal(saved.status,'Draft');
    const oldModified=saved.modified;
    await drawer().getByRole('textbox',{name:/退费原因与依据/}).fill('【演示】已修改的未提交草稿，用于原生控件业务验证。');
    saved=await click(drawer().getByRole('button',{name:'暂存申请',exact:true}));assert.notEqual(saved.modified,oldModified);
    check('官方 DrawerForm 新增及修改真实入库的未提交退费草稿');
    await drawer().getByRole('button',{name:/取\s*消/,exact:true}).click();await page.locator('.ant-drawer-open').waitFor({state:'hidden'});
    check('原生表单取消按钮实际关闭抽屉');
    }else saved={name:report.created[report.created.length-1]};
    await open('clerk','02',saved.name);await drawer().getByRole('button',{name:'作废草稿',exact:true}).click();
    await modal().getByRole('textbox',{name:/本次原因与依据/}).fill('【演示】测试完成，按真实作废操作保留原始历史。');
    await modal().getByRole('checkbox').check();
    const cancelled=await click(modal().getByRole('button',{name:/提\s*交|确\s*[认定]/}));assert.equal(cancelled.status,'Cancelled');
    await drawer().getByText('已取消',{exact:true}).first().waitFor();
    check('官方 ModalForm 作废草稿实际改变状态，并保留可查询历史');
    await page.screenshot({path:`${output}/demo-billing-${suffix}-draft-cancel.png`,fullPage:true});
    // Lose an acknowledged save response. Recovery must bind the original UUID,
    // rather than letting a second click manufacture another refund draft.
    await open('clerk','02');await page.getByRole('button',{name:/新建退费申请/}).click();
    await choose(drawer(),'原已入账费用',name('fee-0'));
    await drawer().getByRole('spinbutton',{name:/本次退费数量/}).fill('1');
    await choose(drawer(),'独立退费审批人','【演示】宋文昭');
    await drawer().getByRole('textbox',{name:/退费原因与依据/}).fill('【演示】丢失响应后的原请求回执恢复验证。');
    let committed;
    await page.route('**/api/method/rehab.billing_v11_api.command',async route=>{
      if(route.request().postData()?.includes('refund.save') && !committed){const response=await route.fetch();assert.ok(response.ok());committed=(await response.json()).message;return route.abort('failed');}return route.continue();
    });
    await drawer().getByRole('button',{name:'暂存申请',exact:true}).click();
    await drawer().getByRole('button',{name:'查询原请求',exact:true}).waitFor();assert.ok(committed?.name);report.created.push(committed.name);
    assert.ok(await drawer().getByRole('button',{name:'暂存申请',exact:true}).isDisabled());
    await drawer().getByRole('button',{name:'查询原请求',exact:true}).click();
    await page.getByText('原请求回执已确认',{exact:true}).last().waitFor();await modal().getByRole('button',{name:/OK|知道了|确\s*[认定]/}).click();
    await drawer().getByRole('textbox',{name:/退费原因与依据/}).waitFor();
    await drawer().getByRole('button',{name:/取\s*消/,exact:true}).click();
    check('丢失保存响应后锁定重复提交，并通过原 UUID 恢复同一份草稿');
    await open('second_supervisor','02',name('report-0'));
    await drawer().getByRole('button',{name:'授权导出报告',exact:true}).click();
    await modal().getByRole('textbox',{name:/本次原因与依据/}).fill('【演示】导出当前授权的独立复核报告。');await modal().getByRole('checkbox').check();
    const downloading=page.waitForEvent('download',{timeout:180000});await click(modal().getByRole('button',{name:/提\s*交|确\s*[认定]/}));const download=await downloading;
    const csv=fs.readFileSync(await download.path(),'utf8');assert.ok(csv.includes('【演示】本地沙盒，非医院结算'));assert.ok(download.suggestedFilename().startsWith('demonstration-'));
    check('报告导出真实下载 CSV，逐行标记演示范围');
    await page.screenshot({path:`${output}/demo-billing-${suffix}-report.png`,fullPage:true});
    assert.deepEqual(report.errors,[]);report.passed=true;
  } catch(error) {
    report.error=safe(error.stack || error);console.error(report.error);
    if(page)await page.screenshot({path:`${output}/demo-billing-${suffix}-failure.png`,fullPage:true}).catch(()=>{});
    process.exitCode=1;
  } finally {
    clearInterval(progress);fs.writeFileSync(record,JSON.stringify(report,null,2));if(browser)await browser.close();
  }
})();
