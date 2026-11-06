import type { Row } from '../services/types';
import type { SpecialtyView } from './contract';

const dimensions = { frailty: '衰弱', fall: '跌倒', sarcopenia: '肌少症', nutrition: '营养', cognition: '认知', pain: '疼痛' };
export const choices = (items: Row[] = []) => items.map((item) => ({
  value: String(item.name), label: String(item.title || item.label || item.name),
}));
const literals = (items: string[]) => items.map((item) => ({ value: item, label: item }));

export function optionsFor(options: Row, task: Row, detail: Row) {
  const settings = options.configuration || [];
  const configs = (kind: string) => choices(settings.filter((row: Row) => row.kind === kind));
  const records = [...(task.records || []), ...(detail.children || [])];
  return {
    company: choices(options.companies), device: configs('DeviceConfiguration'), bundle: configs('CGABundle'),
    scene: configs('VRScene'), rule: configs('VRScreeningRule'), screening: choices(records.filter((r) => r.kind === 'VRScreening' && r.status === 'Passed')),
    method: literals(task.configuration?.content?.methods || []),
    mode: literals([...new Set<string>(settings.flatMap((row: Row) => row.content?.modes || []))]),
    difficulty: literals([...new Set<string>(settings.flatMap((row: Row) => row.content?.difficulties || []))]),
    scope: [{ label: '整体复评', value: 'Overall' }, { label: '认知专项复评', value: 'Cognition' }],
    dimension: Object.entries(dimensions).map(([value, label]) => ({ value, label })),
    role: literals(['Rehab Nutritionist', 'Rehab Nurse', 'Rehab Therapist', 'Rehab Physician']),
    state: [{ label: '待补充', value: 'Pending' }, { label: '无法评估', value: 'Unable' }],
    algorithm: literals(Object.keys(options.algorithms || {})),
    configuration: literals(Object.values(options.algorithms || {}) as string[]),
    retention: [{ label: '历史资料限制访问', value: 'Restricted' },
      { label: '按批准方案调阅历史资料', value: 'ApprovedHistoricalRead' }],
  };
}

type Fields = Record<string, [string, string]>;
export const additional: Record<string, Fields> = {
  '0107': { reaction: ['患者主诉', 'textarea'] },
  '0108': { reason: ['中断原因', 'textarea'], entry_reason: ['实际发生时间补录依据', 'text'] },
  '0202': { device: ['设备协议', 'select'], mode: ['采集模式', 'select'], method: ['已审核方法', 'select'] },
  '0204': { result: ['本次训练模式引用与说明', 'textarea'] },
  '0207': { conclusion: ['执行核对意见', 'textarea'] },
  '0303': { device: ['设备协议', 'select'], mode: ['采集模式', 'select'], method: ['已审核方法', 'select'] },
  '0305': { device: ['设备协议', 'select'], mode: ['采集模式', 'select'], method: ['已审核方法', 'select'] },
  '0307': { conclusion: ['报告核对意见', 'textarea'], reaction: ['实际患者反应', 'textarea'] },
  '0310': { conclusion: ['评估说明', 'textarea'], reaction: ['实际患者反应', 'textarea'] },
  '0402': { bundle: ['已审核评估组合', 'select'], due: ['计划截止', 'date'] },
  '0404': { dimension: ['协作维度', 'select'], role: ['责任岗位', 'select'], assignee: ['协作人员账号', 'text'],
    instruction: ['协作事项', 'textarea'], state: ['维度状态', 'select'], note: ['维度说明', 'textarea'], confirmed: ['确认本次协作', 'check'] },
  '0405': { dimension: ['评估维度', 'select'] },
  '0407': { dimension: ['协作维度', 'select'], role: ['责任岗位', 'select'], assignee: ['协作人员账号', 'text'],
    due: ['计划截止', 'date'], instruction: ['协作事项', 'textarea'] },
  '0409': { scope: ['复评范围', 'select'] },
  '0502': { rule: ['已审核筛查规则', 'select'] },
  '0503': { rule: ['已审核筛查规则', 'select'], doctor: ['复核医师账号', 'text'], note: ['本次筛查说明', 'textarea'],
    confirmed: ['本人确认', 'check'] },
  '0504': { scene: ['场景版本', 'select'], difficulty: ['本次难度', 'select'], screening: ['本次筛查', 'select'],
    position: ['适用体位', 'text'], local_stop: ['本地停止核验证据', 'text'] },
  '0508': { note: ['现场停止观察', 'textarea'] },
  '0509': { conclusion: ['实际结果复核', 'textarea'], reaction: ['患者反应', 'textarea'] },
  '0602': { company: ['项目机构', 'select'], code: ['项目编码', 'text'], approval_ref: ['批准文件编号', 'text'],
    starts_on: ['研究开始日期', 'day'], ends_on: ['研究截止日期', 'day'],
    retention: ['历史资料处置', 'select'] },
  '0605': { device: ['设备协议', 'select'], clock_offset_ms: ['时钟偏差（毫秒）', 'number'],
    synchronized_at: ['同步核对时间', 'date'], quality_evidence: ['信号质量核验证据', 'text'] },
  '0609': { purpose: ['控制申请用途', 'text'], operation: ['已验证联动方式', 'text'],
    expires_at: ['申请期限', 'date'], test_evidence: ['联动验证证据', 'textarea'] },
  '0613': { reason: ['撤回依据', 'textarea'] },
  '0614': { missing: ['缺失区间', 'text'], clock_issue: ['时钟异常', 'text'], confirmed: ['复核确认', 'check'] },
};

export function sectionRows(view: SpecialtyView, model: Row): Row[] {
  const raw = model.rows || [];
  return raw.map((row: Row, index: number) => {
    const item = { ...row.content, ...row };
    return { ...item, name: row.name || row.task || row.external_key || String(index),
      cells: view.columns.map((title) => {
        const direct = item[title];
        if (direct !== undefined) return direct;
        if (title === '综合任务') return item.name;
        if (title === '完成维度') return item.progress;
        if (title === '当前阶段') return item.phase || item.status;
        if (title === '项目编号') return item.code;
        if (title === '负责人') return item.responsible;
        if (title === '研究期限') return [item.starts_on, item.ends_on].filter(Boolean).join(' 至 ');
        if (title === '方案') return item.protocol;
        if (/患者/.test(title)) return [item.patient_name, item.patient].filter(Boolean).join(' ');
        if (/预约|计划时间|计划开始/.test(title)) return item.starts_at || item.due_date || item.due;
        if (/时间|期限|时点/.test(title)) return item.capture_time || item.time || item.expires_at || item.creation;
        if (/执行任务|任务编号|会话|记录编号|来源编号/.test(title)) return item.source_name || item.task || item.name;
        if (/项目 \/ 模板|项目名称|治疗项目|项目 \/ 方法/.test(title))
          return item.template || item.therapy_type || item.title;
        if (/项目编码|受试者编码|样本编码/.test(title)) return item.code || item.name;
        if (/维度|项目|事项|节点/.test(title)) return item.title || item.dimension || item.method;
        if (/来源|归属|依据/.test(title)) return item.origin || item.source_name || item.task || item.quality_evidence;
        if (/类型|分类|专科|活动/.test(title)) return item.domain || item.category_name || item.event || item.kind;
        if (/状态|结果|完整性|校验/.test(title)) return item.state || item.status || item.result;
        if (/责任|人员|执行人/.test(title)) return item.assignee || item.responsible || item.assigned_to;
        if (/版本/.test(title)) return item.version || item.bundle_version || item.protocol || item.algorithm;
        if (/设备/.test(title)) return item.device || item.equipment;
        if (/医嘱/.test(title)) return item.execution?.order_ready ? 'Authorized' : item.rehab_order;
        if (/片段/.test(title)) return item.external_key;
        if (/说明|原因/.test(title)) return item.note || item.reason;
        if (/数值|评分/.test(title)) return item.score ?? item.peak;
        return undefined;
      }) };
  });
}
