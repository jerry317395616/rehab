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
const checks = [],
  errors = [],
  documents = [];
const pathOf = (module, item) =>
  `/console/apps/frappe/${encodeURIComponent(module.name)}/${item.id}`;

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
      viewport: { width: 1440, height: 1080 },
    });
    contexts.push(context);
    assert.equal(
      (
        await context.request.post(`${base}/api/method/login`, {
          data: { usr: auth[actor].user, pwd: auth[actor].password },
        })
      ).status(),
      200,
    );
    const page = await context.newPage();
    page.on('pageerror', (error) => errors.push(error.message));
    page.on('request', (request) => {
      if (request.resourceType() === 'document')
        documents.push(new URL(request.url()).pathname);
    });
    return { context, page };
  };
  const getData = async (context) => {
    const response = await context.request.get(
      `${base}/api/method/rehab.frontend_auth.get_application?app_name=frappe`,
    );
    assert.equal(response.status(), 200);
    return (await response.json()).message;
  };
  const expandModule = async (page, module) => {
    const menu = page.getByRole('menu', { name: '应用模块', exact: true });
    const title = menu
      .locator('.ant-menu-submenu-title')
      .filter({ hasText: module.title })
      .first();
    await title.waitFor();
    if ((await title.getAttribute('aria-expanded')) !== 'true')
      await title.click();
    return menu;
  };
  const compare = async (actor, context, page) => {
    const data = await getData(context);
    assert.deepEqual(
      data.modules.map((module) => module.name).sort(),
      native[actor].modules,
    );
    assert.deepEqual(
      Object.fromEntries(
        data.modules.map((module) => [module.name, module.items]),
      ),
      native[actor].menus,
    );
    const menu = page.getByRole('menu', { name: '应用模块', exact: true });
    await menu.locator(':scope > li.ant-menu-submenu').first().waitFor();
    assert.equal(
      await menu.locator(':scope > li.ant-menu-submenu').count(),
      data.modules.length,
    );
    for (const module of data.modules) {
      await expandModule(page, module);
      const links = menu.locator(
        `a[href^="/console/apps/frappe/${encodeURIComponent(module.name)}/"]`,
      );
      assert.equal(await links.count(), module.items.length);
      for (const item of module.items) {
        const link = menu.locator(`a[href="${pathOf(module, item)}"]`);
        assert.equal(await link.getAttribute('aria-label'), item.title);
      }
    }
    checks.push(
      `${actor}: every module and child menu equals the native permission-filtered result`,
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
    const app = apps.find((entry) => entry.name === 'frappe');
    await page
      .getByRole('link', { name: `打开${app.title}`, exact: true })
      .click();
    await page.waitForURL(/\/console\/apps\/frappe\/[^/]+\/[a-f0-9]{64}$/);
    await page.getByText('菜单内容暂未开发', { exact: true }).waitFor();
    checks.push(
      'application entry selects the first authorized child menu in the new frontend',
    );
    const data = await compare('manager', context, page);
    const users = data.modules.find((module) => module.name === 'Users');
    const item =
      users.items.find((entry) => entry.title === '用户') ||
      users.items[1] ||
      users.items[0];
    const menu = await expandModule(page, users);
    await menu.locator(`a[href="${pathOf(users, item)}"]`).click();
    await page.waitForURL(`**${pathOf(users, item)}`);
    await page
      .getByRole('heading', { name: item.title, exact: true })
      .waitFor();
    await page.reload();
    await page
      .getByRole('heading', { name: item.title, exact: true })
      .waitFor();
    assert.equal(await page.locator('iframe').count(), 0);
    const activeLink = page
      .getByRole('menu', { name: '应用模块', exact: true })
      .locator(`a[href="${pathOf(users, item)}"]`);
    await activeLink.waitFor();
    await page.screenshot({ path: `${operation}/framework-desktop.png` });
    checks.push(
      'child selection, expanded parent and refresh retain the selected local route',
    );

    await page.goto(`${base}/console/apps/frappe/Users`);
    await page.waitForURL(`**${pathOf(users, users.items[0])}`);
    checks.push('a module deep link opens its first authorized menu');
    await page.goto(`${base}/console/apps/frappe/Users/${'0'.repeat(64)}`);
    await page.getByText('当前账号无法访问该菜单', { exact: true }).waitFor();
    await page.goto(`${base}/console/apps/frappe/NotAuthorized`);
    await page.getByText('当前账号无法访问该模块', { exact: true }).waitFor();
    checks.push('forged child identities and module URLs are denied');

    await page.goto(`${base}${pathOf(users, item)}`);
    await page
      .getByRole('heading', { name: item.title, exact: true })
      .waitFor();
    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByRole('img', { name: 'menu', exact: true }).click();
    const mobileMenu = await expandModule(page, users);
    await mobileMenu
      .locator(`a[href="${pathOf(users, users.items[0])}"]`)
      .click();
    await page.waitForURL(`**${pathOf(users, users.items[0])}`);
    await mobileMenu.waitFor({ state: 'hidden' });
    await page.getByRole('button', { name: '账号菜单', exact: true }).click();
    const accountItem = page.getByRole('menuitem', { name: '当前账号' });
    await accountItem.waitFor();
    await page.getByText('菜单内容暂未开发', { exact: true }).click();
    await accountItem.waitFor({ state: 'hidden' });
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
      'mobile module expansion, child selection, drawer closing and account tapping work',
    );
    await page.setViewportSize({ width: 1440, height: 1080 });
    await page.goto(`${base}${pathOf(users, item)}`);
    await page
      .getByRole('heading', { name: item.title, exact: true })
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
      .getByRole('heading', { name: item.title, exact: true })
      .waitFor();
    checks.push(
      'menu loading failure offers retry without leaving the selected page',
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
    checks.push(
      'an empty permitted module set keeps its dedicated empty state',
    );

    const limited = await signIn('limited');
    await limited.page.goto(`${base}/console/apps/frappe`);
    await limited.page.waitForURL(
      /\/console\/apps\/frappe\/[^/]+\/[a-f0-9]{64}$/,
    );
    await compare('limited', limited.context, limited.page);
    await limited.page.goto(`${base}${pathOf(users, item)}`);
    await limited.page
      .getByText('当前账号无法访问该模块', { exact: true })
      .waitFor();
    await limited.page.screenshot({
      path: `${operation}/framework-restricted.png`,
    });
    checks.push(
      'blocking a module also removes all its child menus and denies their deep links',
    );

    const hr = await signIn('hr');
    await hr.page.goto(`${base}${pathOf(users, item)}`);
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
    checks.push(
      'ordinary accounts cannot discover Framework menus or enter their URLs',
    );
    const otherApps = (
      await (
        await hr.context.request.get(
          `${base}/api/method/rehab.frontend_auth.get_apps`,
        )
      ).json()
    ).message;
    const other = otherApps.find((entry) => entry.name !== 'frappe');
    await hr.page.goto(`${base}/console/apps`);
    await hr.page
      .getByRole('link', { name: `打开${other.title}`, exact: true })
      .click();
    await hr.page
      .getByText('该应用的新前端暂未开发', { exact: true })
      .waitFor();
    await hr.page
      .getByRole('button', { name: '返回应用桌面', exact: true })
      .first()
      .click();
    await hr.page.waitForURL('**/console/apps');
    checks.push(
      'other applications retain their local placeholder and desktop return navigation',
    );

    await page.goto(`${base}${pathOf(users, item)}`);
    await page
      .getByRole('heading', { name: item.title, exact: true })
      .waitFor();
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
    checks.push('logout from a child menu revokes menu discovery');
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
    for (const filename of [
      'framework-shell-verification.json',
      'desktop-browser-verification.json',
    ])
      fs.writeFileSync(
        `${operation}/${filename}`,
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
            ).slice(0, 1300),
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
