# 康复站点登录接入

验收入口为 `https://rehab.myyr.top/console/`。站点根路径、`/login` 和 `/desk` 继续使用原版。第一期只发布登录和当前账号页，模板示例源码保留但不发布路由。

## 认证流程

- `POST /api/method/login` 使用 Frappe 原生账号、密码和二次验证。
- `GET /api/method/rehab.frontend_auth.get_session` 校验启用的医院账号与当前角色，返回当前用户、能力和 CSRF Token。访客返回 401，无访问权限返回 403。
- 浏览器管理 HttpOnly `sid` Cookie，CSRF Token 仅保存在内存。写请求向同域 `/api/` 附加 `X-Frappe-CSRF-Token`。
- `POST /api/method/logout` 成功后才清理前端状态。原版和新前端共享同一会话。
- 邮箱、短信和验证器的二次验证沿用 Frappe 挑战；验证器首次绑定使用官方 QRCode 组件。密码过期时提示联系管理员重置，登录页不显示找回密码或原版登录入口。
- 不使用演示 Worker、演示管理员、API Secret 或浏览器密码持久化。登录后只接受 `/console/` 内的安全返回地址。

## 开发及构建

`npm run dev` 关闭 Mock，开发代理将 `/api/` 转发至康复站点，仅本地 HTTP 代理重写 Secure Cookie。正式部署的 Cookie 安全属性由 Frappe 保持。

运行 `npm run lint`、`npx antd lint ./src --format json`、登录相关 Vitest 测试和 `npm run build`。测试依赖 Playwright Chromium，可使用已安装 Chrome 的临时测试配置。

`node scripts/package-rehab-console.mjs <新的绝对输出目录>` 将构建产物、SHA-256 清单和 `integration/rehab` 集成文件打包到康复应用目录结构中。前端资源位于 `rehab/public/console`，与原版资源隔离。

## 部署与验证

`scripts/rehab-console-hooks.py <康复应用目录>` 只追加 `/console/*` 路由和禁止缓存的响应钩子。没有修改上游 Frappe、ERPNext 源码，不需要业务数据库迁移。

本次发布使用 `scripts/rehab-console-qa-*` 在固定的隔离测试站验证，测试账户只在测试站创建。`scripts/deploy-rehab-console.py` 在核对测试结果、源版本和资源哈希后部署，保留原文件备份，检查失败时恢复代码并重启康复 Web 服务。

部署后使用短时验证会话检查正式 HTTPS 页面、原版会话复用与刷新，验证结束撤销该会话。发布操作和证据目录：`/home/zyd/frappe/operations/rehab-discharge-20261102/console-auth-20261109`。

组件使用 LoginForm、ProFormText、PageContainer、ProDescriptions，以及 Ant Design 的 Button、Alert、Result 和 QRCode。自定义样式仅用于登录页的容器尺寸和间距。
