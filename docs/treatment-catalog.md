# 治疗项目管理

主档复用 Healthcare `Therapy Type`，康复扩展、三张关联子表、接口及迁移均由 Rehab 应用维护。新控制台源码在 [rehab-console](https://github.com/jerry317395616/rehab-console)，构建资源随 Rehab 安装到 `rehab/public/console`。

## 基础数据边界（2026-11-12）

治疗项目页面只维护和输出项目定义，操作为新增、查看、修改、删除和启停。页面移除“排程与任务”和具体固定时段维护入口，不新增独立排程菜单；已存在的排程代码、规则、业务记录及授权保留。

`rehab.therapy_definition.install` 幂等增加执行模式、预约模式、数量限制，以及组套、自拆、多人预约、批量预约、线上预约、固定时段、独立预约、反向关联、治疗师开单、执行计费和床旁治疗标记。新标记只表示项目定义，不授予开单权限，不创建预约、患者任务或收费记录。床旁治疗标记与“适用床旁”的允许范围分别保存。

`rehab_fixed_time_booking` / `rehab_multi_booking` 为定义标记；历史 `rehab_fixed_slots_only` / `rehab_fixed_slots` / `rehab_group_enabled` 继续表示原有具体排程策略。迁移仅首次读取历史策略作为标记初值，之后互不改写。维护固定时段标记无需录入具体日期、时间或资源。

`therapy_catalog.get_treatment` 保留原有字段输出，并提供 `definition = {schema_version: 1, attributes: ...}`。其中仅包含当前账号可读的项目字段和已过滤的关联行，不输出隐藏字段、内部来源标记或具体时段。更新继续使用原生写权限、字段白名单及 `modified` 版本校验。

参考金额由 `therapy_reference_prices.get_prices(therapy_type, price_list, on_date)` 只读提供。逐个关联医嘱列出启用的收费明细，读取所选销售价目表当日有效 `Item Price`，显示单价及默认数量参考金额。不同医嘱不相加，可选与按实际数量项目明确标注；缺价、重复有效价格、历史方案或单位不一致均显示原因，不用零金额代替。接口逐层检查治疗、医嘱、收费项目、价格和字段权限，不增加新的可编辑治疗价格。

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
