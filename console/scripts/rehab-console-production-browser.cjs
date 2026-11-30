const assert = require('node:assert/strict');
const fs = require('node:fs');
const {
  chromium,
} = require('/home/zyd/.local/share/qwen-protocol-gateway/releases/0.7.1-rc.12-20260921T112633Z-c6e69bf66d9b/node_modules/playwright');
const out =
  '/home/zyd/frappe/operations/rehab-discharge-20261102/console-auth-20261109';
const base = 'https://rehab.myyr.top';
(async () => {
  const auth = JSON.parse(
    fs.readFileSync(`${out}/verification-session.json`, 'utf8'),
  );
  const browser = await chromium.launch({
    headless: true,
    executablePath:
      '/home/zyd/.cache/ms-playwright/chromium-1228/chrome-linux/chrome',
    args: ['--no-sandbox'],
  });
  try {
    const guest = await browser.newContext({
      viewport: { width: 1440, height: 1000 },
    });
    const login = await guest.newPage();
    const errors = [];
    login.on('pageerror', (error) => errors.push(error.message));
    await login.goto(`${base}/console/`, { waitUntil: 'networkidle' });
    await login.getByLabel('账号', { exact: true }).waitFor();
    assert.ok(login.url().startsWith(`${base}/console/user/login`));
    await login.screenshot({ path: `${out}/production-login.png` });
    const context = await browser.newContext({
      viewport: { width: 1440, height: 1000 },
    });
    await context.addCookies([
      {
        name: 'sid',
        value: auth.sid,
        url: base,
        httpOnly: true,
        secure: true,
        sameSite: 'Lax',
      },
    ]);
    const page = await context.newPage();
    page.on('pageerror', (error) => errors.push(error.message));
    await page.goto(`${base}/console/user/login`, { waitUntil: 'networkidle' });
    await page.getByText('Administrator', { exact: true }).first().waitFor();
    assert.equal(new URL(page.url()).pathname, '/console/session');
    const session = await context.request.get(
      `${base}/api/method/rehab.frontend_auth.get_session`,
    );
    assert.equal(session.status(), 200);
    assert.equal((await session.json()).message.userid, 'Administrator');
    await page.reload({ waitUntil: 'networkidle' });
    await page.getByText('Administrator', { exact: true }).first().waitFor();
    await page.screenshot({ path: `${out}/production-account.png` });
    const native = await context.request.get(
      `${base}/api/method/frappe.auth.get_logged_user`,
    );
    assert.equal((await native.json()).message, 'Administrator');
    assert.deepEqual(errors, []);
    const result = {
      passed: true,
      domain: base,
      checks: [
        'HTTPS guest login page',
        'shared native session',
        'authenticated console entry',
        'refresh persistence',
        'real identity API',
        'no browser exceptions',
      ],
    };
    fs.writeFileSync(
      `${out}/production-browser-verification.json`,
      JSON.stringify(result, null, 2),
    );
    console.log(JSON.stringify(result));
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
