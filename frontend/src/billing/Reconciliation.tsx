import { ArrowLeftOutlined } from '@ant-design/icons';
import { useLocation } from '@umijs/max';
import { Alert, Card, Checkbox, Form, Input, InputNumber, Pagination, Select, Tabs, Typography } from 'antd';
import { useEffect, useState } from 'react';
import EvidenceUpload from './EvidenceUpload';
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
  Facts,
  Identity,
  Loading,
  money,
  ReviewFields,
  required,
  StaffPicker,
  stamp,
  State,
  Summary,
  t,
  useBilling,
  useRemote,
} from './shared';

export function Reconciliation({ company, refresh }: { company: string; refresh: number }) {
  const ui = useBilling();
  const location = useLocation();
  const scope = useRemote(() => C('options', { company }), [company]);
  const [view, setView] = useState('batches');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Row>();
  const [dialog, setDialog] = useState('');
  const [revision, setRevision] = useState(0);
  const q = useRemote(
    () => C('queue', { menu: '02', filters: { company, view, search }, page }),
    [company, view, search, page, refresh, revision],
  );
  useEffect(() => {
    const name = new URLSearchParams(location.search).get('record');
    if (name) setSelected({ name });
  }, [location.search]);
  const close = () => {
    ui.setDirty(false);
    setDialog('');
    setSelected(undefined);
    setRevision((x) => x + 1);
  };
  if (selected) return <Detail company={company} selected={selected} onBack={close} onChange={setSelected} />;
  const rows = q.data?.rows || [];
  return (
    <>
      <Tabs
        activeKey={view}
        onChange={(v) => {
          setView(v);
          setPage(1);
        }}
        items={[
          { key: 'batches', label: '日终对账' },
          { key: 'differences', label: '差异处理' },
          { key: 'refunds', label: '退费跟踪' },
          { key: 'reports', label: '对账报告' },
        ]}
      />
      <div className="billing-toolbar">
        <Input.Search
          style={{ width: 300 }}
          placeholder="批次 / 患者 / 原费用"
          onSearch={(v) => {
            setSearch(v);
            setPage(1);
          }}
        />
        <Button
          onClick={() => {
            setSearch('');
            setPage(1);
          }}
        >
          重置筛选
        </Button>
      </div>
      <Summary
        items={[
          { title: '当前条件记录', value: q.data?.total },
          {
            title: '当前页待复核',
            value: rows.filter((r: Row) => ['Open', 'PendingReview', 'Pending Review'].includes(r.status))
              .length,
          },
          {
            title: '当前页已完成',
            value: rows.filter((r: Row) => ['Closed', 'Reversed', 'Completed'].includes(r.status)).length,
          },
        ]}
      />
      <Loading busy={q.busy} error={q.error} retry={q.reload}>
        <Card title={view === 'refunds' ? '退费申请与原费用链' : '日终对账批次与差异'}>
          <CompactTable
            rows={rows}
            columns={[
              { title: '业务编号', dataIndex: 'name' },
              {
                title: '业务日期 / 患者',
                render: (_: any, r: Row) => content(r).starts_on || r.patient_name || '机构对账',
              },
              {
                title: '康复笔数 / 原费用',
                render: (_: any, r: Row) => content(r).local_count ?? content(r).fee ?? '—',
              },
              {
                title: 'HIS 笔数 / 退费数量',
                render: (_: any, r: Row) => content(r).external_count ?? content(r).quantity ?? '—',
              },
              {
                title: '差异 / 金额',
                render: (_: any, r: Row) => content(r).difference_count ?? money(content(r).amount),
              },
              { title: '状态', dataIndex: 'status', render: (v: any) => <State value={v} /> },
              {
                title: '操作',
                render: (_: any, r: Row) => (
                  <Button type="link" disabled={q.busy} onClick={() => setSelected(r)}>
                    查看与办理
                  </Button>
                ),
              },
            ]}
          />
          <Pagination
            current={page}
            total={q.data?.total || 0}
            pageSize={20}
            showSizeChanger={false}
            onChange={setPage}
          />
        </Card>
      </Loading>
      <ActionBar>
        <Button disabled={!scope.data?.capabilities?.billing} onClick={() => setDialog('refund')}>
          新建退费申请
        </Button>
        <Button
          type="primary"
          disabled={!scope.data?.capabilities?.reconcile}
          onClick={() => setDialog('start')}
        >
          新建对账批次
        </Button>
      </ActionBar>
      <Start
        company={company}
        open={dialog === 'start'}
        onClose={() => setDialog('')}
        onResult={(r) => {
          setDialog('');
          setSelected(r);
        }}
      />
      <Refund
        company={company}
        open={dialog === 'refund'}
        onClose={() => setDialog('')}
        onResult={(r) => {
          setDialog('');
          setSelected(r);
        }}
      />
    </>
  );
}

function Start({
  company,
  open,
  onClose,
  onResult,
}: {
  company: string;
  open: boolean;
  onClose: () => void;
  onResult: (r: Row) => void;
}) {
  const ui = useBilling();
  const [form] = Form.useForm();
  const confirmedField = Form.useWatch('confirmed', form);
  const startsOn = Form.useWatch('starts_on', form);
  const endsOn = Form.useWatch('ends_on', form);
  const [preview, setPreview] = useState<Row>();
  const confirmed = confirmedField;
  const lookup = useRemote(
    () =>
      open
        ? C('preview', {
            menu: '02',
            action: 'reconciliation.options',
            data: { company, starts_on: startsOn, ends_on: endsOn },
          })
        : Promise.resolve({} as Row),
    [open, company, startsOn, endsOn],
  );
  return (
    <ClinicalDrawer
      title="发起日终对账"
      open={open}
      onClose={onClose}
      form={form}
      footer={
        <>
          <Button
            disabled={ui.writing}
            onClick={async () => {
              const v = await form.validateFields(['starts_on', 'ends_on', 'statement']);
              setPreview(
                await C('preview', {
                  menu: '02',
                  action: 'reconciliation.start',
                  data: { company, ...v, basis: 'Posting Date' },
                }),
              );
            }}
          >
            核对账单范围
          </Button>
          <Button
            type="primary"
            disabled={!confirmed || !preview || preview.status !== 'Ready' || ui.writing || !!ui.pending}
            onClick={async () => {
              const v = await form.validateFields();
              const r = await ui.perform('reconciliation.start', {
                company,
                ...v,
                basis: 'Posting Date',
                expected_digest: preview?.expected_digest,
              });
              ui.setDirty(false);
              onResult(r.record || r);
            }}
          >
            开始对账
          </Button>
        </>
      }
    >
      <Alert
        type="info"
        showIcon
        title="日结快照保留版本"
        description="只使用完整 HIS 账单；再次对账建立新批次，保留原差异及处理记录。"
      />
      <div className="billing-grid">
        <Card title="本次填写">
          <Form
            form={form}
            layout="vertical"
            onValuesChange={(changed) => {
              ui.setDirty(true);
              if (!Object.hasOwn(changed, 'confirmed')) {
                setPreview(undefined);
                form.setFieldValue('confirmed', false);
              }
            }}
          >
            <Form.Item name="starts_on" label="起始业务日" rules={required}>
              <ClinicalDate />
            </Form.Item>
            <Form.Item name="ends_on" label="结束业务日" rules={required}>
              <ClinicalDate />
            </Form.Item>
            <Form.Item name="statement" label="HIS 完整账单快照" rules={required}>
              <Select placeholder="选择源系统完整账单版本" options={lookup.data?.statements || []} />
            </Form.Item>
            <Form.Item name="reason" label="对账说明" rules={required}>
              <Input.TextArea rows={3} />
            </Form.Item>
            <Form.Item name="confirmed" valuePropName="checked">
              <Checkbox>已核对业务日、截止时点与完整账单范围</Checkbox>
            </Form.Item>
          </Form>
        </Card>
        <Card title="账单与核对口径">
          <Loading busy={lookup.busy} error={lookup.error} retry={lookup.reload}>
            <Facts
              items={[
                { label: '时间口径', value: 'HIS 入账日期' },
                { label: '源系统', value: lookup.data?.provider?.name || 'HIS' },
                { label: '账单状态', value: preview?.status || lookup.data?.status },
                { label: '康复笔数', value: preview?.comparison?.local_count },
                { label: 'HIS 笔数', value: preview?.comparison?.external_count },
                { label: '差异笔数', value: preview?.comparison?.differences?.length },
              ]}
            />
            {preview?.message && (
              <Alert type={preview.blocked ? 'warning' : 'info'} title={preview.message} />
            )}
          </Loading>
        </Card>
      </div>
    </ClinicalDrawer>
  );
}

function Refund({
  company,
  open,
  onClose,
  onResult,
  fee = '',
  difference = '',
  record,
}: {
  company: string;
  open: boolean;
  onClose: () => void;
  onResult: (r: Row) => void;
  fee?: string;
  difference?: string;
  record?: Row;
}) {
  const ui = useBilling();
  const [form] = Form.useForm();
  const confirmedField = Form.useWatch('confirmed', form);
  const selectedFee = Form.useWatch('fee', form);
  const quantity = Form.useWatch('quantity', form);
  const [savedDraft, setSavedDraft] = useState<Row>();
  const activeDraft = savedDraft || record;
  const fees = useRemote(
    () =>
      open
        ? C('queue', { menu: '01', filters: { company, status: 'Posted', view: 'fees' }, page: 1 })
        : Promise.resolve({} as Row),
    [company, open],
  );
  const [feeSearch, setFeeSearch] = useState('');
  const searchFees = useRemote(
    () =>
      open && feeSearch
        ? C('queue', {
            menu: '01',
            filters: { company, status: 'Posted', view: 'fees', search: feeSearch },
            page: 1,
          })
        : Promise.resolve({} as Row),
    [company, open, feeSearch],
  );
  const check = useRemote(
    () =>
      open && selectedFee && quantity
        ? C('preview', {
            menu: '02',
            action: 'refund.check',
            data: { fee: selectedFee, quantity: String(quantity), name: activeDraft?.name },
          })
        : Promise.resolve({} as Row),
    [open, selectedFee, quantity, activeDraft?.name],
  );
  useEffect(() => {
    if (open) {
      form.resetFields();
      setSavedDraft(undefined);
      form.setFieldsValue({
        ...content(record),
        reviewer: record?.reviewer,
        fee: fee || content(record).fee || undefined,
      });
    }
  }, [open, record, fee, form]);
  const save = async (submit = false) => {
    const v = await form.validateFields();
    let r = await ui.perform('refund.save', {
      ...v,
      fee: selectedFee,
      quantity: String(v.quantity),
      difference: difference || content(record).difference,
      name: activeDraft?.name,
      expected_modified: activeDraft?.modified,
    });
    setSavedDraft(r.record || r);
    if (submit) {
      const doc = r.record || r;
      r = await ui.perform('refund.submit', {
        name: doc.name,
        expected_modified: doc.modified,
        confirmed: true,
      });
    }
    ui.setDirty(false);
    onResult(r.record || r);
  };
  const options = (feeSearch ? searchFees.data : fees.data)?.rows || [];
  const balance = check.data?.balance || check.data?.refund_balance || check.data || {};
  return (
    <ClinicalDrawer
      title="退费申请与原费用选择"
      open={open}
      onClose={onClose}
      form={form}
      draft={() => save(false)}
      footer={
        <>
          <Button disabled={ui.writing || !!ui.pending} onClick={() => save(false)}>
            暂存申请
          </Button>
          <Button
            type="primary"
            disabled={
              ui.writing ||
              !!ui.pending ||
              !confirmedField ||
              check.busy ||
              !!check.error ||
              !check.data ||
              check.data.blocked
            }
            onClick={() => save(true)}
          >
            提交审批
          </Button>
        </>
      }
    >
      <Alert type="info" showIcon title="退费只影响费用，不删除原治疗、签署和归档证据" />
      <div className="billing-grid">
        <Card title="本次申请">
          <Form
            form={form}
            layout="vertical"
            onValuesChange={(changed) => {
              ui.setDirty(true);
              if (!Object.hasOwn(changed, 'confirmed')) form.setFieldValue('confirmed', false);
            }}
          >
            <Form.Item name="fee" label="原已入账费用" rules={required}>
              <Select
                disabled={!!activeDraft || !!fee}
                showSearch
                filterOption={false}
                onSearch={setFeeSearch}
                placeholder="按患者姓名或原费用号检索"
                options={options.map((r: Row) => ({
                  value: r.name,
                  label: `${r.patient_name || ''} · ${r.name} · ${money(content(r).amount)} 元`,
                }))}
                labelRender={(x) => options.find((r: Row) => r.name === x.value)?.patient_name || x.value}
              />
            </Form.Item>
            <Form.Item name="quantity" label="本次退费数量" rules={required}>
              <InputNumber stringMode min="0.00000001" style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item name="reason" label="退费原因与依据" rules={required}>
              <Input.TextArea rows={4} />
            </Form.Item>
            <Form.Item name="reviewer" label="独立审批人" rules={required}>
              <StaffPicker company={company} capability="refund_review" />
            </Form.Item>
            <Form.Item name="confirmed" valuePropName="checked">
              <Checkbox>已核对原费用、剩余可退数量及临床影响</Checkbox>
            </Form.Item>
          </Form>
        </Card>
        <Card title="原费用与可退余额">
          <Loading busy={check.busy} error={check.error} retry={check.reload}>
            <Facts
              items={[
                { label: '原收费数量', value: balance.original_quantity },
                { label: '已完成退费', value: balance.refunded },
                { label: '在途占用', value: balance.pending },
                { label: '剩余可退数量', value: balance.remaining },
                { label: '原金额（元）', value: money(balance.original_amount) },
                { label: '本次退费金额（元）', value: money(check.data?.amount) },
              ]}
            />
            {check.data?.message && (
              <Alert type={check.data.blocked ? 'error' : 'info'} title={check.data.message} />
            )}
          </Loading>
        </Card>
      </div>
    </ClinicalDrawer>
  );
}

function Detail({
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
  const [revision, setRevision] = useState(0);
  const [dialog, setDialog] = useState('');
  const [sourceOpen, setSourceOpen] = useState(false);
  const [sourceReference, setSourceReference] = useState<Row>();
  const [tab, setTab] = useState('info');
  const [form] = Form.useForm();
  const confirmedField = Form.useWatch('confirmed', form);
  const q = useRemote(() => C('detail', { menu: '02', name: selected.name }), [selected.name, revision]);
  const reasonField = Form.useWatch('reason', form);
  const row = q.data?.record || selected;
  const raw = content(row);
  const v = { ...raw.original, ...raw };
  const isRefund = row.kind === 'Refund';
  const isDifference = row.kind === 'Difference';
  const isDifferenceReview = row.kind === 'DifferenceReview';
  const isReport = row.kind === 'ReconciliationReport';
  const isBatch = row.kind === 'Reconciliation';
  const disabled = ui.writing || !!ui.pending || q.busy;
  const permissions = q.data?.permissions || {};
  const evidence = useRemote(
    () =>
      dialog === 'conclude'
        ? C('preview', { menu: '02', action: 'difference.evidence', data: { name: row.name } })
        : Promise.resolve({} as Row),
    [dialog, row.name],
  );
  const open = (d: string) => {
    form.resetFields();
    form.setFieldsValue({
      decision: 'approve',
      conclusion: 'Resolved',
      ...(d === 'refund_review' && ['Approved','Blocked'].includes(row.status) ? { reason: v.review_note } : {}),
    });
    setDialog(d);
  };
  const run = async (action: string, fields: Row = {}) => {
    const r = await ui.perform(action, { name: row.name, expected_modified: row.modified, ...fields });
    ui.setDirty(false);
    setDialog('');
    setRevision((x) => x + 1);
    return r;
  };
  return (
    <>
      <div className="billing-title">
        <Typography.Title level={4}>
          {isRefund
            ? '退费审核与冲正跟踪'
            : isDifference || isDifferenceReview
              ? '对账差异定位与处理'
              : '对账复核与报告'}
        </Typography.Title>
        <Button icon={<ArrowLeftOutlined />} disabled={disabled} onClick={onBack}>
          返回跟踪列表
        </Button>
      </div>
      <Loading busy={q.busy} error={q.error} retry={q.reload}>
        <Identity row={row} />
        {['Sent', 'Unknown', 'Reversing', 'Pending Receipt'].includes(row.status) && (
          <Alert
            type="warning"
            showIcon
            title="冲正结果待查询"
            description="查询原请求，不能因超时再次退费。仅最终成功回执更新已冲正数量。"
          />
        )}
        {row.status === 'Reversed' && (
          <Alert type="success" showIcon title="冲正完成，原费用链及临床记录已保留" />
        )}
        {isRefund && row.status === 'Blocked' && (
          <Alert
            type="warning"
            showIcon
            title={q.data?.unsent_request?.verified ? '原冲正请求尚未发送，须核对原审批及余额' : '原冲正被阻断，须核查发送证据'}
            description={q.data?.unsent_request?.reason || v.dispatch_blocker}
          />
        )}
        <Tabs
          activeKey={tab}
          onChange={setTab}
          items={[
            { key: 'info', label: '业务信息' },
            { key: 'history', label: '办理记录' },
          ]}
        />
        {tab === 'history' ? (
          <Card title="全过程留痕">
            <AuditTrail rows={q.data?.history || []} />
          </Card>
        ) : (
          <>
            <div className="billing-grid">
              <Card title="本次业务">
                <Facts
                  items={[
                    { label: isRefund ? '申请日期' : '业务日', value: isRefund ? stamp(row.creation) : v.starts_on },
                    ...(isRefund ? [] : [{ label: '截止日期', value: v.ends_on }]),
                    { label: '原费用', value: v.fee },
                    { label: '原执行', value: v.execution },
                    { label: isRefund ? '原 HIS 入账回执' : 'HIS 账单', value: isRefund ? v.original_receipt : v.statement?.version || v.statement },
                    { label: '数量', value: v.quantity },
                    { label: '金额（元）', value: money(v.amount) },
                    { label: '申请人', value: row.author_name },
                    { label: '复核人', value: row.reviewer_name },
                    { label: '原因与依据', value: v.reason },
                  ]}
                />
              </Card>
              <Card title={isRefund ? '原费用与可退余额' : '差异与处理依据'}>
                <Facts
                  items={
                    isRefund
                      ? [
                          { label: '原数量', value: q.data?.refund_balance?.original_quantity },
                          { label: '已退', value: q.data?.refund_balance?.refunded },
                          { label: '在途', value: q.data?.refund_balance?.pending },
                          { label: '可退', value: q.data?.refund_balance?.remaining },
                          { label: '原收费请求', value: v.original_request },
                          ...(v.review_note ? [{ label: '原审批依据', value: v.review_note }] : []),
                          { label: '冲正凭据', value: v.result?.provider_receipt },
                        ]
                      : [
                          { label: '康复笔数', value: v.local_count },
                          { label: 'HIS 笔数', value: v.external_count },
                          { label: '原始差异', value: v.difference_count },
                          { label: '责任人', value: row.responsible_name },
                          { label: '核查结论', value: v.conclusion },
                          { label: '核查依据', value: v.evidence_note || v.review_reason },
                        ]
                  }
                />
              </Card>
            </div>
            {isDifference && (
              <div className="billing-grid">
                <Card title="康复费用">
                  <Lines rows={v.local || []} />
                </Card>
                <Card title="HIS 原始账单">
                  <Lines rows={v.external || []} />
                </Card>
              </div>
            )}
            {isBatch && (
              <Card title="原始差异与最终处理依据">
                <CompactTable
                  rows={q.data?.differences || []}
                  columns={[
                    { title: '差异号', dataIndex: 'name' },
                    { title: '原费用', render: (_: any, r: Row) => content(r).fee },
                    { title: '差异类别', render: (_: any, r: Row) => content(r).kinds?.map(t).join('、') },
                    { title: '处理状态', dataIndex: 'status', render: (x: any) => <State value={x} /> },
                    { title: '责任人', dataIndex: 'responsible_name' },
                    {
                      title: '操作',
                      render: (_: any, r: Row) => (
                        <Button type="link" onClick={() => onChange(r)}>
                          查看差异
                        </Button>
                      ),
                    },
                  ]}
                />
              </Card>
            )}
            {isReport && (
              <Card title="本次复核的费用快照">
                <Lines rows={v.current || []} />
              </Card>
            )}
            {isDifference && (
              <Card title="结论与独立复核记录">
                <CompactTable
                  rows={q.data?.reviews || []}
                  columns={[
                    { title: '申请', dataIndex: 'name' },
                    { title: '核查结论', render: (_: any, r: Row) => t(content(r).conclusion) },
                    { title: '状态', dataIndex: 'status', render: (x: any) => <State value={x} /> },
                    { title: '复核人', dataIndex: 'reviewer_name' },
                    {
                      title: '操作',
                      render: (_: any, r: Row) => (
                        <Button type="link" onClick={() => onChange(r)}>
                          查看复核
                        </Button>
                      ),
                    },
                  ]}
                />
              </Card>
            )}
            {isDifferenceReview && (
              <Card title="已提交原始证据">
                <CompactTable
                  rows={v.source_refs || []}
                  rowKey={(r: Row) => `${r.doctype}|${r.name}`}
                  columns={[
                    { title: '证据类型', dataIndex: 'doctype' },
                    { title: '证据编号', dataIndex: 'name' },
                    {
                      title: '查看',
                      render: (_: any, r: Row) =>
                        r.doctype === 'File' ? (
                          <a
                            href={`/api/method/rehab.billing_v11_files.download?name=${encodeURIComponent(r.name)}`}
                            target="_blank"
                            rel="noreferrer"
                          >
                            查看证据
                          </a>
                        ) : (
                          <Button
                            type="link"
                            onClick={() => {
                              setSourceReference(
                                r.doctype === 'Rehab Treatment Task'
                                  ? { task: r.name }
                                  : { business: r.name },
                              );
                              setSourceOpen(true);
                            }}
                          >
                            查看原记录
                          </Button>
                        ),
                    },
                  ]}
                />
              </Card>
            )}
          </>
        )}
        <ActionBar>
          {isRefund && row.status === 'Reversed' && v.difference && (
            <Button onClick={() => onChange({ name: v.difference, kind: 'Difference' })}>复核关闭差异</Button>
          )}
          {(isRefund || isDifference) && <Button onClick={() => setSourceOpen(true)}>查看原执行</Button>}
          {isDifference && (
            <Button onClick={() => ui.go(`/08/01?record=${encodeURIComponent(v.fee)}`)}>查询原流水</Button>
          )}
          {isDifference && row.status !== 'Closed' && (
            <>
              <Button disabled={disabled || !permissions.billing} onClick={() => open('assign')}>
                指定责任人
              </Button>
              <Button disabled={disabled || !permissions.billing} onClick={() => open('refund')}>
                转退费申请
              </Button>
              <Button
                disabled={disabled || !permissions.billing}
                type="primary"
                onClick={() => open('conclude')}
              >
                核查结论与证据
              </Button>
            </>
          )}
          {isDifferenceReview && ['PendingReview', 'Pending Review'].includes(row.status) && (
            <Button
              type="primary"
              disabled={disabled || !permissions.can_review}
              onClick={() => open('difference_review')}
            >
              独立复核
            </Button>
          )}
          {isRefund && ['Draft', 'Returned'].includes(row.status) && (
            <Button type="primary" disabled={disabled || !permissions.billing} onClick={() => open('refund')}>
              补充退费申请
            </Button>
          )}
          {isRefund && ['PendingReview', 'Pending Review'].includes(row.status) && (
            <Button
              type="primary"
              disabled={disabled || !permissions.can_review}
              onClick={() => open('refund_review')}
            >
              审核及影响确认
            </Button>
          )}
          {isRefund && row.status === 'Approved' && !v.request_name && (
            <Button disabled={disabled || !permissions.can_review} onClick={() => open('refund_review')}>
              按原审批继续冲正
            </Button>
          )}
          {isRefund && row.status === 'Blocked' && (
            <Button disabled={disabled || !permissions.can_resume || q.data?.provider?.his !== 'Ready'} onClick={() => open('refund_review')}>
              核对后恢复原冲正
            </Button>
          )}
          {isRefund &&
            !!v.request_name &&
            ['Sent', 'Unknown', 'Approved', 'Reversing', 'Pending Receipt', 'Pending'].includes(
              row.status,
            ) && (
              <Button type="primary" disabled={disabled} onClick={() => run('refund.query')}>
                查询冲正结果
              </Button>
            )}
          {isBatch && row.status !== 'Closed' && (
            <Button
              type="primary"
              disabled={disabled || !permissions.reconcile}
              onClick={() => open('close')}
            >
              复核关闭与报告
            </Button>
          )}
          {isReport && row.status === 'Completed' && (
            <Button
              title={!permissions.export ? '需要报告内原患者的导出授权' : undefined}
              disabled={disabled || !permissions.export}
              onClick={() => open('export')}
            >
              导出授权报告
            </Button>
          )}
        </ActionBar>
      </Loading>
      <SourceEvidence
        open={sourceOpen}
        onClose={() => {
          setSourceOpen(false);
          setSourceReference(undefined);
        }}
        {...(sourceReference || { fee: v.fee })}
      />
      <Refund
        company={company}
        open={dialog === 'refund'}
        onClose={() => setDialog('')}
        onResult={(r) => {
          setDialog('');
          setRevision((value) => value + 1);
          onChange(r);
        }}
        fee={v.fee || ''}
        difference={isDifference ? row.name : ''}
        record={isRefund ? row : undefined}
      />
      <ClinicalDrawer
        title={
          {
            assign: '差异责任分派',
            conclude: '差异核查与独立执行证据',
            difference_review: '差异独立复核',
            refund_review: '退费审核及影响确认',
            close: '对账复核关闭与报告确认',
            export: '授权报告导出',
          }[dialog] || ''
        }
        open={!!dialog && dialog !== 'refund'}
        onClose={() => setDialog('')}
        form={form}
        footer={
          <Button
            type="primary"
            disabled={disabled || !reasonField?.trim() || (dialog !== 'assign' && !confirmedField)}
            onClick={async () => {
              const fields = await form.validateFields();
              const actions: Row = {
                assign: 'difference.assign',
                conclude: 'difference.conclude',
                difference_review: 'difference.review',
                refund_review: 'refund.review',
                close: 'reconciliation.close',
                export: 'reconciliation.export',
              };
              if (fields.decision) fields.decision = fields.decision === 'approve' ? 'Approve' : 'Return';
              if (fields.evidence)
                fields.evidence = fields.evidence.map((s: string) => {
                  const [doctype, ...name] = s.split('|');
                  return { doctype, name: name.join('|') };
                });
              if (fields.evidence_file) {
                fields.evidence = [
                  ...(fields.evidence || []),
                  { doctype: 'File', name: fields.evidence_file },
                ];
                delete fields.evidence_file;
              }
              const r = await run(actions[dialog], fields);
              if (r.download_url) window.location.assign(r.download_url);
              else if (r.record) onChange(r.record);
            }}
          >
            确认提交
          </Button>
        }
      >
        <Identity row={row} />
        <Form
          form={form}
          layout="vertical"
          onValuesChange={(changed) => {
            ui.setDirty(true);
            if (!Object.hasOwn(changed, 'confirmed')) form.setFieldValue('confirmed', false);
          }}
        >
          {dialog === 'refund_review' && ['Approved','Blocked'].includes(row.status) ? (
            <>
              <Facts
                items={[
                  { label: '已批准依据', value: v.review_note },
                  { label: '原费用', value: v.fee },
                  { label: '原退费数量', value: v.quantity },
                ]}
              />
              <Form.Item name="decision" hidden>
                <Input />
              </Form.Item>
              <Form.Item name="reason" hidden>
                <Input />
              </Form.Item>
              <Form.Item name="confirmed" valuePropName="checked">
                <Checkbox>已重新核对当前原费用与可退余额，沿原审批提交冲正</Checkbox>
              </Form.Item>
            </>
          ) : dialog.endsWith('_review') ? (
            <ReviewFields form={form} approveLabel={isRefund ? '批准并提交冲正' : '同意核查结论'} />
          ) : (
            <>
              {dialog === 'assign' && (
                <Form.Item name="responsible" label="责任人员" rules={required}>
                  <StaffPicker company={company} capability="billing" />
                </Form.Item>
              )}
              {dialog === 'conclude' && (
                <>
                  <Form.Item name="conclusion" label="本次核查结论" rules={required}>
                    <Select
                      options={[
                        { value: 'Resolved', label: '差异已有处理依据' },
                        { value: 'Not Duplicate', label: '非重复：存在独立实际执行' },
                      ]}
                      onChange={() =>
                        form.setFieldsValue({ reason: undefined, evidence: [], confirmed: false })
                      }
                    />
                  </Form.Item>
                  <Form.Item name="evidence" label="原始业务证据" rules={required}>
                    <Select
                      mode="multiple"
                      options={evidence.data?.rows || []}
                      placeholder="选择已授权、可核查的原始证据"
                    />
                  </Form.Item>
                  <Form.Item name="evidence_file" label="补充受控 PDF 证据">
                    <EvidenceUpload record={row.name} expectedModified={row.modified} />
                  </Form.Item>
                  <Form.Item name="reviewer" label="独立复核人" rules={required}>
                    <StaffPicker company={company} capability="reconcile" />
                  </Form.Item>
                </>
              )}
              <Form.Item name="reason" label="原因与处理依据" rules={required}>
                <Input.TextArea rows={4} />
              </Form.Item>
              {dialog !== 'assign' && (
                <Form.Item name="confirmed" valuePropName="checked">
                  <Checkbox>已核对当前版本、原始证据与业务影响</Checkbox>
                </Form.Item>
              )}
            </>
          )}
        </Form>
      </ClinicalDrawer>
    </>
  );
}
function Lines({ rows }: { rows: Row[] }) {
  return (
    <CompactTable
      rows={rows}
      rowKey={(r: Row) => r.line_id || r.provider_fee || r.fee}
      columns={[
        { title: '费用 / HIS 流水', render: (_: any, r: Row) => r.provider_fee || r.fee },
        { title: '执行流水', dataIndex: 'execution' },
        { title: '数量', dataIndex: 'quantity' },
        { title: '金额（元）', dataIndex: 'amount', render: money },
        { title: '状态', dataIndex: 'status', render: (v: any) => <State value={v} /> },
      ]}
    />
  );
}
