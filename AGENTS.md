同时遵循 [CLAUDE.md](CLAUDE.md) 中的前端开发约束。

Frappe 相关的后端适配、权限校验、接口扩展和迁移必须统一在 `D:\frappe\ione_core` 仓库中实现，不得直接修改上游 Frappe、ERPNext、Healthcare 应用源码。React/Ant Design 前端代码继续在本仓库维护；业务授权必须由 `ione_core` 在服务端校验，沿用 Frappe 原生权限。

收费项目管理及其与康复医嘱项目关联的功能，按用户明确指定的边界执行：相关后端接口、DocType、权限、迁移、价格联动、计费校验和审计统一放在 `D:\frappe\rehab` 康复应用中，沿用 Frappe 原生权限；React 前端继续在本仓库维护，构建资源随康复应用安装更新。

治疗项目管理及治疗项目侧维护的多医嘱关联、执行科室、设备和排程规则，同样属于康复业务：后端扩展统一放在 Rehab 应用，通过扩展字段、子表及 hooks 复用 `Therapy Type`，不得修改上游 Healthcare 源码。

人员项目对照属于康复基础数据业务：后端在 Rehab 应用中复用 `Rehab Staff Project Scope` 及其子表，实现权限校验、范围维护、任务影响保护与审计；不另建人员或治疗项目主档。

治疗组管理属于康复基础数据业务：后端在 Rehab 应用中复用 `Rehab Therapy Team` 及其成员子表，沿用原生权限，维护成员有效期、组长和带教关系；基础资料保存不得隐式生成排程、派工或转派任务。

排班计划管理属于康复排班业务：后端在 Rehab 中复用 `Rehab Staff Roster Plan`、`Rehab Staff Roster Slot` 与 `Rehab Staff Shift`，沿用原生权限；保存计划仅更新规则，明确预览并确认后才能生成实际班次，不能隐式生成患者预约或治疗任务。
