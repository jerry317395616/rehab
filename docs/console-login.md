# 医院康复管理系统登录页

`/console/user/login` 采用康复协作插画方案：顶部系统标识、左侧康复介绍与治疗师协作插画、右侧账号登录卡片，以及页尾工作平台说明。手机端收起装饰插画和介绍，优先保留完整登录表单。

前端源代码继续位于 `E:/WebstormProjects/ant-design-pro`，对应本仓库的 `console` 分支。页面是 `src/pages/user/login/index.tsx`，插画是 `src/assets/login/rehab-collaboration.png`。源代码提交为 `8c6e7543`。

页面使用现有 `LoginForm`、`ProFormText`、`Card`、`Typography`、`Flex`、`Alert`、`Button`、`QRCode` 和 Ant Design Icons。按钮和表单采用项目已有官方默认样式；新增样式仅控制页面布局、间距、插画尺寸和响应式。未添加其他 UI 库、基础控件、业务区域或全局主题配置。

继续复用原生登录接口、会话投影、账号密码校验、验证器绑定和两步验证、密码更新提示以及安全返回路径。没有增加忘记密码、注册、原版入口或其他认证方式；没有改动后端权限和原生 Desk 首页。

构建结果随康复应用的 `rehab/public/console` 一并发布。插画由打包器生成带内容哈希的静态地址。`manifest.json` 保存入口、文件校验值和前端源代码提交；更新保留已发布的旧哈希资源，供现有页面继续加载。

验证包括类型检查、Biome、Ant Design CLI 检查、生产构建、现有登录服务的 4 项测试，以及浏览器的桌面、390px/320px 手机、空表单、密码错误、密码更新要求、两步验证和成功跳转场景。仓库中其他示例页的既有提示不属于本次修改。
