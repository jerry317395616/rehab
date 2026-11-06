import { DeleteOutlined, PlusOutlined, UploadOutlined } from '@ant-design/icons';
import {
  Alert,
  App,
  Button,
  Card,
  Checkbox,
  Col,
  Collapse,
  DatePicker,
  Descriptions,
  Empty,
  Form,
  Row as GridRow,
  Input,
  InputNumber,
  Radio,
  Select,
  Space,
  Switch,
  Table,
  Tag,
  Timeline,
  Typography,
  Upload,
} from 'antd';
import dayjs from 'dayjs';
import type { ReactNode } from 'react';
import { useEffect, useRef, useState } from 'react';
import StructuredField from '../components/StructuredField';
import { api } from '../services/api';
import type { Field, Row } from '../services/types';
import { common, forms, kindNames, statusNames } from '../spec/forms';
import { InspectionPlan } from './OperationsFields';
import { DictionaryImportRows, MappingSamples, MigrationSourceRows } from './SampleEditors';
import ScreeningSamples from './ScreeningSamples';
import type { AdminColumn, AdminField, AdminPanel } from './types';

export type AdminPanelProps = {
  panel: AdminPanel;
  data: Row;
  datasets: Row;
  form: any;
  disabled: boolean;
  options: Row;
  kind: string;
  module: string;
  record?: Row;
  reviewChoices?: { value: string; label: string }[];
  onSelectRow?: (row: Row, dataset: string) => void;
  onUpload?: (file: File) => Promise<unknown> | unknown;
  onDownload?: (attachment: Row) => Promise<unknown> | unknown;
  loading?: boolean;
};

const names: Row = {
  name: '编号',
  title: '名称',
  status: '状态',
  revision: '版本',
  version: '当前版本',
  created_by: '登记人',
  reviewed_by: '审核人',
  reviewed_at: '审核时间',
  creation: '登记时间',
  modified: '更新时间',
  valid_from: '生效时间',
  valid_to: '失效时间',
  scope: '范围',
  purpose: '用途',
  company: '院区',
  department: '科室',
  code: '编码',
  label: '名称',
  user: '医院账号',
  staff: '工作人员',
  reason: '处理原因',
  review_decision: '审核结论',
  review_comment: '本次审核意见',
};
const nativeNames: Row = {
  Local: '本地维护',
  ReadOnly: '只读诊断',
  Repair: '配置修复',
  existing_native: '沿用已生效原生权限及康复业务守卫',
  'Therapy Type': '康复治疗项目',
  Diagnosis: '诊断',
  'Medical Department': '医疗科室',
  'Rehab Therapy Team': '康复治疗组',
  'Rehab Resource': '设备与场地',
  'Rehab Acupoint': '经络穴位',
  Room: '场地',
  Equipment: '设备',
  Patient: '患者',
  Company: '机构',
  Scheduled: '待生效',
  Expired: '已到期',
  Enabled: '已启用',
  Disabled: '已停用',
  Pending: '待核实',
  Failed: '失败',
  Success: '成功',
  NotConfigured: '未配置',
  submit: '提交审核',
  approve: '审核通过',
  return: '退回修改',
  activate: '执行生效',
  save: '保存草稿',
  revoke: '撤销',
  feedback: '提交处理结果',
  verify: '复核',
  start: '开始处理',
  assign: '分派',
  simulate: '模拟',
  preview: '预校验',
  apply_master: '主数据生效',
};
const fieldOptions: Row = {
  company: 'companies',
  department: 'departments',
  target_department: 'departments',
  staff: 'staff',
  user: 'users',
  reviewer: 'users',
  responsible: 'users',
  business_approver: 'users',
  it_approver: 'users',
  therapy_type: 'therapy_types',
  copy_from: 'roles',
  team: 'teams',
  target_doctype: 'grantable_doctypes',
  item_group: 'item_groups',
  employee: 'employees',
};
const lookupFields = new Set([
  'company',
  'department',
  'target_department',
  'staff',
  'user',
  'reviewer',
  'responsible',
  'business_approver',
  'it_approver',
  'therapy_type',
  'employee',
]);
const structuredFields = new Set([
  'rows',
  'grant_scope',
  'members',
  'tasks',
  'checks',
  'test_results',
  'mapping',
  'test_cases',
]);

function valueAt(object: Row | undefined, key: string): any {
  if (!object) return undefined;
  if (Object.hasOwn(object, key)) return object[key];
  return key.split('.').reduce((value: any, part) => value?.[part], object);
}
function display(value: any): string {
  if (value === undefined || value === null || value === '') return '—';
  if (typeof value === 'boolean') return value ? '是' : '否';
  if (dayjs.isDayjs(value)) return value.format('YYYY-MM-DD HH:mm:ss');
  if (
    typeof value === 'string' &&
    /^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d+)?$/.test(value) &&
    dayjs(value).isValid()
  )
    return dayjs(value).format('YYYY-MM-DD HH:mm:ss');
  if (typeof value === 'object') {
    if (Array.isArray(value)) return value.length ? value.map(display).join('、') : '—';
    return String(value.label || value.title || value.full_name || value.name || '请查看关联明细');
  }
  return (
    statusNames[String(value)] || kindNames[String(value)] || nativeNames[String(value)] || String(value)
  );
}
function resolveField(field: AdminField, kind: string): Field {
  const key = typeof field === 'string' ? field : field.key;
  const base = [...common, ...(forms[kind] || [])].find((candidate) => candidate.key === key) ||
    Object.values(forms)
      .flat()
      .find((candidate) => candidate.key === key) || {
      key,
      label: names[key] || '业务信息',
      type: 'text' as const,
    };
  return typeof field === 'string' ? base : { ...base, ...field };
}
function collection(dataset: any): Row[] {
  if (Array.isArray(dataset)) return dataset.filter((row) => row && typeof row === 'object');
  return Array.isArray(dataset?.rows) ? dataset.rows : [];
}
function status(value: any): ReactNode {
  if (value === undefined || value === null || value === '') return '—';
  const key = String(value);
  const color = ['Active', 'Completed', 'Published', 'Success', 'Enabled', 'Passed', 'true', '1'].includes(
    key,
  )
    ? 'success'
    : ['Failed', 'Rejected', 'Invalid', 'Blocked'].includes(key)
      ? 'error'
      : [
            'Returned',
            'Pending',
            'Pending Review',
            'Pending Verification',
            'Scheduled',
            'Expired',
            'Not Configured',
          ].includes(key)
        ? 'warning'
        : 'default';
  return <Tag color={color}>{display(value)}</Tag>;
}

export function AdminLookupControl({
  field,
  module,
  options,
  record,
  disabled,
  value,
  onChange,
  id,
  lookupField,
  lookupContext,
}: {
  field: Field;
  module: string;
  options: Row;
  record?: Row;
  disabled: boolean;
  value?: string;
  onChange?: (value?: string) => void;
  id?: string;
  lookupField?: string;
  lookupContext?: { company?: string; department?: string };
}) {
  const [results, setResults] = useState<Row[] | undefined>();
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const sequence = useRef(0);
  const scopeKey = `${lookupField || field.key}:${lookupContext?.company || ''}:${lookupContext?.department || ''}`;
  const previousScope = useRef(scopeKey);
  useEffect(() => {
    if (previousScope.current === scopeKey) return;
    previousScope.current = scopeKey;
    sequence.current++;
    setResults(undefined);
    setFailed(false);
    setLoading(false);
  }, [scopeKey]);
  let items: Row[] =
    field.options?.map((item) => ({ value: item, label: nativeNames[item] || item })) ||
    results ||
    options[lookupField || fieldOptions[field.key] || field.key] ||
    [];
  items = items.map((item) =>
    typeof item === 'string' ? { value: item, label: nativeNames[item] || item } : item,
  );
  const old = record?.lookup_labels?.[field.key];
  if (old && !items.some((item) => item.value === old.value)) items = [old, ...items];
  if (value && !items.some((item) => item.value === value))
    items = [{ value, label: record?.[`${field.key}_name`] || value }, ...items];
  async function search(term: string) {
    const id = ++sequence.current;
    setLoading(true);
    setFailed(false);
    try {
      const rows = await api<Row[]>('lookup', {
        module,
        field: lookupField || fieldOptions[field.key] || field.key,
        search: term,
        ...lookupContext,
      });
      if (sequence.current === id) setResults(rows);
    } catch {
      if (sequence.current === id) setFailed(true);
    } finally {
      if (sequence.current === id) setLoading(false);
    }
  }
  const remote = !field.options && (!!lookupField || lookupFields.has(field.key));
  return (
    <Select
      id={id}
      value={value}
      onChange={onChange}
      disabled={disabled}
      loading={loading}
      showSearch
      allowClear
      placeholder={`请选择${field.label}`}
      options={items}
      optionFilterProp="label"
      onSearch={remote ? search : undefined}
      filterOption={remote ? false : undefined}
      notFoundContent={failed ? '查询未完成，请重新输入后查询' : '当前范围没有可选记录'}
    />
  );
}

function GrantScopeControl({
  value,
  onChange,
  disabled,
  options,
  module,
  company,
  department,
}: {
  value?: Row[];
  onChange?: (value: Row[]) => void;
  disabled: boolean;
  options: Row;
  module: string;
  company?: string;
  department?: string;
}) {
  const rows = Array.isArray(value) ? value : [];
  const update = (index: number, patch: Row) =>
    onChange?.(rows.map((row, at) => (at === index ? { ...row, ...patch } : row)));
  return (
    <Space direction="vertical" style={{ width: '100%' }}>
      <Table<Row>
        size="small"
        rowKey={(_row, index) => String(index)}
        dataSource={rows}
        pagination={false}
        scroll={{ x: 620 }}
        columns={[
          {
            title: '范围类型',
            key: 'allow',
            width: 160,
            render: (_value, row, index) => (
              <Select
                aria-label={`第${index + 1}行范围类型`}
                disabled={disabled}
                style={{ width: '100%' }}
                value={row.allow}
                options={options.grant_scope_types || []}
                onChange={(next) =>
                  update(index, { allow: next, for_value: undefined, applicable_for: undefined })
                }
              />
            ),
          },
          {
            title: '实际范围对象',
            key: 'for_value',
            width: 220,
            render: (_value, row, index) => (
              <AdminLookupControl
                field={{ key: 'for_value', label: '实际范围对象', type: 'select' }}
                lookupField={row.allow ? `grant_scope:${row.allow}` : undefined}
                lookupContext={{ company, department }}
                module={module}
                options={{}}
                value={row.for_value}
                disabled={disabled || !row.allow}
                onChange={(next) => update(index, { for_value: next })}
              />
            ),
          },
          {
            title: '适用业务',
            key: 'applicable_for',
            width: 180,
            render: (_value, row, index) => (
              <Select
                aria-label={`第${index + 1}行适用业务`}
                disabled={disabled}
                showSearch
                optionFilterProp="label"
                style={{ width: '100%' }}
                value={row.applicable_for}
                options={(options.grantable_doctypes || []).map((item: any) =>
                  typeof item === 'string' ? { value: item, label: nativeNames[item] || item } : item,
                )}
                onChange={(next) => update(index, { applicable_for: next })}
              />
            ),
          },
          ...(!disabled
            ? [
                {
                  title: '操作',
                  key: 'remove',
                  width: 60,
                  render: (_value: unknown, _row: Row, index: number) => (
                    <Button
                      type="text"
                      danger
                      aria-label={`删除第${index + 1}行范围`}
                      icon={<DeleteOutlined />}
                      onClick={() => onChange?.(rows.filter((_r, at) => at !== index))}
                    />
                  ),
                },
              ]
            : []),
        ]}
        locale={{ emptyText: '尚未选择实际患者、就诊或疗程范围' }}
      />
      {!disabled && (
        <Button type="dashed" block icon={<PlusOutlined />} onClick={() => onChange?.([...rows, {}])}>
          添加限定范围
        </Button>
      )}
      <Typography.Text type="secondary">
        仅允许选择当前有权读取的真实来源；适用业务须存在受原生权限约束的对应关联。审批时再次核对机构及关联完整性。
      </Typography.Text>
    </Space>
  );
}

function DateControl({
  value,
  onChange,
  disabled,
  withTime,
}: {
  value?: any;
  onChange?: (value: any) => void;
  disabled: boolean;
  withTime: boolean;
}) {
  const date = value ? dayjs(value) : undefined;
  return (
    <DatePicker
      value={date?.isValid() ? date : null}
      onChange={onChange}
      disabled={disabled}
      showTime={withTime}
      format={withTime ? 'YYYY-MM-DD HH:mm:ss' : 'YYYY-MM-DD'}
      style={{ width: '100%' }}
    />
  );
}

function PermissionMatrix({
  value,
  onChange,
  disabled,
  outputOnly,
  options,
}: {
  value?: Row[];
  onChange?: (rows: Row[]) => void;
  disabled: boolean;
  outputOnly: boolean;
  options: Row;
}) {
  const rows = Array.isArray(value) ? value : [];
  const rawTargets: Row[] = options.grantable_doctypes || [];
  const targets = rawTargets.map((item) =>
    typeof item === 'string' ? { value: item, label: nativeNames[item] || item } : item,
  );
  const editable = new Set<string>(
    options.grantable_actions || ['read', 'write', 'create', 'print', 'export', 'if_owner'],
  );
  const dimensions: [string, string][] = outputOnly
    ? [
        ['read', '查看'],
        ['export', '导出'],
        ['print', '打印'],
      ]
    : [
        ['read', '查看'],
        ['create', '新增'],
        ['write', '修改'],
        ['execute', '执行'],
        ['review', '审核'],
        ['sign', '签署'],
      ];
  const update = (index: number, key: string, checked: any) =>
    onChange?.(rows.map((row, i) => (i === index ? { ...row, [key]: checked } : row)));
  return (
    <>
      <Table<Row>
        size="small"
        rowKey={(_, index) => String(index)}
        pagination={false}
        scroll={{ x: 'max-content' }}
        dataSource={rows}
        locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="尚未配置权限对象" /> }}
        columns={[
          {
            title: outputOnly ? '对象' : '菜单与业务对象',
            dataIndex: 'doctype',
            width: 185,
            render: (target, _row, index) =>
              disabled || outputOnly ? (
                targets.find((item) => item.value === target)?.label || nativeNames[target] || target
              ) : (
                <Select
                  aria-label={`第${index + 1}行权限对象`}
                  value={target}
                  style={{ width: '100%' }}
                  showSearch
                  optionFilterProp="label"
                  options={targets}
                  onChange={(next) =>
                    onChange?.(
                      rows.map((item, at) =>
                        at !== index
                          ? item
                          : {
                              ...item,
                              doctype: next,
                              permlevel: 0,
                              read: false,
                              write: false,
                              create: false,
                              print: false,
                              export: false,
                              submit: false,
                              cancel: false,
                              delete: false,
                              share: false,
                              if_owner: false,
                              execute: false,
                              review: false,
                              sign: false,
                            },
                      ),
                    )
                  }
                />
              ),
          },
          {
            title: '字段层级',
            dataIndex: 'permlevel',
            width: 120,
            render: (level: number | undefined, row: Row, index: number) =>
              disabled || outputOnly ? (
                `层级 ${level || 0}`
              ) : (
                <Select
                  aria-label={`第${index + 1}行字段层级`}
                  value={level || 0}
                  style={{ width: '100%' }}
                  options={options.role_permlevels?.[row.doctype] || [{ value: 0, label: '0 · 文档权限' }]}
                  onChange={(next) =>
                    onChange?.(
                      rows.map((item, at) =>
                        at !== index
                          ? item
                          : {
                              ...item,
                              permlevel: next,
                              ...(next > 0
                                ? {
                                    create: false,
                                    print: false,
                                    export: false,
                                    submit: false,
                                    cancel: false,
                                    delete: false,
                                    share: false,
                                    if_owner: false,
                                  }
                                : {}),
                            },
                      ),
                    )
                  }
                />
              ),
          },
          ...dimensions.map(([key, label]) => ({
            title: label,
            dataIndex: key,
            width: 72,
            render: (checked: any, row: Row, index: number) => (
              <Checkbox
                aria-label={`${display(row.doctype)} ${label}`}
                checked={checked === true || checked === 1}
                disabled={
                  disabled || !editable.has(key) || (!!row.permlevel && !['read', 'write'].includes(key))
                }
                onChange={(event) => update(index, key, event.target.checked)}
              />
            ),
          })),
          ...(!outputOnly
            ? [
                {
                  title: '仅本人创建',
                  dataIndex: 'if_owner',
                  width: 100,
                  render: (checked: any, row: Row, index: number) => (
                    <Checkbox
                      aria-label={`${display(row.doctype)} 仅本人创建`}
                      checked={checked === true || checked === 1}
                      disabled={disabled || !editable.has('if_owner') || !!row.permlevel}
                      onChange={(event) => update(index, 'if_owner', event.target.checked)}
                    />
                  ),
                },
              ]
            : []),
          ...(!disabled && !outputOnly
            ? [
                {
                  title: '操作',
                  key: 'remove',
                  width: 65,
                  render: (_: any, __: Row, index: number) => (
                    <Button
                      type="text"
                      danger
                      icon={<DeleteOutlined />}
                      aria-label={`移除第${index + 1}个权限对象`}
                      onClick={() => onChange?.(rows.filter((__, i) => i !== index))}
                    />
                  ),
                },
              ]
            : []),
        ]}
      />
      {!disabled && !outputOnly && (
        <Button
          block
          type="dashed"
          icon={<PlusOutlined />}
          disabled={!targets.length}
          onClick={() =>
            onChange?.([
              ...rows,
              {
                doctype: undefined,
                permlevel: 0,
                read: false,
                create: false,
                write: false,
                print: false,
                export: false,
              },
            ])
          }
        >
          添加权限对象
        </Button>
      )}
      {!outputOnly && (
        <Typography.Paragraph type="secondary" className="admin-panel-hint">
          字段层级沿用业务对象现有定义；高层级仅配置该层字段的读写，不改变全局字段分级。未获准配置的执行、审核及签署动作保持只读。
        </Typography.Paragraph>
      )}
    </>
  );
}

function ScreeningConditions({
  value,
  onChange,
  disabled,
  options,
}: {
  value?: Row;
  onChange?: (value: Row) => void;
  disabled: boolean;
  options: Row;
}) {
  const current = value || {};
  const empty = {
    schema: 'rehab-screening-v1',
    title: '',
    diagnoses: [],
    diagnosis_mode: undefined,
    age_min: null,
    age_max: null,
    admission_hours_max: null,
    vitals: [],
    vital_max_age_hours: null,
    risk: undefined,
    region: undefined,
    disease_group: '',
    suggestion: '',
    reference: '',
    review_due_on: '',
    recipient: '',
    automatic: false,
  };
  const update = (key: string, next: any) => onChange?.({ ...empty, ...current, [key]: next });
  const field = (label: string, control: ReactNode, wide = false) => (
    <Col xs={24} md={wide ? 24 : 12} key={label}>
      <div className="admin-context-field">
        <Typography.Text>{label}</Typography.Text>
        <div>{control}</div>
      </div>
    </Col>
  );
  const textInput = (key: string, label: string) => (
    <Input
      aria-label={label}
      disabled={disabled}
      value={current[key]}
      maxLength={200}
      onChange={(e) => update(key, e.target.value)}
    />
  );
  const select = (key: string, label: string, choices: { value: string; label: string }[]) => (
    <Select
      aria-label={label}
      disabled={disabled}
      value={current[key]}
      options={choices}
      style={{ width: '100%' }}
      onChange={(next) => update(key, next)}
    />
  );
  const vitals: Row[] = Array.isArray(current.vitals) ? current.vitals : [];
  const routes: Row[] = Array.isArray(current.department_routes) ? current.department_routes : [];
  const vitalNames: Row = {
    temperature: '体温',
    pulse: '脉搏',
    respiratory_rate: '呼吸频率',
    bp_systolic: '收缩压',
    bp_diastolic: '舒张压',
  };
  const changeRow = (key: string, rows: Row[], index: number, field: string, next: any) =>
    update(
      key,
      rows.map((row, i) => (i === index ? { ...row, [field]: next } : row)),
    );
  return (
    <GridRow gutter={[16, 14]}>
      {field('筛查规则名称', textInput('title', '筛查规则名称'))}
      {field('病种组', textInput('disease_group', '病种组'))}
      {field(
        '纳入诊断',
        <Select
          aria-label="纳入诊断"
          mode="tags"
          disabled={disabled}
          value={current.diagnoses || []}
          options={options.diagnoses || []}
          style={{ width: '100%' }}
          onChange={(next) => update('diagnoses', next)}
        />,
      )}
      {field(
        '排除诊断',
        <Select
          aria-label="排除诊断"
          mode="tags"
          disabled={disabled}
          value={current.excluded_diagnoses || []}
          options={options.diagnoses || []}
          style={{ width: '100%' }}
          onChange={(next) => update('excluded_diagnoses', next)}
        />,
      )}
      {field(
        '诊断匹配方式',
        select('diagnosis_mode', '诊断匹配方式', [
          { value: 'Any', label: '符合任一纳入诊断' },
          { value: 'All', label: '符合全部纳入诊断' },
        ]),
      )}
      {field(
        '就诊类型',
        select('care_setting', '就诊类型', [
          { value: 'Inpatient', label: '住院' },
          { value: 'Outpatient', label: '门诊' },
        ]),
      )}
      {['age_min', 'age_max', 'admission_hours_max', 'vital_max_age_hours'].map((key, index) => {
        const label = ['最低年龄', '最高年龄', '入院后最长小时数', '生命体征最长有效小时数'][index] || key;
        return field(
          label,
          <InputNumber
            aria-label={label}
            disabled={disabled}
            value={current[key]}
            min={0}
            style={{ width: '100%' }}
            onChange={(next) => update(key, next)}
          />,
        );
      })}
      {field(
        '风险分类',
        select('risk', '风险分类', [
          { value: 'High', label: '高风险' },
          { value: 'Moderate', label: '中风险' },
          { value: 'Review', label: '转人工复核' },
        ]),
      )}
      {field(
        '身体部位',
        select('region', '身体部位', [
          { value: 'HeadNeck', label: '头颈部' },
          { value: 'UpperLimb', label: '上肢' },
          { value: 'Trunk', label: '躯干' },
          { value: 'LowerLimb', label: '下肢' },
          { value: 'WholeBody', label: '全身' },
          { value: 'Other', label: '其他' },
        ]),
      )}
      {field(
        '专业建议',
        <Input.TextArea
          aria-label="专业建议"
          rows={3}
          maxLength={2000}
          disabled={disabled}
          value={current.suggestion}
          onChange={(e) => update('suggestion', e.target.value)}
        />,
        true,
      )}
      {field(
        '专业依据',
        <Input.TextArea
          aria-label="专业依据"
          rows={3}
          maxLength={2000}
          disabled={disabled}
          value={current.reference}
          onChange={(e) => update('reference', e.target.value)}
        />,
        true,
      )}
      {field(
        '复核到期日',
        <DateControl
          disabled={disabled}
          withTime={false}
          value={current.review_due_on}
          onChange={(next) => update('review_due_on', next?.format('YYYY-MM-DD') || '')}
        />,
      )}
      {field(
        '默认接收人',
        <Select
          aria-label="默认接收人"
          disabled={disabled}
          value={current.recipient}
          options={options.users || []}
          style={{ width: '100%' }}
          onChange={(next) => update('recipient', next)}
        />,
      )}
      {field(
        '自动筛查',
        <Switch
          aria-label="自动筛查"
          checked={current.automatic === true}
          disabled={disabled}
          onChange={(next) => update('automatic', next)}
        />,
      )}
      {field(
        '生效日期',
        <DateControl
          disabled={disabled}
          withTime={false}
          value={current.valid_from}
          onChange={(next) => update('valid_from', next?.format('YYYY-MM-DD') || '')}
        />,
      )}
      {field(
        '生命体征条件',
        <>
          <Table<Row>
            size="small"
            pagination={false}
            rowKey={(_, index) => String(index)}
            dataSource={vitals}
            scroll={{ x: 'max-content' }}
            columns={[
              {
                title: '生命体征',
                dataIndex: 'field',
                render: (v, _, i) => (
                  <Select
                    aria-label={`第${i + 1}项生命体征`}
                    disabled={disabled}
                    value={v}
                    options={Object.entries(vitalNames).map(([value, label]) => ({ value, label }))}
                    style={{ minWidth: 130 }}
                    onChange={(next) => changeRow('vitals', vitals, i, 'field', next)}
                  />
                ),
              },
              ...[
                ['minimum', '最低值'],
                ['maximum', '最高值'],
              ].map(([key, label]) => ({
                title: label,
                dataIndex: key,
                render: (v: any, _: Row, i: number) => (
                  <InputNumber
                    aria-label={`第${i + 1}项${label}`}
                    disabled={disabled}
                    value={v}
                    onChange={(next) => changeRow('vitals', vitals, i, key || '', next)}
                  />
                ),
              })),
              {
                title: '操作',
                render: (_, __, i) => (
                  <Button
                    disabled={disabled}
                    danger
                    onClick={() =>
                      update(
                        'vitals',
                        vitals.filter((_, index) => index !== i),
                      )
                    }
                  >
                    移除
                  </Button>
                ),
              },
            ]}
          />
          {!disabled && (
            <Button
              type="dashed"
              onClick={() =>
                update('vitals', [...vitals, { field: undefined, minimum: null, maximum: null }])
              }
            >
              添加体征条件
            </Button>
          )}
        </>,
        true,
      )}
      {field(
        '科室通知范围',
        <>
          <Table<Row>
            size="small"
            pagination={false}
            rowKey={(_, index) => String(index)}
            dataSource={routes}
            scroll={{ x: 'max-content' }}
            columns={[
              {
                title: '申请科室',
                dataIndex: 'department',
                render: (v, _, i) => (
                  <Select
                    aria-label={`第${i + 1}项申请科室`}
                    disabled={disabled}
                    value={v}
                    options={options.departments || []}
                    style={{ minWidth: 150 }}
                    onChange={(next) => changeRow('department_routes', routes, i, 'department', next)}
                  />
                ),
              },
              {
                title: '临床接收人',
                dataIndex: 'recipient',
                render: (v, _, i) => (
                  <Select
                    aria-label={`第${i + 1}项临床接收人`}
                    disabled={disabled}
                    value={v}
                    options={options.users || []}
                    style={{ minWidth: 150 }}
                    onChange={(next) => changeRow('department_routes', routes, i, 'recipient', next)}
                  />
                ),
              },
              {
                title: '操作',
                render: (_, __, i) => (
                  <Button
                    disabled={disabled}
                    danger
                    onClick={() =>
                      update(
                        'department_routes',
                        routes.filter((_, index) => index !== i),
                      )
                    }
                  >
                    移除
                  </Button>
                ),
              },
            ]}
          />
          {!disabled && (
            <Button
              type="dashed"
              onClick={() => update('department_routes', [...routes, { department: '', recipient: '' }])}
            >
              添加科室通知
            </Button>
          )}
        </>,
        true,
      )}
      <Col span={24}>
        <Alert
          showIcon
          type="info"
          message="条件须采用医院已核验专业依据。未填写风险数据转人工核对，不预置临床阈值。"
        />
      </Col>
    </GridRow>
  );
}

function ConfigurationControl({
  value,
  onChange,
  disabled,
  domain,
  options,
}: {
  value?: Row;
  onChange?: (value: Row) => void;
  disabled: boolean;
  domain: string;
  options: Row;
}) {
  const cfg = value || {};
  if (domain === '医嘱')
    return (
      <Space direction="vertical" style={{ width: '100%' }}>
        <Select
          aria-label="医嘱确认模式"
          disabled={disabled}
          value={cfg.approval_mode}
          options={[{ value: 'ClinicalAndCA', label: '临床确认后有效签章' }]}
          onChange={(next) =>
            onChange?.({
              ...cfg,
              approval_mode: next,
              require_clinical_review: true,
              require_verified_signature: true,
            })
          }
          placeholder="选择已支持的确认模式"
        />
        <Checkbox checked disabled>
          临床确认、有效签章、执行资格和资源冲突持续强制核验
        </Checkbox>
      </Space>
    );
  if (domain === '消息')
    return (
      <Space direction="vertical" style={{ width: '100%' }}>
        <Select
          aria-label="消息业务事件"
          disabled={disabled}
          value={cfg.event_type}
          options={[{ value: 'Rehab Alert', label: '康复业务预警' }]}
          onChange={(next) =>
            onChange?.({
              ...cfg,
              event_type: next,
              recipient_mode: 'Original',
              deduplicate: true,
              unknown_result: 'QueryFirst',
            })
          }
          placeholder="选择业务事件"
        />
        <Select
          aria-label="通知渠道"
          mode="multiple"
          value={cfg.channels || []}
          disabled={disabled}
          placeholder="选择通知渠道"
          options={[
            { value: 'In App', label: '站内消息' },
            { value: 'WeCom', label: '企业微信' },
            { value: 'WeChat Service Account', label: '微信服务号' },
          ]}
          onChange={(next) =>
            onChange?.({
              ...cfg,
              channels: next,
              recipient_mode: 'Original',
              deduplicate: true,
              unknown_result: 'QueryFirst',
            })
          }
        />
        <Checkbox checked disabled>
          沿用原任务责任人，按原业务事件标识去重，未知回执先查询
        </Checkbox>
        <Typography.Text type="secondary">
          外部渠道仍须独立授权和有效服务商连接。已读、已达与业务完成分别记录。
        </Typography.Text>
      </Space>
    );
  if (domain === '筛查')
    return (
      <ScreeningConditions
        disabled={disabled}
        options={options}
        value={cfg.screening_content}
        onChange={(next) => onChange?.({ ...cfg, screening_content: next })}
      />
    );
  const set = (key: string, next: any) =>
    onChange?.({
      ...cfg,
      [key]: next,
      require_qualification: true,
      require_capacity: true,
      hard_conflict: 'Block',
      soft_conflict: 'AuthorizedReason',
    });
  return (
    <Space direction="vertical" style={{ width: '100%' }}>
      <div>
        <Typography.Text>每日上限</Typography.Text>
        <InputNumber
          aria-label="每日上限"
          disabled={disabled}
          value={cfg.max_per_day}
          min={1}
          onChange={(next) => set('max_per_day', next)}
        />
      </div>
      <div>
        <Typography.Text>默认日期窗口（天）</Typography.Text>
        <InputNumber
          aria-label="默认日期窗口"
          disabled={disabled}
          value={cfg.window_days}
          min={1}
          max={90}
          onChange={(next) => set('window_days', next)}
        />
      </div>
      <div>
        <Typography.Text>默认每页条数</Typography.Text>
        <InputNumber
          aria-label="默认每页条数"
          disabled={disabled}
          value={cfg.page_size}
          min={1}
          max={100}
          onChange={(next) => set('page_size', next)}
        />
      </div>
      <Checkbox checked disabled>
        资格、资源容量及硬冲突持续强制校验
      </Checkbox>
      <Typography.Text type="secondary">
        日期窗口和每页条数只影响初始显示；软冲突调整须限定范围并经授权。
      </Typography.Text>
    </Space>
  );
}

export function AdminPanelView(props: AdminPanelProps) {
  const {
    panel,
    data,
    datasets,
    disabled,
    options,
    kind,
    module,
    record,
    reviewChoices,
    onSelectRow,
    onUpload,
    onDownload,
    loading,
  } = props;
  const { message } = App.useApp();
  const [uploading, setUploading] = useState(false);
  const targetDoctype = Form.useWatch('target_doctype', props.form) || data.target_doctype;
  const staffChangeType = Form.useWatch('change_type', props.form) || data.change_type;
  const resolved = (panel.fields || [])
    .map((field) => resolveField(field, kind))
    .filter((field) => field.key !== 'target_department' || staffChangeType === '调岗')
    .filter(
      (field) =>
        !['item_code', 'item_group'].includes(field.key) ||
        kind === 'dictionary_import' ||
        targetDoctype === 'Therapy Type',
    );
  const raw =
    panel.dataset === 'context'
      ? data
      : (valueAt(datasets, panel.dataset || '') ?? valueAt(data, panel.dataset || ''));
  const rows = collection(raw);
  const domain = Form.useWatch('domain', props.form) || data.domain;
  const mapping = Form.useWatch('mapping', props.form) || data.mapping;
  const fieldValue = (field: Field, source = data) => {
    const projected = collection(datasets.context).find((row) => row.field === field.key)?.value;
    const rawValue =
      kind === 'remote_session' && ['approval_reference', 'recording_reference'].includes(field.key)
        ? projected
        : (valueAt(source, field.key) ?? projected);
    const selected = record?.lookup_labels?.[field.key];
    if (field.type === 'date' && rawValue && dayjs(rawValue).isValid())
      return dayjs(rawValue).format('YYYY-MM-DD');
    return selected && selected.value === rawValue
      ? selected.label
      : valueAt(source, `${field.key}_name`) || rawValue;
  };
  function control(field: Field, readOnly: boolean): ReactNode {
    if (field.key === 'rows' && kind === 'dictionary_import')
      return <DictionaryImportRows disabled={readOnly} />;
    if (field.key === 'test_cases' && kind === 'rule' && domain === '筛查')
      return <ScreeningSamples disabled={readOnly} />;
    if (field.key === 'output_actions')
      return (
        <Select
          mode="multiple"
          disabled={readOnly}
          options={[
            { value: 'print', label: '打印' },
            { value: 'export', label: '导出' },
          ]}
        />
      );
    if (field.key === 'source_rows') return <MigrationSourceRows disabled={readOnly} />;
    if (field.key === 'test_cases' && kind === 'interface_mapping')
      return <MappingSamples disabled={readOnly} mapping={mapping} />;
    if (field.key === 'review_decision')
      return <Radio.Group disabled={readOnly} options={reviewChoices || []} />;
    if (field.key === 'review_comment')
      return (
        <Input.TextArea
          disabled={readOnly}
          rows={4}
          maxLength={4000}
          showCount
          placeholder="请填写与本次结论对应的具体依据"
        />
      );
    if (field.key === 'matrix')
      return (
        <PermissionMatrix
          disabled={readOnly}
          outputOnly={panel.dataset === 'output_matrix'}
          options={options}
        />
      );
    if (field.key === 'grant_scope' && ['temporary_access', 'cover_access'].includes(kind))
      return (
        <GrantScopeControl
          disabled={readOnly}
          options={options}
          module={module}
          company={data.company}
          department={data.department}
        />
      );
    if (field.key === 'checks' && kind === 'inspection') return <InspectionPlan disabled={readOnly} />;
    if (field.key === 'configuration')
      return <ConfigurationControl disabled={readOnly} domain={domain || ''} options={options} />;
    if (field.type === 'json')
      return (
        <StructuredField
          fieldKey={structuredFields.has(field.key) ? field.key : 'checks'}
          disabled={readOnly}
          options={options}
        />
      );
    if (field.type === 'textarea')
      return <Input.TextArea disabled={readOnly} rows={3} maxLength={4000} showCount />;
    if (field.type === 'number')
      return <InputNumber disabled={readOnly} min={1} max={1000000} style={{ width: '100%' }} />;
    if (field.type === 'switch') return <Switch disabled={readOnly} />;
    if (field.type === 'datetime' || field.type === 'date')
      return <DateControl disabled={readOnly} withTime={field.type === 'datetime'} />;
    if (field.type === 'select' || fieldOptions[field.key] || field.key === 'related_incident')
      return (
        <AdminLookupControl
          field={field}
          lookupField={
            ['identity', 'staff_change'].includes(kind) && field.key === 'staff'
              ? 'practitioners'
              : field.key === 'related_incident'
                ? 'related_incident'
                : undefined
          }
          lookupContext={
            field.key === 'related_incident'
              ? { company: data.company, department: data.department }
              : undefined
          }
          module={module}
          options={
            ['identity', 'staff_change'].includes(kind) && field.key === 'staff'
              ? { ...options, staff: options.practitioners || options.staff || [] }
              : kind === 'export_permission'
                ? { ...options, grantable_doctypes: options.output_doctypes || [] }
                : options
          }
          record={record}
          disabled={readOnly}
        />
      );
    return <Input disabled={readOnly} maxLength={1000} autoComplete="off" />;
  }
  function fields() {
    return (
      <GridRow gutter={[20, 0]} className="admin-panel-form">
        {resolved.map((field) => {
          const review = field.key === 'review_decision' || field.key === 'review_comment';
          const contextOnly =
            (!!reviewChoices?.length && !review) ||
            (kind === 'remote_session' && ['approval_reference', 'recording_reference'].includes(field.key));
          const unsupportedRoleScope =
            kind === 'role_profile' &&
            [
              'team',
              'cross_department',
              'grant_scope',
              'sensitive_fields',
              'field_scope',
              'output_scope',
              'print_scope',
            ].includes(field.key);
          const wide = field.type === 'textarea' || field.type === 'json' || review;
          return (
            <Col xs={24} md={wide ? 24 : 12} key={field.key}>
              {contextOnly ? (
                <div className="admin-context-field">
                  <Typography.Text type="secondary">{field.label}</Typography.Text>
                  <div>{display(fieldValue(field))}</div>
                </div>
              ) : (
                <Form.Item
                  name={field.key.includes('.') ? field.key.split('.') : field.key}
                  label={field.label}
                  valuePropName={field.type === 'switch' ? 'checked' : 'value'}
                  extra={
                    unsupportedRoleScope
                      ? '当前沿用原生范围；此自定义设置尚不支持生效，请使用临时或代班授权。'
                      : field.hint
                  }
                  rules={
                    field.required && !disabled ? [{ required: true, message: `请填写${field.label}` }] : []
                  }
                >
                  {control(field, disabled || unsupportedRoleScope)}
                </Form.Item>
              )}
            </Col>
          );
        })}
      </GridRow>
    );
  }
  function facts() {
    const source = raw && !Array.isArray(raw) && !Array.isArray(raw.rows) ? raw : data;
    return (
      <Descriptions
        column={1}
        size="small"
        layout="vertical"
        items={resolved.map((field) => ({
          key: field.key,
          label: field.label,
          children: field.key.includes('status')
            ? status(valueAt(source, field.key))
            : display(fieldValue(field, source)),
        }))}
      />
    );
  }
  function table() {
    const boundedFields = panel.dataset === 'field_scope';
    const columns: AdminColumn[] = panel.columns ||
      raw?.columns || [
        { key: 'name', title: '编号' },
        { key: 'title', title: '事项' },
        { key: 'status', title: '状态', status: true },
      ];
    return (
      <Table<Row>
        rowKey={(row, i) => String(row.name || row.id || row.row || i)}
        size="small"
        pagination={false}
        loading={loading}
        dataSource={rows}
        scroll={boundedFields ? { y: 360 } : { x: 'max-content' }}
        tableLayout={boundedFields ? 'fixed' : undefined}
        locale={{
          emptyText: (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={raw?.notice || '当前对象没有可核验的关联记录'}
            />
          ),
        }}
        columns={columns.map((column, index) => ({
          title: column.title,
          dataIndex: column.key,
          width: boundedFields ? (index === 0 ? '42%' : '29%') : column.width,
          render: (value: any, row: Row) =>
            index === 0 && onSelectRow && (row.name || row.id) ? (
              <Button
                type="link"
                className="admin-row-link"
                onClick={() => onSelectRow(row, panel.dataset || 'rows')}
              >
                {display(valueAt(row, column.key))}
              </Button>
            ) : column.status ? (
              status(column.key === 'status' ? row.runtime_status || value : value)
            ) : (
              display(valueAt(row, column.key))
            ),
        }))}
      />
    );
  }
  function content() {
    if (panel.type === 'form') return fields();
    if (panel.type === 'facts') return facts();
    if (panel.type === 'matrix')
      return (
        <Form.Item name="matrix" noStyle>
          <PermissionMatrix
            disabled={disabled || !!reviewChoices?.length}
            outputOnly={panel.dataset === 'output_matrix'}
            options={options}
          />
        </Form.Item>
      );
    if (panel.type === 'checks' && resolved.length) return fields();
    if (panel.type === 'timeline')
      return rows.length ? (
        <Timeline
          items={rows.map((row, index) => ({
            key: row.name || index,
            color: ['Completed', 'Active', 'Published'].includes(row.status) ? 'green' : 'blue',
            children: (
              <div>
                <Space wrap>
                  <Typography.Text strong>
                    {display(row.occurred_at || row.event_time || row.creation)}
                  </Typography.Text>
                  <Typography.Text>{display(row.title || row.action || row.event)}</Typography.Text>
                  {row.status && status(row.status)}
                </Space>
                <div>{display(row.actor_name || row.user_name || row.full_name)}</div>
                {row.note && <Typography.Paragraph>{display(row.note)}</Typography.Paragraph>}
              </div>
            ),
          }))}
        />
      ) : (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="当前对象尚无实际发生的历史记录" />
      );
    if (panel.type === 'evidence')
      return (
        <Space direction="vertical" style={{ width: '100%' }}>
          {rows.length ? (
            rows.map((file, index) => (
              <div className="admin-evidence-row" key={file.name || index}>
                <div>
                  <Typography.Text strong>
                    {display(file.file_name || file.title || file.name)}
                  </Typography.Text>
                  <div>
                    <Typography.Text type="secondary">
                      {display(file.created_at || file.creation)} ·{' '}
                      {display(file.uploaded_by_name || file.owner_name)}
                    </Typography.Text>
                  </div>
                </div>
                {onDownload && (
                  <Button
                    onClick={async () => {
                      try {
                        await onDownload(file);
                      } catch (error) {
                        message.error((error as Error).message || '证据下载未完成');
                      }
                    }}
                  >
                    核验并下载
                  </Button>
                )}
              </div>
            ))
          ) : (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="尚未上传可核验的证据材料" />
          )}
          {onUpload && (
            <Upload
              showUploadList={false}
              accept=".pdf,application/pdf"
              disabled={disabled || uploading || !record?.name}
              beforeUpload={async (file) => {
                setUploading(true);
                try {
                  await onUpload(file);
                } catch (error) {
                  message.error((error as Error).message || '材料上传未完成');
                } finally {
                  setUploading(false);
                }
                return false;
              }}
            >
              <Button icon={<UploadOutlined />} disabled={disabled || !record?.name} loading={uploading}>
                上传证据材料
              </Button>
            </Upload>
          )}
          {!record?.name && onUpload && (
            <Typography.Text type="secondary">先保存当前记录，再关联证据材料。</Typography.Text>
          )}
        </Space>
      );
    return (
      <>
        {table()}
        {resolved.length > 0 && (
          <Collapse
            className="admin-panel-inputs"
            items={[{ key: 'inputs', label: '核对输入与预期结果', children: fields() }]}
          />
        )}
      </>
    );
  }
  return (
    <Card
      className={`admin-v11-panel admin-v11-panel-${panel.type}`}
      title={panel.title}
      loading={loading && panel.type === 'facts'}
    >
      {content()}
      {panel.note && <Alert showIcon type="info" message={panel.note} className="admin-panel-note" />}
    </Card>
  );
}

export default AdminPanelView;
