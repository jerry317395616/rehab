import { ArrowLeftOutlined, SearchOutlined } from '@ant-design/icons';
import { useLocation } from '@umijs/max';
import { Alert, Card, Checkbox, Form, Input, Pagination, Select, Tabs, Typography } from 'antd';
import type { Key } from 'react';
import { useEffect, useState } from 'react';
import { SourceEvidence } from './SourceEvidence';
import type { Row } from './shared';
import {
  ActionBar,
  AuditTrail,
  Button,
  C,
  ClinicalDate,
  ClinicalDrawer,
  CompactTable,
  content,
  Evidence,
  Facts,
  feeContent,
  Identity,
  Loading,
  money,
  ReviewFields,
  required,
  StaffPicker,
  State,
  Summary,
  t,
  useBilling,
  useRemote,
} from './shared';

export function Billing({ company, refresh }: { company: string; refresh: number }) {
  const ui = useBilling();
  const location = useLocation();
  const [view, setView] = useState('all');
  const [search, setSearch] = useState('');
  const [query, setQuery] = useState('');
  const [date, setDate] = useState('');
  const [status, setStatus] = useState('');
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Row>();
  const [focused, setFocused] = useState('');
  const [department, setDepartment] = useState('');
  const scopes = useRemote(() => C('options', { company }), [company]);
  const [batch, setBatch] = useState<Row>();
  const [revision, setRevision] = useState(0);
  const q = useRemote(
    () =>
      C('queue', { menu: '01', filters: { company, department, view, search: query, date, status }, page }),
    [company, department, view, query, date, status, page, refresh, revision],
  );
  useEffect(() => {
    const name = new URLSearchParams(location.search).get('record');
    if (name) setSelected({ name });
  }, [location.search]);
  const reload = () => {
    setRevision((v) => v + 1);
  };
  const back = () => {
    ui.setDirty(false);
    setSelected(undefined);
    setBatch(undefined);
    reload();
  };
  if (batch)
    return (
      <Batch
        company={company}
        value={batch}
        onBack={back}
        onOpen={(r) => {
          setBatch(undefined);
          setSelected(r);
        }}
      />
    );
  if (selected) return <Fee company={company} selected={selected} onBack={back} onChange={setSelected} />;
  const rows = q.data?.rows || [];
  const active = rows.find((r: Row) => r.name === focused);
  return (
    <>
      <Tabs
        activeKey={view}
        onChange={(v) => {
          setView(v);
          setPage(1);
        }}
        items={[
          { key: 'all', label: '费用队列' },
          { key: 'candidates', label: '未计费执行' },
          { key: 'corrections', label: '补偿复核' },
          { key: 'batches', label: '批次记录' },
        ]}
      />
      <div className="billing-toolbar">
        <Input.Search
          prefix={<SearchOutlined />}
          placeholder="患者姓名 / 费用流水 / 执行号"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          onSearch={() => {
            setQuery(search);
            setPage(1);
          }}
        />
        <Select
          aria-label="授权科室"
          placeholder="授权科室"
          allowClear
          value={department || undefined}
          style={{ minWidth: 180 }}
          options={scopes.data?.departments || []}
          onChange={(value) => {
            setDepartment(value || '');
            setPage(1);
          }}
        />
        <ClinicalDate
          value={date}
          onChange={(v) => {
            setDate(v);
            setPage(1);
          }}
        />
        <Select
          aria-label="费用状态"
          placeholder="全部状态"
          allowClear
          value={status || undefined}
          style={{ minWidth: 160 }}
          options={[
            'Prepared',
            'Pending Receipt',
            'Unknown',
            'Posted',
            'Failed',
            'Not Posted',
            'Blocked',
            'Pending Review',
          ].map((v) => ({
            value: v,
            label: t(v),
          }))}
          onChange={(v) => {
            setStatus(v || '');
            setPage(1);
          }}
        />
        <Button type="primary" onClick={() => { setQuery(search); setPage(1); reload(); }}>
          查询
        </Button>
        <Button
          onClick={() => {
            setSearch('');
            setQuery('');
            setDate('');
            setStatus('');
            setDepartment('');
            setPage(1);
          }}
        >
          重置
        </Button>
      </div>
      {['all','candidates'].includes(view) && <Summary
        items={[
          { title: '待发送', value: q.data?.stats?.prepared, suffix: '笔', hint: '发送前再次核对当前条件' },
          {
            title: '结果待查询',
            value: q.data?.stats?.unknown,
            suffix: '笔', hint: '沿原请求查询',
          },
          {
            title: '明确失败',
            value: q.data?.stats?.failed,
            suffix: '笔', hint: '已取得最终未入账依据',
          },
        ]}
      />}
      <Loading busy={q.busy} error={q.error} retry={q.reload}>
        <Card title={{ candidates: '未计费执行候选', corrections: '费用补偿复核', batches: '待计费批次记录' }[view] || '当前授权费用'}>
          <CompactTable
            rows={rows}
            rowSelection={{
              type: 'radio',
              selectedRowKeys: active ? [active.name] : [],
              onChange: (keys: Key[]) => setFocused(String(keys[0] || '')),
            }}
            rowClassName={(r: Row) => (r.name === focused ? 'billing-selected' : '')}
            columns={[
              { title: '费用 / 执行号', dataIndex: 'name' },
              {
                title: '患者 / 就诊',
                dataIndex: 'patient_name',
                render: (v: any, r: Row) => (
                  <>
                    <strong>{v || '—'}</strong>
                    <div className="billing-muted">{r.encounter_key || content(r).encounter_key}</div>
                  </>
                ),
              },
              {
                title: '项目',
                render: (_: any, r: Row) =>
                  feeContent(r).project_name || feeContent(r).therapy_type || r.project_name || r.title,
              },
              {
                title: '执行 / 签署',
                render: (_: any, r: Row) => (
                  <>
                    <State value={r.execution_status || feeContent(r).execution_status} />
                    <State value={r.signature_status || feeContent(r).signature_status} />
                  </>
                ),
              },
              { title: '费用状态', dataIndex: 'status', render: (v: any) => <State value={v} /> },
              { title: '金额（元）', render: (_: any, r: Row) => money(content(r).amount ?? r.amount) },
              {
                title: '操作',
                render: (_: any, r: Row) => (
                  <Button type="link" disabled={q.busy} onClick={() => setSelected(r)}>
                    {r.kind === 'Execution'
                      ? r.status === 'Blocked'
                        ? '查看缺项'
                        : '核对发送'
                      : r.kind === 'BillingBatch'
                        ? '查看本批结果'
                        : ['Unknown', 'Pending Receipt', 'Pending'].includes(r.status)
                          ? '查询结果'
                          : ['Failed', 'Not Posted'].includes(r.status)
                            ? '处理失败'
                            : r.status === 'Posted'
                              ? '查看回执'
                              : r.kind === 'FeeCorrection'
                                ? '补偿复核'
                                : '核对发送'}
                  </Button>
                ),
              },
            ]}
          />
          <Pagination
            current={page}
            pageSize={20}
            total={q.data?.total || 0}
            showSizeChanger={false}
            onChange={setPage}
          />
        </Card>
      </Loading>
      <ActionBar>
        <Button
          type="primary"
          disabled={
            !active ||
            !['Execution', 'Fee'].includes(active.kind) ||
            !['Eligible', 'Prepared', 'Not Configured', 'Blocked'].includes(active.status)
          }
          onClick={() => setSelected(active)}
        >
          核对发送
        </Button>
        <Button
          disabled={!active || !['Unknown', 'Pending Receipt', 'Pending'].includes(active.status)}
          onClick={() => setSelected(active)}
        >
          查询结果
        </Button>
        <Button
          disabled={!active || !['Failed', 'Not Posted'].includes(active.status)}
          onClick={() => setSelected(active)}
        >
          处理失败费用
        </Button>
        <Button
          disabled={!scopes.data?.capabilities?.billing || q.busy || ui.writing || !!ui.pending}
          onClick={async () => {
            const v = await C('preview', {
              menu: '01',
              action: 'billing.batch',
              data: { company, date, department },
            });
            setBatch({ ...v, date, department });
          }}
        >
          生成待计费批次
        </Button>
      </ActionBar>
    </>
  );
}

function Fee({
  company,
  selected,
  onBack,
  onChange,
}: {
  company: string;
  selected: Row;
  onBack: () => void;
  onChange: (r: Row) => void;
}) {
  const ui = useBilling();
  const [mode, setMode] = useState('overview');
  const [mapping, setMapping] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const [dialog, setDialog] = useState('');
  const [sourceOpen, setSourceOpen] = useState(false);
  const [form] = Form.useForm();
  const confirmedField = Form.useWatch('confirmed', form);
  const reasonField = Form.useWatch('reason', form);
  const [revision, setRevision] = useState(0);
  const d = useRemote(() => C('detail', { menu: '01', name: selected.name }), [selected.name, revision]);
  const record = d.data?.record || selected;
  const candidate = record.kind === 'Execution';
  const proposedMapping = content(record).proposal?.mapping?.mapping || '';
  const check = useRemote(
    () =>
      !record.kind
        ? Promise.resolve({} as Row)
        : C('preview', {
            menu: '01',
            action: 'billing.check',
            data: {
              ...(candidate ? { task: selected.name } : { name: selected.name }),
              mapping: mapping || proposedMapping,
            },
          }),
    [selected.name, record.kind, candidate, mapping, proposedMapping, revision],
  );
  const v = { ...feeContent(d.data?.fee), ...feeContent(record) };
  const ck = check.data || {};
  const checked = { ...ck.source, ...ck.mapping, ...ck, mapping: ck.mapping?.mapping || ck.mapping };
  const disabled = ui.writing || !!ui.pending || d.busy || check.busy;
  const changed = () => {
    setConfirmed(false);
    setRevision((x) => x + 1);
  };
  const run = async (action: string, data: Row) => {
    const r = await ui.perform(action, data);
    ui.setDirty(false);
    changed();
    return r;
  };
  const open = (name: string) => {
    form.resetFields();
    form.setFieldsValue({ decision: 'approve' });
    setDialog(name);
  };
  const correction = record.kind === 'FeeCorrection';
  const batch = record.kind === 'BillingBatch';
  const permissions = d.data?.permissions || {};
  const currentChecks = Array.isArray(checked.checks)
    ? checked.checks
    : (checked.blockers || []).map((message: string) => ({
        label: '发送条件',
        evidence: message,
        status: 'Blocked',
      }));
  const sendAllowed =
    checked.can_send ??
    checked.eligible ??
    (!currentChecks.some(
      (r: Row) => r.passed === false || ['Blocked', 'Failed', 'Missing'].includes(r.status),
    ) &&
      currentChecks.length > 0);
  return (
    <>
      <div className="billing-title">
        <Typography.Title level={4}>
          {candidate
            ? '费用发送前逐项核对'
            : correction
              ? '费用补偿复核与发送确认'
              : batch
                ? '批量核对与部分成功反馈'
                : '费用核对与处理轨迹'}
        </Typography.Title>
        <Button icon={<ArrowLeftOutlined />} disabled={disabled} onClick={onBack}>
          返回队列
        </Button>
      </div>
      <Loading busy={d.busy} error={d.error} retry={d.reload}>
        <Identity row={{ ...record, ...(candidate ? checked : {}) }} />
        {['Sent', 'Unknown', 'Pending Receipt'].includes(record.status) && (
          <Alert
            type="warning"
            showIcon
            title="结果待确认，请查询原请求"
            description="请求发送或网关接收不代表 HIS 入账。已完成治疗及原签署继续保留。"
          />
        )}
        {record.status === 'Posted' && (
          <Alert
            type="success"
            showIcon
            title="原费用已取得 HIS 入账回执"
            description="重复回执不新增费用，退费须通过独立审批及冲正。"
          />
        )}
        {['Failed', 'Not Posted'].includes(record.status) && (
          <Alert
            type="error"
            showIcon
            title="费用明确失败"
            description="请核对原失败证据和已生效收费映射，由独立人员复核后补偿。"
          />
        )}
        {!candidate && record.kind === 'Fee' && record.status === 'Blocked' && (
          <Alert
            type="warning"
            showIcon
            title={d.data?.unsent_request?.verified ? '原请求尚未发送，须重新核对前置条件' : '原请求被阻断，须核查发送证据'}
            description={d.data?.unsent_request?.reason || v.dispatch_blocker}
          />
        )}
        <Tabs
          activeKey={mode}
          onChange={setMode}
          items={[
            { key: 'overview', label: '业务信息' },
            { key: 'history', label: '办理记录' },
          ]}
        />
        {mode === 'history' ? (
          <Card title="原请求完整处理轨迹">
            <AuditTrail rows={d.data?.history || []} />
            <CompactTable
              rows={d.data?.requests || []}
              columns={[
                { title: '请求号', dataIndex: 'name' },
                { title: '业务方向', render: (_: any, r: Row) => content(r).operation },
                { title: '状态', dataIndex: 'status', render: (x: any) => <State value={x} /> },
                {
                  title: '回执凭据',
                  render: (_: any, r: Row) =>
                    content(r).provider_receipt || content(r).receipt?.provider_receipt || '待取得',
                },
              ]}
            />
          </Card>
        ) : batch ? (
          <BatchResult value={v} onOpen={onChange} />
        ) : (
          <div className="billing-grid">
            <Card title="本次核对">
              <Facts
                items={[
                  { label: '原执行', value: v.execution || v.task || record.source_name || selected.name },
                  { label: '医嘱及版本', value: v.order_version || checked.order_version || v.order },
                  { label: '项目', value: v.project_name || v.therapy_type || checked.therapy_type },
                  { label: '实际量', value: checked.quantity || v.quantity },
                  { label: '计费数量', value: checked.billing_quantity || v.quantity },
                  { label: '单位', value: checked.unit || v.unit },
                  {
                    label: '收费单价（元）',
                    value: money(checked.price ?? checked.unit_price ?? v.price ?? v.unit_price),
                  },
                  { label: '本次金额（元）', value: money(checked.amount ?? v.amount) },
                  { label: '映射版本', value: checked.mapping || v.mapping },
                  { label: '原请求', value: v.request_name || v.previous_request },
                  { label: '失败或修正依据', value: v.reason || v.result?.message },
                ]}
              />
              {candidate && (
                <Form layout="vertical">
                  <Form.Item label="适用收费映射">
                    <Select
                      value={mapping || undefined}
                      allowClear
                      placeholder="按生效范围自动匹配"
                      options={checked.mappings || []}
                      onChange={(x) => {
                        setMapping(x || '');
                        setConfirmed(false);
                      }}
                    />
                  </Form.Item>
                </Form>
              )}
              {!correction && (
                <Checkbox
                  checked={confirmed}
                  onChange={(e) => setConfirmed(e.target.checked)}
                  disabled={disabled}
                >
                  已核对本次原执行、数量和有效版本
                </Checkbox>
              )}
            </Card>
            <Card title="发送条件与当前版本核验">
              <Loading busy={check.busy} error={check.error} retry={check.reload}>
                <Evidence rows={currentChecks} />
                {checked.blockers?.map((r: any) => (
                  <Alert
                    key={typeof r === 'string' ? r : r.code}
                    type="warning"
                    title={typeof r === 'string' ? r : r.message}
                  />
                ))}
              </Loading>
            </Card>
          </div>
        )}
        <ActionBar>
          {!batch && <Button onClick={() => setSourceOpen(true)}>查看原执行</Button>}
          {['Sent', 'Unknown', 'Pending Receipt', 'Pending'].includes(record.status) && (
            <Button
              type="primary"
              disabled={disabled}
              onClick={() => run('billing.query', { name: record.name })}
            >
              查询 HIS 结果
            </Button>
          )}
          {['Unknown', 'Pending Receipt', 'Pending'].includes(record.status) && (
            <Button disabled={disabled || !permissions.billing} onClick={() => open('manual')}>
              发起人工核查
            </Button>
          )}
          {['Failed', 'Not Posted'].includes(record.status) && (
            <Button
              type="primary"
              disabled={disabled || !permissions.billing}
              onClick={() => open('correct')}
            >
              提交修正复核
            </Button>
          )}
          {correction && ['PendingReview', 'Pending Review'].includes(record.status) && (
            <Button
              type="primary"
              disabled={disabled || !permissions.can_review}
              onClick={() => open('review')}
            >
              补偿复核
            </Button>
          )}
          {!batch &&
            !correction &&
            (candidate ||
              ['Ready', 'Blocked', 'Draft', 'Prepared', 'Not Configured'].includes(record.status)) && (
              <Button
                type="primary"
                disabled={disabled || !confirmed || !(candidate ? checked.can_prepare : sendAllowed) || (!candidate && record.status === 'Blocked' && !permissions.can_resume)}
                onClick={async () => {
                  const r = await run(candidate ? 'billing.prepare' : 'billing.send', {
                    ...(candidate
                      ? { task: selected.name, mapping }
                      : { name: record.name, expected_modified: record.modified }),
                    expected_digest: checked.expected_digest || checked.digest,
                    confirmed,
                  });
                  if (candidate && r.name) onChange(r.record || { ...r, kind: 'Fee' });
                }}
              >
                {' '}
                {candidate ? '确认生成费用' : record.status === 'Blocked' ? '重新核对并恢复原请求' : '发送费用'}{' '}
              </Button>
            )}
          {!sendAllowed && !batch && !correction && record.status !== 'Posted' && (
            <>
              <Button onClick={() => setSourceOpen(true)}>查看签署任务</Button>
              {!candidate && (
                <Button disabled={disabled || !permissions.billing} onClick={() => open('remind')}>
                  提醒责任人
                </Button>
              )}
            </>
          )}
        </ActionBar>
      </Loading>
      <SourceEvidence
        open={sourceOpen}
        onClose={() => setSourceOpen(false)}
        task={v.task || checked.task || (candidate ? selected.name : undefined)}
      />
      <ClinicalDrawer
        title={
          dialog === 'correct'
            ? '费用修正申请'
            : dialog === 'review'
              ? '费用补偿复核'
              : dialog === 'manual'
                ? '原费用人工核查'
                : '提醒责任人'
        }
        open={!!dialog}
        onClose={() => setDialog('')}
        form={form}
        footer={
          <Button
            type="primary"
            disabled={
              disabled ||
              !reasonField?.trim() ||
              (['review', 'correct', 'manual'].includes(dialog) && !confirmedField)
            }
            onClick={async () => {
              const fields = await form.validateFields();
              const r = await run(
                dialog === 'correct'
                  ? 'billing.correct'
                  : dialog === 'review'
                    ? 'billing.correction_review'
                    : dialog === 'manual'
                      ? 'difference.manual'
                      : 'billing.remind',
                {
                  name: record.name,
                  expected_modified: record.modified,
                  ...fields,
                  ...(dialog === 'review'
                    ? { decision: fields.decision === 'approve' ? 'Approve' : 'Return' }
                    : {}),
                },
              );
              setDialog('');
              if (dialog === 'manual' && r.name) ui.go(`/08/02?record=${encodeURIComponent(r.name)}`);
              if (r.name && dialog === 'correct') onChange(r.record || { ...r, kind: 'FeeCorrection' });
            }}
          >
            确认提交
          </Button>
        }
      >
        <Identity row={record} />
        <Form
          form={form}
          layout="vertical"
          onValuesChange={(changed) => {
            ui.setDirty(true);
            if (!Object.hasOwn(changed, 'confirmed')) form.setFieldValue('confirmed', false);
          }}
        >
          {dialog === 'review' ? (
            <ReviewFields form={form} approveLabel="同意补偿" />
          ) : (
            <>
              <Form.Item name="reason" label="原因与依据" rules={required}>
                <Input.TextArea rows={4} />
              </Form.Item>
              {dialog === 'manual' && (
                <>
                  <Form.Item name="responsible" label="核查责任人" rules={required}>
                    <StaffPicker company={company} capability="billing" />
                  </Form.Item>
                  <Form.Item name="confirmed" valuePropName="checked">
                    <Checkbox>已核对原请求，结果未知期间保留原治疗及费用，不再次发送</Checkbox>
                  </Form.Item>
                </>
              )}
              {dialog === 'correct' && (
                <>
                  <Form.Item name="mapping" label="已生效收费映射" rules={required}>
                    <Select
                      options={checked.mappings || d.data?.mappings || []}
                      showSearch
                      optionFilterProp="label"
                    />
                  </Form.Item>
                  <Form.Item name="reviewer" label="独立复核人" rules={required}>
                    <StaffPicker company={company} capability="compensation" />
                  </Form.Item>
                  <Form.Item name="confirmed" valuePropName="checked">
                    <Checkbox>已核对明确未入账证据及新映射适用范围</Checkbox>
                  </Form.Item>
                </>
              )}
            </>
          )}
        </Form>
      </ClinicalDrawer>
    </>
  );
}

function Batch({
  company,
  value,
  onBack,
  onOpen,
}: {
  company: string;
  value: Row;
  onBack: () => void;
  onOpen: (r: Row) => void;
}) {
  const ui = useBilling();
  const [keys, setKeys] = useState<Key[]>([]);
  const [confirmed, setConfirmed] = useState(false);
  const [result, setResult] = useState<Row>();
  const rows = (value.rows || value.candidates || value.items || []).map((r: Row) => ({
    ...r.source,
    ...r.mapping,
    ...r,
    mapping: r.mapping?.mapping || r.mapping,
  }));
  const items = rows.filter((r: Row) => keys.includes(r.task || r.name));
  return (
    <>
      <div className="billing-title">
        <Typography.Title level={4}>{result ? '批量发送处理结果' : '待计费批次候选核对'}</Typography.Title>
        <Button onClick={onBack} disabled={ui.writing || !!ui.pending}>
          返回费用队列
        </Button>
      </div>
      <Alert
        type="info"
        showIcon
        title="候选清单仅供核对，确认前不会发送费用"
        description="提交时逐项复核医嘱、签署、映射和唯一费用；并发变化逐项阻断，已发送项复用原请求。"
      />
      {result ? (
        <BatchResult value={content(result).items ? content(result) : result} onOpen={onOpen} />
      ) : (
        <Card title={`本批候选 · ${rows.length} 项`}>
          <CompactTable
            rows={rows}
            rowKey={(r: Row) => r.task || r.name}
            rowSelection={{
              selectedRowKeys: keys,
              onChange: (v: Key[]) => {
                setKeys(v);
                setConfirmed(false);
              },
            }}
            columns={[
              {
                title: '患者 / 就诊',
                dataIndex: 'patient_name',
                render: (v: any, r: Row) => (
                  <>
                    {v}
                    <div className="billing-muted">{r.encounter_key}</div>
                  </>
                ),
              },
              { title: '原执行', render: (_: any, r: Row) => r.task || r.name },
              { title: '项目', render: (_: any, r: Row) => r.project_name || r.therapy_type },
              { title: '实际量', dataIndex: 'quantity' },
              { title: '签署', dataIndex: 'signature_status', render: (v: any) => <State value={v} /> },
              { title: '金额（元）', dataIndex: 'amount', render: money },
              { title: '核验', render: (_: any, r: Row) => r.blockers?.join('；') || '提交时重检' },
            ]}
          />
          <Checkbox checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)}>
            已核对所选 {keys.length} 项原执行、数量和费用范围
          </Checkbox>
        </Card>
      )}
      <ActionBar>
        <Button onClick={onBack} disabled={ui.writing || !!ui.pending}>
          取消批次
        </Button>
        {!result && (
          <Button
            type="primary"
            disabled={!confirmed || !keys.length || ui.writing || !!ui.pending}
            onClick={async () => {
              const r = await ui.perform('billing.batch_send', {
                company,
                date: value.date,
                department: value.department,
                items: items.map((x: Row) => ({
                  task: x.task || x.name,
                  expected_digest: x.expected_digest || x.digest,
                  mapping: x.mapping,
                })),
                confirmed,
              });
              setResult(r);
            }}
          >
            确认核对并发送所选 {keys.length} 项
          </Button>
        )}
      </ActionBar>
    </>
  );
}
function BatchResult({ value, onOpen }: { value: Row; onOpen: (r: Row) => void }) {
  const rows = value.outcomes || value.items || value.results || value.rows || [];
  return (
    <Card title="逐笔处理结果">
      <CompactTable
        rows={rows}
        rowKey={(r: Row) => r.task || r.name || r.execution}
        columns={[
          { title: '患者', dataIndex: 'patient_name' },
          { title: '执行流水', render: (_: any, r: Row) => r.task || r.execution },
          { title: '结果', dataIndex: 'status', render: (x: any) => <State value={x} /> },
          { title: '核对说明', render: (_: any, r: Row) => r.message || r.reason },
          { title: '金额（元）', dataIndex: 'amount', render: money },
          {
            title: '下一步',
            render: (_: any, r: Row) =>
              (r.fee || r.name) && (
                <Button type="link" onClick={() => onOpen({ name: r.fee || r.name, kind: 'Fee' })}>
                  查看原费用
                </Button>
              ),
          },
        ]}
      />
    </Card>
  );
}
