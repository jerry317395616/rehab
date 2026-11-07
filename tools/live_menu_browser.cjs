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
const report = { routes: [], errors: [], interactions: [], screenshots: [], passed: false };
const safe = text => String(text).replaceAll(password, '[SECRET]').replaceAll(user, '[USER]')
  .split('Call log:')[0].slice(0, 500);
(async () => {
  let browser, context, page;
  try {
    browser = await chromium.launch({ executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
    context = await browser.newContext({ baseURL: base, viewport: { width: 1600, height: 1100 }, locale: 'zh-CN',
      userAgent: 'Mozilla/5.0 Chrome/155.0.0.0 Safari/537.36 RehabMenuDataVerification/20261107' });
    const login = await context.request.post('/api/method/login', { form: { usr: user, pwd: password } });
    assert.ok(login.ok(), 'Hospital login failed');
    page = await context.newPage();
    page.setDefaultTimeout(30000);
    page.on('pageerror', error => report.errors.push(safe(error.message)));
    const routes = [
      ['01/01'], ['01/02','院区'], ['01/03'],
      ['02/01'], ['02/04'], ['02/05'], ['03/01'], ['03/02'], ['03/03', '方案模板所属机构'],
      ['03/05', '临床路径所属机构'], ['03/06', '多学科协作所属机构'],
      ['04/01'], ['04/02'], ['04/03'], ['04/04'], ['04/05'], ['04/06'],
      ['07/01'], ['07/02'], ['07/03'], ['07/04'], ['07/05'],
      ['08/01','授权机构'], ['08/02','授权机构'], ['08/03','授权机构'], ['08/04','授权机构'],
      ['05/01'], ['05/02'], ['05/03'], ['05/04'], ['05/05'], ['05/06'],
      ['09/01','业务机构'], ['09/02','业务机构'], ['09/03','业务机构'], ['09/04','业务机构'],
      ['10/01','业务机构'], ['10/02','业务机构'], ['10/03','业务机构'],
      ['06/02'], ['06/03'], ['11/02'],
      ['12/09'], ['12/10'], ['12/11'], ['12/12'],
      ['12/14'], ['12/15'], ['12/16'], ['12/17'],
    ];
    for (const [route, label] of routes) {
      if (process.env.MENU_ONLY && !process.env.MENU_ONLY.split(',').includes(route)) continue;
      await page.goto('/rehab/' + route, { waitUntil: 'domcontentloaded', timeout: 60000 });
      const financial=route.startsWith('08/')?page.waitForResponse(r=>r.url().includes('billing_v11_api.readiness')&&r.ok(),{timeout:60000}):null;
      if (label) {
        const select = page.getByRole('combobox', { name: label, exact: true });
        await select.click({timeout:60000});
        await page.locator('.ant-select-dropdown:visible .ant-select-item-option-content').getByText(company, { exact: true }).click();
      }
      if(financial){
        const value=(await (await financial).json()).message;
        assert.ok(value.readiness_only&&value.total>=50,'Financial source list is not populated');
        report.interactions.push({route,readiness_sources_total:value.total,financial_receipts_fabricated:false});
      }
      if(route==='01/02'){
        await page.getByRole('combobox',{name:'科室',exact:true}).click();
        await page.locator('.ant-select-dropdown:visible .ant-select-item-option-content').getByText('【演示】康复医学科',{exact:true}).click();
        await page.getByRole('button',{name:'在治患者明细',exact:true}).click();
      }
      if(route==='09/01')await page.getByRole('button',{name:'主任大屏',exact:true}).click();
      try {
        const dataRows=route==='04/01'?page.locator('.v9-calendar .v9-task'):page.locator('.ant-table-tbody .ant-table-row');
        await dataRows.first().waitFor({ timeout: 30000 });
        const count = await dataRows.count();
        report.routes.push({ route, visible_rows: count, has_data: count > 0 });
      } catch {
        report.routes.push({ route, visible_rows: 0, has_data: false,
          feedback: safe((await page.locator('.ant-alert-message,.ant-empty-description').allTextContents()).join(' / ')) });
      }
      if(route==='08/03'){
        await page.getByRole('button',{name:'查看条件',exact:true}).first().click();
        const dialog=page.getByRole('dialog');
        await dialog.getByText('需核对条件',{exact:true}).waitFor();
        await dialog.getByRole('button').last().click();
        report.interactions.push({route,conditions_dialog_opened_and_closed:true});
        const before=await page.locator('.ant-table-tbody .ant-table-row').first().innerText();
        const next=page.waitForResponse(r=>r.url().includes('billing_v11_api.readiness')&&r.ok());
        await page.locator('.ant-pagination-next button').click();
        const value=(await (await next).json()).message;
        assert.equal(value.page,2);
        await page.waitForFunction(old=>document.querySelector('.ant-table-tbody .ant-table-row')?.innerText!==old,before);
        report.interactions.push({route,native_pagination_page:2});
      }
      if(['09/01','10/02','10/03'].includes(route)){
        const before=await page.locator('.ant-table-tbody .ant-table-row').first().innerText();
        await page.locator('.ant-pagination-item[title="6"]').last().click();
        await page.waitForFunction(old=>document.querySelector('.ant-table-tbody .ant-table-row')?.innerText!==old,before);
        report.interactions.push({route,client_pagination_page:6,records_after_fiftieth_accessible:true});
      }
      if(route==='09/02'){
        const staff=(await page.locator('.ant-table-tbody .ant-table-row').first().locator('td').nth(1).innerText()).trim();
        assert.ok(staff,'Workload staff cell is empty');
        const response=page.waitForResponse(r=>r.url().includes('operations_v13_api.preview')&&r.request().postData()?.includes(staff)&&r.ok());
        await page.getByRole('textbox',{name:'查询关键词',exact:true}).fill(staff);
        await page.getByRole('button',{name:/^查\s*询$/}).click();
        const result=(await (await response).json()).message;
        assert.equal(result.summaries.length,1);
        assert.equal(result.summaries[0].staff,staff);
        await page.waitForFunction(()=>document.querySelectorAll('.ant-table-tbody .ant-table-row').length===1);
        await page.getByRole('button',{name:/^重\s*置$/}).click();
        await page.waitForFunction(()=>document.querySelectorAll('.ant-table-tbody .ant-table-row').length>1);
        report.interactions.push({route,staff_search_returns_exact_person:true,reset_restores_full_queue:true});
      }
      if(['06/02','06/03','11/02'].includes(route)){
        await page.locator('input[id="status"]').click();
        const states=await page.locator('.ant-select-dropdown:visible .ant-select-item-option-content').allTextContents();
        if(route==='06/02')assert.deepEqual(states,['草稿','进行中','已结束']);
        else assert.ok(!states.includes('进行中')&&!states.includes('已结束'));
        await page.locator('.ant-select-dropdown:visible .ant-select-item-option-content').getByText('草稿',{exact:true}).click();
        await page.getByRole('button',{name:/^查\s*询$/}).click();
        const before=await page.locator('.ant-table-row').first().innerText();
        await page.locator('.ant-pagination-item[title="3"]').last().click();
        await page.locator('.ant-pagination-item-active[title="3"]').waitFor();
        await page.waitForFunction(old=>document.querySelector('.ant-table-tbody .ant-table-row')?.innerText!==old,before);
        const screenshot=route.replace('/','-')+'.png';
        await page.screenshot({path:path.join(output,screenshot),fullPage:false});
        report.screenshots.push(screenshot);
        const row=page.locator('.ant-table-row').filter({hasText:'【演示】全菜单业务样例'}).first();
        await row.getByRole('button',{name:'查看',exact:true}).click();
        await page.getByRole('button',{name:'编辑草稿',exact:true}).waitFor();
        await page.getByRole('button',{name:'编辑草稿',exact:true}).click();
        let input=page.locator('.ant-modal:visible input[id="title"]');
        const original=await input.inputValue();
        await input.fill(original+'（交互核验）');
        const endpoint=route==='06/02'?'patient_home_api.update_plan':route==='06/03'?'knowledge_api.update_article':'protocol_api.update_protocol';
        let saved=page.waitForResponse(r=>r.url().includes(endpoint)&&r.request().method()==='POST');
        await page.getByRole('button',{name:'保存草稿',exact:true}).click();
        const result=await (await saved).json();
        assert.ok(!result.exc&&result.message,'Draft update failed');
        await page.locator('.ant-modal:visible').waitFor({state:'hidden'});
        await page.getByRole('button',{name:'编辑草稿',exact:true}).click();
        input=page.locator('.ant-modal:visible input[id="title"]');
        assert.equal(await input.inputValue(),original+'（交互核验）');
        await input.fill(original);
        saved=page.waitForResponse(r=>r.url().includes(endpoint)&&r.request().method()==='POST');
        await page.getByRole('button',{name:'保存草稿',exact:true}).click();
        assert.ok(!(await (await saved).json()).exc,'Draft restore failed');
        report.interactions.push({route,native_pagination_page:3,valid_status_filter_applied:true,actual_draft_edit_saved_and_restored:true});
      }
      if (['01/01','03/03', '04/03','04/06','05/01','05/02','05/03','05/04','05/05','05/06','08/03','09/02','10/02','12/17'].includes(route)) {
        const filename = route.replace('/', '-') + '.png';
        await page.screenshot({ path: path.join(output, filename), fullPage: false });
        report.screenshots.push(filename);
      }
      console.log('MENU_BROWSER_ROUTE', route, report.routes.at(-1).visible_rows);
    }
    if (process.env.MENU_ONLY && !process.env.MENU_ONLY.split(',').includes('12/17')) {
      report.passed=report.routes.every(row=>row.has_data)&&report.errors.length===0;
      return;
    }
    const row = page.locator('.ant-table-row').filter({ hasText: '【演示】全菜单业务样例智能排程规则' }).first();
    await row.getByRole('button', { name: '编辑', exact: true }).click();
    let title = page.locator('input[id="rule_title"]');
    const original = await title.inputValue();
    await title.fill(original + '（交互核验）');
    let saved = page.waitForResponse(r => r.url().endsWith('rehab.optimization_profile_api.save') && r.request().method() === 'POST');
    await page.getByRole('button', { name: '保存规则', exact: true }).click();
    assert.ok((await saved).ok(), 'Rule edit was not saved');
    await page.getByText(original + '（交互核验）', { exact: true }).waitFor();
    report.interactions.push({ action: 'edit_rule', saved_and_reloaded: true });
    await page.locator('.ant-table-row').filter({ hasText: original + '（交互核验）' }).getByRole('button', { name: '编辑', exact: true }).click();
    title = page.locator('input[id="rule_title"]');
    await title.fill(original);
    saved = page.waitForResponse(r => r.url().endsWith('rehab.optimization_profile_api.save') && r.request().method() === 'POST');
    await page.getByRole('button', { name: '保存规则', exact: true }).click();
    assert.ok((await saved).ok());
    await page.getByText(original, { exact: true }).waitFor();
    report.interactions.push({ action: 'restore_rule_title', saved_and_reloaded: true });
    report.passed = report.routes.every(row => row.has_data) && report.errors.length === 0;
  } catch (error) {
    report.errors.push(safe(error.message));
    if (page) {
      await page.screenshot({path:path.join(output,'browser-error.png'),fullPage:false}).catch(()=>{});
      report.page_feedback=safe((await page.locator('body').innerText()).slice(0,3000));
      report.comboboxes=await page.getByRole('combobox').evaluateAll(nodes=>nodes.map(node=>({label:node.getAttribute('aria-label'),id:node.id})));
    }
  } finally {
    if (context) {
      await context.request.post('/api/method/logout').catch(() => {});
      await context.close();
    }
    if (browser) await browser.close();
    fs.writeFileSync(path.join(output, 'browser-results.json'), JSON.stringify(report, null, 2));
    console.log(JSON.stringify(report));
    if (!report.passed) process.exitCode = 1;
  }
})();
