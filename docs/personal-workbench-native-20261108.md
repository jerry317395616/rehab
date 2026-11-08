# 个人责任工作台增量（2026-11-08）

依据权威 HTML 的 07.01.01、07.01.02、07.01.03、07.01.04、07.01.09、07.01.10，重构“我的工作台”。这不是对完整 07 组或全部 380 项功能的完成声明；科室工作台、消息中心的既有页面及完整异常任务覆盖仍需继续验收。

## 官方组件对应

实际依赖保持 Ant Design 6.7.0、ProComponents 3.1.14-2、Umi 4.7.31、React 19.3.1，不升级主要版本。

| 业务区域 | 官方组件 | 参考 |
| --- | --- | --- |
| 应用导航与页面 | ProLayout、PageContainer | [Ant Design Pro](https://github.com/ant-design/ant-design-pro) |
| 岗位、日期、机构与科室 | QueryFilter、ProFormSelect、ProFormDatePicker | [ProForm](https://pro-components.antdigital.dev/components/form) |
| 待办、逾期、台账、患者、交接、提醒及个人效能 | ProTable 的内置搜索、服务端分页、标签工具栏 | [ProTable](https://pro-components.antdigital.dev/components/table) |
| 原任务、轨迹、交接及送达回执 | Drawer、ProDescriptions、ProTable、Tag | [Ant Design](https://ant.design/components/overview-cn/) |
| 转交、接收、阅读与岗位设置 | ModalForm、ProFormList、ProFormCheckbox.Group | [ProForm](https://pro-components.antdigital.dev/components/form) |
| 结果、错误及原请求恢复 | message、Alert、Button、Result、Skeleton | [Ant Design](https://ant.design/components/overview-cn/) |

只组合官方组件，没有新增基础控件、第三方 UI 库、控件皮肤或自定义样式。个人页面不再依赖旧工作台的 Frame/Grid/Cards 样式，科室及消息页继续使用既有独立入口。

## 实际业务

- 本人待办包含当前及以前未关闭的真实任务；原日期持续保留。工作台账包含已完成任务，逾期事项单独查询，不能把历史待办改日期伪装为当天。
- 治疗、护理及评估仍由原生任务控制。临床审核员新增其本人指定的 Pending Review 医嘱来源；不为医嘱捏造截止时间。进入办理前重核原任务、责任人、岗位、版本与当前就诊，医嘱进入对应 order 链接。
- 患者档案跳转携带患者、就诊和疗程。床旁入口须核对当前住院及疗程，临床医嘱签收不使用床旁评分按钮。
- 转交申请不提前改变责任人，只有指定接收人可确认。接收后更新原生任务的实际 assigned_to，冻结原评分和进度，保留交接轨迹。旧责任人不能继续办理。
- 个人效能复用 operations_v13_metrics.workload，以实际提交/结束日期归期；不将到期日的任务数量冒充实际工作量。仅返回本人的明细与归属数据。
- 岗位角色和接收资格读取当前启用角色，撤回不能依赖旧角色缓存继续办理。
- 布局顺序和收起项作用于实际显示，默认机构、科室与日期作用于重新打开页面，默认排序作用于真实队列。责任任务和未完成事项不可隐藏。
- 写入使用既有持久请求回执及原生校验，结果不明时保留当前表单、阻止重复办理并查询同一请求。恢复回执会重查当前对象与访问范围。
- 各列表按需读取原生来源，不为打开一个任务清单同时读取全部患者、消息和交接；首屏不重复刷新同一队列。

## 数据和边界

日期专属数据集 `REHAB_DEMO_PERSONAL_20261108_V1` 仅属于“【演示】康复业务中心”。复用原有 60 位虚拟患者，保留其既有住院、门诊、评估和费用历史；20 位门诊患者另建当天的教学接诊，40 位住院患者继续绑定其真实当前演示住院。

240 个核心评估任务覆盖 60 个待评分、60 个已完成、60 个待交接及 60 个接收人本人待办，另设 1 个浏览器交接用任务。60 份已提交软件记录保留 0 分及 Not Connected 签章状态。60 个待临床签收医嘱、60 项交接与对应院内演示提醒实际入库。只有虚构系统账号接收站内提醒，不发送短信、邮件或其他对外通知，不生成治疗执行、费用或医院 CA 验签。

`demo_personal_workspace_seed.py` 只接受精确的隔离测试库，或正式站显式 `--apply`。`demo_personal_workspace_verify.py` 按实际医师、接收人和审核员账号读取各自的队列，逐个检查核心任务、完成结果、责任归属及原管理员任务保留情况，不能只用管理员全站总数作证。

仍待完整覆盖：审核之外的全部异常事项来源、每种治疗/护理/床旁分支的 50 组场景，以及科室工作台与消息中心的原生页面改造。没有任务的岗位、日期或状态应明确显示真实空状态，不得借用其他人的任务填充。
