const assert = require('node:assert/strict');
const fs = require('node:fs');
const {
  chromium,
} = require('/home/zyd/.local/share/qwen-protocol-gateway/releases/0.7.1-rc.12-20260921T112633Z-c6e69bf66d9b/node_modules/playwright');
const operation =
  process.argv[2] ||
  '/home/zyd/frappe/operations/rehab-discharge-20261102/console-desktop-20261109';
const auth = JSON.parse(
  fs.readFileSync(`${operation}/qa-credentials.json`, 'utf8'),
);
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
  const counts = {};
  try {
    const context = await browser.newContext({
      viewport: { width: 1280, height: 900 },
    });
    const page = await context.newPage();
    page.on('pageerror', (error) => errors.push(error.message));
    await page.goto(`${base}/console/`);
    await page.getByLabel('账号', { exact: true }).waitFor();
    await page.getByLabel('账号', { exact: true }).fill(auth.manager.user);
    await page.getByLabel('密码', { exact: true }).fill(auth.manager.password);
    await page.getByRole('button', { name: /^登\s*录$/ }).click();
    await page.waitForURL('**/console/apps');
    await page.getByRole('list', { name: '可用应用' }).waitFor();
    checks.push('password login defaults to the application desktop');

    const compareNative = async (actor, browserContext, browserPage) => {
      const native = await browserContext.request.get(
        `${base}/api/method/frappe.apps.get_apps`,
      );
      const projected = await browserContext.request.get(
        `${base}/api/method/rehab.frontend_auth.get_apps`,
      );
      assert.equal(native.status(), 200);
      assert.equal(projected.status(), 200);
      const nativeApps = (await native.json()).message;
      const expected = (await projected.json()).message;
      assert.deepEqual(
        expected.filter((app) => app.name !== 'frappe'),
        nativeApps.filter((app) => app.name !== 'frappe'),
      );
      const framework = expected.filter((app) => app.name === 'frappe');
      assert.equal(framework.length, actor === 'manager' ? 1 : 0);
      if (framework.length) {
        assert.equal(framework[0].route, '/desk/build');
        assert.equal(
          framework[0].logo,
          '/assets/frappe/images/frappe-framework-logo.svg',
        );
      }
      await browserPage
        .getByText(`${expected.length} 个可用应用`, { exact: true })
        .waitFor();
      assert.equal(
        await browserPage.getByRole('listitem').count(),
        expected.length,
      );
      for (const app of expected) {
        const link = browserPage.getByRole('link', {
          name: `打开${app.title}`,
          exact: true,
        });
        assert.equal(
          await link.getAttribute('href'),
          `/console/apps/${app.name}`,
        );
      }
      counts[actor] = expected.length;
      checks.push(
        `${actor}: native apps are preserved and Framework follows its permission hook`,
      );
      return expected;
    };

    const apps = await compareNative('manager', context, page);
    assert.ok(apps.length > 0);
    await page.waitForFunction((expected) => {
      const images = [
        ...document.querySelectorAll('[aria-label="可用应用"] .ant-avatar img'),
      ];
      return (
        images.length === expected &&
        images.every((image) => image.complete && image.naturalWidth > 0)
      );
    }, apps.length);
    checks.push('native app logos load successfully');
    await page.screenshot({ path: `${operation}/desktop-manager.png` });

    const search = page.getByPlaceholder('搜索可用应用');
    await search.fill(apps[0].title);
    assert.equal(
      await page.getByRole('listitem').count(),
      apps.filter((app) =>
        app.title.toLowerCase().includes(apps[0].title.toLowerCase()),
      ).length,
    );
    await search.fill('no-such-application-20261109');
    await page.getByText('没有匹配的应用', { exact: true }).waitFor();
    await search.fill('');
    await page.getByRole('list', { name: '可用应用' }).waitFor();
    checks.push('search only filters the authorized application set');

    const identity = (
      await (
        await context.request.get(
          `${base}/api/method/rehab.frontend_auth.get_session`,
        )
      ).json()
    ).message;
    await page.getByText(identity.name, { exact: true }).first().hover();
    await page.getByRole('menuitem', { name: '当前账号' }).click();
    await page.waitForURL('**/console/session');
    await page.getByText(auth.manager.user, { exact: true }).first().waitFor();
    assert.equal(
      await page.getByText('进入原版工作台', { exact: true }).count(),
      0,
    );
    await page.getByText('工作台', { exact: true }).first().click();
    await page.waitForURL('**/console/apps');
    checks.push(
      'account details live in the avatar menu and the logo returns to desktop',
    );

    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByPlaceholder('搜索可用应用').waitFor();
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    );
    await page.screenshot({
      path: `${operation}/desktop-mobile.png`,
      fullPage: true,
    });
    await page.setViewportSize({ width: 1280, height: 900 });
    checks.push('mobile desktop retains search without horizontal overflow');

    await page.route('**/api/method/rehab.frontend_auth.get_apps', (route) =>
      route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: '{"message":[]}',
      }),
    );
    await page.reload();
    await page
      .getByText('当前账号暂无可用应用，请联系管理员。', { exact: true })
      .waitFor();
    await page.getByText('0 个可用应用', { exact: true }).waitFor();
    checks.push('controlled empty permission response shows a zero-app state');
    await page.unroute('**/api/method/rehab.frontend_auth.get_apps');
    await page.route('**/api/method/rehab.frontend_auth.get_apps', (route) =>
      route.abort(),
    );
    await page.reload();
    await page.getByText('暂时无法读取应用列表', { exact: true }).waitFor();
    assert.ok(page.url().endsWith('/console/apps'));
    await page.unroute('**/api/method/rehab.frontend_auth.get_apps');
    await page.getByRole('button', { name: /重\s*试/ }).click();
    await page.getByRole('list', { name: '可用应用' }).waitFor();
    checks.push(
      'application API failure offers retry rather than an empty desktop or login loop',
    );

    for (const actor of ['hr', 'rehab']) {
      const actorContext = await browser.newContext({
        viewport: { width: 1280, height: 900 },
      });
      const login = await actorContext.request.post(
        `${base}/api/method/login`,
        { data: { usr: auth[actor].user, pwd: auth[actor].password } },
      );
      assert.equal(login.status(), 200);
      const identityResponse = await actorContext.request.get(
        `${base}/api/method/rehab.frontend_auth.get_session`,
      );
      assert.equal(identityResponse.status(), 200);
      const actorIdentity = (await identityResponse.json()).message;
      assert.equal(actorIdentity.capabilities.can_admin, false);
      const actorPage = await actorContext.newPage();
      actorPage.on('pageerror', (error) => errors.push(error.message));
      await actorPage.goto(`${base}/console/user/login`);
      await actorPage.waitForURL('**/console/apps');
      await compareNative(actor, actorContext, actorPage);
      if (actor === 'hr') {
        assert.ok(
          !actorIdentity.roles.some((role) => role.startsWith('Rehab ')),
        );
        await actorPage.screenshot({ path: `${operation}/desktop-hr.png` });
        checks.push(
          'HR-only system users enter the desktop without requiring a Rehab role',
        );
      }
      await actorContext.close();
    }

    const website = await browser.newContext();
    await website.request.post(`${base}/api/method/login`, {
      data: { usr: auth.website.user, pwd: auth.website.password },
    });
    assert.equal(
      (
        await website.request.get(
          `${base}/api/method/rehab.frontend_auth.get_session`,
        )
      ).status(),
      403,
    );
    assert.equal(
      (
        await website.request.get(
          `${base}/api/method/rehab.frontend_auth.get_apps`,
        )
      ).status(),
      403,
    );
    checks.push('website-only accounts remain outside the system desktop');
    await website.close();

    await page.getByText(identity.name, { exact: true }).first().hover();
    await page.getByRole('menuitem', { name: /退出登录/ }).click();
    await page.getByLabel('账号', { exact: true }).waitFor();
    assert.equal(
      (
        await context.request.get(
          `${base}/api/method/rehab.frontend_auth.get_apps`,
        )
      ).status(),
      401,
    );
    checks.push('logout revokes application discovery and returns to login');
    assert.deepEqual(errors, []);
    const result = {
      passed: true,
      site: 'test_rehab_adminv11_20261106',
      native_permission_counts: counts,
      checks,
      console_errors: errors,
    };
    fs.writeFileSync(
      `${operation}/desktop-browser-verification.json`,
      JSON.stringify(result, null, 2),
    );
    console.log(JSON.stringify(result));
    await context.close();
  } catch (error) {
    for (const context of browser.contexts())
      for (const page of context.pages()) {
        await page
          .screenshot({ path: `${operation}/desktop-failure.png` })
          .catch(() => {});
        console.error(
          JSON.stringify({
            url: page.url(),
            text: (
              await page
                .locator('body')
                .textContent()
                .catch(() => '')
            ).slice(0, 1800),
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
