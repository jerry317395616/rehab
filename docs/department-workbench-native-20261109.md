# 科室工作台增量

对应权威功能清单 07.01.05—07.01.08：科室核心指标、近7天趋势、人员周期排名与异常事项。全站380项尚未全部验收。

保持当前 React 19.3.1、Ant Design 6.7.0、ProComponents 3.1.14-2、Umi 4.7.31。业务页面使用官方默认布局和控件，不新增 UI 库、基础控件、主题或自定义样式。

| 业务区域 | 官方组件 | 官方参考 |
| --- | --- | --- |
| 应用与页面 | ProLayout、PageContainer | https://github.com/ant-design/ant-design-pro |
| 机构、科室、统计日、排名周期 | QueryFilter、ProFormSelect、ProFormDatePicker | https://pro-components.antdigital.dev/components/form |
| 核心指标 | ProCard、Statistic、Row、Col、Button | https://ant.design/components/overview-cn/ |
| 患者、任务、异常及排名 | ProTable 原生查询、分页、列配置、密度与刷新 | https://pro-components.antdigital.dev/components/table |
| 近7天柱形趋势 | ProTable + Ant Design Progress | https://ant.design/components/progress-cn/ |
| 原始记录及完成事实 | Drawer、ProDescriptions、ProTable | https://pro-components.antdigital.dev/components/descriptions |
| 概览报表 | ModalForm、ProFormCheckbox、原请求恢复、原生下载 | https://pro-components.antdigital.dev/components/form |

趋势通过官方 Progress 展示各日数值相对同指标7天峰值的柱长，不使用自绘 SVG、Canvas 或资源时间轴。原有治疗资源排程入口仍由真实预约和设备工单承接。

一次统计查询采用相同机构、科室、日期与截止时点。页面在这批真实授权数据上使用 ProTable 的原生筛选与分页，切换页签不反复获取整套临床来源；刷新按钮重新查询。详情与办理入口仍重新验证原记录权限和版本。

评估完成量按实际 submitted_by/submitted_at 归属，不能用后续分配人冒充完成人。人员排名沿用 V13-绩效归属-1，按当日、近7天或近30天切换；评估份数、治疗折算次与护理完成次分别排序。截止之后的真实提交不进入本次窗口，治疗使用原实际结束记录及已审核归属，不把安排量当成完成量。

异常分区包含原截止时间已过的未关闭评估、治疗和护理任务，医嘱待签收/待医院签章，以及尚未开始但被原设备停机影响的预约。医嘱没有原生截止时间时留空，不伪造超时期限。来源不可用时显示不可用和原因，不填0。汇总岗位不返回患者、任务或人员完成明细。

原任务可读而旧关联医嘱或就诊不可展开时，保留任务和统计数量，完整投影标明上下文待核对，不提供临床办理权限。详情仍重新校验原关联权限。设备影响查询使用非加锁读取，实际办理保留原加锁校验；概览报表复核同一列表投影，避免重复展开全部患者明细。

在治患者为当前仍有效、日期覆盖所选日的疗程与有效医嘱，按患者去重；不宣称它是过去某日的冻结住院人口快照。住院须对应患者当前入院记录，门诊优先最新有效疗程，档案跳转保留就诊与疗程标识。

`REHAB_DEMO_DEPARTMENT_20261109_V1` 仅属于“【演示】康复业务中心”，保留原患者、评估、执行、费用和签名历史。新增60位虚拟医师、60位虚拟治疗师及240个自定义0至1软件评估任务，其中120份通过原接口实际提交；60份待临床签收医嘱保留未签章状态。仍有次数的原演示计划可安排剩余时段；已用满时，通过原生临床确认及既有本地软件签署建立独立演示医嘱和治疗计划，不扩充旧签署医嘱的次数。真实预约接口安排60个未开始预约，登记60个独立虚拟设备的软件停机工单，不产生新治疗执行或费用。本地软件验证只使用既有逐人登记的虚构患者、演示账号和私有密钥，不配置或声称接通医院CA/HIS。

不会为形成趋势改历史日期、补写完成事实或放宽医院CA/HIS验证。报表沿原截止和来源摘要保存；来源变化要求刷新，结果不明时查询同一持久请求。
