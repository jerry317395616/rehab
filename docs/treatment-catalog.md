# 治疗项目管理

主档复用 Healthcare `Therapy Type`，康复扩展、三张关联子表、接口及迁移均由 Rehab 应用维护。新控制台源码在 `E:/WebstormProjects/ant-design-pro`，构建资源随 Rehab 安装到 `rehab/public/console`。

- `rehab_treatment_code` 是固定且唯一的治疗编码。显示名称独立于原生记录标识，改名不改写历史引用。
- `Rehab Therapy Order Item` 是治疗项目侧的多医嘱关联；同一医嘱可由不同治疗项目承接。临床候选只有一个匹配时可带入，多个匹配需明确选择。
- `Rehab Therapy Department` 配置适用机构和医疗科室；机构留空表示不额外限制机构，实际业务仍遵守账号和医嘱的原生范围。
- `Rehab Therapy Equipment Type` 表示可用设备类型，多个类型为备选。排程仍检查设备归属、区域、巡检、占用及故障状态。
- 新建的独立执行目录不创建 `Item` 或 `Item Price`。收费以患者实际医嘱的 `Rehab Order Item → Item` 关联和冻结快照为准，关联清单不会自动开医嘱或合并收费。
- 已有收费型治疗项目保留原生收费绑定和价格；控制台禁止通过项目说明间接改写其收费主数据。
- 有待执行任务时保护时长和执行规则；有有效医嘱时保护被引用的映射。停用作用于新的选择和排程，历史医嘱、任务及收费快照保留。

`after_migrate` / `after_install` 执行 `rehab.therapy_catalog_install.install`。迁移旧配置与历史医嘱关系一次；后续通过就绪标记保留用户已修改的关系，避免升级时恢复被移除的旧关联。旧管理界面写入同一原生主档，旧排程所需的 JSON 是兼容投影，不是第二套独立配置。

权限使用 `Therapy Type` 原生读取、新增、修改、删除权限，关联来源另行校验角色权限、字段权限与 User Permission。安装器不为既有角色自动授权；站点角色授权使用已有权限管理接口，保留其他角色规则并记录审计。

验证：

```text
python -m unittest discover -s tests -p test_therapy_catalog.py
python -m unittest discover -s tests -p test_independent_order_items.py
python -m unittest discover -s tests -p test_*charge*.py
```

`tests/qa_therapy_catalog.py` 为隔离站点集成检查，使用合成用户、原生角色权限和关联资料，不允许在生产站点运行。覆盖多对多关系、无权限和只读操作、机构范围、关联行归属、并发版本、停用、隐藏关联保护及无收费副作用。
