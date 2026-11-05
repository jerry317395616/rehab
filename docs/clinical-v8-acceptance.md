# V8 诊疗与评估实施及验收索引

范围：用户提供的《康复系统完整功能说明V8.docx》03 诊疗与评估。源文件 SHA-256：`c367d44bfe6cea5e44bb7d4009b877fc39d06761481dbab2c3fa661d14bffecf`。

65 个业务状态、112 个原型视图合并为 6 个实际工作台及流程抽屉、弹窗。该数量表示需求覆盖索引，不表示 112 个独立菜单或 112 次独立自动验收。

## 使用及业务边界

Frappe 登录及原有 Desk 入口保留。进入康复系统后，诊疗与评估使用 Ant Design Pro 界面；患者、就诊及疗程分别标识。全部实现位于 rehab 应用，私有临床工作区采用受控 API、版本校验及追加审计，原业务记录不复制替代。

HIS、CA 及院方病历归档厂商尚未确定。本次提供真实状态查询与受控接口边界：未配置时明确返回未接通，正式签章、验签及医院归档均不会标为成功；未验签医嘱不能进入实际治疗或计费。内部数据冻结、临床审核与正式签署分别记录。

评估总分遵循冻结量表规则。零分、未评、无法评估分别保存；缺项不能以零补齐。跨规则版本、跨就诊报告不计算差值。未经医院审核的演示量表不作为临床诊疗依据。

## 六个工作台

|入口|功能|实现内容|
|---|---|---|
|`/rehab/03/01`|康复评估|批量派工、独立任务时限、冻结量表、逐项评分、岗位协作、完整性检查、待签、加密床旁草稿、逐字段冲突合并|
|`/rehab/03/02`|评估报告|原件调阅、同规则比较、修订与作废申请、独立退回重提与复核、私有PDF/HTML输出、下载授权复核|
|`/rehab/03/03`|目标与方案|长短期目标树、原始基线、方案模板及版本、临床审核、方案调整影响、有证据的目标评价、独立疗程小结|
|`/rehab/03/04`|医嘱管理|评估与治疗医嘱、组合开立、结构化剂量与风险、重复核验、临床本人确认、退回新版本、原草稿编辑、撤销、未来停止、条码输出|
|`/rehab/03/05`|临床路径|机构启用范围、专业模板发布、逐项准入、补充待办、原业务复用、证据进度、变异、调整审核与定时生效、退出及全量历史|
|`/rehab/03/06`|多学科协作|会议预约与周历、限时参会范围、冻结病例资料、本人意见、主持草稿、责任任务、限频催办、转交接收、完成证据、独立协作小结|

## 状态与实现文件

每个状态的原文要求、视图标题及图片引用保存在 `rehab/clinical_v8_catalog.json` 与前端镜像索引中。原型图片留在本地审阅目录，不随生产应用发布。

|V8 状态|名称|前端工作台|业务服务|原型视图数|
|---|---|---|---|---|
|03-01-01|评估任务队列|`frontend/src/clinical/Assessment.tsx`|`rehab/clinical_v8_assessment.py`|1|
|03-01-02|批量选择量表与阶段|`frontend/src/clinical/Assessment.tsx`|`rehab/clinical_v8_assessment.py`|2|
|03-01-03|按岗位分派与责任确认|`frontend/src/clinical/Assessment.tsx`|`rehab/clinical_v8_assessment.py`|2|
|03-01-04|初期评估题项录入|`frontend/src/clinical/Assessment.tsx`|`rehab/clinical_v8_assessment.py`|2|
|03-01-05|缺项与无法评估的校验反馈|`frontend/src/clinical/Assessment.tsx`|`rehab/clinical_v8_assessment.py`|1|
|03-01-06|评估结论与目标关联|`frontend/src/clinical/Assessment.tsx`|`rehab/clinical_v8_assessment.py`|1|
|03-01-07|提交前完整性复核|`frontend/src/clinical/Assessment.tsx`|`rehab/clinical_v8_assessment.py`|2|
|03-01-08|多角色签署与证据核验|`frontend/src/clinical/Assessment.tsx`|`rehab/clinical_v8_assessment.py`|1|
|03-01-09|评估已完成与归档回执|`frontend/src/clinical/Assessment.tsx`|`rehab/clinical_v8_assessment.py`|1|
|03-01-10|中期复评与基线引用|`frontend/src/clinical/Assessment.tsx`|`rehab/clinical_v8_assessment.py`|2|
|03-01-11|末期评估与疗程评价|`frontend/src/clinical/Assessment.tsx`|`rehab/clinical_v8_assessment.py`|2|
|03-01-12|移动床旁评估与草稿同步|`frontend/src/clinical/Assessment.tsx`|`rehab/clinical_v8_assessment.py`|2|
|03-01-13|评估作废申请与原记录保留|`frontend/src/clinical/Assessment.tsx`|`rehab/clinical_v8_assessment.py`|2|
|03-01-14|并发修改与离线草稿冲突|`frontend/src/clinical/Assessment.tsx`|`rehab/clinical_v8_assessment.py`|2|
|03-02-01|评估报告检索|`frontend/src/clinical/Reports.tsx`|`rehab/clinical_v8_reports.py`|1|
|03-02-02|正式报告阅读与签署校验|`frontend/src/clinical/Reports.tsx`|`rehab/clinical_v8_reports.py`|1|
|03-02-03|同量表多周期对比|`frontend/src/clinical/Reports.tsx`|`rehab/clinical_v8_reports.py`|2|
|03-02-04|版本不一致的不可比提示|`frontend/src/clinical/Reports.tsx`|`rehab/clinical_v8_reports.py`|1|
|03-02-05|已签报告修订申请|`frontend/src/clinical/Reports.tsx`|`rehab/clinical_v8_reports.py`|2|
|03-02-06|修订审核与版本链|`frontend/src/clinical/Reports.tsx`|`rehab/clinical_v8_reports.py`|2|
|03-02-07|评估报告打印与授权导出|`frontend/src/clinical/Reports.tsx`|`rehab/clinical_v8_reports.py`|2|
|03-02-08|作废审核与引用处影响确认|`frontend/src/clinical/Reports.tsx`|`rehab/clinical_v8_reports.py`|2|
|03-03-01|目标与方案总览|`frontend/src/clinical/Plans.tsx`|`rehab/clinical_v8_plans.py`|1|
|03-03-02|短长期目标编辑与基线绑定|`frontend/src/clinical/Plans.tsx`|`rehab/clinical_v8_plans.py`|2|
|03-03-03|选择方案模板与引用范围|`frontend/src/clinical/Plans.tsx`|`rehab/clinical_v8_plans.py`|2|
|03-03-04|项目频次周期与资源配置|`frontend/src/clinical/Plans.tsx`|`rehab/clinical_v8_plans.py`|2|
|03-03-05|方案审核与生效确认|`frontend/src/clinical/Plans.tsx`|`rehab/clinical_v8_plans.py`|2|
|03-03-06|方案退回与字段错误定位|`frontend/src/clinical/Plans.tsx`|`rehab/clinical_v8_plans.py`|1|
|03-03-07|方案调整及任务影响预览|`frontend/src/clinical/Plans.tsx`|`rehab/clinical_v8_plans.py`|2|
|03-03-08|方案版本与有效范围|`frontend/src/clinical/Plans.tsx`|`rehab/clinical_v8_plans.py`|2|
|03-03-09|目标完成评价与证据|`frontend/src/clinical/Plans.tsx`|`rehab/clinical_v8_plans.py`|2|
|03-03-10|疗程结束评价与康复小结|`frontend/src/clinical/Plans.tsx`|`rehab/clinical_v8_plans.py`|1|
|03-04-01|医嘱全状态清单|`frontend/src/clinical/Orders.tsx`|`rehab/clinical_v8_orders.py`|1|
|03-04-02|选择医嘱类型与项目|`frontend/src/clinical/Orders.tsx`|`rehab/clinical_v8_orders.py`|2|
|03-04-03|医嘱项目频次与有效期录入|`frontend/src/clinical/Orders.tsx`|`rehab/clinical_v8_orders.py`|1|
|03-04-04|组合医嘱与评估分派设置|`frontend/src/clinical/Orders.tsx`|`rehab/clinical_v8_orders.py`|2|
|03-04-05|重复医嘱核验与提交预览|`frontend/src/clinical/Orders.tsx`|`rehab/clinical_v8_orders.py`|1|
|03-04-06|临床医师待确认工作区|`frontend/src/clinical/Orders.tsx`|`rehab/clinical_v8_orders.py`|2|
|03-04-07|确认医嘱与本人电子签章|`frontend/src/clinical/Orders.tsx`|`rehab/clinical_v8_orders.py`|2|
|03-04-08|退回修改与重新提交|`frontend/src/clinical/Orders.tsx`|`rehab/clinical_v8_orders.py`|2|
|03-04-09|医嘱已确认与同步结果|`frontend/src/clinical/Orders.tsx`|`rehab/clinical_v8_orders.py`|2|
|03-04-10|停止医嘱的范围与影响预览|`frontend/src/clinical/Orders.tsx`|`rehab/clinical_v8_orders.py`|2|
|03-04-11|撤销未生效医嘱确认|`frontend/src/clinical/Orders.tsx`|`rehab/clinical_v8_orders.py`|2|
|03-04-12|医嘱变更链与受影响任务处理|`frontend/src/clinical/Orders.tsx`|`rehab/clinical_v8_orders.py`|2|
|03-04-13|长期医嘱与治疗条码打印|`frontend/src/clinical/Orders.tsx`|`rehab/clinical_v8_orders.py`|2|
|03-04-14|HIS同步详情与异常待核实|`frontend/src/clinical/Orders.tsx`|`rehab/clinical_v8_orders.py`|2|
|03-04-15|未确认医嘱的执行与计费阻断|`frontend/src/clinical/Orders.tsx`|`rehab/clinical_v8_orders.py`|2|
|03-04-16|草稿医嘱与撤销入口|`frontend/src/clinical/Orders.tsx`|`rehab/clinical_v8_orders.py`|1|
|03-05-01|在径患者与阶段任务|`frontend/src/clinical/Paths.tsx`|`rehab/clinical_v8_paths.py`|2|
|03-05-02|路径模板与准入条件查看|`frontend/src/clinical/Paths.tsx`|`rehab/clinical_v8_paths.py`|1|
|03-05-03|患者入径核对与医嘱复用|`frontend/src/clinical/Paths.tsx`|`rehab/clinical_v8_paths.py`|2|
|03-05-04|阶段轨道与实际任务回写|`frontend/src/clinical/Paths.tsx`|`rehab/clinical_v8_paths.py`|2|
|03-05-05|路径变异登记|`frontend/src/clinical/Paths.tsx`|`rehab/clinical_v8_paths.py`|2|
|03-05-06|路径调整与影响核对|`frontend/src/clinical/Paths.tsx`|`rehab/clinical_v8_paths.py`|2|
|03-05-07|退出路径与后续方案选择|`frontend/src/clinical/Paths.tsx`|`rehab/clinical_v8_paths.py`|2|
|03-05-08|已退出路径与完整追溯|`frontend/src/clinical/Paths.tsx`|`rehab/clinical_v8_paths.py`|2|
|03-05-09|准入不满足与模板不可用|`frontend/src/clinical/Paths.tsx`|`rehab/clinical_v8_paths.py`|2|
|03-06-01|团队会议与病例协作列表|`frontend/src/clinical/MDT.tsx`|`rehab/clinical_v8_mdt.py`|2|
|03-06-02|会议预约与参会范围|`frontend/src/clinical/MDT.tsx`|`rehab/clinical_v8_mdt.py`|2|
|03-06-03|会前病例资料包|`frontend/src/clinical/MDT.tsx`|`rehab/clinical_v8_mdt.py`|2|
|03-06-04|多学科意见与会议记录|`frontend/src/clinical/MDT.tsx`|`rehab/clinical_v8_mdt.py`|2|
|03-06-05|会议决策与责任任务分派|`frontend/src/clinical/MDT.tsx`|`rehab/clinical_v8_mdt.py`|2|
|03-06-06|会后任务跟踪与催办|`frontend/src/clinical/MDT.tsx`|`rehab/clinical_v8_mdt.py`|1|
|03-06-07|任务催办与责任转交|`frontend/src/clinical/MDT.tsx`|`rehab/clinical_v8_mdt.py`|2|
|03-06-08|协作小结与会议归档|`frontend/src/clinical/MDT.tsx`|`rehab/clinical_v8_mdt.py`|1|

## 验证与部署

- 17 张原型联系表已人工核对，覆盖 112 个参考视图。
- 本地检查包括前端类型检查、格式检查、生产打包及既有前端合约测试，后端完整单元测试。
- `tools/clinical_v8_qa.py`：真实 Frappe 评估派工、评分冻结、目标基线、独立方案审核、原生医嘱及实际签署阻断。
- `tools/clinical_v8_qa_extended.py`：报告输出与修订重提、模板发布复制、路径准入及退出、会议本人意见、任务转交及真实证据。
- `tools/clinical_v8_qa_roles.py`：护士无医师或管理角色，仅能读写明确分配的题项，不能代写主评估人结论。
- `tools/clinical_v8_qa_guards.py`：未来调整及停止、原执行保留、私有文件不可改挂、撤权后下载拒绝、报告作废的新引用阻断与历史保留。
- `tools/clinical_v8_browser.cjs` 与 `tools/clinical_v8_browser_offline.cjs`：六工作台、主要弹窗、1920/1366/390 宽度、真实浏览器加密草稿、错误口令、重连冲突选择及提交到待签。
- 患者中心与系统管理使用既有浏览器脚本回归。以上真实数据脚本只允许专用隔离 QA 数据库及合成演示账号运行；不得在生产运行。

生产部署使用 `tools/clinical_v8_release.py` 与 `tools/clinical_v8_site.py`，发布前备份数据库及文件并检查摘要；仅新增三个私有临床模型、索引与本应用定时任务，保留医院自定义权限。部署日志记载实际提交、资源摘要、登录与 18 个入口验证结果。失败时如已有新业务，保留新后端及全部临床记录，并使用原生 Desk 入口回退。
