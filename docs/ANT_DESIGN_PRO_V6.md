# 康复系统 Ant Design Pro V6

入口：Frappe 医院账号登录 → 桌面「康复系统」→ `/rehab/12/01`。
系统管理七个路由 `/rehab/12/01` 至 `/rehab/12/07`。现有康复业务入口仍可访问。

所有运行代码、接口、模型、安装扩展、前端源代码和生产资源均归康复应用。
SPA 基于 Umi Max 构建，不运行生产开发服务器。Cookie Session 和 CSRF 由 Frappe 管理。
`rehab/www/rehab.py` 校验工作人员会话，`hooks.py` 的路由只匹配 `/rehab/`。

前端基线：官方 Ant Design Pro 6.0.3，参考提交
`42f2cb1d303380909ea04c73b5e60679d09c321a`。
精确锁定 React 19.3.1、Umi Max 4.7.31、Ant Design 6.7.0、
ProComponents 3.1.14-2、TypeScript 5.9.3；依赖图见 `frontend/package-lock.json`。
ProComponents 3 使用与 antd 6 兼容的官方预发布版本。
生产 Node 24；支持 Node 22 至 26。构建：`npm ci`，`npm run typecheck`，
`npm run lint`，`npm run build`，`npm test`。
构建产物和 SHA256 清单在 `rehab/public/frontend/`。

V6 状态索引已保留 72 个状态与 114 张原型视图的对应关系，
见 `rehab/admin_catalog.json`；这是界面追溯索引，不代表全部外部适配器已接通。
原型中的演示医院、人员、请求号及处理成功示例不作为真实运行结果写入系统。

系统管理角色：`Rehab System Administrator`、`Rehab Security Reviewer`、
`Rehab Operations Engineer`、`Rehab Business Approver`、`Rehab Security Responsible`。安装不自动分配给人员。
原生 System Manager 和 Administrator 可进入系统管理。
临床专业审核沿用 Rehab Physician / Rehab Clinical Reviewer，
管理权限不会自动授予医疗签名或绕过原有临床、医保及收费守卫。

管理变更存于 Rehab Admin Record；操作证据与回执存于
Rehab Admin Event / Rehab Admin Command，只能通过受控接口写入。
命令要求请求号和预期版本；同号同内容返回原回执，同号异内容拒绝。
网络未知回执先查询，再用原请求重发；不自动创建新的业务请求。
配置草稿、审核结果、正式生效及真实外部执行分别管理。
未配置的 HIS / CA / 归档 / 迁移 / 生产恢复执行器不会被页面模拟成功。

V6 的 G 编号在旧状态与新组件分类间有冲突。前端组件采用实际组件名称，
不重定义原 G 编号。登录遵从用户最新要求，统一使用 Frappe。
