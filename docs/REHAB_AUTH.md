# 康复站点登录接入

前端以 `E:\WebstormProjects\ant-design-pro` 本地源码为准。应用入口为 `/console/apps`，登录后默认显示应用桌面；当前账号页为 `/console/session`，从右上角头像菜单进入。模板示例源码保留但不发布路由。

## 认证流程

- `POST /api/method/login` 使用 Frappe 原生账号、密码和二次验证。
- `GET /api/method/rehab.frontend_auth.get_session` 校验已启用的 System User，返回当前用户、能力和 CSRF Token。访客返回 401，停用账号和 Website User 返回 403；没有康复角色的人力、ERP 等系统账号也可登录桌面。
- `GET /api/method/rehab.frontend_auth.get_apps` 在检查系统账号后调用 Frappe 的 `frappe.apps.get_apps()`，沿用停用应用、初始化状态、配套应用和应用自身权限钩子。原生接口会跳过 `frappe`，因此额外读取框架自身的 `add_to_apps_screen` 注册信息，并通过其 `has_permission` 检查后补入 Framework 入口；当前版本仅系统管理员可见。前端不维护应用名单或角色到应用的映射。
- 应用桌面展示服务器返回的图标、名称；搜索只过滤当前账号已获准的应用。卡片统一进入新前端 `/console/apps/<app_name>`，不使用原生注册入口跳转，也不嵌入原版页面。尚未开发的应用显示新前端占位页。
- `GET /api/method/rehab.frontend_auth.get_application?app_name=frappe` 重新校验会话和应用权限，返回应用元数据及当前账号可见的模块。其他获准应用返回 `supported=false` 和空模块列表，未知或未获准应用返回 403。
- 系统框架调用原生 `get_navigable_modules`、`SidebarContext` 和 `resolve_sidebar`，保留模块屏蔽、停用应用、仅承载代码的模块排除、条目权限和用户侧栏定制。同模块的多个侧栏合并为一个一级菜单，可访问的菜单项放在模块下作为二级菜单，按原侧栏顺序去重；分隔项不生成入口，没有可用菜单的模块不显示。
- 二级菜单只返回标题与原生菜单身份的 SHA-256 标识，不向前端传递原版 URL、过滤条件或业务数据。相同标题的不同菜单保留独立标识，已有菜单地址不受翻译或排序变化影响。
- 系统框架使用独立 ProLayout，默认进入第一个可见模块的第一个可用菜单。`/console/apps/frappe/<module_name>/<item_id>` 保留展开的模块与选中项并支持刷新；直接访问模块地址时进入其首个菜单，未获准的模块或菜单显示 403。右侧只有菜单标题、所属模块和“菜单内容暂未开发”占位，不实现表单、列表、工作区或设置操作。
- 浏览器管理 HttpOnly `sid` Cookie，CSRF Token 仅保存在内存。写请求向同域 `/api/` 附加 `X-Frappe-CSRF-Token`。
- `POST /api/method/logout` 成功后才清理前端状态。原版和新前端共享同一会话。
- 邮箱、短信和验证器的二次验证沿用 Frappe 挑战；验证器首次绑定使用官方 QRCode 组件。密码过期时提示联系管理员重置，登录页不显示找回密码或原版登录入口。
- 不使用演示 Worker、演示管理员、API Secret 或浏览器密码持久化。登录后只接受 `/console/` 内的安全返回地址。

## 开发及构建

`npm run dev` 关闭 Mock，开发代理将 `/api/` 转发至康复站点，仅本地 HTTP 代理重写 Secure Cookie。正式部署的 Cookie 安全属性由 Frappe 保持。

开发代理同时转发各应用的图标、`/desk` 页面及实时连接；`/assets/rehab/console/` 保留给 Umi 开发服务器，避免前端脚本被旧版线上资源覆盖。可通过 `REHAB_API_TARGET` 指定隔离测试后端。

运行 `npm run lint`、`npx antd lint ./src --format json`、登录相关 Vitest 测试和 `npm run build`。测试依赖 Playwright Chromium，可使用已安装 Chrome 的临时测试配置。

`node scripts/package-rehab-console.mjs <新的绝对输出目录>` 将构建产物、SHA-256 清单和 `integration/rehab` 集成文件打包到康复应用目录结构中。前端资源位于 `rehab/public/console`，与原版资源隔离。

## 部署与验证

`scripts/rehab-console-hooks.py <康复应用目录>` 只追加 `/console/*` 路由和禁止缓存的响应钩子。没有修改上游 Frappe、ERPNext 源码，不需要业务数据库迁移。

本次发布使用 `scripts/rehab-console-qa-*` 在固定的隔离测试站验证，测试账户只在测试站创建。`scripts/deploy-rehab-console.py` 在核对测试结果、源版本和资源哈希后部署，保留原文件备份，检查失败时恢复代码并重启康复 Web 服务。

应用桌面在本地源码开发，使用 `scripts/desktop-qa-*` 和 `scripts/desktop-browser-qa.cjs` 比较管理员、人力岗位、康复岗位与 Frappe 原生应用列表。`scripts/sync-desktop-api.py` 只同步配套后端接口，`scripts/verify-desktop-api.py` 核对真实权限结果；前端发布单独进行。

系统框架使用 `scripts/framework-shell-expected.py` 独立读取原生 boot 模块列表，再用 `scripts/framework-shell-browser-qa.cjs` 验证菜单、刷新、伪造地址、普通账号拒绝、受限管理员的模块屏蔽、移动端以及退出。测试账号仅位于静默 QA 站点，结束后禁用并撤销会话、删除临时密码文件。

部署后使用短时验证会话检查正式 HTTPS 页面、原版会话复用与刷新，验证结束撤销该会话。发布操作和证据目录：`/home/zyd/frappe/operations/rehab-discharge-20261102/console-auth-20261109`。

组件使用官方 ProLayout、LoginForm、ProFormText、PageContainer、ProDescriptions，以及 Ant Design 的 Card、Avatar、Input.Search、Typography.Link、Empty、Button、Alert、Result 和 QRCode。桌面使用顶栏布局，头像菜单提供当前账号与退出。自定义样式仅用于容器尺寸、响应式网格、间距及语义列表默认间距复位，没有覆盖组件皮肤。
