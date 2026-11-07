/* Actual native ProTable queries and retained clinical-draft CRUD on the formal site. */
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { chromium } = require('C:/Users/ADMINIST/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const output = 'D:/frappe/.codex-tmp/menu-data-verification';
const fields = fs.readFileSync('C:/Users/ADMINIST/.codex/private/rehab-20261022/康复系统登录资料.txt', 'utf8').split(/\r?\n/).flatMap(line => {
  const match = line.match(/^\s*(?:[-*]\s+)?([^:：=]+?)\s*[:：=]\s*(.+?)\s*$/);
  return match ? [{ label: match[1], value: match[2].replace(/^`([^`]+)`$/, '$1') }] : [];
});
const user = fields.find(row => /账号|帐号|用户名|username|admin_user/i.test(row.label))?.value;
const password = fields.find(row => /密码|password|admin_password/i.test(row.label))?.value;
assert.ok(user && password);
const safe = value => String(value).replaceAll(password, '[SECRET]').replaceAll(user, '[USER]').split('Call log:')[0].slice(0, 650);
const report = { passed: false, stage: 'login', checks: [], created: [], errors: [] };
fs.mkdirSync(output, { recursive: true });
const progress = setInterval(() => fs.writeFileSync(path.join(output, 'clinical-content-progress.json'), JSON.stringify(report)), 3000);
(async () => {
  let browser, page;
  try {
    browser = await chromium.launch({ executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
    const context = await browser.newContext({ baseURL: 'https://rehab.myyr.top', viewport: { width: 1700, height: 1150 }, locale: 'zh-CN' });
    assert.ok((await context.request.post('/api/method/login', { form: { usr: user, pwd: password } })).ok());
    page = await context.newPage();page.setDefaultTimeout(40000);
    page.on('pageerror', error => report.errors.push(safe(error.message)));
    const rows = () => page.locator('.ant-table-tbody .ant-table-row:visible');
    const drawer = () => page.locator('.ant-drawer-open').last();
    const modal = () => page.locator('.ant-modal:visible').last();
    const response = method => {
      const pending = page.waitForResponse(r => r.url().includes('knowledge_api.' + method) && r.request().method() === 'POST');
      pending.catch(() => {});return pending;
    };
    const result = async pending => {
      const r = await pending;const v = await r.json();
      assert.ok(r.ok() && !v.exc, 'Native API failed with HTTP ' + r.status());return v.message;
    };
    const choose = async (name, text) => {
      const input = page.locator(`input[id="${name}"],input[id$="_${name}"]`).first();await input.click();
      const owner = await input.getAttribute('aria-controls');assert.ok(owner);
      const popup = page.locator('.ant-select-dropdown:visible').filter({ has: page.locator(`[id=${JSON.stringify(owner)}]`) });
      const option = popup.locator('.ant-select-item-option-content').getByText(text, { exact: true });
      // Native Ant virtual lists only mount their visible options. Keyboard
      // navigation scrolls the actual control, rather than assuming every row exists.
      for (let step = 0; step < 100 && !await option.isVisible(); step++) await input.press('ArrowDown');
      assert.ok(await option.isVisible(), 'Native option not found: ' + text);
      await option.click();
    };
    const search = async () => {
      const pending = response('get_catalog');await page.getByRole('button', { name: /查\s*询/, exact: true }).click();return result(pending);
    };
    for (const [audience, route] of [['Professional', '/rehab/11/03'], ['Education', '/rehab/06/03']]) {
      report.stage = 'queries_' + audience;
      await page.goto(route, { waitUntil: 'domcontentloaded', timeout: 60000 });await rows().first().waitFor();
      await page.getByPlaceholder('标题、正文、要点、标签或素材说明').fill('【演示】临床内容待审核');
      const list = await search();assert.equal(list.total, 60);assert.equal(list.articles.length, 20);
      const old = await rows().first().innerText();const paging = response('get_catalog');
      await page.locator('.ant-pagination-item[title="3"]').click();const third = await result(paging);
      assert.equal(third.total, 60);assert.equal(third.articles.length, 20);
      await page.waitForFunction(text => document.querySelector('.ant-table-tbody .ant-table-row')?.innerText !== text, old);
      await page.screenshot({ path: path.join(output, 'clinical-content-' + audience + '-list.png') });
      report.stage = 'filters_' + audience;
      await choose('category', '帕金森病');await choose('impairment', '日常活动受限');
      const filtered = await search();assert.equal(filtered.total, 1);assert.equal(filtered.articles[0].category, '帕金森病');
      await page.waitForFunction(() => document.querySelectorAll('.ant-table-tbody .ant-table-row').length === 1);
      await rows().first().getByRole('button', { name: '查看', exact: true }).click();
      await drawer().getByRole('button', { name: '复制新版本', exact: true }).waitFor({ state: 'visible' });
      await drawer().getByText(/NICE；NG71/).first().waitFor();
      await page.screenshot({ path: path.join(output, 'clinical-content-' + audience + '-detail.png') });
      report.stage = 'copy_edit_' + audience;
      await drawer().getByRole('button', { name: '复制新版本', exact: true }).click();
      const title = '【演示】临床资料界面闭环核验 ' + audience + ' ' + Date.now();
      await drawer().locator(`[id="knowledge_editor_${audience}_title"]`).fill(title);
      const create = response('create_article');await drawer().getByRole('button', { name: '保存资料草稿', exact: true }).click();
      const copy = await result(create);assert.ok(copy.article.name);report.created.push(copy.article.name);
      await page.waitForFunction(() => document.querySelectorAll('.ant-drawer-open').length === 1);
      await drawer().getByRole('button', { name: '编辑草稿', exact: true }).click();
      await drawer().locator(`[id="knowledge_editor_${audience}_summary"]`).fill('【演示】实际保存的来源资料编辑核验，完成后删除并保留历史。');
      const update = response('update_article');await drawer().getByRole('button', { name: '保存资料草稿', exact: true }).click();
      const edited = await result(update);assert.equal(edited.content.summary, '【演示】实际保存的来源资料编辑核验，完成后删除并保留历史。');
      await page.waitForFunction(() => document.querySelectorAll('.ant-drawer-open').length === 1);
      await drawer().getByRole('button', { name: '删除草稿', exact: true }).click();
      await modal().locator(`[id="knowledge_operation_${audience}_reason"]`).fill('【演示】结束界面操作核验，保留完整历史。');
      const remove = response('change_article');await modal().getByRole('button', { name: '删除草稿', exact: true }).click();
      assert.equal((await result(remove)).article.status, 'Discarded');
      await modal().waitFor({ state: 'hidden' });
      await drawer().getByRole('tab', { name: '操作历史', exact: true }).click();
      await drawer().getByText('删除草稿', { exact: true }).first().waitFor();
      await drawer().getByRole('button', { name: /Close|关闭/ }).click();
      await page.locator('.ant-drawer-open').waitFor({ state: 'hidden' });
      report.checks.push({ audience, actual_rows: 60, three_pages: true, disease_impairment_filter: true, source_and_body_visible: true,
        actual_copy_edit_delete_with_history: true, save_then_close: true });
    }
    assert.equal(report.errors.length, 0);report.passed = true;report.stage = 'complete';
  } catch (error) {
    report.errors.push(safe(error.message));
    if (page) await page.screenshot({ path: path.join(output, 'clinical-content-browser-error.png') }).catch(() => {});
  } finally {
    if (browser) await browser.close();
    clearInterval(progress);
    fs.writeFileSync(path.join(output, 'clinical-content-browser.json'), JSON.stringify(report, null, 2));
    console.log(JSON.stringify(report));if (!report.passed) process.exitCode = 1;
  }
})();
