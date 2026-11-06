/* Regression test for cross-module navigation on the isolated release site. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require(process.env.REHAB_PLAYWRIGHT || 'playwright');

const base = 'http://127.0.0.1:18123';
const credentials = JSON.parse(fs.readFileSync(process.env.REHAB_QA_FIXTURE, 'utf8'));
const appGroups = ['工作台', '患者中心', '诊疗与评估', '治疗管理', '专科与科研', '患者服务',
  '文书与质控', '费用与医保', '科室运营', '设备管理', '知识与模板', '系统管理'];

async function login(browser, role, viewport) {
  const context = await browser.newContext({ viewport });
  context.setDefaultTimeout(60000);
  if (process.env.REHAB_TEST_ASSETS) {
    await context.route(base + '/assets/rehab/frontend/**', async (route) => {
      const name = path.basename(new URL(route.request().url()).pathname);
      const asset = path.join(process.env.REHAB_TEST_ASSETS, name);
      if (fs.existsSync(asset)) await route.fulfill({ path: asset });
      else await route.continue();
    });
  }
  const account = credentials.users[role];
  const result = await context.request.post(base + '/api/method/login', {
    form: { usr: account.user, pwd: account.password },
  });
  assert.equal(result.status(), 200);
  return context;
}

const side = (page) => page.locator('.ant-pro-sider:visible, .sp-sidebar:visible').first();
const groupTitle = (page, name) => side(page).locator('.ant-menu-submenu-title').filter({
  has: page.getByText(name, { exact: true }),
});

async function showGroup(page, name) {
  const title = groupTitle(page, name);
  await title.waitFor();
  if (await title.getAttribute('aria-expanded') !== 'true') await title.click();
}

async function switchTo(page, group, item, target) {
  await showGroup(page, group);
  await side(page).getByRole('link', { name: item }).click();
  await page.waitForURL((url) => url.pathname === target);
  const selected = side(page).locator('.ant-menu-item-selected');
  await selected.getByRole('link', { name: item }).waitFor();
  await groupTitle(page, '患者中心').waitFor();
  console.log('Switched to', target);
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.REHAB_BROWSER || undefined });
  try {
    const manager = await login(browser, 'manager', { width: 1440, height: 900 });
    const page = await manager.newPage();
    await page.goto(base + '/rehab/01/01');
    for (const group of appGroups) await groupTitle(page, group).waitFor();
    await switchTo(page, '科室运营', '运营分析', '/rehab/09/01');
    await switchTo(page, '设备管理', '设备运维', '/rehab/10/02');
    await switchTo(page, '专科与科研', '中医工作站', '/rehab/05/01');
    for (const group of appGroups) await groupTitle(page, group).waitFor();
    await switchTo(page, '文书与质控', '文书中心', '/rehab/07/01');
    await switchTo(page, '费用与医保', '计费工作台', '/rehab/08/01');
    await switchTo(page, '系统管理', '组织与人员', '/rehab/12/01');
    await switchTo(page, '工作台', '我的工作台', '/rehab/01/01');
    await page.goBack();
    await page.waitForURL((url) => url.pathname === '/rehab/12/01');
    await groupTitle(page, '工作台').waitFor();

    await showGroup(page, '患者服务');
    assert.equal(await side(page).getByRole('link', { name: '随访管理' }).getAttribute('href'), '/desk/rehab-followups');
    await showGroup(page, '知识与模板');
    assert.equal(await side(page).getByRole('link', { name: '专业知识库' }).getAttribute('href'), '/desk/rehab-knowledge');
    await side(page).getByRole('link', { name: '专业知识库' }).click();
    await page.waitForURL((url) => url.pathname === '/desk/rehab-knowledge');
    console.log('Desktop: all 12 groups visible, 7 feature switches, browser back and native Desk links passed.');

    const restricted = await login(browser, 'sender', { width: 1440, height: 900 });
    const therapist = await restricted.newPage();
    await therapist.goto(base + '/rehab/01/01');
    await groupTitle(therapist, '工作台').waitFor();
    assert.equal(await groupTitle(therapist, '科室运营').count(), 0);
    assert.equal(await side(therapist).getByRole('link', { name: '科室工作台' }).count(), 0);
    await therapist.goto(base + '/rehab/01/02');
    await therapist.getByText('当前岗位未获工作台授权', { exact: true }).waitFor();
    await groupTitle(therapist, '工作台').waitFor();
    console.log('Permissions: therapist sidebar does not expose department operations or department workbench.');

    const mobile = await manager.newPage();
    await mobile.setViewportSize({ width: 390, height: 844 });
    await mobile.goto(base + '/rehab/01/01');
    await mobile.getByRole('button', { name: '打开功能菜单' }).click();
    const drawer = mobile.locator('.ant-drawer-open').getByRole('button', { name: '设备运维', exact: true });
    await drawer.click();
    await mobile.waitForURL((url) => url.pathname === '/rehab/10/02');
    await mobile.getByRole('button', { name: '打开功能菜单' }).waitFor();
    console.log('Mobile: drawer retains cross-module navigation.');
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
