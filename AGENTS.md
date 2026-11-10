CLAUDE.md

Frappe 相关的后端适配、权限校验、接口扩展和迁移必须统一在 `D:\frappe\ione_core` 仓库中实现，不得直接修改上游 Frappe、ERPNext、Healthcare 应用源码。React/Ant Design 前端代码继续在本仓库维护；业务授权必须由 `ione_core` 在服务端校验，沿用 Frappe 原生权限。
