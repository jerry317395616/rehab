/* Real native catalogue UI, independent scoped actors and persisted commands. */
const fs = require('node:fs');
const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require('C:/Users/ADMINIST/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const base = process.env.REHAB_PRICE_BASE || 'http://127.0.0.1:18124';
const credentialFile = process.env.REHAB_PRICE_CREDENTIALS || 'C:/Users/ADMINIST/.codex/private/rehab-20261022/demo-catalog-qa.json';
const credentials = JSON.parse(fs.readFileSync(credentialFile, 'utf8'));
const output = 'D:/frappe/.codex-tmp/menu-data-verification';
const suffix = base.startsWith('https') ? 'formal' : 'qa';
const report = { passed: false, stage: 'login', checks: [], created: [], errors: [] };
const company = '【演示】康复业务中心';
const safe = value => {
  let text = String(value);
  for (const user of Object.values(credentials)) text = text.replaceAll(user.password, '[SECRET]');
  return text.split('Call log:')[0].slice(0, 800);
};
const progress = setInterval(() => fs.writeFileSync(path.join(output, `catalog-native-${suffix}-progress.json`), JSON.stringify(report)), 3000);
(async () => {
  let browser, page, context;
  try {
    browser = await chromium.launch({ executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
    const open = async role => {
      if (context) await context.close();
      context = await browser.newContext({ baseURL: base, viewport: { width: 1600, height: 1050 }, locale: 'zh-CN' });
      const actor = credentials[role];
      assert.equal((await context.request.post('/api/method/login', { form: { usr: actor.user, pwd: actor.password } })).status(), 200);
      page = await context.newPage();page.setDefaultTimeout(45000);
      page.on('pageerror', error => report.errors.push(safe(error.message)));
      await page.goto(`/rehab/08/03?${new URLSearchParams({ company })}`, { waitUntil: 'networkidle', timeout: 90000 });
      await page.getByRole('tab', { name: '全部目录', exact: true }).waitFor();
    };
    const wait = method => {
      const promise = page.waitForResponse(response => response.url().includes('billing_v11_api.' + method), { timeout: 90000 });
      promise.catch(() => {});return promise;
    };
    const result = async pending => {
      const response = await pending, value = await response.json();
      assert.ok(response.ok() && !value.exc, 'Native API failed: HTTP ' + response.status());return value.message;
    };
    const drawer = () => page.locator('.ant-drawer-open').last();
    const modal = () => page.locator('.ant-modal:visible').last();
    const choose = async (scope, label, text, search = false) => {
      const input = scope.getByRole('combobox', { name: label, exact: true });await input.click();
      if (search) await input.fill(text);
      const owner = await input.getAttribute('aria-controls');assert.ok(owner);
      const popup = page.locator('.ant-select-dropdown:visible').filter({ has: page.locator(`[id=${JSON.stringify(owner)}]`) });
      const option = popup.locator('.ant-select-item-option-content').getByText(text, { exact: true });
      for (let i = 0; i < 60 && !await option.isVisible(); i++) { await input.press('ArrowDown');await page.waitForTimeout(50); }
      await option.click();await input.press('Tab');
    };
    const tab = async label => {
      const pending = wait('queue');await page.getByRole('tab', { name: label, exact: true }).click();return result(pending);
    };
    const find = async (label, name) => {
      await tab(label);
      const search = page.getByRole('textbox', { name: '检索', exact: true });await search.fill(name);
      const pending = wait('queue');await page.getByRole('button', { name: /查\s*询/ }).click();const value = await result(pending);
      const row = page.locator(`[data-row-key="${name}"]`);
      // Native keyword search matches body/title, so a record id is opened via
      // its exact native project, rather than relying on backend-only id search.
      if (!value.rows.some(item => item.name === name)) return false;
      await row.getByRole('button', { name: '查看', exact: true }).click();await drawer().waitFor();return true;
    };
    const openRecord = async (label, project, name) => {
      await tab(label);const search = page.getByRole('textbox', { name: '检索', exact: true });await search.fill(project);
      const pending = wait('queue');await page.getByRole('button', { name: /查\s*询/ }).click();const value = await result(pending);
      assert.ok(value.rows.some(item => item.name === name));
      const detail = wait('detail');await page.locator(`[data-row-key="${name}"]`).getByRole('button', { name: '查看', exact: true }).click();await result(detail);
      await drawer().waitFor();
    };
    const submit = async (tcm = false) => {
      await drawer().getByRole('button', { name: '提交独立审核', exact: true }).click();
      await choose(modal(), '独立收费审核人', '【演示】周明澈');
      if (tcm) await choose(modal(), '独立中医专业审核人', '【演示】林雨晴');
      const pending = wait('command');await modal().getByRole('button', { name: /提\s*交|确\s*认/ }).click();
      const saved = await result(pending);await page.locator('.ant-modal:visible').waitFor({ state: 'hidden' });return saved;
    };
    const review = async (button, decision = '同意') => {
      await drawer().getByRole('button', { name: button, exact: true }).click();
      await choose(modal(), '审核结论', decision);
      await modal().getByRole('textbox', { name: '审核依据', exact: true }).fill('【演示】原生界面独立审核核验，不代表医院正式价格或临床签章。');
      await modal().getByRole('checkbox').check();
      const pending = wait('command');await modal().getByRole('button', { name: /提\s*交|确\s*认/ }).click();
      const saved = await result(pending);await page.locator('.ant-modal:visible').waitFor({ state: 'hidden' });return saved;
    };
    await open('editor');report.stage = 'pagination';
    let pending = wait('queue');await page.locator('.ant-pagination-item[title="3"]').click();let value = await result(pending);
    assert.equal(value.total, 120);assert.equal(value.rows.length, 20);report.checks.push('Persistent 120-item native ProTable and page 3');
    await page.screenshot({ path: path.join(output, `catalog-native-${suffix}-list.png`) });
    for (const [label, count] of [['康复映射', 60], ['中医映射', 60], ['同步记录', 120]]) { value = await tab(label);assert.ok(value.total >= count); }
    pending = wait('command');await page.getByRole('button', { name: /同步预览/ }).click();value = await result(pending);
    assert.equal(value.no_changes, true);await page.getByText('没有新的目录变更，已保留原导入历史。', { exact: true }).waitFor();report.checks.push('No-change import gives real receipt and feedback');
    const project = '【演示】收费样本·运动治疗 001';
    report.stage = 'create';await page.getByRole('button', { name: /新建康复映射/ }).click();
    await choose(drawer(), '治疗项目', project, true);
    const catalogInput = drawer().getByRole('combobox', { name: '来源目录版本', exact: true });await catalogInput.click();
    let owner = await catalogInput.getAttribute('aria-controls');
    await page.locator('.ant-select-dropdown:visible').filter({ has: page.locator(`[id=${JSON.stringify(owner)}]`) }).locator('.ant-select-item-option-content').first().click();
    await catalogInput.press('Tab');await choose(drawer(), '实际量单位', '次', true);
    await drawer().getByRole('textbox', { name: '变更依据', exact: true }).fill('【演示】浏览器新增映射核验；软件样本非医院价格。');
    pending = wait('command');await drawer().getByRole('button', { name: '保存映射草稿', exact: true }).click();value = await result(pending);
    const name = value.name;report.created.push(name);await page.getByRole('button', { name: '编辑映射', exact: true }).waitFor();
    report.stage = 'trial';await drawer().getByRole('button', { name: '单位与金额试算', exact: true }).click();
    await modal().getByRole('spinbutton', { name: '实际完成量', exact: true }).fill('2');
    pending = wait('preview');await modal().getByRole('button', { name: '试算', exact: true }).click();value = await result(pending);assert.equal(value.writes_performed, false);assert.equal(value.quote.amount, '60.00');
    await modal().getByText('本次试算仅验证规则，不生成执行、费用或HIS请求。', { exact: true }).waitFor();
    await page.screenshot({ path: path.join(output, `catalog-native-${suffix}-trial.png`) });await modal().getByRole('button', { name: /取\s*消/ }).click();
    await page.locator('.ant-modal:visible').waitFor({ state: 'hidden' });report.checks.push('Real unit and decimal trial, no clinical/fee writes');
    await drawer().getByRole('button', { name: '编辑映射', exact: true }).click();
    await drawer().getByRole('textbox', { name: '变更依据', exact: true }).fill('【演示】浏览器修改映射核验；软件样本非医院价格。');
    pending = wait('command');await drawer().getByRole('button', { name: '保存映射草稿', exact: true }).click();await result(pending);
    await page.getByRole('button', { name: '提交独立审核', exact: true }).waitFor();await submit();
    report.stage = 'return';await open('reviewer');await openRecord('康复映射', project, name);assert.equal((await review('收费审核', '退回修改')).status, 'Returned');
    await open('editor');await openRecord('康复映射', project, name);await submit();
    report.stage = 'approve';await open('reviewer');await openRecord('康复映射', project, name);assert.equal((await review('收费审核')).status, 'Published');
    report.checks.push('Persisted create/edit, independent return, resubmit and publication');
    report.stage = 'history';await drawer().getByRole('tab', { name: '版本与操作历史', exact: true }).click();
    await drawer().getByText('收费审核通过并发布', { exact: true }).waitFor();await page.screenshot({ path: path.join(output, `catalog-native-${suffix}-review-history.png`) });
    await open('editor');await openRecord('康复映射', project, name);await drawer().getByRole('button', { name: '查看原始目录版本', exact: true }).click();
    await drawer().getByText('DEMO-BILL-REHAB-001', { exact: true }).waitFor();await drawer().getByRole('button', { name: 'Close', exact: true }).click();
    report.stage = 'next-version';await drawer().getByRole('button', { name: '新建下一版本', exact: true }).click();
    await drawer().getByRole('textbox', { name: '变更依据', exact: true }).fill('【演示】浏览器下一版本草稿删除核验。');
    pending = wait('command');await drawer().getByRole('button', { name: '保存映射草稿', exact: true }).click();value = await result(pending);report.created.push(value.name);
    await page.getByRole('button', { name: '作废草稿', exact: true }).waitFor();await drawer().getByRole('button', { name: '作废草稿', exact: true }).click();
    pending = wait('command');await page.locator('.ant-popconfirm').getByRole('button', { name: /确\s*定|确\s*认/ }).click();value = await result(pending);assert.equal(value.status, 'Cancelled');
    report.checks.push('Original directory snapshot and next-version deletion retain history');
    assert.equal(report.errors.length, 0);report.passed = true;report.stage = 'complete';
  } catch (error) {
    report.errors.push(safe(error.message));
    if (page) { await page.screenshot({ path: path.join(output, `catalog-native-${suffix}-error.png`) }).catch(() => {});report.body = (await page.locator('body').innerText()).slice(-5500); }
    process.exitCode = 1;
  } finally {
    clearInterval(progress);fs.writeFileSync(path.join(output, `catalog-native-${suffix}.json`), JSON.stringify(report, null, 2));
    console.log(JSON.stringify({ passed: report.passed, stage: report.stage, checks: report.checks, created: report.created, errors: report.errors }));
    if (browser) await browser.close();
  }
})();
