同时遵循 [CLAUDE.md](CLAUDE.md) 中的前端开发约束。

Frappe 相关的后端适配、权限校验、接口扩展和迁移必须统一在 `D:\frappe\ione_core` 仓库中实现，不得直接修改上游 Frappe、ERPNext、Healthcare 应用源码。React/Ant Design 前端代码继续在本仓库维护；业务授权必须由 `ione_core` 在服务端校验，沿用 Frappe 原生权限。

收费项目管理及其与康复医嘱项目关联的功能，按用户明确指定的边界执行：相关后端接口、DocType、权限、迁移、价格联动、计费校验和审计统一放在 `D:\frappe\rehab` 康复应用中，沿用 Frappe 原生权限；React 前端继续在本仓库维护，构建资源随康复应用安装更新。
