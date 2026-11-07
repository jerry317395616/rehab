const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { chromium } = require('C:/Users/ADMINIST/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const output = 'D:/frappe/.codex-tmp/menu-data-verification';
const values = fs.readFileSync('C:/Users/ADMINIST/.codex/private/rehab-20261022/康复系统登录资料.txt', 'utf8').split(/\r?\n/).flatMap(line => {
  const m = line.match(/^\s*(?:[-*]\s+)?([^:：=]+?)\s*[:：=]\s*(.+?)\s*$/);return m ? [{ label: m[1], value: m[2].replace(/^`([^`]+)`$/, '$1') }] : [];
});
const user = values.find(r => /账号|帐号|用户名|username|admin_user/i.test(r.label))?.value;
const password = values.find(r => /密码|password|admin_password/i.test(r.label))?.value;
assert.ok(user && password);
const safe = text => String(text).replaceAll(password, '[SECRET]').replaceAll(user, '[USER]').split('Call log:')[0].slice(0, 600);
const report = { passed: false, stage: 'login', checks: [], errors: [] };
const progress = setInterval(() => fs.writeFileSync(path.join(output, 'staff-project-progress.json'), JSON.stringify(report)), 3000);
(async () => {
  let browser, context, page, original, removed = false;
  try {
    browser = await chromium.launch({ executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
    context = await browser.newContext({ baseURL: 'https://rehab.myyr.top', viewport: { width: 1700, height: 1100 }, locale: 'zh-CN' });
    assert.ok((await context.request.post('/api/method/login', { form: { usr: user, pwd: password } })).ok());
    page = await context.newPage();page.setDefaultTimeout(40000);page.on('pageerror', e => report.errors.push(safe(e.message)));
    const wait = method => {
      const pending = page.waitForResponse(r => r.url().includes('staff_project_api.' + method));
      pending.catch(() => {});return pending;
    };
    const result = async pending => { const r = await pending, v = await r.json();assert.ok(r.ok() && !v.exc);return v.message; };
    const choose = async (scope, label, text, type = false) => {
      const input = scope.getByRole('combobox', { name: label, exact: true });await input.click();
      if (type) await input.fill(text);
      const owner = await input.getAttribute('aria-controls');assert.ok(owner);
      const popup = page.locator('.ant-select-dropdown:visible').filter({ has: page.locator(`[id=${JSON.stringify(owner)}]`) });
      await popup.locator('.ant-select-item-option-content').getByText(text, { exact: true }).click();await input.press('Tab');
    };
    await page.goto('/rehab/12/13', { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.getByRole('button', { name: /新增对照/ }).waitFor();report.stage = 'list';
    await choose(page, '筛选机构', '【演示】康复业务中心');
    let pending = wait('directory');await page.getByRole('button', { name: /查\s*询/ }).click();const directory = await result(pending);
    assert.ok(directory.total >= 60);assert.equal(directory.rows.length, 20);
    pending = wait('directory');await page.locator('.ant-pagination-item[title="3"]').click();const third = await result(pending);
    assert.equal(third.rows.length, 20);assert.ok(!third.rows.some(r => directory.rows.some(x => x.name === r.name)));
    await page.screenshot({ path: path.join(output, 'staff-project-sixty-records.png') });
    const options = await context.request.get('/api/method/rehab.staff_project_api.choices', { params: { company: '【演示】康复业务中心', kind: 'staff', search: '教学治疗师01' } });
    const staff = (await options.json()).message;assert.equal(staff.length, 1);
    await choose(page, '筛选治疗师', staff[0].label, true);
    pending = wait('directory');await page.getByRole('button', { name: /查\s*询/ }).click();const filtered = await result(pending);
    assert.equal(filtered.total, 1);original = filtered.rows[0];assert.equal(original.status, 'Allowed');
    await page.waitForFunction(() => document.querySelectorAll('.ant-table-tbody .ant-table-row').length === 1);
    report.stage = 'configure';
    await page.getByRole('button', { name: '配置范围', exact: true }).click();
    const drawer = page.locator('.ant-drawer-open');await drawer.locator('[id="staff-project-profile_note"]').fill('【演示】实际界面配置核验，不代表专业资质、班次或签章授权。');
    pending = wait('configure');await drawer.getByRole('button', { name: '保存范围', exact: true }).click();await result(pending);
    await drawer.waitFor({ state: 'hidden' });
    // Wait for the actual refreshed row/version before the next controlled mutation.
    const refreshed = await context.request.get('/api/method/rehab.staff_project_api.directory', { params: { company: original.company, therapist: original.therapist } });
    const current = (await refreshed.json()).message.rows[0];assert.notEqual(current.modified, original.modified);
    report.stage = 'remove';
    await page.getByRole('button', { name: '解除', exact: true }).click();
    let modal = page.locator('.ant-modal:visible');await modal.locator('[id="staff-project-remove_note"]').fill('【演示】实际解除对照交互核验，不代表专业资质变更。');
    pending = wait('change_project');await modal.getByRole('button', { name: '确认解除', exact: true }).click();assert.equal((await result(pending)).allowed, false);removed = true;
    await modal.waitFor({ state: 'hidden' });await page.getByText('已解除', { exact: true }).waitFor();
    report.stage = 'restore';await page.getByRole('button', { name: /新增对照/ }).click();modal = page.locator('.ant-modal:visible');
    await choose(modal, '选择治疗师', original.person, true);await choose(modal, '选择治疗项目', original.project, true);
    await modal.locator('[id="staff-project-target_note"]').fill('【演示】通过实际界面恢复原项目对照，不代表专业资质、班次或签章授权。');
    report.restore_buttons = await modal.getByRole('button').allTextContents();
    pending = wait('change_project');await modal.getByRole('button', { name: '保存对照', exact: true }).click();assert.equal((await result(pending)).allowed, true);removed = false;
    await modal.waitFor({ state: 'hidden' });await page.getByText('范围内', { exact: true }).waitFor();
    await page.screenshot({ path: path.join(output, 'staff-project-restored.png') });
    report.checks.push({ total: directory.total, real_pagination: true, displayed_person_names: true, staff_filter: true,
      actual_configuration_save: true, actual_remove_and_add: true, restored_original_scope: true });
    assert.equal(report.errors.length, 0);report.passed = true;report.stage = 'complete';
  } catch (e) {
    report.errors.push(safe(e.message));if (page) await page.screenshot({ path: path.join(output, 'staff-project-browser-error.png') }).catch(() => {});
  } finally {
    if (removed && original && context && page) {
      try {
        const r = await context.request.get('/api/method/rehab.staff_project_api.detail', { params: { company: original.company, therapist: original.therapist } });
        const current = (await r.json()).message;
        const token = await page.locator('meta[name="frappe-csrf-token"]').getAttribute('content');
        const restored = await context.request.post('/api/method/rehab.staff_project_api.change_project', { headers: { 'X-Frappe-CSRF-Token': token }, data: {
          company: original.company, therapist: original.therapist, therapy_type: original.therapy_type, action: 'allow', expected: current.version,
          note: '【演示】自动化核验结束，恢复原项目范围，不代表专业资质、班次或签章授权。',
        } });
        assert.ok(restored.ok() && (await restored.json()).message.allowed);report.cleanup_restored_original_scope = true;
      } catch (e) { report.errors.push('Restore: ' + safe(e.message)); }
    }
    if (browser) await browser.close();clearInterval(progress);
    fs.writeFileSync(path.join(output, 'staff-project-browser.json'), JSON.stringify(report, null, 2));console.log(JSON.stringify(report));if (!report.passed) process.exitCode = 1;
  }
})();
