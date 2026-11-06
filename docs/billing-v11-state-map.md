# V11 费用与医保状态映射

来源：康复系统完整功能说明V11.docx；SHA-256 `2f6bebbe83b43be974453caf48061370d7c654a404c08dbb3d0c283590c21bd7`。

范围：08-01 至 08-04，共43个业务状态、63个界面视图。状态在同一业务对象上动态呈现；示例患者、数值不作为生产数据。

前端使用既有 Ant Design Pro 外壳、深色导航、过滤区、白色核对卡、原对象身份区与底部操作条；小屏转记录卡。后台独立保留执行、签署、原请求和HIS结果。

| 文档状态 | 名称 | 实现入口 | 业务连接 |
|---|---|---|---|
| 08-01-01 | 计费队列与状态总览 | `frontend/src/billing/Billing.tsx / SourceEvidence.tsx` | 费用队列、科室/业务日/状态、原执行检索、三个状态汇总、所选费用操作 |
| 08-01-02 | 费用发送前逐项核对 | `frontend/src/billing/Billing.tsx / SourceEvidence.tsx` | 来源与当前条件核对；明示确认后准备/发送；来源变化重新核验 |
| 08-01-03 | 费用请求已发送等待回执 | `frontend/src/billing/Billing.tsx / SourceEvidence.tsx` | 持久化原请求、查询业务回执，已尝试请求不能再次发送 |
| 08-01-04 | HIS 超时结果待查询 | `frontend/src/billing/Billing.tsx / SourceEvidence.tsx` | Unknown 原请求查询；人工核查差异；原治疗保留 |
| 08-01-05 | HIS 入账结果与去重回执 | `frontend/src/billing/Billing.tsx / SourceEvidence.tsx` | 最终入账回执及接收去重；处理轨迹 |
| 08-01-06 | 明确失败费用修正 | `frontend/src/billing/Billing.tsx / SourceEvidence.tsx` | 修正映射/依据/独立复核人；原失败依据保留 |
| 08-01-07 | 费用补偿复核与发送确认 | `frontend/src/billing/Billing.tsx / SourceEvidence.tsx` | 指定补偿复核；互斥决定清空意见；再次确认未入账后发送 |
| 08-01-08 | 前置条件不满足的费用 | `frontend/src/billing/Billing.tsx / SourceEvidence.tsx` | 前置条件逐项阻断；只读原执行；责任提醒 |
| 08-01-09 | 批量核对与部分成功反馈 | `frontend/src/billing/Billing.tsx / SourceEvidence.tsx` | 本批原候选逐笔结果；部分成功、阻断和去重 |
| 08-01-10 | 陈某费用入账确认 | `frontend/src/billing/Billing.tsx / SourceEvidence.tsx` | 原费用已入账状态与原请求轨迹 |
| 08-01-11 | 王某补偿费用结果确认 | `frontend/src/billing/Billing.tsx / SourceEvidence.tsx` | 补偿沿原费用记录；历史原请求与批准的新版本 |
| 08-01-12 | 待计费批次候选核对与发送确认 | `frontend/src/billing/Billing.tsx / SourceEvidence.tsx` | 候选预览、明确选择和确认；提交时逐笔重检 |
| 08-02-01 | 日终对账批次与差异 | `frontend/src/billing/Reconciliation.tsx / EvidenceUpload.tsx` | 日终批次、差异、退费与报告队列 |
| 08-02-02 | 发起日终对账 | `frontend/src/billing/Reconciliation.tsx / EvidenceUpload.tsx` | 完整账单范围/日期口径核对；独立快照批次 |
| 08-02-03 | 对账差异定位与处理 | `frontend/src/billing/Reconciliation.tsx / EvidenceUpload.tsx` | 原费用/HIS明细对照；责任分派、原流水查询 |
| 08-02-04 | 疑似重复收费逐笔核查 | `frontend/src/billing/Reconciliation.tsx / EvidenceUpload.tsx` | 逐笔执行身份核查；独立证据，不自动冲正 |
| 08-02-05 | 退费申请与原费用选择 | `frontend/src/billing/Reconciliation.tsx / EvidenceUpload.tsx` | 原费用/可退余额、在途占用、十进制分摊；草稿与提交 |
| 08-02-06 | 退费审核及影响确认 | `frontend/src/billing/Reconciliation.tsx / EvidenceUpload.tsx` | 指定独立审批；Approve/Return意见互斥；原费用重检 |
| 08-02-07 | 冲正处理中及超时分支 | `frontend/src/billing/Reconciliation.tsx / EvidenceUpload.tsx` | 冲正原请求查询；未配置保持原批准，沿原依据恢复 |
| 08-02-08 | 冲正完成及原费用链 | `frontend/src/billing/Reconciliation.tsx / EvidenceUpload.tsx` | 最终冲正结果、原费用与临床证据；关联差异复核 |
| 08-02-09 | 对账复核关闭与报告 | `frontend/src/billing/Reconciliation.tsx / EvidenceUpload.tsx` | 未处理差异阻断结案；独立版本报告和授权下载 |
| 08-02-10 | 非重复费用核查结论与证据补充 | `frontend/src/billing/Reconciliation.tsx / EvidenceUpload.tsx` | 真实独立执行与私有PDF证据；独立结论复核 |
| 08-03-01 | 收费目录与有效版本 | `frontend/src/billing/Catalog.tsx` | 详见对应目录/医保专项验收清单；依据文档前置条件动态展示同一原业务状态 |
| 08-03-02 | HIS 目录增量预览 | `frontend/src/billing/Catalog.tsx` | 详见对应目录/医保专项验收清单；依据文档前置条件动态展示同一原业务状态 |
| 08-03-03 | 目录同步完成与异常行 | `frontend/src/billing/Catalog.tsx` | 详见对应目录/医保专项验收清单；依据文档前置条件动态展示同一原业务状态 |
| 08-03-04 | 康复项目收费映射编辑 | `frontend/src/billing/Catalog.tsx` | 详见对应目录/医保专项验收清单；依据文档前置条件动态展示同一原业务状态 |
| 08-03-05 | 中医项目实际量与收费映射 | `frontend/src/billing/Catalog.tsx` | 详见对应目录/医保专项验收清单；依据文档前置条件动态展示同一原业务状态 |
| 08-03-06 | 映射审核与定时生效 | `frontend/src/billing/Catalog.tsx` | 详见对应目录/医保专项验收清单；依据文档前置条件动态展示同一原业务状态 |
| 08-03-07 | 映射换算预览与单位冲突 | `frontend/src/billing/Catalog.tsx` | 详见对应目录/医保专项验收清单；依据文档前置条件动态展示同一原业务状态 |
| 08-03-08 | 映射版本与历史引用 | `frontend/src/billing/Catalog.tsx` | 详见对应目录/医保专项验收清单；依据文档前置条件动态展示同一原业务状态 |
| 08-03-09 | 中医计费映射专业与收费审核 | `frontend/src/billing/Catalog.tsx` | 详见对应目录/医保专项验收清单；依据文档前置条件动态展示同一原业务状态 |
| 08-03-10 | 中医计费映射发布结果 | `frontend/src/billing/Catalog.tsx` | 详见对应目录/医保专项验收清单；依据文档前置条件动态展示同一原业务状态 |
| 08-03-11 | 言语训练映射试算预览 | `frontend/src/billing/Catalog.tsx` | 详见对应目录/医保专项验收清单；依据文档前置条件动态展示同一原业务状态 |
| 08-04-01 | 医保项目与规则库 | `frontend/src/billing/Insurance.tsx / EvidenceUpload.tsx` | 详见对应目录/医保专项验收清单；依据文档前置条件动态展示同一原业务状态 |
| 08-04-02 | 医保项目编码映射 | `frontend/src/billing/Insurance.tsx / EvidenceUpload.tsx` | 详见对应目录/医保专项验收清单；依据文档前置条件动态展示同一原业务状态 |
| 08-04-03 | 医保规则条件编辑 | `frontend/src/billing/Insurance.tsx / EvidenceUpload.tsx` | 详见对应目录/医保专项验收清单；依据文档前置条件动态展示同一原业务状态 |
| 08-04-04 | 升级规则试算与差异评估 | `frontend/src/billing/Insurance.tsx / EvidenceUpload.tsx` | 详见对应目录/医保专项验收清单；依据文档前置条件动态展示同一原业务状态 |
| 08-04-05 | 规则专业审核与生效确认 | `frontend/src/billing/Insurance.tsx / EvidenceUpload.tsx` | 详见对应目录/医保专项验收清单；依据文档前置条件动态展示同一原业务状态 |
| 08-04-06 | 医保校验异常队列 | `frontend/src/billing/Insurance.tsx / EvidenceUpload.tsx` | 详见对应目录/医保专项验收清单；依据文档前置条件动态展示同一原业务状态 |
| 08-04-07 | 医保人工复核与证据 | `frontend/src/billing/Insurance.tsx / EvidenceUpload.tsx` | 详见对应目录/医保专项验收清单；依据文档前置条件动态展示同一原业务状态 |
| 08-04-08 | 重新校验通过与处理轨迹 | `frontend/src/billing/Insurance.tsx / EvidenceUpload.tsx` | 详见对应目录/医保专项验收清单；依据文档前置条件动态展示同一原业务状态 |
| 08-04-09 | 医保规则发布历史与停用 | `frontend/src/billing/Insurance.tsx / EvidenceUpload.tsx` | 详见对应目录/医保专项验收清单；依据文档前置条件动态展示同一原业务状态 |
| 08-04-10 | 医保项目编码复核与生效 | `frontend/src/billing/Insurance.tsx / EvidenceUpload.tsx` | 详见对应目录/医保专项验收清单；依据文档前置条件动态展示同一原业务状态 |

## 证据与接入边界

- 规则单测：`tests/test_billing_v11*.py`。
- 财务事务：`tools/billing_v11_qa_finance.py`；真实Frappe事务中使用隔离内存HIS合约，不冒充医院HIS验收。
- 收费目录：`docs/billing-v11-catalog-acceptance.md`。
- 医保规则与附件：`docs/billing-v11-insurance-acceptance.md`。
- 文档要求中的原执行回看由财务专用只读来源视图提供；不要求收费人员兼任临床角色，不授予治疗写权限。
- 真实HIS/CA尚未配置时，界面明确显示未接入/待核验；不生成虚假入账、冲正或签署。
- 外部HIS目录与费用适配器必须返回真实来源、版本、精度/舍入约定和完整最终业务回执。
- 新专业角色只提供必要来源读取与业务操作能力；不自动绑定任何生产用户，医院原有自定义授权保留。
