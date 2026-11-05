import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import { Button, Input, InputNumber, Select, Space, Switch, Table, Typography } from 'antd';
import type { Row } from '../services/types';

type Props = {
  fieldKey: string;
  value?: any;
  onChange?: (value: any) => void;
  disabled?: boolean;
  options?: Row;
};
const labels: Record<string, string> = {
  allow: '授权对象类型',
  for_value: '原生记录编号',
  applicable_for: '适用业务类型',
  duration: '时长（分钟）',
  if_owner: '仅本人创建',
  code: '编码',
  label: '名称',
  system: '来源系统',
  doctype: '业务对象',
  read: '查看',
  write: '修改',
  create: '新增',
  print: '打印',
  export: '导出',
  therapist: '治疗师账号',
  public_alias: '显示姓名',
  valid_from: '有效开始',
  valid_to: '有效截止',
  task: '任务编号',
  scope: '范围',
  name: '项目 / 场景',
  passed: '实际通过',
  evidence: '实际证据编号',
  source: '来源字段',
  target: '本地字段',
  required: '必填',
  expected: '预期结果',
  signature_valid: '签章有效',
  qualification_valid: '资质有效',
  capacity_available: '容量可用',
  risk_complete: '风险信息完整',
  same_business_key: '重复业务键',
  count: '已有次数',
};
const columnsByKey: Record<string, string[]> = {
  rows: ['system', 'code', 'label', 'duration'],
  grant_scope: ['allow', 'for_value', 'applicable_for'],
  matrix: ['doctype', 'read', 'write', 'create', 'print', 'export', 'if_owner'],
  members: ['therapist', 'public_alias', 'valid_from', 'valid_to'],
  tasks: ['task', 'scope'],
  checks: ['name', 'passed', 'evidence'],
  test_results: ['name', 'passed', 'evidence'],
  mapping: ['source', 'target', 'required'],
  test_cases: [
    'name',
    'signature_valid',
    'qualification_valid',
    'capacity_available',
    'risk_complete',
    'same_business_key',
    'count',
    'expected',
  ],
};
const boolKeys = new Set([
  'if_owner',
  'read',
  'write',
  'create',
  'print',
  'export',
  'passed',
  'required',
  'signature_valid',
  'qualification_valid',
  'capacity_available',
  'risk_complete',
  'same_business_key',
]);

export default function StructuredField({ fieldKey, value, onChange, disabled, options }: Props) {
  if (fieldKey === 'configuration') {
    const cfg = value || {};
    return (
      <div className="configuration-box">
        <Space wrap>
          <label htmlFor="rule-max-per-day">
            每日上限{' '}
            <InputNumber
              id="rule-max-per-day"
              aria-label="每日上限"
              min={1}
              max={1000}
              value={cfg.max_per_day}
              disabled={disabled}
              onChange={(v) => onChange?.({ ...cfg, max_per_day: v })}
            />
          </label>
          <label htmlFor="rule-deduplicate">
            相同业务键去重{' '}
            <Switch
              id="rule-deduplicate"
              checked={!!cfg.deduplicate}
              disabled={disabled}
              onChange={(v) => onChange?.({ ...cfg, deduplicate: v })}
            />
          </label>
          <label htmlFor="rule-window">
            默认排程窗口（天）{' '}
            <InputNumber
              id="rule-window"
              aria-label="默认排程窗口"
              min={1}
              max={90}
              value={cfg.window_days}
              disabled={disabled}
              onChange={(v) => onChange?.({ ...cfg, window_days: v })}
            />
          </label>
        </Space>
        <Typography.Paragraph type="secondary">
          签章验证、项目资质与资源容量硬约束持续有效。未填写风险信息进入人工复核。
        </Typography.Paragraph>
      </div>
    );
  }
  const keys = columnsByKey[fieldKey] || ['name', 'passed', 'evidence'];
  const raw: Row[] = Array.isArray(value) ? value : [];
  const data = fieldKey === 'test_cases' ? raw.map((r) => ({ ...r, ...r.input })) : raw;
  function change(index: number, key: string, val: any) {
    const next = data.map((r, i) => (i === index ? { ...r, [key]: val } : r));
    onChange?.(
      fieldKey === 'test_cases'
        ? next.map((r) => ({
            name: r.name,
            expected: r.expected,
            input: Object.fromEntries(
              keys.filter((k) => !['name', 'expected'].includes(k)).map((k) => [k, r[k]]),
            ),
          }))
        : next,
    );
  }
  const columns = keys.map((key) => ({
    title: labels[key] || key,
    key,
    dataIndex: key,
    width: boolKeys.has(key) ? 92 : 160,
    render: (val: any, _r: Row, index: number) => {
      if (boolKeys.has(key))
        return (
          <Switch
            aria-label={`${labels[key]} ${index + 1}`}
            size="small"
            disabled={disabled}
            checked={val === true || val === 1}
            onChange={(v) => change(index, key, v)}
          />
        );
      if (key === 'allow')
        return (
          <Select
            value={val}
            disabled={disabled}
            style={{ width: 150 }}
            options={['Company', 'Medical Department', 'Patient'].map((v) => ({
              value: v,
              label: ({ Company: '机构', 'Medical Department': '科室', Patient: '患者' } as Row)[v],
            }))}
            onChange={(v) => change(index, key, v)}
          />
        );
      if (key === 'count' || key === 'duration')
        return (
          <InputNumber
            aria-label={`已有次数 ${index + 1}`}
            min={0}
            value={val}
            disabled={disabled}
            onChange={(v) => change(index, key, v)}
          />
        );
      if (key === 'expected')
        return (
          <Select
            aria-label={`预期结果 ${index + 1}`}
            value={val}
            disabled={disabled}
            style={{ width: 120 }}
            options={['Allow', 'Block', 'Review'].map((v) => ({
              value: v,
              label: { Allow: '允许', Block: '阻断', Review: '人工复核' }[v],
            }))}
            onChange={(v) => change(index, key, v)}
          />
        );
      if (key === 'therapist')
        return (
          <Select
            aria-label={`治疗师 ${index + 1}`}
            showSearch
            optionFilterProp="label"
            value={val}
            disabled={disabled}
            style={{ minWidth: 150 }}
            options={options?.users || []}
            onChange={(v) => change(index, key, v)}
          />
        );
      return (
        <Input
          aria-label={`${labels[key] || key} ${index + 1}`}
          value={val}
          disabled={disabled}
          onChange={(e) => change(index, key, e.target.value)}
        />
      );
    },
  }));
  if (!disabled)
    columns.push({
      title: '操作',
      key: 'remove',
      dataIndex: '',
      width: 70,
      render: (_v: any, _r: Row, index: number) => (
        <Button
          danger
          type="text"
          aria-label={`删除第${index + 1}行`}
          icon={<DeleteOutlined />}
          onClick={() => onChange?.(raw.filter((_r, i) => i !== index))}
        />
      ),
    });
  return (
    <div className="structured-field">
      <Table
        size="small"
        rowKey={(_r, index) => String(index)}
        columns={columns}
        dataSource={data}
        pagination={false}
        scroll={{ x: 'max-content' }}
        locale={{ emptyText: '尚未添加条目' }}
      />
      {!disabled && (
        <Button type="dashed" block icon={<PlusOutlined />} onClick={() => onChange?.([...raw, {}])}>
          添加一行
        </Button>
      )}
    </div>
  );
}
