import type { ReactNode } from 'react';
import type { Row } from '../services/types';
import { documentFieldLabel } from './DocumentParts';
import { t } from './shared';

const fields: Record<string, string> = {
  modified: '来源更新时间',
  validity: '有效性',
  duration_min: '单次最短时长（分钟）',
  duration_max: '单次最长时长（分钟）',
  period_kind: '周期方式',
  period_days: '频次周期（天）',
  period_limit: '每周期次数上限',
  gap_minutes: '相邻治疗最少间隔（分钟）',
  weekdays: '允许治疗的星期',
  equipment: '设备要求',
  risk: '临床风险核对',
  disposition: '核对结论',
  assessed_at: '核对时间',
  checks: '核对项目',
  precautions: '注意事项与处置方案',
  label: '项目',
  result: '结果',
  finding: '核对发现',
  source_modified: '来源更新时间',
  source_status: '来源状态',
  source_name: '来源编号',
  revision: '正文版本',
  source_doctype: '来源类型',
  therapy_type: '治疗项目',
  clinical_notes: '临床说明',
  body: '正文',
};
const values: Record<string, string> = {
  Calendar: '固定日历周期',
  Rolling: '滚动时间窗',
  Required: '必须使用设备',
  Optional: '设备按实际需要',
  Clear: '已逐项核实，无所列阻断',
  Precaution: '需注意',
  Precautions: '有注意事项，按明确处置',
  Contraindicated: '存在禁忌',
  'Do Not Treat': '禁忌或资料未明，暂不治疗',
  Current: '当前有效',
  Changed: '来源已变化',
  Valid: '有效',
  Invalid: '无效',
  'Rehab Assessment Task': '评估任务',
  'Rehab Treatment Task': '治疗任务',
  'Rehab Clinical Record': '临床记录',
  'Rehab Nursing Task': '护理任务',
  'Rehab Order': '康复医嘱',
  'Rehab Clinical Workspace': '临床文书',
  'Rehab Consent Case': '知情同意记录',
};
export const centerFieldLabel = (key: string) => fields[key] || documentFieldLabel(key);
const columnOrder = [
  'parameter',
  'score',
  'description',
  'answered',
  'minimum_score',
  'maximum_score',
  'doctype',
  'name',
  'status',
  'modified',
  'validity',
];
export const centerFieldOrder = (a: string, b: string) =>
  (columnOrder.includes(a) ? columnOrder.indexOf(a) : columnOrder.length) -
  (columnOrder.includes(b) ? columnOrder.indexOf(b) : columnOrder.length);
export const centerVisibleField = (key: string) =>
  !/digest|token|json|password/.test(key) && !['schema', 'key'].includes(key);
function parsed(value: unknown): unknown {
  if (typeof value !== 'string' || !/^\s*[[{]/.test(value)) return value;
  try {
    return JSON.parse(value);
  } catch {
    return value;
  }
}
// Presentation only: never rewrite the frozen source object or its canonical text.
export function CenterValue({ value: raw, field = '' }: { value: unknown; field?: string }): ReactNode {
  const value = parsed(raw);
  if (value === undefined || value === null || value === '') return '—';
  if (field === 'answered' && [0, 1, '0', '1', false, true].includes(value as string | number | boolean))
    return Number(value) === 1 ? '已作答' : '未作答';
  if (typeof value === 'boolean') return value ? '是' : '否';
  if (Array.isArray(value)) {
    if (field === 'weekdays')
      return (
        value
          .map((day) => ['周一', '周二', '周三', '周四', '周五', '周六', '周日'][Number(day)] || String(day))
          .join('、') || '—'
      );
    return value.length
      ? value.map((item, index) => (
          <div
            key={
              typeof item === 'object' && item
                ? (item as Row).key || (item as Row).name || (item as Row).label || String(index)
                : String(item)
            }
          >
            <CenterValue value={item} />
          </div>
        ))
      : '—';
  }
  if (typeof value === 'object')
    return (
      <dl className="document-center-structured-values">
        {Object.entries(value)
          .filter(([key]) => centerVisibleField(key))
          .map(([key, item]) => (
            <div key={key}>
              <dt>{centerFieldLabel(key)}</dt>
              <dd>
                <CenterValue value={item} field={key} />
              </dd>
            </div>
          ))}
      </dl>
    );
  // Translate only structured enums, never narrative text or record identifiers.
  return [
    'period_kind',
    'equipment',
    'disposition',
    'result',
    'validity',
    'doctype',
    'source_doctype',
    'status',
    'source_status',
  ].includes(field)
    ? values[String(value)] || t(value)
    : String(value);
}
