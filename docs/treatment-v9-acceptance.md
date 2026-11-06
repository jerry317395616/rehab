# V9 治疗管理实施与验收索引

范围：用户提供的《康复系统完整功能说明V9.docx》04 治疗管理及其技术、交互附录。
源文件 SHA-256：`81cc70bd9e3cd3f6bf9cc07bb03525b7f8c537d4244e4e1c13f53b01ee6f53a2`。

72 个业务状态、120 个原型视图整合为六个工作台和业务抽屉、移动及终端页面。此数量是原文需求索引，不是 120 个独立菜单，也不表示执行了 120 次独立自动验收。原文要求和原型引用保存在 `rehab/treatment_v9_catalog.json` 及前端镜像。

## 入口与实现

Frappe 保留登录、会话与 Desk 康复系统入口；治疗管理使用 Ant Design Pro。全部源代码、文档、私有模型、业务适配、打包资源和部署工具位于 rehab 应用，不修改 Frappe、ERPNext、Healthcare、HR 或其他站点。

|入口|工作台|主要业务|
|---|---|---|
|`/rehab/04/01`|治疗排程|治疗师/患者/治疗组/资源日历、拖动形成待确认草案、智能候选、未排原因、手工与周期安排、硬冲突与替代时段、批量改约、逐项回执、暂停恢复衔接、出院停嘱事件、个人偏好、门诊当日|
|`/rehab/04/02`|签到候诊|人工身份核对、实际到达与离线补登记、同预约去重、叫号/再次呼叫/到场、过号重排、取消及恢复到达、历史留痕|
|`/rehab/04/03`|治疗工作站|本人领取、身份及风险二次核对、真正开始与结束、过程观察、实际量与患者反应、独立签署/归档/费用状态、跨日补录、床旁布局、加密草稿与冲突合并|
|`/rehab/04/04`|交接与异常|单次及限定长期范围转派、本人接收或拒绝、责任时间轴、独立中断草稿、实际中断与部分执行量、专业复核、关联补做、改约取消和暂停恢复衔接|
|`/rehab/04/05`|护理工作站|责任任务、医嘱逐项核对、护理协同评估衔接、治疗前后观察、独立风险交接、本人接收及专业处理、原护士复看、私有条码打印、分业务身份工作量|
|`/rehab/04/06`|执行记录|实际或录入日期台账、患者/项目/执行人检索、原执行与时间链、未完成原因下钻、独立补记修订及复核、原版持续保留、证据查询、字段及范围确认的私有导出|
|`/rehab/checkin-terminal`|自助签到终端|专用终端身份、短期签名就诊码、本人/代办明确核对、重复原号、45 秒清屏、离线阻止成功提示、人工求助独立回执|
|`/rehab/waiting-display`|候诊大屏|只读授权范围内的脱敏排队号、姓名和地点，连接失败隐藏旧内容|
|`/rehab/my-visit`|患者移动页|本人当天计划、单任务单终端限时照护者授权及撤回、照护者自己的门户身份与单独短期码|

## 业务边界

- 患者、就诊、疗程、医嘱、预约及真实执行分别关联。所选疗程的列表不混入同患者其他疗程；已发生执行及出院历史不删除。
- 候选计算不占资源；提交用原生排程校验和锁，硬冲突不能用说明绕过。批量独立逐行保存；若原生并发处理已回滚整笔，则整笔返回失败，不能保留虚假的成功回执。
- 签到只登记行政到达，不替代治疗前核验、开始执行、患者签名或收费。照护者授权只适用于到达，不赋予患者病历、治疗确认或签署权。
- 治疗结束同事务登记基于实际量的本地费用核对意图，保持未计费、未发送 HIS；中断单独待专业核对。此对象不替代发票、医院价格或 HIS 回执。
- HIS、CA、医院正式病历归档厂商尚未确定。界面明确显示未接通、待本人签署或证据待核实；未签章医嘱仍被原生开始与计费门禁阻断。内部审核、手写采集、冻结版本不冒充正式验签。
- 补录及补记保留原发生时间、录入时间、复核时间和原版本；独立审核人只获得该待办明确来源的调阅范围。修订实际量进入费用核对，不覆盖原执行或已入账流水。
- 五个私有模型由受控 API 操作，事件及请求回执只追加。文件必须私有、不能改挂或复制无保护入口；每次下载重新核验患者、就诊、来源、本人及输出权限，并核对原始字节摘要。

## 验证方法

本地执行前端类型检查、Biome、生产构建、前端合约测试、全量 Python 单元测试。真实 Frappe 集成与 Playwright 只在隔离测试站 `test_rehab_outday_20261101` 运行，使用明确标记的合成演示数据，关闭调度及邮件；不向生产导入测试账号或模拟签章。

|脚本|实际验证内容|
|---|---|
|`tools/treatment_v9_qa_schedule_nursing.py`|排程读取和失败逐项回执、签到状态流、护理观察冻结、指定接收人交接、打印及拒权|
|`tools/treatment_v9_qa_schedule_success.py`|真实手工/周期/智能保存、部分失败、改约影响与通知、并发争用、不同疗程筛选|
|`tools/treatment_v9_qa_transfer.py`|单次与长期转派、本人接收、拒绝保留原责任、不可用任务阻断与明确缩窄范围|
|`tools/treatment_v9_qa_execution_records.py`|真正 CA 缺失拒绝、隔离进程模拟签署来源下的原生开始链、真实结束/中断、费用意图、补录修订与独立复核、私有 CSV 字节与权限|
|`tools/treatment_v9_qa_patient.py`|不同身份的真实 HTTP、患者明确授权、照护者短期码、终端行政到达、错误范围/撤回/禁用/改约拒绝、求助幂等及接口隔离|
|`tools/treatment_v9_qa_browser.js`|六工作台 1920/1366 布局、真实排程表单、签到流、护理观察及多岗位交接、条码输出及拒权|
|`tools/treatment_v9_patient_browser.cjs`|患者移动页、照护者身份及就诊码、终端扫码/超时/离线、脱敏候诊屏|
|`tools/treatment_v9_browser_clinical.cjs`|执行/交接/台账详情与真实预览、390 宽度床旁页面，原临床事实与修订版本不变|
|`tools/treatment_v9_qa_export_integrity.py`|普通受限治疗师的 CSV 与护理 HTML 原始字节、私有来源、下载完整性与拒权|
|`tools/treatment_v9_browser_regression.cjs`|原患者中心五工作台与诊疗评估六工作台的只读回归|
|`tools/clinical_v8_browser_regression.cjs`|原诊疗私有 PDF、访客拒权、系统管理七菜单及既有证据下载回归|

开始链的阳性自动测试使用仅进程内、仅独立演示医嘱的模拟 CA 来源，并另测真实未验签拒绝；数据库签章字段始终未验签。测试时钟仅用于可重复的合成已发生时段。这些结果不是医院真实 CA、HIS 或临床安全验收。

### 已完成的验收结果（2026-11-06）

|范围|结果|
|---|---|
|本地 Python 全量测试|共 1,718 项，1,714 项通过、4 项既有外部条件测试跳过|
|前端|TypeScript、Biome、生产构建通过；3 项既有合约测试通过|
|排程、签到、护理集成|45/45 通过|
|实际成功排程、周期、智能、并发与疗程隔离|35/35 通过|
|实际单次及长期转派|20/20 通过|
|执行、中断、补录、修订、费用意图与来源权限|101/101 通过|
|CSV 与护理 HTML 原始字节和私有下载|18/18 通过|
|患者、照护者和终端接口|48 项独立 HTTP、身份、来源及权限断言通过；脚本另记 1 个浏览器套件汇总，不重复计数|
|患者移动页、自助终端及脱敏大屏|9/9 浏览器检查通过，包括真实分页、授权预览、同一队列、独立短期码、扫码、45 秒清屏、离线与隐私|
|六工作台真实浏览器操作|20 项独立检查通过；重复执行的 2 项护理复测不重复计数|
|治疗、交接、台账及床旁浏览器详情|12/12 通过；真实姓名、医嘱状态与版本时间的 API 和页面断言通过，四张宽屏截图已人工复看|
|既有患者中心、诊疗评估页面|11/11 只读浏览器检查通过|
|既有诊疗 PDF、系统管理与访客权限|11 项回归通过|
|权限快照与失败恢复|7 项隔离模拟校验通过：原时间保存、不可覆盖、增删改恢复、原状无写、维护态、摘要及数据库限制|

患者分页、本人读取代办行政到达和授权表单已在最终候选复测通过。浏览器核对无 JavaScript 运行错误。各测试使用同一隔离测试站，分项之间可能包含共同的权限与状态检查，不将这些数字相加作为独立需求数量。

## 发布

`tools/treatment_v9_release.py` 在现行 V8 基线之上备份数据库和文件并核验摘要，仅更新康复服务；`tools/treatment_v9_site.py` 只增加五个私有模型及索引，提交前验证医院自定义权限摘要不变。私有快照保存完整原权限，失败时先按原标识恢复并核验；恢复失败保持维护状态。发布后核验 Frappe 登录、27 个登录后深层入口、静态资源摘要及访客拒权。若已录入新业务，回退只切回原生 Desk，保留新后端约束和全量历史。

## 原型状态与实现文件

以下是原型映射；实际测试结果以专用 QA 结果及发布日志为准。

|V9 状态|名称|前端|业务服务|原型数|
|---|---|---|---|---|
|04-01-01|治疗师资源日历|`frontend/src/treatment/Schedule.tsx`|`rehab/treatment_v9_schedule.py`|1|
|04-01-02|患者时间轴与风险提示|`frontend/src/treatment/Schedule.tsx`|`rehab/treatment_v9_schedule.py`|1|
|04-01-03|治疗组负荷与团队派工|`frontend/src/treatment/Schedule.tsx`|`rehab/treatment_v9_schedule.py`|2|
|04-01-04|场地与设备资源视图|`frontend/src/treatment/Schedule.tsx`|`rehab/treatment_v9_schedule.py`|1|
|04-01-05|智能排程参数与任务选择|`frontend/src/treatment/Schedule.tsx`|`rehab/treatment_v9_schedule.py`|2|
|04-01-06|候选排程与未排原因|`frontend/src/treatment/Schedule.tsx`|`rehab/treatment_v9_schedule.py`|1|
|04-01-07|手工预约与周期安排|`frontend/src/treatment/Schedule.tsx`|`rehab/treatment_v9_schedule.py`|2|
|04-01-08|强冲突阻断与替代时段|`frontend/src/treatment/Schedule.tsx`|`rehab/treatment_v9_schedule.py`|2|
|04-01-09|可说明调整的负荷提示|`frontend/src/treatment/Schedule.tsx`|`rehab/treatment_v9_schedule.py`|2|
|04-01-10|批量改约与停机影响预览|`frontend/src/treatment/Schedule.tsx`|`rehab/treatment_v9_schedule.py`|2|
|04-01-11|预约保存结果与通知回执|`frontend/src/treatment/Schedule.tsx`|`rehab/treatment_v9_schedule.py`|1|
|04-01-12|指定范围暂停与恢复安排|`frontend/src/treatment/Schedule.tsx`|`rehab/treatment_v9_schedule.py`|1|
|04-01-13|患者出院与停嘱事件处理|`frontend/src/treatment/Schedule.tsx`|`rehab/treatment_v9_schedule.py`|1|
|04-01-14|个人排程视窗与默认条件|`frontend/src/treatment/Schedule.tsx`|`rehab/treatment_v9_schedule.py`|1|
|04-01-15|门诊当日接诊与治疗安排|`frontend/src/treatment/Schedule.tsx`|`rehab/treatment_v9_schedule.py`|2|
|04-02-01|签到候诊总队列|`frontend/src/treatment/Checkin.tsx`|`rehab/treatment_v9_checkin.py`|1|
|04-02-02|自助签到终端欢迎与扫码|`frontend/src/treatment/Checkin.tsx`|`rehab/treatment_v9_checkin.py`|1|
|04-02-03|扫码后预约匹配确认|`frontend/src/treatment/Checkin.tsx`|`rehab/treatment_v9_checkin.py`|2|
|04-02-04|签到成功与候诊指引|`frontend/src/treatment/Checkin.tsx`|`rehab/treatment_v9_checkin.py`|2|
|04-02-05|重复扫码的既有签到反馈|`frontend/src/treatment/Checkin.tsx`|`rehab/treatment_v9_checkin.py`|2|
|04-02-06|无当日预约或预约已失效|`frontend/src/treatment/Checkin.tsx`|`rehab/treatment_v9_checkin.py`|2|
|04-02-07|人工签到与身份核验登记|`frontend/src/treatment/Checkin.tsx`|`rehab/treatment_v9_checkin.py`|1|
|04-02-08|终端离线与补登记核对|`frontend/src/treatment/Checkin.tsx`|`rehab/treatment_v9_checkin.py`|2|
|04-02-09|叫号与到场确认|`frontend/src/treatment/Checkin.tsx`|`rehab/treatment_v9_checkin.py`|2|
|04-02-10|过号重排与取消到达|`frontend/src/treatment/Checkin.tsx`|`rehab/treatment_v9_checkin.py`|1|
|04-02-11|候诊大屏脱敏展示|`frontend/src/treatment/Checkin.tsx`|`rehab/treatment_v9_checkin.py`|2|
|04-02-12|患者移动就诊码与当天计划|`frontend/src/treatment/Checkin.tsx`|`rehab/treatment_v9_checkin.py`|2|
|04-02-13|自助终端人工协助与处理指引|`frontend/src/treatment/Checkin.tsx`|`rehab/treatment_v9_checkin.py`|1|
|04-03-01|我的治疗任务工作区|`frontend/src/treatment/Treatment.tsx`|`rehab/treatment_v9_execution.py`|1|
|04-03-02|任务领取与责任确认|`frontend/src/treatment/Treatment.tsx`|`rehab/treatment_v9_execution.py`|1|
|04-03-03|治疗前患者任务二次核对|`frontend/src/treatment/Treatment.tsx`|`rehab/treatment_v9_execution.py`|1|
|04-03-04|扫码身份不一致的阻断|`frontend/src/treatment/Treatment.tsx`|`rehab/treatment_v9_execution.py`|2|
|04-03-05|风险注意事项与授权确认|`frontend/src/treatment/Treatment.tsx`|`rehab/treatment_v9_execution.py`|2|
|04-03-06|开始治疗与实际开始时间|`frontend/src/treatment/Treatment.tsx`|`rehab/treatment_v9_execution.py`|1|
|04-03-07|治疗进行中与观察记录|`frontend/src/treatment/Treatment.tsx`|`rehab/treatment_v9_execution.py`|2|
|04-03-08|实际结束执行量与患者反应|`frontend/src/treatment/Treatment.tsx`|`rehab/treatment_v9_execution.py`|2|
|04-03-09|执行记录缺项与时间错误|`frontend/src/treatment/Treatment.tsx`|`rehab/treatment_v9_execution.py`|1|
|04-03-10|治疗师签名与患者确认|`frontend/src/treatment/Treatment.tsx`|`rehab/treatment_v9_execution.py`|2|
|04-03-11|执行完成与费用独立状态|`frontend/src/treatment/Treatment.tsx`|`rehab/treatment_v9_execution.py`|2|
|04-03-12|未完成原因与临床交接|`frontend/src/treatment/Treatment.tsx`|`rehab/treatment_v9_execution.py`|1|
|04-03-13|移动床旁执行核验|`frontend/src/treatment/Treatment.tsx`|`rehab/treatment_v9_execution.py`|2|
|04-03-14|跨日补录与实际时间说明|`frontend/src/treatment/Treatment.tsx`|`rehab/treatment_v9_execution.py`|1|
|04-03-15|重复提交与网络恢复结果核对|`frontend/src/treatment/Treatment.tsx`|`rehab/treatment_v9_execution.py`|2|
|04-03-16|移动床旁治疗进行中|`frontend/src/treatment/Treatment.tsx`|`rehab/treatment_v9_execution.py`|2|
|04-03-17|移动床旁结束与签名提交|`frontend/src/treatment/Treatment.tsx`|`rehab/treatment_v9_execution.py`|2|
|04-03-18|床旁离线草稿与联网核对|`frontend/src/treatment/Treatment.tsx`|`rehab/treatment_v9_execution.py`|2|
|04-04-01|交接与异常处理队列|`frontend/src/treatment/Handover.tsx`|`rehab/treatment_v9_handover.py`|2|
|04-04-02|单次任务转派申请|`frontend/src/treatment/Handover.tsx`|`rehab/treatment_v9_handover.py`|2|
|04-04-03|长期转派范围与未来任务预览|`frontend/src/treatment/Handover.tsx`|`rehab/treatment_v9_handover.py`|2|
|04-04-04|接收交接与责任确认|`frontend/src/treatment/Handover.tsx`|`rehab/treatment_v9_handover.py`|2|
|04-04-05|拒绝交接与重新分派|`frontend/src/treatment/Handover.tsx`|`rehab/treatment_v9_handover.py`|1|
|04-04-06|执行中断与已发生事实登记|`frontend/src/treatment/Handover.tsx`|`rehab/treatment_v9_handover.py`|1|
|04-04-07|中断复核与补做任务建立|`frontend/src/treatment/Handover.tsx`|`rehab/treatment_v9_handover.py`|2|
|04-04-08|改约与取消的影响确认|`frontend/src/treatment/Handover.tsx`|`rehab/treatment_v9_handover.py`|2|
|04-04-09|取消确认与暂停恢复处理|`frontend/src/treatment/Handover.tsx`|`rehab/treatment_v9_handover.py`|2|
|04-04-10|交接处理结果与责任时间轴|`frontend/src/treatment/Handover.tsx`|`rehab/treatment_v9_handover.py`|2|
|04-05-01|护理责任任务与医嘱核对|`frontend/src/treatment/Nursing.tsx`|`rehab/treatment_v9_nursing.py`|1|
|04-05-02|护理医嘱逐项核对|`frontend/src/treatment/Nursing.tsx`|`rehab/treatment_v9_nursing.py`|2|
|04-05-03|护理核对完成与独立责任记录|`frontend/src/treatment/Nursing.tsx`|`rehab/treatment_v9_nursing.py`|2|
|04-05-04|护理条码单据预览与打印|`frontend/src/treatment/Nursing.tsx`|`rehab/treatment_v9_nursing.py`|2|
|04-05-05|护理协同评估题项|`frontend/src/treatment/Nursing.tsx`|`rehab/treatment_v9_nursing.py`|2|
|04-05-06|治疗前后护理观察|`frontend/src/treatment/Nursing.tsx`|`rehab/treatment_v9_nursing.py`|2|
|04-05-07|护理风险交接与接收人选择|`frontend/src/treatment/Nursing.tsx`|`rehab/treatment_v9_nursing.py`|2|
|04-05-08|护理交接回执与处理结果|`frontend/src/treatment/Nursing.tsx`|`rehab/treatment_v9_nursing.py`|2|
|04-05-09|护理与治疗工作量分开核对|`frontend/src/treatment/Nursing.tsx`|`rehab/treatment_v9_nursing.py`|2|
|04-06-01|执行台账检索|`frontend/src/treatment/Records.tsx`|`rehab/treatment_v9_records.py`|1|
|04-06-02|单次执行完整详情|`frontend/src/treatment/Records.tsx`|`rehab/treatment_v9_records.py`|2|
|04-06-03|全流程时间与补录时间对照|`frontend/src/treatment/Records.tsx`|`rehab/treatment_v9_records.py`|2|
|04-06-04|未完成原因统计与明细下钻|`frontend/src/treatment/Records.tsx`|`rehab/treatment_v9_records.py`|2|
|04-06-05|已签执行文书补记与修订|`frontend/src/treatment/Records.tsx`|`rehab/treatment_v9_records.py`|2|
|04-06-06|执行签署归档费用证据链|`frontend/src/treatment/Records.tsx`|`rehab/treatment_v9_records.py`|2|
|04-06-07|执行台账导出范围与字段确认|`frontend/src/treatment/Records.tsx`|`rehab/treatment_v9_records.py`|2|
