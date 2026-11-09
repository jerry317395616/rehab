const assert = require('node:assert/strict');
const fs = require('node:fs');
const {
  chromium,
} = require('/home/zyd/.local/share/qwen-protocol-gateway/releases/0.7.1-rc.12-20260921T112633Z-c6e69bf66d9b/node_modules/playwright');
const operation = process.argv[2];
const auth = JSON.parse(
  fs.readFileSync(`${operation}/qa-credentials.json`, 'utf8'),
);
const native = JSON.parse(
  fs.readFileSync(`${operation}/native-module-expectations.json`, 'utf8'),
);
const base = 'http://127.0.0.1:18129';
const checks = [];
const errors = [];
const documents = [];

(async () => {
  const browser = await chromium.launch({
    headless: true,
    executablePath:
      '/home/zyd/.cache/ms-playwright/chromium-1228/chrome-linux/chrome',
    args: ['--no-sandbox'],
  });
  const contexts = [];
  const signIn = async (actor) => {
    const context = await browser.newContext({
      viewport: { width: 1440, height: 1000 },
    });
    contexts.push(context);
    const response = await context.request.post(`${base}/api/method/login`, {
      data: { usr: auth[actor].user, pwd: auth[actor].password },
    });
    assert.equal(response.status(), 200);
    const page = await context.newPage();
    page.on('pageerror', (error) => errors.push(error.message));
    page.on('request', (request) => {
      if (request.resourceType() === 'document')
        documents.push(new URL(request.url()).pathname);
    });
    return { context, page };
  };
  const getContext = async (context, appName = 'frappe') => {
    const response = await context.request.get(
      `${base}/api/method/rehab.frontend_auth.get_application?app_name=${appName}`,
    );
    assert.equal(response.status(), 200);
    return (await response.json()).message;
  };
  const verifyMenus = async (actor, context, page) => {
    const data = await getContext(context);
    assert.deepEqual(
      data.modules.map((module) => module.name).sort(),
      native[actor].modules,
    );
    const menu = page.getByRole('menu', { name: '应用模块', exact: true });
    await menu.waitFor();
    assert.equal(await menu.getByRole('menuitem').count(), data.modules.length);
    assert.equal(await menu.locator('.ant-menu-submenu').count(), 0);
    for (const module of data.modules) {
      const link = menu.getByRole('link', { name: module.title, exact: true });
      assert.equal(
        await link.getAttribute('href'),
        `/console/apps/frappe/${encodeURIComponent(module.name)}`,
      );
    }
    checks.push(
      `${actor}: first-level menus equal the native permission-filtered module set`,
    );
    return data;
  };
  try {
    const { context, page } = await signIn('manager');
    await page.goto(`${base}/console/apps`);
    await page.getByRole('list', { name: '可用应用' }).waitFor();
    const apps = (
      await (
        await context.request.get(
          `${base}/api/method/rehab.frontend_auth.get_apps`,
        )
      ).json()
    ).message;
    for (const app of apps)
      assert.equal(
        await page
          .getByRole('link', { name: `打开${app.title}`, exact: true })
          .getAttribute('href'),
        `/console/apps/${app.name}`,
      );
    const framework = apps.find((app) => app.name === 'frappe');
    await page
      .getByRole('link', { name: `打开${framework.title}`, exact: true })
      .click();
    await page.waitForURL(/\/console\/apps\/frappe\/[^/]+$/);
    await page.getByText('本模块内容暂未开发', { exact: true }).waitFor();
    checks.push(
      'application cards stay in the new frontend and Framework selects its first module',
    );
    const data = await verifyMenus('manager', context, page);
    const users = data.modules.find((module) => module.name === 'Users');
    await page
      .getByRole('menu', { name: '应用模块', exact: true })
      .getByRole('link', { name: users.title, exact: true })
      .click();
    await page.waitForURL('**/console/apps/frappe/Users');
    await page
      .getByRole('heading', { name: users.title, exact: true })
      .waitFor();
    await page.reload();
    await page
      .getByRole('heading', { name: users.title, exact: true })
      .waitFor();
    assert.ok(page.url().endsWith('/console/apps/frappe/Users'));
    assert.equal(await page.locator('iframe').count(), 0);
    await page.screenshot({ path: `${operation}/framework-desktop.png` });
    checks.push(
      'module selection, direct links and refresh retain the new frontend placeholder',
    );

    await page.goto(`${base}/console/apps/frappe/NotAuthorized`);
    await page.getByText('当前账号无法访问该模块', { exact: true }).waitFor();
    checks.push('forged module URLs show access denied');
    await page.goto(`${base}/console/apps/frappe/Users`);
    await page
      .getByRole('heading', { name: users.title, exact: true })
      .waitFor();
    await page.setViewportSize({ width: 390, height: 844 });
    await page
      .getByRole('button', { name: /返回应用桌面/ })
      .first()
      .waitFor();
    await page.getByRole('img', { name: 'menu', exact: true }).click();
    const mobileMenu = page.getByRole('menu', {
      name: '应用模块',
      exact: true,
    });
    await mobileMenu.waitFor();
    const build = data.modules.find((module) => module.name === 'Build');
    await mobileMenu
      .getByRole('link', { name: build.title, exact: true })
      .click();
    await page.waitForURL('**/console/apps/frappe/Build');
    await mobileMenu.waitFor({ state: 'hidden' });
    await page
      .getByRole('heading', { name: build.title, exact: true })
      .waitFor();
    await page.getByRole('button', { name: '账号菜单', exact: true }).click();
    const accountItem = page.getByRole('menuitem', { name: '当前账号' });
    await accountItem.waitFor();
    await page.getByText('本模块内容暂未开发', { exact: true }).click();
    await accountItem.waitFor({ state: 'hidden' });
    checks.push('the mobile account control opens its menu by tapping');
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    );
    await page.screenshot({
      path: `${operation}/framework-mobile.png`,
      fullPage: true,
    });
    checks.push(
      'mobile drawer opens, selects a module, closes and stays within the viewport',
    );
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.goto(`${base}/console/apps/frappe/Users`);
    await page
      .getByRole('heading', { name: users.title, exact: true })
      .waitFor();

    await page.route(
      '**/api/method/rehab.frontend_auth.get_application?*',
      (route) => route.abort(),
    );
    await page.reload();
    await page.getByText('暂时无法读取应用模块', { exact: true }).waitFor();
    await page.unroute('**/api/method/rehab.frontend_auth.get_application?*');
    await page.getByRole('button', { name: /重\s*试/ }).click();
    await page
      .getByRole('heading', { name: users.title, exact: true })
      .waitFor();
    checks.push(
      'module API failure supports retry without leaving the application',
    );
    await page.route(
      '**/api/method/rehab.frontend_auth.get_application?*',
      (route) =>
        route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ message: { ...data, modules: [] } }),
        }),
    );
    await page.goto(`${base}/console/apps/frappe`);
    await page
      .getByText('当前账号没有可用模块，请联系管理员。', { exact: true })
      .waitFor();
    await page.unroute('**/api/method/rehab.frontend_auth.get_application?*');
    checks.push('an empty permitted module set has a dedicated empty state');

    const limited = await signIn('limited');
    await limited.page.goto(`${base}/console/apps/frappe`);
    await limited.page.waitForURL(/\/console\/apps\/frappe\/[^/]+$/);
    await verifyMenus('limited', limited.context, limited.page);
    await limited.page.goto(`${base}/console/apps/frappe/Users`);
    await limited.page
      .getByText('当前账号无法访问该模块', { exact: true })
      .waitFor();
    await limited.page.screenshot({
      path: `${operation}/framework-restricted.png`,
    });
    checks.push(
      'a System Manager with blocked modules cannot recover them through a direct URL',
    );

    const hr = await signIn('hr');
    await hr.page.goto(`${base}/console/apps/frappe`);
    await hr.page
      .getByText('当前账号无法访问该应用', { exact: true })
      .waitFor();
    assert.equal(
      (
        await hr.context.request.get(
          `${base}/api/method/rehab.frontend_auth.get_application?app_name=frappe`,
        )
      ).status(),
      403,
    );
    const hrApps = (
      await (
        await hr.context.request.get(
          `${base}/api/method/rehab.frontend_auth.get_apps`,
        )
      ).json()
    ).message;
    const other = hrApps.find((app) => app.name !== 'frappe');
    assert.ok(other);
    await hr.page.goto(`${base}/console/apps`);
    await hr.page
      .getByRole('link', { name: `打开${other.title}`, exact: true })
      .click();
    await hr.page.waitForURL(`**/console/apps/${other.name}`);
    await hr.page
      .getByText('该应用的新前端暂未开发', { exact: true })
      .waitFor();
    checks.push(
      'ordinary staff cannot enter Framework and other apps open their own frontend placeholder',
    );
    await hr.page
      .getByRole('button', { name: /返回应用桌面/ })
      .first()
      .click();
    await hr.page.waitForURL('**/console/apps');
    await hr.page.getByRole('list', { name: '可用应用' }).waitFor();
    checks.push('the application header returns to the application desktop');
    await hr.page.goto(`${base}/console/apps/not-installed`);
    await hr.page
      .getByText('当前账号无法访问该应用', { exact: true })
      .waitFor();
    checks.push('uninstalled and unpermitted application URLs are denied');

    await page.goto(`${base}/console/apps/frappe/Users`);
    await page.getByText('本模块内容暂未开发', { exact: true }).waitFor();
    const identity = (
      await (
        await context.request.get(
          `${base}/api/method/rehab.frontend_auth.get_session`,
        )
      ).json()
    ).message;
    await page.getByText(identity.name, { exact: true }).first().hover();
    await page.getByRole('menuitem', { name: /退出登录/ }).click();
    await page.getByLabel('账号', { exact: true }).waitFor();
    assert.equal(
      (
        await context.request.get(
          `${base}/api/method/rehab.frontend_auth.get_application?app_name=frappe`,
        )
      ).status(),
      401,
    );
    checks.push(
      'logout from the application revokes module discovery and returns to login',
    );
    assert.deepEqual(errors, []);
    assert.ok(documents.every((path) => path.startsWith('/console/')));
    const result = {
      passed: true,
      checks,
      console_errors: errors,
      native_document_navigations: documents.filter(
        (path) => !path.startsWith('/console/'),
      ),
    };
    fs.writeFileSync(
      `${operation}/framework-shell-verification.json`,
      JSON.stringify(result, null, 2),
    );
    // The guarded API sync also accepts the broader desktop verification evidence.
    fs.writeFileSync(
      `${operation}/desktop-browser-verification.json`,
      JSON.stringify(result, null, 2),
    );
    console.log(JSON.stringify(result));
  } catch (error) {
    for (const context of contexts)
      for (const page of context.pages()) {
        await page
          .screenshot({ path: `${operation}/framework-failure.png` })
          .catch(() => {});
        console.error(
          JSON.stringify({
            url: page.url(),
            text: (
              await page
                .locator('body')
                .textContent()
                .catch(() => '')
            ).slice(0, 1400),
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
