# 医疗科室管理

新前端入口：康复管理 → 基础数据 → 医疗科室管理。使用原生 Healthcare `Medical Department`，不另建临床科室主档。

列表使用官方 ProTable；新增、查看和编辑使用 DrawerForm；抽屉 Tabs 提供基本信息和关联组织部门。后者与组织部门页面共用同一个组件、`Rehab Department Mapping` 数据和保存接口。无新增 UI 库、自定义样式、统计区域。

## 字段及操作

- 科室名称为原生 `department`，同时是记录编号。新增必填；已有名称通过独立改名操作维护。
- 照护类型使用原生 `patient_care_type` → `Patient Care Type`。
- 全局停用使用 Rehab 安装的 `rehab_disabled` Check，自定义字段权限级别为 1。已有科室默认启用。
- 原生 `show_in_portal` 和 `portal_image` 不在此页面修改，编辑保留原值。
- 新增、修改、删除使用原生 create/write/delete。改名与删除只允许无引用的科室；原生入口同样校验引用，禁止合并。
- 全局启停需科室 write，以及第 1 级字段 write。前端展示跨机构影响说明并确认，提交再次校验权限和 modified。普通 Physician 等已有的第 0 级 write 不自动取得全局启停权。
- 停用影响治疗项目、治疗组、排班计划及临床开立的新科室选择。已存在且未改变的关联保留；不改写历史医嘱、就诊、任务、排班明细或对应关系。旧资料查询仍可见。组织部门的对应关系停用仅影响该机构，科室全局启用也不会重新启用已停用关系。

## 安装与授权

`medical_department_install.install` 在 after_install/after_migrate 注册：仅新增字段、一次性授权和菜单。默认角色沿用 `setup_defaults/system_administrator.json` 中的康复系统管理员，医疗科室第 0 级 read/create/write/delete/select，第 1 级 read/write；照护类型 read/select。没有 submit/cancel 等不适用权限，没有增加用户角色或改变 User Permission。

`rehab.medical_department.v1.permissions` 记录本次获准升级；后续 migrate 不恢复管理员撤销的权限。其他角色和其他 DocType 的既有权限不变。全新安装的默认快照包含上述权限。

菜单默认清单加入 Medical Department；既有站点采用 `rehab.medical_department.v1.menu` 增量插入，保持已有菜单编排与隐藏项，不重复重排全菜单。权限仍由原生侧边栏筛选。

## 验证

`tests/integration/test_medical_departments.py` 在隔离、静默站点运行，逐例回滚：原生 CRUD 与引用保护、全局状态独立授权、并发版本、原字段保留、双向关联、查询与操作权限范围、历史关联、安装后撤权保留。
