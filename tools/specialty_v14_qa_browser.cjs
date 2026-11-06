/* Render the first six V14 workspaces at the document's viewport in loopback QA. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const ops = '/home/zyd/frappe/operations/rehab-v14-20261106';
const origin = 'http://127.0.0.1:18099';
const fixture = JSON.parse(fs.readFileSync('/home/zyd/frappe/operations/rehab-discharge-20261102/v9-treatment-fixture.json', 'utf8'));
const output = path.join(ops, 'v14-screenshots');
const reference = JSON.parse(fs.readFileSync(path.join(ops, 'candidate/rehab/specialty_v14_catalog.json'), 'utf8'));
const files = [];
const failures = [];

async function main() {
  fs.mkdirSync(output, { mode: 0o700, recursive: true });
  const browser = await chromium.launch({
    headless: true, executablePath: '/home/zyd/.cache/ms-playwright/chromium-1228/chrome-linux/chrome',
    args: ['--no-sandbox'],
  });
  try {
    const context = await browser.newContext({ viewport: { width: 1600, height: 900 }, deviceScaleFactor: 1.8 });
    const page = await context.newPage();
    page.on('pageerror', (error) => failures.push(error.message));
    page.on('response', (response) => {
      if (response.status() >= 500 || (response.status() >= 400 && response.url().includes('specialty_v14')))
        failures.push(response.status() + ' ' + new URL(response.url()).pathname);
    });
    const login = await page.request.post(origin + '/api/method/login', {
      form: { usr: fixture.users.doctor.user, pwd: fixture.users.doctor.password },
    });
    assert.equal(login.status(), 200);
    const selected = ['01', '02', '03', '04', '05', '06'];
    for (const menu of selected) {
      const spec = reference.views['05-' + menu + '-01:1'];
      await page.goto(origin + '/rehab/05/' + menu, { waitUntil: 'networkidle' });
      await page.getByTestId('specialty-workspace').waitFor();
      await page.getByRole('heading', { name: spec.title, exact: true }).waitFor();
      await page.evaluate(() => document.fonts.ready);
      await page.locator('.ant-spin-spinning:visible').waitFor({ state: 'hidden' });
      assert.equal(await page.locator('.ant-alert-error').count(), 0);
      const geometry = await page.evaluate(() => ({
        x: document.querySelector('.sp-title').getBoundingClientRect().x,
        y: document.querySelector('.sp-title').getBoundingClientRect().y,
        sider: document.querySelector('.sp-sidebar').getBoundingClientRect().right,
        footerTop: document.querySelector('.sp-footer').getBoundingClientRect().top,
        footer: document.querySelector('.sp-footer').getBoundingClientRect().bottom,
        overflow: document.documentElement.scrollWidth > innerWidth + 1,
      }));
      assert.deepEqual(geometry, { x: 190, y: 56, sider: 190, footerTop: 834, footer: 900, overflow: false });
      const filename = '05-' + menu + '-01.png';
      const png = await page.screenshot({ path: path.join(output, filename), animations: 'disabled' });
      assert.equal(png.readUInt32BE(16), 2880);
      assert.equal(png.readUInt32BE(20), 1620);
      files.push({ file: filename, reference: spec.reference, geometry });
      console.log('PASS V14 queue ' + menu);
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(origin + '/rehab/05/01', { waitUntil: 'networkidle' });
    await page.getByTestId('specialty-workspace').waitFor();
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth+1), true);
    await page.getByRole('button', { name: '更多条件', exact: true }).click();
    await page.getByRole('dialog').waitFor();
    console.log('PASS 390px queue and filters drawer');
    const guest = await browser.newContext({ viewport: { width: 1600, height: 900 } });
    const terminal = await guest.newPage();
    await terminal.goto(origin + '/rehab/vr-prepare', { waitUntil: 'networkidle' });
    await terminal.getByRole('heading', { name: '本次准备已关闭', exact: true }).waitFor();
    assert.equal(await terminal.locator('.sp-sidebar').count(), 0);
    assert.equal(await terminal.locator('body').innerText().then((value) => value.includes(fixture.patient)), false);
    console.log('PASS isolated patient terminal');
    assert.deepEqual(failures, []);
  } finally {
    await browser.close();
    fs.writeFileSync(path.join(output, 'queue-results.json'), JSON.stringify({ files, failures }, null, 2), { mode: 0o600 });
  }
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
