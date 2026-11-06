import spec from '../../../rehab/specialty_v14_catalog.json';
import type { Row } from '../services/types';

export type SpecialtyView = {
  title: string;
  mode: string;
  panel: string;
  columns: string[];
  tabs: string[];
  fields: { label: string; type: string; key?: string }[];
  actions: { label: string; target: string }[];
  reference: string;
};
export const views = spec.views as Record<string, SpecialtyView>;

const tcm = { '针灸': '02', '推拿': '05', '拔罐': '06', '其他': '13' };
export function taskView(menu: string, row: Row) {
  if (menu === '01') return Object.entries(tcm).find(([name]) => row.category_name?.includes(name))?.[1] || '13';
  if (menu === '02') return ({ PT: '02', Hand: '04', OT: '05' } as Row)[row.domain] || '02';
  if (menu === '03') return ({ Speech: '02', TonguePressure: '03', Swallowing: '05' } as Row)[row.domain] || '02';
  if (menu === '04' && row.kind === 'CGAReassessment') return '09';
  if (menu === '04' && row.collaboration_only) return '08';
  if (menu === '06' && row.kind === 'Subject') return '03';
  return ({ '04': '03', '05': '02', '06': '02' } as Row)[menu];
}

const labels: Record<string, string> = {
  Draft: '草稿', Submitted: '待审核', Published: '已启用', Active: '有效', Withdrawn: '已撤回',
  Superseded: '已替换', Suspended: '已封存', Enrolled: '已登记', Prepared: '准备中', Capturing: '正在采集',
  Running: '进行中', Stopped: '已结束', Interrupted: '已中断', Scheduled: '已排程',
  Accepted: '已接单', Completed: '已完成', Pending: '待补充', Unable: '无法评估',
  'In Progress': '办理中', PendingReview: '待专业审批', PendingTechnical: '待技术核验',
  Approved: '已批准', Rejected: '已拒绝', Ready: '待签署', Reviewed: '已复核',
  Quarantined: '已隔离', 'Not Configured': '未配置', Configured: '已配置', Unknown: '待核对',
  Passed: '已通过', Blocked: '未通过', Recorded: '已记录', Assigned: '待接收',
  Received: '已接收', Restricted: '权限受限', Authorized: '已确认', Cancelled: '已取消', PendingAssessment: '待评估',
  PT: '运动训练', Hand: '手功能', OT: 'OT活动', Speech: '言语活动', TonguePressure: '舌压评估',
  Swallowing: '吞咽训练', VR: 'VR认知训练', CGA: '老年综合评估',
};

export const hasStatusLabel = (value: unknown) => typeof value === 'string' && Object.hasOwn(labels, value);

export const label = (value: unknown) => {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'boolean') return value ? '是' : '否';
  return labels[String(value)] || String(value);
};

export const inputKeys: Record<string, string> = {
  '执行前确认': 'confirmed', '本人核对': 'confirmed', '本人确认': 'confirmed',
  '执行确认': 'confirmed', '准备确认': 'confirmed', '处方核对': 'confirmed',
  '专业确认': 'confirmed', '签署前确认': 'confirmed',
  '提交确认': 'confirmed', '本次开始确认': 'confirmed', '确认理解': 'confirmed',
  '开始确认': 'confirmed', '申请确认': 'confirmed', '登记确认': 'confirmed',
  '记录确认': 'confirmed', '本人复核': 'confirmed', '配置确认': 'confirmed',
  '复核确认': 'confirmed', '时钟核对': 'confirmed', '申请用途': 'purpose',
  '项目名称': 'title', '研究目的': 'purpose', '采集方案': 'protocol', '批准文件': 'proof',
  '开始时间': 'actual_start', '实际开始': 'actual_start', '结束时间': 'actual_end', '实际结束': 'actual_end',
  '患者反应': 'reaction', '实际表现': 'result', '活动结果': 'result', '任务完成情况': 'result',
  '提示方式': 'cue', '帮助程度': 'assistance', '目标与下次侧重点': 'next',
  '活动模板': 'method', '训练模式': 'method', '训练侧别': 'cue',
  '观察时间': 'observed_at', '事件时间': 'occurred_at', '发生时间': 'occurred_at',
  '疼痛评估状态': 'pain_state', '体征引用': 'vital',
  '撤回时间': 'occurred_at', '事件类型': 'event', '事件类别': 'event', '备注说明': 'note',
  '患者描述': 'reaction', '已实施措施': 'handling', '通知对象': 'receiver',
  '原因与安排': 'arrangement', '原因为何': 'reason', '处理说明': 'reason', '说明': 'note',
  '计划截止': 'due', '整体复评日期': 'due', '认知复评时间': 'due',
  '计划说明': 'note', '筛查说明': 'note', '确认原因': 'reason', '退出原因': 'reason', '现场观察': 'note',
  '复核结论': 'conclusion', '结论说明': 'conclusion', '用途': 'purpose', '接收范围': 'recipient', '使用期限': 'expires_at',
  '算法版本': 'algorithm', '配置版本': 'configuration', '分析用途': 'purpose',
  '异常说明': 'reason', '人工选择': 'difficulty', '认知状态': 'state', '无法评估原因': 'note',
};

export const fieldKey = (title: string) => inputKeys[title] || title;

export type ActionPlan = { command?: string; record?: string; detail?: string; special?: string };
const plan: Record<string, ActionPlan> = {
  '0102|选择穴位': { command: 'tcm_preflight' },
  '0102|通用执行': { command: 'tcm_preflight' },
  '0103|确认选穴': { command: 'tcm_points' },
  '0103|切换耳穴': { special: 'ear' },
  '0104|保存草稿': { command: 'tcm_save' },
  '0104|提交核对': { command: 'tcm_save' },
  '0105|保存并进入执行核对': { command: 'tcm_save' },
  '0106|保存并进入执行核对': { command: 'tcm_save' },
  '0107|提交核对': { command: 'tcm_observe' },
  '0108|提交事件': { command: 'clinical_interrupt' },
  '0109|暂存': { command: 'tcm_evaluate' },
  '0109|完整填写后提交': { command: 'tcm_evaluate' },
  '0202|开始数据采集': { command: 'clinical_capture_prepare', special: 'capture' },
  '0203|结束采集': { command: 'capture_stop', record: 'ClinicalSession' },
  '0204|保存并进入执行': { command: 'activity_save' },
  '0205|保存OT记录': { command: 'activity_save' },
  '0207|确认记录': { command: 'clinical_report', record: 'ClinicalSession' },
  '0302|保存记录': { command: 'activity_save' },
  '0303|采集波形': { command: 'clinical_capture_prepare', special: 'capture' },
  '0304|结束采集': { command: 'capture_stop', record: 'ClinicalSession' },
  '0305|进入训练监测': { command: 'clinical_capture_prepare', special: 'capture' },
  '0306|结束并核对': { command: 'capture_stop', record: 'ClinicalSession' },
  '0307|确认关联': { command: 'clinical_report', record: 'ClinicalSession' },
  '0310|预览评估报告': { command: 'clinical_report', record: 'ClinicalSession' },
  '0402|创建维度任务': { command: 'cga_assign' },
  '0404|发送协作任务': { command: 'cga_intervention', record: 'CGA' },
  '0404|暂存': { command: 'cga_dimension', record: 'CGA' },
  '0405|保存维度': { command: 'cga_dimension', record: 'CGA' },
  '0407|确认分派': { command: 'cga_intervention', record: 'CGA' },
  '0409|保存复评计划': { command: 'cga_reassess', record: 'CGA' },
  '0502|通过并选场景': { command: 'vr_screening' },
  '0503|保存并通知医师': { command: 'vr_screening' },
  '0504|治疗师确认开始': { command: 'vr_start', record: 'VRSession' },
  '0504|预览任务指引': { special: 'terminal', record: 'VRSession' },
  '0507|确认调整': { command: 'vr_adjust', record: 'VRSession' },
  '0508|保存退出记录': { command: 'vr_stop', record: 'VRSession' },
  '0509|生成效果报告': { command: 'clinical_report', record: 'VRSession' },
  '0602|保存项目': { command: 'project_save' },
  '0603|核验并启用': { command: 'consent_activate', record: 'Consent' },
  '0605|开始采集': { command: 'research_prepare', special: 'capture' },
  '0606|结束并回放': { command: 'capture_stop', record: 'ResearchSession' },
  '0607|保存事件': { command: 'research_annotate', record: 'ResearchSession' },
  '0609|提交授权申请': { command: 'control_request', record: 'ResearchSession' },
  '0610|运行分析': { command: 'research_analyze', record: 'ResearchSession' },
  '0612|提交导出审批': { command: 'export_request', record: 'ResearchSession' },
  '0613|确认撤回': { command: 'consent_withdraw', record: 'Consent' },
  '0614|保存异常并复核': { command: 'research_quality', record: 'ResearchSession' },
  '0615|刷新本人申请': { special: 'reload' },
  '0616|刷新本人申请': { special: 'reload' },
};

export const actionPlan = (menu: string, state: string, name: string) => plan[`${menu}${state}|${name}`] || {};
