# V11 计费、对账与退费验收索引

范围为 V11 文档 08-01 的 12 个状态、08-02 的 10 个状态；实现核对了全部相关原型联系图。前端由主代理集成，以下记录服务端实现与可重跑证据。

| 文档状态 | 业务实现 |
|---|---|
| 08-01-01 | 实际执行日查询、机构科室与患者来源授权、完整筛选统计；执行、完整收费签署、HIS 结果分别记录。Blocked 不计明确失败。 |
| 08-01-02 | 原医嘱、实际执行、完整签署门禁、已发布目录报价及摘要再次核对；浏览器不能输入单价。 |
| 08-01-03 | 持久化原请求后入队；发送前复核；外部调用前提交 Unknown，崩溃不能造成重复发送。 |
| 08-01-04 | 只查询原请求；人工核查关联原 Fee，重复发起复用未关闭差异，不回退临床状态。 |
| 08-01-05 | 回执逐项匹配请求、执行、费用、方向、数量、金额及币种；重复回执追加接收审计。 |
| 08-01-06 | 只有最终明确未入账才能提出修正；保留原请求、拟修正来源、指定独立审核人。 |
| 08-01-07 | 审核时再查询原请求、再核目录/执行摘要；冲突或查询未知保存阻断证据，禁止补偿。 |
| 08-01-08 | 原执行只读投影、逐项阻断原因、本人责任人站内提醒；能证明从未发送的 Blocked 原请求经完整重核后显式恢复；不代签、不修改临床事实。 |
| 08-01-09 | 同一批次逐项保存结果；来源变化仅回滚对应条目，已存在费用去重；重放不重复发送。 |
| 08-01-10、11 | 原收费及补偿收费各自持久化原请求、最终业务回执和祖先关系。 |
| 08-01-12 | 候选预览无写；提交再核实际来源和唯一费用身份；结果始终保留原选择条目。 |
| 08-02-01、02 | 完整期间、版本、来源、科室及 Posting Date 口径的 HIS 账单快照；笔数、数量、金额、状态、币种分别比较。 |
| 08-02-03、04 | 原流水差异、指派、真实证据及独立复核；不能用同日同项目证明重复或非重复。 |
| 08-02-05、06 | 已入账原费用、已退及在途量、原精度/舍入方式和最终尾差分摊；独立审批及提交前重核。 |
| 08-02-07、08 | 未配置接口保留 Approved，可沿原审批继续；从未发送的 Blocked 仅由原审批本人重核余额后恢复同一原请求；Unknown 仅查原冲正；最终匹配 Reversed 才计已退。 |
| 08-02-09 | 所有期间费用/冲正须有最终结果，原费用人工核查及批次差异均完成独立复核后才能生成不可覆盖报告；新结果生成新版本。 |
| 08-02-10 | 非重复结论须覆盖差异中至少两份不同的真实执行；证据患者及实际执行身份与原差异一致。 |

## 权限与审计

`billing_v11_policy.py` 只接受显式在岗专业角色；技术 Administrator 不自动获得专业审批权。目录/医保全机构写入另检查科室限制。临床来源通过有限只读投影校验原字段、Company/Patient/Department User Permission、就诊和来源身份，未扩充旧临床写角色。

安装器只为新增专业角色添加实际必需的原生 read/select 和 permlevel，不自动绑定用户、不授 create/write/export。医院已存在的 role+doctype 配置保留；原 Custom DocPerm 全行逐行核对不变。新增清单记录在 `rehab_v11_source_permission_manifest`，每次结果在 `rehab_v11_source_permission_last_result`。报告导出还要求全部原患者当前原生 export 权限，在创建 Output 前及下载时分别核验。

受控 Workspace、Event、Operation 保存不可变业务身份、冻结版本、追加审计与 actor/request 幂等回执。原请求终态不可被相反回执覆盖；旧请求晚到不能覆盖新的补偿请求，并生成关联冲突核查。退款锁序为原 Fee → Refund → Request。完整余额与业务记录使用 current read，避免等待行锁后仍读取旧 RR 快照。

只读 API 使用单请求、actor 绑定缓存；命令、文件授权和 `for_update` 不缓存。原执行来源和临床签署门禁未被放宽。完整收费签署状态仅由原生 `billable` 门禁确认，医嘱签章单列为 `order_signature_status`。

Blocked 查询直接返回原发送前阻断证据，不初始化或调用 HIS。恢复必须存在当前请求摘要和原 actor 一致的 `Dispatch Prerequisite Changed` 事件，且不存在 `Dispatch Started`、任何回执或 response；仅有 Blocked 状态不足以证明从未发送。恢复重新核对原 Fee 的执行、完整签署、目录与封存摘要，退款还要求原指定审批本人、原审批意见和当前额度。只有原请求及父业务状态改变，原 request ID、正文、payload、审批与阻断文字不变；来源变化或 Unknown 都不能恢复。首次及再次阻断、恢复动作的追加审计 note 分别保留实际原因。未放开 Blocked 正文的冻结限制。

费用主队列的默认/all 范围只含 Fee 和真实执行候选；批次、补偿仍在各自专用视图。total 和 stats 使用完整授权筛选结果，不把批次或补偿记录计入费用统计。

## 验证入口与边界

- `tests/test_billing_v11_rules.py`：24 项金额、回执、在途额度、币种和完整对账规则检查。
- `tests/test_billing_v11_readcache.py`：6 项请求/actor 隔离、异常清理和锁读取检查。
- `tools/billing_v11_qa_finance.py`：隔离站实际数据库与 API 的 29 项请求、退费、冲突、独立复核及日结检查，结果 `v11-finance-qa-result.json`。
- `tools/billing_v11_qa_permissions.py`：6 项只含单一专业角色的来源权限、禁止临床/发票写入、菜单和旧权限保留检查，结果 `v11-permissions-result.json`。
- `tools/billing_v11_qa_billing.py`：20 项双进程不同 actor 原执行竞争、准备幂等、批次部分结果、明确失败修正和再次查询补偿检查，结果 `v11-billing-contract-result.json`。初始插入竞争之后的脚本因零计量 mock 抛错，修正 mock 后复用已持久化演示 Fee 完成后续链，不删除历史来重跑。
- 同一工具 `--race-existing`：另 4 项强制原费用并发版本变化、明确 `BillingRetryError`/HTTP 409、新事务同 UUID/正文恢复唯一 Fee、原临床版本不变检查；结果 `v11-billing-race-result.json`。不在业务事务中擅自提交来回避数据库的快照冲突。
- `tools/billing_v11_qa_blocked.py`：41 项实际数据库/API/worker 的未发送阻断恢复检查，结果 `v11-blocked-recovery-result.json`。在独立代码副本 `blocked-fix-review` 新进程运行，未更改冻结 candidate 或 worker 配置；覆盖真实发送前失败、查询零外部调用、无发送/回执证据、正文冻结、原请求/actor 不变、封存来源变化拒绝、原退款审批/余额、重复发送去重、重复阻断历史原因保留、Unknown 不重发及主队列统计。结果中 `ui` 提供关联真实原执行的 Blocked Fee/Refund 演示记录，供无接口环境只读核验。
- `tools/billing_v11_qa_ui.py`：真实现有 Task/Execution 只读关联的演示财务界面样本，结果 `v11-finance-ui-fixture.json`；检查原临床 modified 未变。
- `tools/billing_v11_qa_timing.py`：真实来源的 CLI SQL/时间量测，结果 `v11-read-timing.json`。首轮 detail SQL 从 571 降为 129、候选 queue 从 970 降为 466；未复现浏览器数分钟延迟，不能将冷启动耗时差当作稳定收益。

全部集成工具硬限定 `test_rehab_v11_20261106`、paused scheduler 和 muted emails。模拟 HIS、报价及 CA/document eligibility 仅存在于测试进程，未安装永久绕过、未生成原生发票、未修改原治疗事实。目录发布/生效和医保原生规则另有各自专项验收。真实医院 HIS/CA 尚未接通，不能将隔离合约回执称为医院入账、退费或真实签章验收；生产部署、浏览器最终验收与真实厂商联调由总体交接继续记录。
