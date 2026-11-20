# V11 费用与医保运行说明

范围为《康复系统完整功能说明V11.docx》的 08-01 至 08-04。43 个状态的对应关系见 `billing-v11-state-map.md`，各专项验收分别见 finance、catalog、insurance acceptance 文件。入口为 `/rehab/08/01`、`/rehab/08/02`、`/rehab/08/03`、`/rehab/08/04`。

## 治疗收费工作台

新前端的「收费管理 → 治疗收费」沿用原有的「待收费」及「收费记录」页签。详情关联已提交的 `Therapy Session`、康复医嘱、原生 `Sales Invoice` 以及相关贷项通知单和付款凭证。

| 操作 | 需要的原生权限 |
|---|---|
| 生成草稿 | Sales Invoice 读取、新增 |
| 审核及提交 | Sales Invoice 读取、写入、提交 |
| 撤回草稿 | Sales Invoice 读取、删除，仅对未提交草稿开放 |
| 登记实收、登记实退 | Sales Invoice、Customer、同币种现金或银行 Account 读取，Payment Entry 新增、写入及提交，Mode of Payment 选择 |
| 确认退费并生成贷项单 | Sales Invoice 读取、新增、写入及提交 |
| 核销贷项抵扣应收 | Payment Reconciliation 读取及 Journal Entry 新增、写入、提交 |

每个动作仍须通过所属机构和原治疗记录的原生读取范围。现有角色权限由站点维护。跨币种收付款及含付款折扣、扣减的凭证在原生 ERPNext 办理。服务端按实际治疗时间及既有授权校验跨天收费。受控回执记录请求、原单据、办理人、时间和原因，并按治疗记录和单据创建时间区分撤回后复用的单号。

## 岗位与授权

| 工作 | 专业角色 |
|---|---|
| 计费、退费申请 | Rehab Billing Clerk |
| 对账、差异独立复核、日结报告 | Rehab Reconciliation Supervisor |
| 退费独立审批 | Rehab Refund Reviewer |
| 明确失败后的补偿独立审批 | Rehab Billing Compensation Reviewer |
| 目录及收费映射维护 | Rehab Price Administrator |
| 收费映射审核 | Rehab Price Reviewer |
| 专业口径审核 | Rehab Price Clinical Reviewer |
| 医保规则、编码、试运行和例外办理 | Rehab Insurance Officer |
| 医保独立审核 | Rehab Insurance Reviewer |
| 授权范围内审计只读及报告 | Rehab Auditor |

技术管理员不自动获得专业审批权；审核人须另行授权且不能为申请人。安装不自动给现有用户分配专业角色。沿用医院原有 Company、Medical Department、Patient 及原业务读权限；全机构配置不接受仅有单科室范围的人员。报告下载还检查原患者的当前导出权限。

安装只增加 V11 三张受控业务表、必要角色及新增专业角色的最小原生 read/select 权限。现有 Custom DocPerm 保留，新授权不包含临床和发票写入。安装清单保存在 DefaultValue 的 `rehab_v11_source_permission_manifest` 和 `rehab_v11_source_permission_last_result`。

## 外部接口边界

当前未接入真实医院 HIS 费用及收费目录适配器，也未代替原生 CA 签署。界面按实际连接状态提示，未配置接口不会生成虚假入账或冲正结果。医保发布沿用真实原生 Policy / Scope / Case 来源，不使用演示规则代替医院配置。

院方适配插件的 `rehab_billing_provider` hook 指向唯一工厂函数，其对象提供 `send_charge(payload)`、`send_refund(payload)`、`query(payload)`、`statement(criteria)`。传输超时视为 Unknown，只查询原请求，不能重新发送。最终回执须逐项匹配 request、fee、execution、quantity、amount、currency，并包含 provider_receipt、occurred_at；明确失败还须有 `final: true`。账单须提供完整机构、科室、期间、Posting Date 口径、来源和版本，不接受截断结果。

`rehab_billing_catalog_provider` hook 指向唯一函数，按 `company=...` 返回 source_system、source_receipt、version、rows。价格只能来自该服务器适配，必须包含原始金额精度与舍入方式；浏览器无法注入单价。实际字段与验证约束以 `billing_v11_catalog_rules.py` 为准。厂商凭证放在院方受控配置中，不写入前端或仓库。

后台收费队列使用站点 `rehab_billing_queue`，未指定时使用 default。持久化 Prepared 请求在事务提交后入队；恢复任务只恢复从未发送的 Prepared，不重发 Unknown。发送前重新检查人员权限、执行、完整签署、目录和余额。

发送前条件变化而进入 Blocked 时，详情展示原阻断证据。仅原请求没有发送尝试、没有回执、身份及摘要匹配时，才显示重新核对并恢复同一请求的入口；退费还要求原指定审批人和原审批意见。原正文不改写，重复阻断与恢复均追加原因。真实接口仍未接通则保持阻断。

使用自定义队列时须在该站 `workers` 配置中声明对应队列，并启动监听该队列的 worker。隔离站使用 `tools/billing_v11_qa_worker.py` 显式加载测试站配置；`tools/billing_v11_qa_worker_health.py` 通过实际只读任务检验两条队列，不能仅凭进程存在判断队列可用。生产默认队列沿用现有服务。

## 发布与恢复

使用 `tools/billing_v11_release.py` 和 `tools/billing_v11_site.py`：先核对当前生产提交与干净候选、获得站点发布锁，再验证数据库和公私文件备份、现有权限快照，执行 fast-forward 更新。不得覆盖同时进行的 V10 或系统管理开发。

发布后验证 36 个入口的登录重定向、全部 JS/CSS 的 SHA-256、匿名接口拒绝、私有文件保护和调度任务。若尚无新增 V11 业务，失败恢复原代码；已有新业务时保留后端及证据，仅通过 `rehab_billing_frontend_disabled` 隔离新工作台，不能删除新流水或回滚业务数据库。

QA 工具仅允许隔离站 `test_rehab_v11_20261106`，该站暂停调度并禁发邮件。测试中的合成 HIS 回执、报价、CA 门禁替代仅用于显式测试进程，不能带入生产或充当真实医院联调验收。
