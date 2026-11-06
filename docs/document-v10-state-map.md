# V10 文书与质控状态映射

依据《康复系统完整功能说明V10.docx》07章，原文件SHA-256：0af4e639544108195c8685965c5d850dbcfd53c7367e27f8cb659355c18bebc3。共60个业务状态、86张原型视图。患者姓名、编号和结果取真实授权数据，不写死原型中的演示值。

完整功能依据和各续图说明保存在 rehab/document_v10_catalog.json 与 frontend/src/spec/document_catalog.json。下表为实现入口，不表示每张视图均已逐像素比对；实际验收证据见本目录document-v10-acceptance.md、document-v10-backend-acceptance.md和document-v10-quality-acceptance.md。

| 界面编号 | 文档界面与状态 | 原型视图 | 路由 | 实现文件 |
| --- | --- | ---: | --- | --- |
| 07-01-01 | 文书中心检索 | 2 | /rehab/07/01 | Documents.tsx / document_v10_documents.py |
| 07-01-02 | 文书预览与来源定位 | 2 | /rehab/07/01 | Documents.tsx / document_v10_documents.py |
| 07-01-03 | 新建文书与业务来源 | 1 | /rehab/07/01 | Documents.tsx / document_v10_documents.py |
| 07-01-04 | 知情同意书填写与宣读 | 2 | /rehab/07/01 | Documents.tsx / document_v10_documents.py |
| 07-01-05 | 沟通记录填写 | 1 | /rehab/07/01 | Documents.tsx / document_v10_documents.py |
| 07-01-06 | 疗程结束评价与康复小结 | 2 | /rehab/07/01 | Documents.tsx / document_v10_documents.py |
| 07-01-07 | 文书版本与修订入口 | 1 | /rehab/07/01 | Documents.tsx / document_v10_documents.py |
| 07-01-08 | 跨疗程授权调阅申请 | 1 | /rehab/07/01 | Documents.tsx / document_v10_documents.py |
| 07-02-01 | 待签与归档队列 | 1 | /rehab/07/02 | Signing.tsx、Terminal.tsx / document_v10_signing.py、document_v10_terminal.py |
| 07-02-02 | 签署前文书核对 | 2 | /rehab/07/02 | Signing.tsx、Terminal.tsx / document_v10_signing.py、document_v10_terminal.py |
| 07-02-03 | 本人电子证书签署 | 2 | /rehab/07/02 | Signing.tsx、Terminal.tsx / document_v10_signing.py、document_v10_terminal.py |
| 07-02-04 | 王某本人知情同意签署 | 2 | /rehab/07/02 | Signing.tsx、Terminal.tsx / document_v10_signing.py、document_v10_terminal.py |
| 07-02-05 | 多人签署进度与结果 | 1 | /rehab/07/02 | Signing.tsx、Terminal.tsx / document_v10_signing.py、document_v10_terminal.py |
| 07-02-06 | 签名验证与证据详情 | 2 | /rehab/07/02 | Signing.tsx、Terminal.tsx / document_v10_signing.py、document_v10_terminal.py |
| 07-02-07 | CA失败或结果未知 | 1 | /rehab/07/02 | Signing.tsx、Terminal.tsx / document_v10_signing.py、document_v10_terminal.py |
| 07-02-08 | 已签文书修订申请 | 2 | /rehab/07/02 | Signing.tsx、Terminal.tsx / document_v10_signing.py、document_v10_terminal.py |
| 07-02-09 | 修订差异与重新签署 | 2 | /rehab/07/02 | Signing.tsx、Terminal.tsx / document_v10_signing.py、document_v10_terminal.py |
| 07-02-10 | 归档发送与完整性核对 | 1 | /rehab/07/02 | Signing.tsx、Terminal.tsx / document_v10_signing.py、document_v10_terminal.py |
| 07-02-11 | 归档成功与回执详情 | 1 | /rehab/07/02 | Signing.tsx、Terminal.tsx / document_v10_signing.py、document_v10_terminal.py |
| 07-02-12 | 归档失败核查与重送 | 2 | /rehab/07/02 | Signing.tsx、Terminal.tsx / document_v10_signing.py、document_v10_terminal.py |
| 07-02-13 | 授权查询与文书导出 | 1 | /rehab/07/02 | Signing.tsx、Terminal.tsx / document_v10_signing.py、document_v10_terminal.py |
| 07-02-14 | 王某同意书签署结果 | 1 | /rehab/07/02 | Signing.tsx、Terminal.tsx / document_v10_signing.py、document_v10_terminal.py |
| 07-02-15 | 陈某评估患者确认 | 2 | /rehab/07/02 | Signing.tsx、Terminal.tsx / document_v10_signing.py、document_v10_terminal.py |
| 07-02-16 | 修订版V2本人签署 | 1 | /rehab/07/02 | Signing.tsx、Terminal.tsx / document_v10_signing.py、document_v10_terminal.py |
| 07-02-17 | 导出完成与下载审计 | 1 | /rehab/07/02 | Signing.tsx、Terminal.tsx / document_v10_signing.py、document_v10_terminal.py |
| 07-02-18 | 王某同意书本人签署回执 | 2 | /rehab/07/02 | Signing.tsx、Terminal.tsx / document_v10_signing.py、document_v10_terminal.py |
| 07-02-19 | 陈某评估本人确认回执 | 2 | /rehab/07/02 | Signing.tsx、Terminal.tsx / document_v10_signing.py、document_v10_terminal.py |
| 07-02-20 | 患者签署窗口结束 | 1 | /rehab/07/02 | Signing.tsx、Terminal.tsx / document_v10_signing.py、document_v10_terminal.py |
| 07-02-21 | 临床代理身份与签署范围核验 | 2 | /rehab/07/02 | Signing.tsx、Terminal.tsx / document_v10_signing.py、document_v10_terminal.py |
| 07-02-22 | 王某同意书代理签署 | 2 | /rehab/07/02 | Signing.tsx、Terminal.tsx / document_v10_signing.py、document_v10_terminal.py |
| 07-02-23 | 王某同意书代理签署回执 | 2 | /rehab/07/02 | Signing.tsx、Terminal.tsx / document_v10_signing.py、document_v10_terminal.py |
| 07-03-01 | 康复质控工作台 | 2 | /rehab/07/03 | Quality.tsx / document_v10_quality.py |
| 07-03-02 | 评估时效检查详情 | 1 | /rehab/07/03 | Quality.tsx / document_v10_quality.py |
| 07-03-03 | 医嘱与执行一致性检查 | 1 | /rehab/07/03 | Quality.tsx / document_v10_quality.py |
| 07-03-04 | 中医疗效节点检查 | 1 | /rehab/07/03 | Quality.tsx / document_v10_quality.py |
| 07-03-05 | 缺失文书与签署检查 | 1 | /rehab/07/03 | Quality.tsx / document_v10_quality.py |
| 07-03-06 | 治疗前风险核验追踪 | 1 | /rehab/07/03 | Quality.tsx / document_v10_quality.py |
| 07-03-07 | 运行质控检查与结果预览 | 1 | /rehab/07/03 | Quality.tsx / document_v10_quality.py |
| 07-03-08 | 检查误报复核与排除 | 1 | /rehab/07/03 | Quality.tsx / document_v10_quality.py |
| 07-04-01 | 整改任务清单 | 1 | /rehab/07/04 | Rectification.tsx / document_v10_rectification.py |
| 07-04-02 | 问题分派与责任确认 | 1 | /rehab/07/04 | Rectification.tsx / document_v10_rectification.py |
| 07-04-03 | 整改反馈与证据提交 | 2 | /rehab/07/04 | Rectification.tsx / document_v10_rectification.py |
| 07-04-04 | 整改提交校验失败 | 1 | /rehab/07/04 | Rectification.tsx / document_v10_rectification.py |
| 07-04-05 | 独立复核与证据对照 | 2 | /rehab/07/04 | Rectification.tsx / document_v10_rectification.py |
| 07-04-06 | 复核退回补充 | 1 | /rehab/07/04 | Rectification.tsx / document_v10_rectification.py |
| 07-04-07 | 问题关闭确认 | 2 | /rehab/07/04 | Rectification.tsx / document_v10_rectification.py |
| 07-04-08 | 整改闭环历史 | 1 | /rehab/07/04 | Rectification.tsx / document_v10_rectification.py |
| 07-04-09 | 逾期催办与升级 | 1 | /rehab/07/04 | Rectification.tsx / document_v10_rectification.py |
| 07-05-01 | 指标规则目录 | 1 | /rehab/07/05 | Metrics.tsx / document_v10_metrics.py |
| 07-05-02 | 指标定义与计算口径 | 1 | /rehab/07/05 | Metrics.tsx / document_v10_metrics.py |
| 07-05-03 | 预警触发与责任配置 | 2 | /rehab/07/05 | Metrics.tsx / document_v10_metrics.py |
| 07-05-04 | 规则试算与样本核对 | 1 | /rehab/07/05 | Metrics.tsx / document_v10_metrics.py |
| 07-05-05 | 规则发布申请与版本比较 | 2 | /rehab/07/05 | Metrics.tsx / document_v10_metrics.py |
| 07-05-06 | 质控报表与明细钻取 | 1 | /rehab/07/05 | Metrics.tsx / document_v10_metrics.py |
| 07-05-07 | 规则历史与撤回影响 | 1 | /rehab/07/05 | Metrics.tsx / document_v10_metrics.py |
| 07-05-08 | 评审任务与材料范围 | 2 | /rehab/07/05 | Metrics.tsx / document_v10_metrics.py |
| 07-05-09 | 评审材料校验与缺项 | 1 | /rehab/07/05 | Metrics.tsx / document_v10_metrics.py |
| 07-05-10 | 评审材料包与交付清单 | 2 | /rehab/07/05 | Metrics.tsx / document_v10_metrics.py |
| 07-05-11 | 质控报表分母明细 | 1 | /rehab/07/05 | Metrics.tsx / document_v10_metrics.py |
| 07-05-12 | 独立专业审核与生效决定 | 2 | /rehab/07/05 | Metrics.tsx / document_v10_metrics.py |
