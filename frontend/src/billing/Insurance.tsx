import {
  Alert,
  Card,
  Form,
  Input,
  InputNumber,
  Modal,
  Pagination,
  Select,
  Space,
  Tabs,
  Tag,
  Typography,
} from 'antd';
import { useEffect, useState } from 'react';
import {
  ActionBar,
  AuditTrail,
  Button,
  C,
  ClinicalDate,
  ClinicalDrawer,
  CompactTable,
  Facts,
  ReviewFields,
  type Row,
  required,
  StaffPicker,
  State,
  Summary,
  stamp,
  useBilling,
  useRemote,
} from './shared';
import './insurance.css';
import EvidenceUpload from './EvidenceUpload';

const labels: Record<string, string> = {
  qualification: '人员资质',
  department: '科室范围',
  max_units: '周期数量',
  max_amount: '周期金额',
  min_gap: '治疗间隔',
  combination: '组合限制',
  order_total: '医嘱总次数',
  max_days: '治疗日期数',
};
const settingOptions = [
  { value: 'Inpatient', label: '住院' },
  { value: 'Outpatient', label: '门诊' },
  { value: 'Bedside', label: '床旁' },
];
function NativePick({
  company,
  doctype,
  value,
  onChange,
  multiple = false,
  ...rest
}: {
  company: string;
  doctype: string;
  value?: any;
  onChange?: (v: any) => void;
  multiple?: boolean;
  [key: string]: any;
}) {
  const [search, setSearch] = useState('');
  const q = useRemote(
    () => C('preview', { menu: '04', action: 'insurance.sources', data: { company, doctype, search } }),
    [company, doctype, search],
  );
  return (
    <Select
      {...rest}
      mode={multiple ? 'multiple' : undefined}
      value={value}
      onChange={onChange}
      showSearch
      filterOption={false}
      onSearch={setSearch}
      loading={q.busy}
      options={q.data?.rows || []}
      placeholder={q.error || '查询并选择原始资料'}
    />
  );
}
function Field({ name, label, children }: { name: any; label: string; children?: any }) {
  return (
    <Form.Item name={name} label={label} rules={required}>
      {children || <Input />}
    </Form.Item>
  );
}
function ScopeFields({ company }: { company: string }) {
  return (
    <>
      <Field name="title" label="版本名称" />
      <Field name="payor" label="险种 / 支付方">
        <NativePick company={company} doctype="Insurance Payor" />
      </Field>
      <Field name="jurisdiction" label="统筹地区" />
      <Field name="source_reference" label="实际政策来源及文件版本">
        <Input.TextArea rows={2} />
      </Field>
      <Field name="valid_from" label="适用开始日期">
        <ClinicalDate />
      </Field>
      <Field name="valid_to" label="适用结束日期">
        <ClinicalDate />
      </Field>
    </>
  );
}
function CodeRows({ company }: { company: string }) {
  return (
    <Form.List
      name="catalog"
      rules={[
        {
          validator: (_, v) =>
            v?.length ? Promise.resolve() : Promise.reject(new Error('请添加实际编码映射')),
        },
      ]}
    >
      {(fields, { add, remove }) => (
        <>
          <div className="insurance-code-rows">
            {fields.map((f) => (
              <Card
                size="small"
                key={f.key}
                title={`编码映射 ${f.name + 1}`}
                extra={
                  <Button danger type="text" onClick={() => remove(f.name)}>
                    移除
                  </Button>
                }
              >
                <div className="insurance-form-grid">
                  <Field name={[f.name, 'key']} label="映射标识" />
                  <Field name={[f.name, 'therapy_type']} label="康复项目">
                    <NativePick company={company} doctype="Therapy Type" />
                  </Field>
                  <Field name={[f.name, 'item_code']} label="原始收费项目">
                    <NativePick company={company} doctype="Item" />
                  </Field>
                  <Field name={[f.name, 'code_system']} label="医保编码系统">
                    <NativePick company={company} doctype="Code System" />
                  </Field>
                  <Field name={[f.name, 'code_value']} label="正式医保编码">
                    <NativePick company={company} doctype="Code Value" />
                  </Field>
                  <Field name={[f.name, 'source_uom']} label="原生收费单位">
                    <NativePick company={company} doctype="UOM" />
                  </Field>
                  <Field name={[f.name, 'unit']} label="医保计量单位" />
                  <Field name={[f.name, 'unit_basis']} label="实际量依据">
                    <Select
                      options={[
                        { value: 'Session', label: '治疗次数' },
                        { value: 'Minute', label: '实际分钟' },
                        { value: 'InvoiceQuantity', label: '原始收费数量' },
                      ]}
                    />
                  </Field>
                  <Field name={[f.name, 'units_per_basis']} label="每单位换算量">
                    <Input placeholder="明确十进制换算量" />
                  </Field>
                  <Field name={[f.name, 'care_settings']} label="适用场景">
                    <Select mode="multiple" options={settingOptions} />
                  </Field>
                </div>
              </Card>
            ))}
          </div>
          <Button onClick={() => add({})}>添加编码映射</Button>
        </>
      )}
    </Form.List>
  );
}
function Condition({
  index,
  form,
  company,
  entries,
}: {
  index: number;
  form: any;
  company: string;
  entries: Row[];
}) {
  const kind = Form.useWatch(['rules', index, 'kind'], form);
  const period = Form.useWatch(['rules', index, 'params', 'period'], form);
  const n = (k: string) => [index, 'params', k];
  return (
    <div className="insurance-form-grid">
      <Field name={[index, 'key']} label="条件标识" />
      <Field name={[index, 'title']} label="条件名称" />
      <Field name={[index, 'kind']} label="结构化条件">
        <Select
          options={Object.entries(labels).map(([value, label]) => ({ value, label }))}
          onChange={() => form.setFieldValue(['rules', index, 'params'], {})}
        />
      </Field>
      <Field name={[index, 'entries']} label="适用编码项">
        <Select mode="multiple" options={entries} />
      </Field>
      <Field name={[index, 'stages']} label="核验环节">
        <Select
          mode="multiple"
          options={[
            { value: 'Order', label: '医嘱开立' },
            { value: 'Schedule', label: '排程' },
            { value: 'Execution', label: '实际执行' },
            { value: 'Billing', label: '计费' },
          ]}
        />
      </Field>
      <Field name={[index, 'severity']} label="级别">
        <Select
          options={[
            { value: 'Block', label: '阻断' },
            { value: 'Warn', label: '提示' },
          ]}
        />
      </Field>
      {kind === 'qualification' && (
        <>
          <Field name={n('roles')} label="核验岗位">
            <Select
              mode="multiple"
              options={[
                { value: 'requester', label: '开立医师' },
                { value: 'reviewer', label: '审核医师' },
                { value: 'therapist', label: '实际治疗师' },
              ]}
            />
          </Field>
          <Field name={n('codes')} label="院方资质类型">
            <Select mode="tags" tokenSeparators={[',', '，']} />
          </Field>
          <Field name={n('match')} label="匹配方式">
            <Select
              options={[
                { value: 'All', label: '全部具备' },
                { value: 'Any', label: '至少一项' },
              ]}
            />
          </Field>
        </>
      )}
      {kind === 'department' && (
        <Field name={n('departments')} label="允许科室">
          <NativePick company={company} doctype="Medical Department" multiple />
        </Field>
      )}
      {['max_units', 'max_amount', 'max_days', 'order_total'].includes(kind) && (
        <Field name={n('maximum')} label="上限">
          {kind === 'max_days' ? <InputNumber min={1} max={10000} /> : <Input />}
        </Field>
      )}
      {kind === 'min_gap' && (
        <>
          <Field name={n('minutes')} label="最小间隔分钟">
            <InputNumber min={1} max={527040} />
          </Field>
          <Field name={n('gap_basis')} label="间隔口径">
            <Select
              options={[
                { value: 'StartToStart', label: '开始到开始' },
                { value: 'EndToStart', label: '结束到下次开始' },
              ]}
            />
          </Field>
        </>
      )}
      {['max_units', 'max_amount', 'max_days', 'combination'].includes(kind) && (
        <>
          <Field name={n('period')} label="统计周期">
            <Select
              onChange={() => {
                const params = { ...form.getFieldValue(['rules', index, 'params']) };
                delete params.days;
                delete params.week_starts_on;
                form.setFieldValue(['rules', index, 'params'], params);
              }}
              options={[
                { value: 'CalendarDay', label: '自然日' },
                { value: 'CalendarWeek', label: '自然周' },
                { value: 'CalendarMonth', label: '自然月' },

                { value: 'RollingDays', label: '滚动时长' },
                { value: 'RollingCalendarDays', label: '滚动自然日' },
              ]}
            />
          </Field>
          <Field name={n('time_basis')} label="时间口径">
            <Select
              options={[
                { value: 'Service', label: '实际服务时间' },
                { value: 'Posting', label: '实际过账时间' },
              ]}
            />
          </Field>
          {period === 'CalendarWeek' && (
            <Field name={n('week_starts_on')} label="每周开始日">
              <Select
                options={['周一', '周二', '周三', '周四', '周五', '周六', '周日'].map((label, value) => ({
                  label,
                  value,
                }))}
              />
            </Field>
          )}
          {['RollingDays', 'RollingCalendarDays'].includes(period) && (
            <Field name={n('days')} label="滚动天数">
              <InputNumber min={1} max={366} />
            </Field>
          )}
        </>
      )}
      {['max_units', 'max_amount', 'max_days', 'min_gap', 'combination'].includes(kind) && (
        <Field name={n('include_planned')} label="是否纳入未执行安排">
          <Select
            options={[
              { value: false, label: '仅实际发生' },
              { value: true, label: '包含已计划安排' },
            ]}
          />
        </Field>
      )}
      {['max_units', 'max_amount'].includes(kind) && (
        <Field name={n('financial_basis')} label="财务数量口径">
          <Select
            options={[
              { value: 'NotApplicable', label: '不涉及财务' },
              { value: 'GrossDebits', label: '原始正向发生额' },
              { value: 'NetCharges', label: '扣除有效冲正的净额' },
            ]}
          />
        </Field>
      )}
      {kind === 'max_amount' && (
        <>
          <Field name={n('currency')} label="币种">
            <NativePick company={company} doctype="Currency" />
          </Field>
          <Field name={n('amount_basis')} label="金额口径">
            <Select
              options={[
                { value: 'LineNetAmount', label: '原始行净额' },
                { value: 'InsuranceAmount', label: '医保支付额' },
              ]}
            />
          </Field>
        </>
      )}
      {kind === 'combination' && (
        <>
          <Field name={n('mode')} label="组合要求">
            <Select
              options={[
                { value: 'AnyPair', label: '任意两项组合' },
                { value: 'AllTogether', label: '全部项目组合' },
              ]}
            />
          </Field>
          <Field name={n('presence_basis')} label="发生口径">
            <Select
              options={[
                { value: 'PerformedServices', label: '实际服务' },
                { value: 'GrossBilled', label: '正向收费' },
                { value: 'NetBilled', label: '净收费' },
              ]}
            />
          </Field>
        </>
      )}
    </div>
  );
}

export default function Insurance({ company, refresh }: { company: string; refresh: number }) {
  const ui = useBilling();
  const [tab, setTab] = useState('rules');
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState('');
  const [revision, setRevision] = useState(0);
  const [selected, setSelected] = useState('');
  const [mode, setMode] = useState('');
  const [form] = Form.useForm();
  const list = useRemote(
    () => C('queue', { menu: '04', filters: { company, tab, search }, page }),
    [company, tab, search, page, refresh, revision],
  );
  const current = useRemote(
    () => (selected ? C('detail', { menu: '04', name: selected }) : Promise.resolve(undefined)),
    [selected, revision, refresh],
  );
  const opts = useRemote(
    () => C('preview', { menu: '04', action: 'insurance.options', data: { company } }),
    [company, revision],
  );
  const checks = useRemote(
    () =>
      mode === 'trial'
        ? C('preview', { menu: '04', action: 'insurance.checks', data: { company } })
        : Promise.resolve({ rows: [] }),
    [mode, company],
  );
  const d = current.data;
  const value = d?.content || {};
  const definition = value.definition || {};
  const selectedCodes = Form.useWatch('codes', form) || [];
  const reviewDecision = Form.useWatch('decision', form);
  const reviewReason = Form.useWatch('reason', form);
  const reviewConfirmed = Form.useWatch('confirmed', form);
  const selectedTrial = Form.useWatch('trial', form);
  const trialReady = (trial?: Row) => {
    const data = trial?.content;
    if (!data || data.rule_digest !== d?.content_digest || !data.rows?.length) return false;
    const approved = new Set(
      (d?.related || [])
        .filter(
          (r: Row) =>
            r.kind === 'InsuranceDisposition' && r.status === 'Published' && r.content.trial === trial?.name,
        )
        .map((r: Row) => r.content.check),
    );
    return data.rows.every(
      (r: Row) => !r.missing && r.after.status !== 'Unknown' && (!r.changed || approved.has(r.check)),
    );
  };
  const readyToSubmit =
    d?.kind !== 'InsuranceRule' ||
    (d.related || []).some((r: Row) => r.kind === 'InsuranceTrial' && trialReady(r));
  const entries = (opts.data?.codes || [])
    .filter((c: Row) => selectedCodes.includes(c.name))
    .flatMap((c: Row) =>
      (c.content.definition.catalog || []).map((x: Row) => ({
        value: x.key,
        label: `${x.key} · ${x.therapy_type}`,
      })),
    );
  // biome-ignore lint/correctness/useExhaustiveDependencies: changing institution clears selected business context.
  useEffect(() => {
    setSelected('');
    setPage(1);
    setMode('');
  }, [company]);
  const reload = () => {
    setRevision((x) => x + 1);
    ui.setDirty(false);
  };
  const open = (next: string, initial: Row = {}) => {
    form.resetFields();
    form.setFieldsValue(initial);
    setMode(next);
    ui.setDirty(false);
  };
  const edit = (kind: string, previous = false) =>
    open(kind, {
      ...(d?.kind === kind ? definition : {}),
      ...(previous
        ? { previous: d?.name, name: undefined }
        : { name: d?.kind === kind ? d?.name : undefined, previous: undefined }),
      company,
    });
  const close = () => {
    if (ui.writing || ui.pending) return;
    if (!ui.dirty) {
      setMode('');
      return;
    }
    Modal.confirm({
      title: '有尚未保存的内容',
      content: '可以继续填写，或放弃本次修改后返回列表。',
      okText: '放弃修改',
      cancelText: '继续填写',
      onOk: () => {
        form.resetFields();
        ui.setDirty(false);
        setMode('');
      },
    });
  };
  const perform = async (action: string, data: Row) => {
    const result = await ui.perform(action, data);
    reload();
    setMode('');
    setSelected(result.name || selected);
    return result;
  };
  const save = async () => {
    const v = await form.validateFields();
    const kind = mode === 'InsuranceCode' ? 'code' : 'rule';
    await perform(`insurance.${kind}.save`, {
      company,
      name: v.name,
      expected: d?.modified,
      previous: v.previous,
      content: v,
    });
  };
  const submit = async () => {
    const v = await form.validateFields();
    let action = '';
    let data: Row = { ...v, name: d?.name, expected: d?.modified, company };
    if (mode === 'submit')
      action = d?.kind === 'InsuranceCode' ? 'insurance.code.submit' : 'insurance.rule.submit';
    if (mode === 'review')
      action = (
        {
          InsuranceCode: 'insurance.code.review',
          InsuranceRule: 'insurance.rule.review',
          InsuranceDisposition: 'insurance.disposition.review',
          InsuranceRetirement: 'insurance.retirement.review',
        } as Row
      )[d?.kind || ''];
    if (mode === 'trial') action = 'insurance.rule.trial';
    if (mode === 'disposition') action = 'insurance.trial.disposition';
    if (mode === 'retire') action = 'insurance.rule.retire';
    if (mode === 'exception') {
      action = 'insurance.exception.review';
      data = { ...data, check: d?.name };
    }
    await perform(action, data);
  };
  const rowColumns = [
    {
      title: '业务编号',
      dataIndex: 'name',
      render: (v: string) => (
        <Button type="link" onClick={() => setSelected(v)}>
          {v}
        </Button>
      ),
    },
    { title: '名称', dataIndex: 'title' },
    {
      title: '地区 / 险种',
      render: (_: any, r: Row) =>
        `${r.content?.definition?.jurisdiction || '—'} / ${r.content?.definition?.payor || '—'}`,
    },
    { title: '版本', dataIndex: 'revision' },
    { title: '状态', dataIndex: 'status', render: (v: any) => <State value={v} /> },
    { title: '生效日期', render: (_: any, r: Row) => r.content?.definition?.valid_from || stamp(r.modified) },
  ];
  return (
    <div className="insurance-workspace">
      <Tabs
        activeKey={tab}
        onChange={(v) => {
          setTab(v);
          setPage(1);
          setSelected('');
        }}
        items={[
          { key: 'rules', label: '规则库' },
          { key: 'codes', label: '项目编码' },
          { key: 'exceptions', label: '校验异常' },
          { key: 'history', label: '发布历史' },
          { key: 'trials', label: '试算与处置' },
        ]}
      />
      <div className="insurance-filter">
        <Input.Search
          placeholder="规则名称 / 业务编号"
          allowClear
          onSearch={(v) => {
            setSearch(v);
            setPage(1);
          }}
        />
        <Button
          onClick={() => {
            setSearch('');
            setPage(1);
            reload();
          }}
        >
          重置
        </Button>
        <Button onClick={() => list.reload()}>刷新</Button>
      </div>
      {list.error && <Alert type="error" showIcon title={list.error} />}
      <Card
        size="small"
        title={tab === 'exceptions' ? '异常清单 · 按发生时规则版本复核' : '已审核院内配置 · 规则版本分开管理'}
        loading={list.busy}
      >
        <CompactTable
          rows={list.data?.rows || []}
          columns={
            tab === 'exceptions'
              ? [
                  ...rowColumns.slice(0, 2),
                  { title: '患者', dataIndex: 'patient_name' },
                  { title: '原执行 / 费用', dataIndex: 'source_name' },
                  ...rowColumns.slice(4),
                ]
              : rowColumns
          }
          rowSelection={{
            type: 'radio',
            selectedRowKeys: selected ? [selected] : [],
            onChange: (keys: any) => setSelected(keys[0]),
          }}
        />
        <Pagination current={page} total={list.data?.total || 0} pageSize={20} onChange={setPage} />
      </Card>
      <Typography.Paragraph type="secondary" className="insurance-footnote">
        规则来源、适用范围及生效时间须经院方确认。缺失资料单独显示；试算、复核和规则发布均不会直接产生费用。
      </Typography.Paragraph>
      {current.error && <Alert type="error" showIcon title={current.error} />}{' '}
      {d && (
        <Card
          size="small"
          title={`${d.title || '医保异常'} · ${d.revision ? `V${d.revision}` : d.name}`}
          extra={<State value={d.status} />}
        >
          <Facts
            items={[
              { label: '当前业务号', value: d.name },
              { label: '患者', value: d.patient_name || d.patient },
              {
                label: '来源与版本',
                value: definition.source_reference || value.policy_content?.source_reference,
              },
              {
                label: '适用期间',
                value: definition.valid_from ? `${definition.valid_from} 至 ${definition.valid_to}` : '—',
              },
              { label: '申请人', value: d.author_name },
              { label: '专业审核人', value: d.reviewer_name },
              { label: '原生医保适用范围', value: value.activation?.scope },
              { label: '将替换原规则版本', value: value.activation?.replaces },
              { label: '原规则系列', value: value.activation?.family },
              ...(value.check
                ? [
                    { label: '原校验记录', value: value.check },
                    { label: '原校验规则版本', value: value.policy?.name },
                    { label: '原业务来源', value: value.source_name },
                  ]
                : []),
            ]}
          />
          {definition.catalog && (
            <CompactTable
              rows={definition.catalog}
              rowKey="key"
              columns={[
                { title: '项目', dataIndex: 'therapy_type' },
                { title: '收费项目', dataIndex: 'item_code' },
                { title: '医保编码', dataIndex: 'code_value' },
                { title: '单位', dataIndex: 'unit' },
                { title: '实际量换算', dataIndex: 'units_per_basis' },
              ]}
            />
          )}
          {value.policy?.rules && (
            <CompactTable
              rows={value.policy.rules}
              rowKey="key"
              columns={[
                { title: '条件', dataIndex: 'title' },
                { title: '结构化来源', dataIndex: 'kind', render: (v: string) => labels[v] },
                {
                  title: '级别',
                  dataIndex: 'severity',
                  render: (v: string) => (
                    <Tag color={v === 'Block' ? 'red' : 'gold'}>{v === 'Block' ? '阻断' : '提示'}</Tag>
                  ),
                },
                { title: '适用环节', dataIndex: 'stages', render: (v: any) => v.join(' / ') },
              ]}
            />
          )}
          {d.kind === 'InsuranceTrial' && (
            <>
              <Summary
                items={[
                  { title: '测试样本', value: value.rows.length },
                  { title: '存在差异', value: value.rows.filter((r: Row) => r.changed).length },
                  { title: '资料待核实', value: value.rows.filter((r: Row) => r.missing).length },
                ]}
              />
              <CompactTable
                rows={value.rows}
                rowKey="check"
                columns={[
                  { title: '测试样本', dataIndex: 'check' },
                  { title: '原版结论', render: (_: any, r: Row) => <State value={r.before.status} /> },
                  { title: '新版结论', render: (_: any, r: Row) => <State value={r.after.status} /> },
                  {
                    title: '变化',
                    dataIndex: 'changed',
                    render: (v: boolean) => (v ? '须核对处置' : '一致'),
                  },
                ]}
              />
            </>
          )}
          {value.result?.findings && (
            <CompactTable
              rows={value.result.findings}
              rowKey={(r: Row, i: number) => `${r.rule}-${i}`}
              columns={[
                { title: '核验条件', dataIndex: 'rule' },
                { title: '原始依据与结论', dataIndex: 'message' },
                { title: '状态', dataIndex: 'status', render: (v: any) => <State value={v} /> },
              ]}
            />
          )}
          {value.input_snapshot && (
            <>
              <Typography.Paragraph type="secondary">
                原始输入快照 · 历史来源 {value.history_count} 条 · 摘要 {value.original_digest}
              </Typography.Paragraph>
              <CompactTable
                rows={value.input_snapshot}
                rowKey="id"
                columns={[
                  { title: '原服务', dataIndex: 'id' },
                  { title: '原项目', dataIndex: 'therapy_type' },
                  { title: '服务时间', dataIndex: 'service_at' },
                  { title: '实际数量', dataIndex: 'quantity' },
                  {
                    title: '分钟 / 次数',
                    render: (_: any, r: Row) => `${r.minutes ?? '—'} / ${r.sessions ?? '—'}`,
                  },
                ]}
              />
            </>
          )}
          {(d.reviews || []).map((r: Row) => (
            <Card
              key={r.name}
              size="small"
              title={`${r.title} · ${stamp(r.modified)}`}
              extra={
                <Button type="link" onClick={() => setSelected(r.name)}>
                  {r.kind === 'ExceptionRecheck' ? '查看重检详情' : '查看复核详情'}
                </Button>
              }
            >
              <Facts
                items={[
                  { label: '办理人', value: r.author_name },
                  { label: '结论 / 依据', value: r.content.reason || r.content.result?.status },
                ]}
              />
              {r.content.file?.url && (
                <Typography.Link href={r.content.file.url} target="_blank">
                  查看原私有证据
                </Typography.Link>
              )}
            </Card>
          ))}
          {value.reason && (
            <Facts
              items={[
                { label: '原因', value: value.reason },
                { label: '处理方案', value: value.plan || value.impact },
                { label: '证据文件', value: value.file?.file_name },
              ]}
            />
          )}
          {value.file?.url && (
            <Typography.Link href={value.file.url} target="_blank">
              查看原私有证据
            </Typography.Link>
          )}
          <AuditTrail rows={d.events || []} />
          <Space wrap>
            {['InsuranceCode', 'InsuranceRule'].includes(d.kind) &&
              ['Draft', 'Returned'].includes(d.status) && (
                <>
                  <Button disabled={!opts.data?.can_edit} onClick={() => edit(d.kind)}>
                    编辑草稿
                  </Button>
                  {d.kind === 'InsuranceRule' && <Button onClick={() => open('trial')}>规则试算</Button>}
                  <Button
                    type="primary"
                    disabled={!opts.data?.can_edit || !readyToSubmit}
                    onClick={() => open('submit')}
                  >
                    提交专业审核
                  </Button>
                </>
              )}
            {d.status === 'PendingReview' && (
              <Button disabled={!opts.data?.can_review_config} type="primary" onClick={() => open('review')}>
                核对证据并审核
              </Button>
            )}
            {['InsuranceCode', 'InsuranceRule'].includes(d.kind) &&
              ['Published', 'Suspended'].includes(d.status) && (
                <Button disabled={!opts.data?.can_edit} onClick={() => edit(d.kind, true)}>
                  申请下一版本
                </Button>
              )}
            {d.kind === 'InsuranceRule' && d.status === 'Published' && (
              <Button disabled={!opts.data?.can_edit} onClick={() => open('retire')}>
                申请停用
              </Button>
            )}
            {d.kind === 'InsuranceTrial' && <Button onClick={() => open('disposition')}>试算差异处置</Button>}
            {d.kind === 'Exception' && (
              <>
                <Button disabled={!opts.data?.can_review} onClick={() => open('exception')}>
                  人工复核
                </Button>
                <Button
                  disabled={!opts.data?.can_review}
                  onClick={() => perform('insurance.exception.recheck', { check: d.name })}
                >
                  按原规则重新校验
                </Button>
                <Button onClick={() => ui.go('/12/01')}>查看人员资质</Button>
              </>
            )}
            {d.kind === 'ExceptionRecheck' && (
              <Button
                disabled={value.result?.status !== 'Pass'}
                onClick={() =>
                  ui.go(
                    `/08/01?source=${encodeURIComponent(value.source_name || '')}&source_kind=${encodeURIComponent(value.source_kind || '')}&check=${encodeURIComponent(value.check)}`,
                  )
                }
              >
                进入计费核对
              </Button>
            )}
            {(d.related || []).map((r: Row) => (
              <Button key={r.name} type="link" onClick={() => setSelected(r.name)}>
                {r.title} · <State value={r.status} />
              </Button>
            ))}
          </Space>
        </Card>
      )}
      <ActionBar>
        <Button
          disabled={!opts.data?.can_edit}
          onClick={() => {
            setSelected('');
            open('InsuranceCode');
          }}
        >
          维护项目编码
        </Button>
        <Button
          disabled={!opts.data?.can_edit}
          onClick={() => {
            setSelected('');
            open('InsuranceRule', { rules: [{ key: 'condition-1', params: {} }] });
          }}
        >
          新建规则版本
        </Button>
        <Button onClick={() => setTab('exceptions')}>处理校验异常</Button>
      </ActionBar>
      <ClinicalDrawer
        title={
          mode === 'InsuranceCode'
            ? '医保项目编码映射'
            : mode === 'InsuranceRule'
              ? '医保规则条件编辑'
              : (
                  {
                    submit: '提交专业审核',
                    review: '规则与证据专业审核',
                    trial: '升级规则试算与差异评估',
                    disposition: '试算差异处置与提交限制',
                    retire: '规则停用及影响确认',
                    exception: '医保人工复核与证据',
                  } as Row
                )[mode] || ''
        }
        open={!!mode}
        onClose={() => setMode('')}
        form={form}
        draft={['InsuranceCode', 'InsuranceRule'].includes(mode) ? save : undefined}
        footer={
          <Space>
            <Button onClick={close}>返回列表</Button>
            <Button
              type="primary"
              disabled={
                ui.writing ||
                !!ui.pending ||
                (mode === 'review' && (!reviewDecision || !reviewReason?.trim() || !reviewConfirmed)) ||
                (mode === 'submit' &&
                  d?.kind === 'InsuranceRule' &&
                  !trialReady((d.related || []).find((r: Row) => r.name === selectedTrial)))
              }
              onClick={['InsuranceCode', 'InsuranceRule'].includes(mode) ? save : submit}
            >
              {mode === 'review'
                ? '提交本次审核结论'
                : mode === 'trial'
                  ? '执行规则试算'
                  : mode === 'InsuranceCode'
                    ? '保存编码草稿'
                    : mode === 'InsuranceRule'
                      ? '保存规则草稿'
                      : '确认提交'}
            </Button>
          </Space>
        }
      >
        <Alert
          showIcon
          type="info"
          title="以实际来源与本次版本为准"
          description="编码复核与规则发布分别办理；专业审核不替代医保源系统回执。"
        />
        <Form form={form} layout="vertical" onValuesChange={() => ui.setDirty(true)}>
          <Form.Item name="name" hidden>
            <Input />
          </Form.Item>
          <Form.Item name="previous" hidden>
            <Input />
          </Form.Item>
          {['InsuranceCode', 'InsuranceRule'].includes(mode) && (
            <>
              <div className="insurance-form-grid">
                <ScopeFields company={company} />
                {mode === 'InsuranceCode' ? (
                  <Field name="source_version" label="医保目录来源版本" />
                ) : (
                  <>
                    <Field name="review_due_on" label="院方复核截止日">
                      <ClinicalDate />
                    </Field>
                    <Field name="scope_anchor" label="原生已审核医保适用范围">
                      <Select
                        options={opts.data?.scopes || []}
                        placeholder="明确选择机构、地区、险种所绑定的原规则系列"
                      />
                    </Field>
                    <Field name="codes" label="已专业复核的编码版本">
                      <Select
                        mode="multiple"
                        options={(opts.data?.codes || []).map((c: Row) => ({
                          value: c.name,
                          label: `${c.title} · V${c.revision}`,
                        }))}
                      />
                    </Field>
                  </>
                )}
              </div>
              {mode === 'InsuranceRule' && (
                <Alert
                  type="warning"
                  showIcon
                  title="本次建立该明确适用系列的下一版本"
                  description="审核会复核所选原生机构范围、支付方、地区、生效期间及原规则系列；发布后在该范围选择新版。已有费用与原校验保留，受影响支付关联仍须重新核对。"
                />
              )}
              {mode === 'InsuranceCode' ? (
                <CodeRows company={company} />
              ) : (
                <Form.List name="rules">
                  {(fields, { add, remove }) => (
                    <>
                      {fields.map((f) => (
                        <Card
                          size="small"
                          key={f.key}
                          title={`规则条件 ${f.name + 1}`}
                          extra={<Button onClick={() => remove(f.name)}>移除</Button>}
                        >
                          <Condition index={f.name} form={form} company={company} entries={entries} />
                        </Card>
                      ))}
                      <Button onClick={() => add({ params: {} })}>添加结构化条件</Button>
                    </>
                  )}
                </Form.List>
              )}
            </>
          )}
          {mode === 'submit' && (
            <>
              <Field name="reviewer" label="独立医保专业审核人">
                <StaffPicker company={company} capability="insurance_review" />
              </Field>
              {d?.kind === 'InsuranceRule' && (
                <Field name="trial" label="本次规则试算批次">
                  <Select
                    options={(d.related || [])
                      .filter((r: Row) => r.kind === 'InsuranceTrial')
                      .map((r: Row) => ({ value: r.name, label: `${r.title} · ${stamp(r.modified)}` }))}
                  />
                </Field>
              )}
            </>
          )}
          {mode === 'review' && (
            <>
              <Facts
                items={[
                  { label: '原对象', value: d?.name },
                  { label: '版本', value: d?.revision },
                  { label: '申请人', value: d?.author_name },
                  { label: '实际适用日期', value: definition.valid_from },
                  { label: '明确原生适用范围', value: value.activation?.scope },
                  { label: '将替换原规则', value: value.activation?.replaces },
                  { label: '原规则系列', value: value.activation?.family },
                ]}
              />
              <ReviewFields form={form} approveLabel="同意按范围生效" />
            </>
          )}
          {mode === 'trial' && (
            <>
              <Field name="checks" label="已封存业务样本">
                <Select mode="multiple" options={checks.data?.rows || []} />
              </Field>
              <Alert type="warning" showIcon title="仅对比原版与新版结果，不更改原执行、费用或患者记录。" />
            </>
          )}
          {mode === 'disposition' && (
            <>
              <Field name="check" label="存在差异的测试样本">
                <Select
                  options={(value.rows || [])
                    .filter((r: Row) => r.changed)
                    .map((r: Row) => ({ value: r.check, label: r.check }))}
                />
              </Field>
              <Field name="reason" label="差异原因">
                <Input.TextArea rows={3} />
              </Field>
              <Field name="plan" label="处理方案及责任范围">
                <Input.TextArea rows={4} />
              </Field>
              <Field name="file" label="私有证据附件">
                <EvidenceUpload record={d?.name || ''} expectedModified={d?.modified || ''} />
              </Field>
              <Field name="reviewer" label="方案独立审核人">
                <StaffPicker company={company} capability="insurance_review" />
              </Field>
            </>
          )}
          {mode === 'retire' && (
            <>
              <Field name="reason" label="停用依据">
                <Input.TextArea />
              </Field>
              <Field name="impact" label="业务影响与替代安排">
                <Input.TextArea rows={4} />
              </Field>
              <Field name="reviewer" label="独立审核人">
                <StaffPicker company={company} capability="insurance_review" />
              </Field>
            </>
          )}
          {mode === 'exception' && (
            <>
              <Field name="conclusion" label="处置方式">
                <Select
                  onChange={() => form.setFieldsValue({ reason: undefined, approved_plan: undefined })}
                  options={[
                    { value: 'CorrectData', label: '补齐数据后按原规则重检' },
                    { value: 'MaintainBlock', label: '保留阻断并交责任人核对' },
                    { value: 'PolicyException', label: '引用已审批的院方例外方案' },
                  ]}
                />
              </Field>
              <Field name="reason" label="实际复核依据">
                <Input.TextArea rows={4} />
              </Field>
              <Field name="file" label="私有证据附件">
                <EvidenceUpload record={d?.name || ''} expectedModified={d?.modified || ''} />
              </Field>
              <Form.Item name="approved_plan" label="已审核例外方案编号（采用例外时必填）">
                <Input />
              </Form.Item>
              <Alert type="warning" title="复核意见不能直接忽略阻断，原校验快照和实际治疗保留。" />
            </>
          )}
        </Form>
      </ClinicalDrawer>
    </div>
  );
}
export { Insurance };
