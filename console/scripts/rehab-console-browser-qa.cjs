const assert = require('node:assert/strict');
const fs = require('node:fs');
const {
  chromium,
} = require('/home/zyd/.local/share/qwen-protocol-gateway/releases/0.7.1-rc.12-20260921T112633Z-c6e69bf66d9b/node_modules/playwright');
const out =
  '/home/zyd/frappe/operations/rehab-discharge-20261102/console-auth-20261109';
const auth = JSON.parse(fs.readFileSync(`${out}/qa-credentials.json`, 'utf8'));
const base = 'http://127.0.0.1:18129';

(async () => {
  const browser = await chromium.launch({
    headless: true,
    executablePath:
      '/home/zyd/.cache/ms-playwright/chromium-1228/chrome-linux/chrome',
    args: ['--no-sandbox'],
  });
  const checks = [];
  const errors = [];
  try {
    const context = await browser.newContext({
      viewport: { width: 1440, height: 1000 },
    });
    const page = await context.newPage();
    page.on('pageerror', (error) => errors.push(error.message));
    await page.goto(`${base}/console/session`);
    await page.getByLabel('账号', { exact: true }).waitFor();
    assert.ok(page.url().includes('/console/user/login?redirect='));
    checks.push('guest deep link returns to console login');
    await page.screenshot({ path: `${out}/qa-login.png` });
    await page.getByLabel('账号', { exact: true }).fill(auth.staff.user);
    await page
      .getByLabel('密码', { exact: true })
      .fill('incorrect-qa-password');
    await page.getByRole('button', { name: /^登\s*录$/ }).click();
    await page
      .getByText('账号、密码或验证码不正确，请重新核对。', { exact: true })
      .waitFor();
    checks.push('incorrect password is rejected by native Frappe');
    await page.getByLabel('密码', { exact: true }).fill(auth.staff.password);
    await page.getByRole('button', { name: /^登\s*录$/ }).click();
    await page.getByText(auth.staff.user, { exact: true }).first().waitFor();
    assert.ok(page.url().includes('/console/session'));
    const session = await context.request.get(
      `${base}/api/method/rehab.frontend_auth.get_session`,
    );
    assert.equal(session.status(), 200);
    const identity = (await session.json()).message;
    assert.equal(identity.userid, auth.staff.user);
    assert.equal(identity.capabilities.can_admin, false);
    assert.ok(identity.roles.includes('Rehab Physician'));
    checks.push(
      'real password login projects the actual staff identity and role',
    );
    await page.reload();
    await page.getByText(auth.staff.user, { exact: true }).first().waitFor();
    checks.push('refresh restores the server session');
    await page.screenshot({ path: `${out}/qa-session.png` });
    const original = await context.request.get(
      `${base}/api/method/frappe.auth.get_logged_user`,
    );
    assert.equal((await original.json()).message, auth.staff.user);
    checks.push(
      'console and native Frappe share the same authenticated session',
    );
    const invalidCsrf = await context.request.post(
      `${base}/api/method/logout`,
      { headers: { 'X-Frappe-CSRF-Token': 'invalid-csrf' } },
    );
    assert.ok(invalidCsrf.status() >= 400);
    assert.equal(
      (
        await (
          await context.request.get(
            `${base}/api/method/rehab.frontend_auth.get_session`,
          )
        ).json()
      ).message.userid,
      auth.staff.user,
    );
    checks.push('server rejects a forged CSRF token without logging out');
    await page.route('**/api/method/logout', (route) =>
      route.fulfill({
        status: 503,
        contentType: 'application/json',
        body: '{}',
      }),
    );
    await page.getByText(identity.name, { exact: true }).first().hover();
    await page.getByRole('menuitem', { name: /退出登录/ }).click();
    await page
      .getByText('暂时无法连接服务器，请检查网络后重试。', { exact: true })
      .waitFor();
    assert.equal(
      (
        await context.request.get(
          `${base}/api/method/rehab.frontend_auth.get_session`,
        )
      ).status(),
      200,
    );
    checks.push(
      'failed logout keeps both the local user and the server session',
    );
    await page.unroute('**/api/method/logout');
    await page.getByText(identity.name, { exact: true }).first().hover();
    const logoutRequest = page.waitForRequest((request) =>
      request.url().endsWith('/api/method/logout'),
    );
    await page.getByRole('menuitem', { name: /退出登录/ }).click();
    assert.equal(
      (await logoutRequest).headers()['x-frappe-csrf-token'],
      identity.csrf_token,
    );
    await page.getByLabel('账号', { exact: true }).waitFor();
    assert.equal(
      (
        await context.request.get(
          `${base}/api/method/rehab.frontend_auth.get_session`,
        )
      ).status(),
      401,
    );
    checks.push(
      'UI logout sends CSRF and invalidates the actual shared session',
    );

    const native = await browser.newContext();
    const nativeLogin = await native.request.post(`${base}/api/method/login`, {
      data: { usr: auth.staff.user, pwd: auth.staff.password },
    });
    assert.equal(nativeLogin.status(), 200);
    const nativePage = await native.newPage();
    await nativePage.goto(`${base}/console/user/login`);
    await nativePage
      .getByText(auth.staff.user, { exact: true })
      .first()
      .waitFor();
    checks.push('an existing native login skips the custom login page');
    await native.clearCookies();
    await nativePage.reload();
    await nativePage.getByLabel('账号', { exact: true }).waitFor();
    checks.push('an expired session returns to login');

    const denied = await browser.newContext();
    await denied.request.post(`${base}/api/method/login`, {
      data: { usr: auth.denied.user, pwd: auth.denied.password },
    });
    const deniedPage = await denied.newPage();
    await deniedPage.goto(`${base}/console/session`);
    await deniedPage
      .getByText('当前账号没有康复应用访问权限。', { exact: true })
      .waitFor();
    assert.ok(deniedPage.url().endsWith('/console/session'));
    checks.push(
      'authenticated users without Rehab permission see 403 without a login loop',
    );

    const offline = await browser.newContext();
    await offline.route(
      '**/api/method/rehab.frontend_auth.get_session',
      (route) => route.abort(),
    );
    const offlinePage = await offline.newPage();
    await offlinePage.goto(`${base}/console/session`);
    await offlinePage
      .getByText('暂时无法连接服务器，请检查网络后重试。', { exact: true })
      .waitFor();
    assert.ok(offlinePage.url().endsWith('/console/session'));
    await offline.unroute('**/api/method/rehab.frontend_auth.get_session');
    await offlinePage.getByRole('button', { name: /重\s*试/ }).click();
    await offlinePage.getByLabel('账号', { exact: true }).waitFor();
    checks.push(
      'network failure offers retry and is not treated as authentication failure',
    );
    assert.deepEqual(errors, []);
    const result = {
      passed: true,
      site: 'test_rehab_adminv11_20261106',
      checks,
      console_errors: errors,
    };
    fs.writeFileSync(
      `${out}/qa-browser-verification.json`,
      JSON.stringify(result, null, 2),
    );
    console.log(JSON.stringify(result));
  } catch (error) {
    for (const context of browser.contexts())
      for (const page of context.pages()) {
        await page
          .screenshot({ path: `${out}/qa-failure.png` })
          .catch(() => {});
        console.error(
          JSON.stringify({
            url: page.url(),
            text: (
              await page
                .locator('body')
                .textContent()
                .catch(() => '')
            ).slice(0, 1600),
            errors,
          }),
        );
      }
    throw error;
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
