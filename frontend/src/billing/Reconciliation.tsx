import { PlusOutlined } from '@ant-design/icons';
import {
  type ActionType,
  DrawerForm,
  ModalForm,
  type ProColumns,
  ProDescriptions,
  ProFormCheckbox,
  ProFormDatePicker,
  ProFormSelect,
  ProFormTextArea,
  ProTable,
} from '@ant-design/pro-components';
import { useLocation } from '@umijs/max';
import { Alert, App, Button, Drawer, Form, InputNumber, Result, Space, Tabs, Tag } from 'antd';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from '../services/api';
import EvidenceUpload from './EvidenceUpload';
import { SourceEvidence } from './SourceEvidence';
import { C, content, money, type Row, State, t, useBilling } from './shared';

const required = [{ required: true, message: '请填写此项' }];
const confirm = [
  {
    validator: (_: unknown, value: boolean) =>
      value ? Promise.resolve() : Promise.reject(new Error('请核对后确认')),
  },
];
const actions: Record<string, string> = {
  assign: 'difference.assign',
  conclude: 'difference.conclude',
  difference_review: 'difference.review',
  refund_review: 'refund.review',
  close: 'reconciliation.close',
  export: 'reconciliation.export',
  refund_cancel: 'refund.cancel',
};
const titles: Record<string, string> = {
  assign: '指定核查责任人',
  conclude: '提交处理结论',
  difference_review: '独立复核核查结论',
  refund_review: '独立退费审批',
  close: '独立确认对账报告',
  export: '授权导出报告',
  refund_cancel: '作废未提交退费草稿',
};

export function Reconciliation({ company, refresh }: { company: string; refresh: number }) {
  const ui = useBilling();
  const { message, modal } = App.useApp();
  const location = useLocation();
  const table = useRef<ActionType>(undefined);
  const serial = useRef(0);
  const [view, setView] = useState('batches');
  const [meta, setMeta] = useState<Row>({});
  const [detail, setDetail] = useState<Row>();
  const [busy, setBusy] = useState(false);
  const [evidenceBusy, setEvidenceBusy] = useState(false);
  const [error, setError] = useState('');
  const [operation, setOperation] = useState('');
  const [newBatch, setNewBatch] = useState(false);
  const [preview, setPreview] = useState<Row>();
  const [refund, setRefund] = useState<Row>();
  const [refundCheck, setRefundCheck] = useState<Row>();
  const [source, setSource] = useState<Row>();
  const [opForm] = Form.useForm();
  const [startForm] = Form.useForm();
  const [refundForm] = Form.useForm();
  const locked = busy || evidenceBusy || ui.writing || !!ui.pending;
  const row = detail?.record;
  const value = content(row);
  const permission = detail?.permissions || {};
  const recover = async () => {
    try {
      const pending = ui.pending;
      if (!pending) return;
      const result = await C('receipt', { request: pending.request });
      await ui.recover?.();
      if (result.found) {
        ui.setDirty(false);
        table.current?.reload();
        if (pending.action === 'refund.save') {
          setRefund(result.record || result);
          refundForm.setFieldsValue({ ...content(result.record), reviewer: result.record?.reviewer });
        } else if (result.name && result.record) {
          setOperation('');
          setNewBatch(false);
          setRefund(undefined);
          await load(result.name);
        }
      }
    } catch (e) {
      failure(e);
    }
  };
  const recovery = ui.pending ? (
    <Button key="recover" loading={ui.writing} disabled={busy || evidenceBusy} onClick={recover}>
      查询原请求
    </Button>
  ) : null;
  const clear = useCallback(() => {
    serial.current++;
    setDetail(undefined);
    setOperation('');
    setRefund(undefined);
    setNewBatch(false);
    setSource(undefined);
    setPreview(undefined);
    setRefundCheck(undefined);
    setBusy(false);
  }, []);
  const failure = useCallback(
    (e: unknown) => {
      const text = e instanceof Error ? e.message : '操作未完成，请重新核对';
      message.error(text);
      if (e instanceof ApiError && e.status === 403) clear();
      return text;
    },
    [clear, message],
  );
  const load = useCallback(
    async (name: string) => {
      const version = ++serial.current;
      setBusy(true);
      setError('');
      try {
        const result = await C('detail', { menu: '02', name });
        if (result.record.company !== company) throw new Error('原记录不属于当前机构');
        if (version === serial.current) setDetail(result);
      } catch (e) {
        if (version === serial.current) setError(failure(e));
      } finally {
        if (version === serial.current) setBusy(false);
      }
    },
    [company, failure],
  );
  useEffect(() => {
    const name = new URLSearchParams(location.search).get('record');
    if (name) void load(name);
  }, [location.search, load]);
  useEffect(() => {
    window.addEventListener('rehab-authority-changed', clear);
    return () => {
      window.removeEventListener('rehab-authority-changed', clear);
      serial.current++;
    };
  }, [clear]);
  const close = (fn: () => void) => {
    if (locked) return;
    if (ui.dirty)
      modal.confirm({
        title: '放弃尚未保存的修改？',
        content: '已保存的原业务及证据继续保留。',
        onOk: () => {
          ui.setDirty(false);
          fn();
        },
      });
    else fn();
  };
  const execute = async (action: string, data: Row) => {
    try {
      const result = await ui.perform(action, data);
      ui.setDirty(false);
      table.current?.reload();
      return result;
    } catch (e) {
      failure(e);
      return undefined;
    }
  };
  const people = async (capability: string, search = '') =>
    (await C('directory', { company, capability, search })).options;
  const begin = (name: string) => {
    opForm.resetFields();
    opForm.setFieldsValue({
      decision: 'Approve',
      conclusion: 'Resolved',
      ...(['Approved', 'Blocked'].includes(row?.status) && name === 'refund_review'
        ? { reason: value.review_note }
        : {}),
    });
    setOperation(name);
  };
  const openRefund = (original?: Row) => {
    refundForm.resetFields();
    setRefundCheck(undefined);
    const initial = original || {};
    setRefund(initial);
    refundForm.setFieldsValue({
      ...content(initial),
      fee: content(initial).fee || value.fee,
      reviewer: initial.reviewer,
    });
  };
  const columns: ProColumns<Row>[] = [
    {
      title: '检索',
      dataIndex: 'search',
      hideInTable: true,
      fieldProps: { placeholder: '患者 / 批次 / 原费用' },
    },
    {
      title: '状态',
      dataIndex: 'status',
      valueType: 'select',
      fieldProps: {
        options: [
          'Open',
          'Closed',
          'Draft',
          'Pending Review',
          'Approved',
          'Returned',
          'Pending Receipt',
          'Unknown',
          'Reversed',
          'Blocked',
          'Completed',
        ].map((value) => ({ value, label: t(value) })),
      },
      render: (_, item) => <State value={item.status} />,
    },
    { title: '业务号', dataIndex: 'name', search: false, copyable: true },
    { title: '患者', dataIndex: 'patient_name', search: false },
    { title: '原就诊', dataIndex: 'encounter_key', search: false },
    {
      title: '期间 / 原费用',
      key: 'source',
      search: false,
      render: (_, item) =>
        content(item).starts_on
          ? `${content(item).starts_on} 至 ${content(item).ends_on}`
          : content(item).fee || item.source_name,
    },
    {
      title: '本地笔数 / 数量',
      key: 'quantity',
      search: false,
      render: (_, item) => content(item).local_count ?? content(item).quantity ?? '—',
    },
    {
      title: '对方笔数 / 金额',
      key: 'amount',
      search: false,
      render: (_, item) => content(item).external_count ?? money(content(item).amount),
    },
    {
      title: '数据范围',
      key: 'scope',
      search: false,
      render: (_, item) =>
        item.patient_name?.startsWith('【演示】') || content(item).statement?.scope === 'Demonstration' ? (
          <Tag>演示</Tag>
        ) : (
          '业务数据'
        ),
    },
    {
      title: '操作',
      valueType: 'option',
      render: (_, item) => [
        <Button key="open" type="link" disabled={locked} onClick={() => load(item.name)}>
          查看与办理
        </Button>,
      ],
    },
  ];
  return (
    <>
      <ProTable<Row>
        actionRef={table}
        rowKey="name"
        columns={columns}
        params={{ company, view, refresh }}
        scroll={{ x: 'max-content' }}
        pagination={{ pageSize: 20, showSizeChanger: false }}
        request={async ({ current, pageSize: _size, ...filters }) => {
          const result = await C('queue', { menu: '02', filters, page: current || 1 });
          setMeta(result);
          return { data: result.rows, total: result.total, success: true };
        }}
        onRequestError={failure}
        toolbar={{
          menu: {
            type: 'tab',
            activeKey: view,
            onChange: (key) => {
              if (!locked) setView(String(key));
            },
            items: [
              { key: 'batches', label: '日终对账' },
              { key: 'differences', label: '差异处理' },
              { key: 'refunds', label: '退费跟踪' },
              { key: 'reports', label: '对账报告' },
            ],
          },
        }}
        toolBarRender={() => [
          recovery,
          <Button
            key="refund"
            icon={<PlusOutlined />}
            disabled={locked || !meta.capabilities?.billing}
            onClick={() => openRefund()}
          >
            新建退费申请
          </Button>,
          <Button
            key="batch"
            type="primary"
            icon={<PlusOutlined />}
            disabled={locked || !meta.capabilities?.reconcile}
            onClick={() => {
              startForm.resetFields();
              setPreview(undefined);
              setNewBatch(true);
            }}
          >
            新建对账批次
          </Button>,
        ]}
      />
      {error && (
        <Result
          status="error"
          title="读取未完成"
          subTitle={error}
          extra={
            <Button
              onClick={() => {
                setError('');
                table.current?.reload();
              }}
            >
              重新读取
            </Button>
          }
        />
      )}
      <Drawer
        title="原业务与处理记录"
        open={!!detail}
        width={1100}
        loading={busy}
        maskClosable={!locked}
        keyboard={!locked}
        onClose={() =>
          close(() => {
            serial.current++;
            setDetail(undefined);
          })
        }
        extra={
          <Space>
            {recovery}
            <Button disabled={locked} onClick={() => row && load(row.name)}>
              刷新原业务
            </Button>
          </Space>
        }
      >
        {row && (
          <>
            {detail.provider?.scope === 'Demonstration' && (
              <Alert
                type="info"
                showIcon
                title="【演示】本地软件沙盒，非医院结算"
                description={detail.provider.message}
              />
            )}
            <ProDescriptions
              column={2}
              dataSource={{
                ...row,
                ...value,
                receipt: value.result?.provider_receipt,
                balance: detail.refund_balance?.remaining,
                statement_version: (value.statement || value.original?.statement)?.version,
                starts_on: value.starts_on || value.original?.starts_on,
                ends_on: value.ends_on || value.original?.ends_on,
                local_count: value.local_count ?? value.original?.local_count,
                external_count: value.external_count ?? value.original?.external_count,
                difference_count: value.difference_count ?? value.original?.difference_count,
                reviewer_name:
                  row.reviewer_name || (row.kind === 'ReconciliationReport' ? row.author_name : undefined),
              }}
              columns={[
                { title: '业务号', dataIndex: 'name', copyable: true },
                { title: '患者', dataIndex: 'patient_name' },
                { title: '原就诊', dataIndex: 'encounter_key' },
                { title: '业务类型', dataIndex: 'kind', renderText: t },
                { title: '状态', dataIndex: 'status', render: () => <State value={row.status} /> },
                ...(row.kind === 'Refund'
                  ? [
                      { title: '原费用', dataIndex: 'fee' },
                      { title: '原执行', dataIndex: 'execution' },
                      { title: '原请求', dataIndex: 'request_name' },
                      { title: '原入账回执', dataIndex: 'original_receipt' },
                      { title: '本次回执', dataIndex: 'receipt' },
                      { title: '数量', dataIndex: 'quantity' },
                      { title: '金额（元）', dataIndex: 'amount', renderText: money },
                      { title: '可退数量', dataIndex: 'balance' },
                    ]
                  : ['Reconciliation', 'ReconciliationReport'].includes(row.kind)
                    ? [
                        { title: '起始过账日', dataIndex: 'starts_on' },
                        { title: '结束过账日', dataIndex: 'ends_on' },
                        { title: '本地笔数', dataIndex: 'local_count' },
                        { title: '对方笔数', dataIndex: 'external_count' },
                        { title: '原始差异笔数', dataIndex: 'difference_count' },
                        { title: '账单版本', dataIndex: 'statement_version' },
                        ...(row.kind === 'ReconciliationReport'
                          ? [{ title: '独立复核时间', dataIndex: 'reviewed_at' }]
                          : []),
                      ]
                    : [
                        {
                          title: row.kind === 'DifferenceReview' ? '原差异' : '原业务',
                          dataIndex: 'source_name',
                        },
                        { title: '原费用', dataIndex: 'fee' },
                        { title: '核查结论', dataIndex: 'conclusion', renderText: t },
                      ]),
                { title: '申请人', dataIndex: 'author_name' },
                { title: '复核人', dataIndex: 'reviewer_name' },
                ...(row.kind === 'Difference' ? [{ title: '责任人', dataIndex: 'responsible_name' }] : []),
                { title: '原因与依据', dataIndex: 'reason' },
                ...(value.review_note ? [{ title: '原审批意见', dataIndex: 'review_note' }] : []),
              ]}
            />
            <Tabs
              items={[
                {
                  key: 'history',
                  label: '办理记录',
                  children: (
                    <ProTable<Row>
                      rowKey="name"
                      search={false}
                      pagination={false}
                      options={false}
                      dataSource={detail.history || []}
                      columns={[
                        { title: '时间', dataIndex: 'creation', valueType: 'dateTime' },
                        { title: '操作', dataIndex: 'action', renderText: t },
                        { title: '办理人', dataIndex: 'actor_name' },
                        { title: '依据', dataIndex: 'note' },
                      ]}
                    />
                  ),
                },
                ...(row.kind === 'Reconciliation'
                  ? [
                      {
                        key: 'differences',
                        label: '原始差异',
                        children: (
                          <ProTable<Row>
                            rowKey="name"
                            search={false}
                            pagination={false}
                            dataSource={detail.differences || []}
                            columns={[
                              { title: '差异号', dataIndex: 'name' },
                              { title: '原费用', render: (_, item) => content(item).fee },
                              {
                                title: '差异类别',
                                render: (_, item) => content(item).kinds?.map(t).join('、'),
                              },
                              { title: '状态', dataIndex: 'status', renderText: t },
                              {
                                title: '操作',
                                valueType: 'option',
                                render: (_, item) => (
                                  <Button type="link" disabled={locked} onClick={() => load(item.name)}>
                                    查看差异
                                  </Button>
                                ),
                              },
                            ]}
                          />
                        ),
                      },
                    ]
                  : []),
                ...(row.kind === 'Difference'
                  ? [
                      {
                        key: 'reviews',
                        label: '独立复核',
                        children: (
                          <ProTable<Row>
                            rowKey="name"
                            search={false}
                            pagination={false}
                            dataSource={detail.reviews || []}
                            columns={[
                              { title: '复核申请', dataIndex: 'name' },
                              { title: '状态', dataIndex: 'status', renderText: t },
                              { title: '复核人', dataIndex: 'reviewer_name' },
                              {
                                title: '操作',
                                valueType: 'option',
                                render: (_, item) => (
                                  <Button type="link" disabled={locked} onClick={() => load(item.name)}>
                                    查看复核
                                  </Button>
                                ),
                              },
                            ]}
                          />
                        ),
                      },
                      ...['local', 'external'].map((key) => ({
                        key,
                        label: key === 'local' ? '本地费用' : '对方账单',
                        children: (
                          <ProTable<Row>
                            rowKey={(item) => item.fee || item.execution}
                            search={false}
                            pagination={false}
                            options={false}
                            dataSource={value[key] || []}
                            columns={[
                              { title: '原费用', dataIndex: 'fee' },
                              { title: '执行', dataIndex: 'execution' },
                              { title: '数量', dataIndex: 'quantity' },
                              { title: '金额', dataIndex: 'amount', renderText: money },
                              { title: '状态', dataIndex: 'status', renderText: t },
                            ]}
                          />
                        ),
                      })),
                    ]
                  : []),
                ...(row.kind === 'ReconciliationReport'
                  ? [
                      {
                        key: 'snapshot',
                        label: '复核费用快照',
                        children: (
                          <ProTable<Row>
                            rowKey="fee"
                            search={false}
                            pagination={false}
                            dataSource={value.current || []}
                            columns={[
                              { title: '费用号', dataIndex: 'fee' },
                              { title: '执行', dataIndex: 'execution' },
                              { title: '数量', dataIndex: 'quantity' },
                              { title: '金额', dataIndex: 'amount', renderText: money },
                              { title: '状态', dataIndex: 'status', renderText: t },
                            ]}
                          />
                        ),
                      },
                    ]
                  : []),
                ...(row.kind === 'DifferenceReview'
                  ? [
                      {
                        key: 'evidence',
                        label: '原始证据',
                        children: (
                          <ProTable<Row>
                            rowKey={(item) => `${item.doctype}|${item.name}`}
                            search={false}
                            pagination={false}
                            dataSource={value.source_refs || []}
                            columns={[
                              { title: '类型', dataIndex: 'doctype' },
                              { title: '证据号', dataIndex: 'name' },
                              {
                                title: '操作',
                                valueType: 'option',
                                render: (_, item) =>
                                  item.doctype === 'File' ? (
                                    <Button
                                      type="link"
                                      href={`/api/method/rehab.billing_v11_files.download?name=${encodeURIComponent(item.name)}`}
                                      target="_blank"
                                    >
                                      查看证据
                                    </Button>
                                  ) : (
                                    <Button
                                      type="link"
                                      onClick={() =>
                                        setSource(
                                          item.doctype === 'Rehab Treatment Task'
                                            ? { task: item.name }
                                            : { business: item.name },
                                        )
                                      }
                                    >
                                      打开原记录
                                    </Button>
                                  ),
                              },
                            ]}
                          />
                        ),
                      },
                    ]
                  : []),
              ]}
            />
            <Space wrap>
              {recovery}
              {['Refund', 'Difference'].includes(row.kind) && (
                <>
                  <Button onClick={() => setSource({ fee: value.fee || row.source_name })}>查看原执行</Button>
                  <Button
                    disabled={locked}
                    onClick={() =>
                      ui.go(
                        `/08/01?company=${encodeURIComponent(company)}&record=${encodeURIComponent(value.fee || row.source_name)}`,
                      )
                    }
                  >
                    查询原费用流水
                  </Button>
                </>
              )}
              {row.kind === 'Difference' && row.status !== 'Closed' && (
                <>
                  <Button disabled={locked || !permission.billing} onClick={() => begin('assign')}>
                    指定责任人
                  </Button>
                  <Button disabled={locked || !permission.billing} onClick={() => openRefund()}>
                    转退费申请
                  </Button>
                  <Button
                    type="primary"
                    disabled={locked || !permission.billing}
                    onClick={() => begin('conclude')}
                  >
                    提交处理结论
                  </Button>
                </>
              )}
              {row.kind === 'DifferenceReview' && row.status === 'Pending Review' && (
                <Button
                  type="primary"
                  disabled={locked || !permission.can_review}
                  onClick={() => begin('difference_review')}
                >
                  独立复核
                </Button>
              )}
              {row.kind === 'Refund' && ['Draft', 'Returned'].includes(row.status) && (
                <Button
                  type="primary"
                  disabled={locked || !permission.can_edit}
                  onClick={() => openRefund(row)}
                >
                  编辑并提交退费
                </Button>
              )}
              {row.kind === 'Refund' && ['Draft', 'Returned'].includes(row.status) && (
                <Button
                  danger
                  disabled={locked || !permission.can_cancel}
                  onClick={() => begin('refund_cancel')}
                >
                  作废草稿
                </Button>
              )}
              {row.kind === 'Refund' && ['Pending Review', 'Approved', 'Blocked'].includes(row.status) && (
                <Button
                  type="primary"
                  disabled={locked || !(permission.can_review || permission.can_resume)}
                  onClick={() => begin('refund_review')}
                >
                  {row.status === 'Blocked' ? '沿原审批恢复冲正' : '独立退费审批'}
                </Button>
              )}
              {row.kind === 'Refund' &&
                ['Pending Receipt', 'Unknown', 'Sent', 'Reversing'].includes(row.status) && (
                  <Button
                    disabled={locked}
                    onClick={async () => {
                      if (await execute('refund.query', { name: row.name })) await load(row.name);
                    }}
                  >
                    查询原冲正结果
                  </Button>
                )}
              {row.kind === 'Refund' && row.status === 'Reversed' && value.difference && (
                <Button disabled={locked} onClick={() => load(value.difference)}>
                  继续复核原差异
                </Button>
              )}
              {row.kind === 'Reconciliation' && (
                <Button
                  type="primary"
                  disabled={locked || !permission.reconcile}
                  onClick={() => begin('close')}
                >
                  独立确认报告
                </Button>
              )}
              {row.kind === 'ReconciliationReport' && (
                <Button disabled={locked || !permission.export} onClick={() => begin('export')}>
                  授权导出报告
                </Button>
              )}
            </Space>
          </>
        )}
      </Drawer>
      <ModalForm<Row>
        disabled={locked}
        title="新建对账批次"
        open={newBatch}
        onOpenChange={(open) => {
          if (!open) close(() => setNewBatch(false));
        }}
        form={startForm}
        modalProps={{
          destroyOnHidden: true,
          maskClosable: false,
          keyboard: !locked,
        }}
        onValuesChange={(changed) => {
          ui.setDirty(true);
          if (!Object.hasOwn(changed, 'confirmed')) {
            setPreview(undefined);
            startForm.setFieldValue('confirmed', false);
          }
        }}
        submitter={{
          submitButtonProps: { disabled: locked || preview?.status !== 'Ready' },
          resetButtonProps: { disabled: locked },
          searchConfig: { submitText: '开始对账' },
          render: (_, dom) => [
            <Button
              key="preview"
              disabled={locked}
              onClick={async () => {
                try {
                  const fields = await startForm.validateFields(['starts_on', 'ends_on', 'statement']);
                  const all = startForm.getFieldsValue();
                  setBusy(true);
                  setPreview(
                    await C('preview', {
                      menu: '02',
                      action: 'reconciliation.start',
                      data: { company, ...all, ...fields, basis: 'Posting Date' },
                    }),
                  );
                } catch (e) {
                  failure(e);
                } finally {
                  setBusy(false);
                }
              }}
            >
              核对完整账单范围
            </Button>,
            ...dom,
            recovery,
          ],
        }}
        onFinish={async (fields) => {
          const result = await execute('reconciliation.start', {
            company,
            ...fields,
            basis: 'Posting Date',
            expected_digest: preview?.expected_digest,
          });
          if (!result || result.status === 'Not Configured') return false;
          setNewBatch(false);
          await load(result.name);
          return true;
        }}
      >
        <ProFormDatePicker name="starts_on" label="起始过账日" rules={required} />
        <ProFormDatePicker name="ends_on" label="结束过账日" rules={required} />
        <ProFormSelect
          name="scope_fee"
          label="患者就诊范围"
          tooltip="不选则核对当前授权机构的完整账单。选择原费用后，只核对该患者同一次就诊。"
          fieldProps={{ showSearch: true, allowClear: true }}
          request={async ({ keyWords }) =>
            (
              await C('preview', {
                menu: '02',
                action: 'reconciliation.scope_options',
                data: {
                  company,
                  search: keyWords || '',
                  selected: startForm.getFieldValue('scope_fee') || '',
                },
              })
            ).options
          }
        />
        <ProFormSelect
          name="statement"
          label="完整账单来源"
          rules={required}
          request={async () =>
            (await C('preview', { menu: '02', action: 'reconciliation.options', data: { company } }))
              .statements
          }
        />
        <ProFormTextArea name="reason" label="本次对账说明" rules={required} />
        {preview && (
          <>
            <ProDescriptions
              column={1}
              dataSource={{ ...preview, ...preview.comparison, source: preview.statement?.source }}
              columns={[
                { title: '范围状态', dataIndex: 'status', renderText: t },
                { title: '账单来源', dataIndex: 'source' },
                { title: '本地笔数', dataIndex: 'local_count' },
                { title: '对方笔数', dataIndex: 'external_count' },
              ]}
            />
            {preview.message && <Alert type="warning" title={preview.message} />}
          </>
        )}
        <ProFormCheckbox name="confirmed" rules={confirm}>
          已核对过账日期、版本和完整范围
        </ProFormCheckbox>
      </ModalForm>
      <DrawerForm<Row>
        disabled={locked}
        title="原费用退费申请"
        open={!!refund}
        onOpenChange={(open) => {
          if (!open) close(() => setRefund(undefined));
        }}
        form={refundForm}
        drawerProps={{
          destroyOnHidden: true,
          maskClosable: false,
          keyboard: !locked,
        }}
        onValuesChange={(changed) => {
          ui.setDirty(true);
          if (!Object.hasOwn(changed, 'confirmed')) {
            setRefundCheck(undefined);
            refundForm.setFieldValue('confirmed', false);
          }
        }}
        submitter={{
          submitButtonProps: { disabled: locked || !refundCheck },
          resetButtonProps: { disabled: locked },
          searchConfig: { submitText: '保存并提交审批' },
          render: (_, dom) => [
            <Button
              key="check"
              disabled={locked}
              onClick={async () => {
                try {
                  const fields = await refundForm.validateFields(['fee', 'quantity']);
                  setBusy(true);
                  setRefundCheck(
                    await C('preview', {
                      menu: '02',
                      action: 'refund.check',
                      data: { ...fields, quantity: String(fields.quantity), name: refund?.name },
                    }),
                  );
                } catch (e) {
                  failure(e);
                } finally {
                  setBusy(false);
                }
              }}
            >
              核对可退余额
            </Button>,
            <Button
              key="draft"
              disabled={locked}
              onClick={async () => {
                try {
                  const fields = await refundForm.validateFields(['fee', 'quantity', 'reviewer', 'reason']);
                  const result = await execute('refund.save', {
                    ...fields,
                    quantity: String(fields.quantity),
                    name: refund?.name,
                    expected_modified: refund?.modified,
                    difference: value.difference || (row?.kind === 'Difference' ? row.name : ''),
                  });
                  if (result) {
                    setRefund(result.record);
                    refundForm.setFieldsValue({
                      ...content(result.record),
                      reviewer: result.record.reviewer,
                    });
                    setRefundCheck(undefined);
                  }
                } catch (e) {
                  failure(e);
                }
              }}
            >
              暂存申请
            </Button>,
            ...dom,
            recovery,
          ],
        }}
        onFinish={async (fields) => {
          const result = await execute('refund.save', {
            ...fields,
            quantity: String(fields.quantity),
            name: refund?.name,
            expected_modified: refund?.modified,
            difference: content(refund).difference || (row?.kind === 'Difference' ? row.name : ''),
          });
          if (!result) return false;
          const saved = result.record;
          setRefund(saved);
          const submitted = await execute('refund.submit', {
            name: saved.name,
            expected_modified: saved.modified,
            confirmed: true,
          });
          if (!submitted) return false;
          setRefund(undefined);
          await load(saved.name);
          return true;
        }}
      >
        <ProFormSelect
          name="fee"
          label="原已入账费用"
          rules={required}
          disabled={!!refund?.name || !!(row?.kind === 'Difference')}
          fieldProps={{ showSearch: true }}
          request={async ({ keyWords }) => {
            const result = await C('preview', {
              menu: '02',
              action: 'refund.options',
              data: { company, search: keyWords || '' },
            });
            return result.fees;
          }}
        />
        <Form.Item name="quantity" label="本次退费数量" rules={required}>
          <InputNumber<string> stringMode min="0.00000001" />
        </Form.Item>
        <ProFormSelect
          name="reviewer"
          label="独立退费审批人"
          rules={required}
          fieldProps={{ showSearch: true }}
          request={async ({ keyWords }) => people('refund_review', keyWords)}
        />
        <ProFormTextArea
          name="reason"
          label="退费原因与依据"
          rules={required}
          fieldProps={{ maxLength: 2000 }}
        />
        {refundCheck && (
          <ProDescriptions
            title="原费用与可退余额"
            column={1}
            dataSource={{ ...refundCheck.balance, amount: refundCheck.amount }}
            columns={[
              { title: '原数量', dataIndex: 'original_quantity' },
              { title: '已退数量', dataIndex: 'refunded' },
              { title: '在途占用', dataIndex: 'pending' },
              { title: '剩余数量', dataIndex: 'remaining' },
              { title: '本次金额（元）', dataIndex: 'amount', renderText: money },
            ]}
          />
        )}
        <ProFormCheckbox name="confirmed" rules={confirm}>
          已核对原费用、余额和影响范围
        </ProFormCheckbox>
      </DrawerForm>
      <ModalForm<Row>
        disabled={locked}
        title={titles[operation]}
        open={!!operation}
        onOpenChange={(open) => {
          if (!open) close(() => setOperation(''));
        }}
        form={opForm}
        modalProps={{
          destroyOnHidden: true,
          maskClosable: false,
          keyboard: !locked,
        }}
        onValuesChange={(changed) => {
          ui.setDirty(true);
          if (!Object.hasOwn(changed, 'confirmed')) opForm.setFieldValue('confirmed', false);
        }}
        submitter={{
          submitButtonProps: { disabled: locked },
          resetButtonProps: { disabled: locked },
          render: (_, dom) => [...dom, recovery],
        }}
        onFinish={async (fields) => {
          if (!row) return false;
          const data: Row = { name: row.name, expected_modified: row.modified, ...fields };
          if (fields.evidence)
            data.evidence = fields.evidence.map((key: string) => {
              const [doctype, ...name] = key.split('|');
              return { doctype, name: name.join('|') };
            });
          if (fields.evidence_file) {
            data.evidence = [...(data.evidence || []), { doctype: 'File', name: fields.evidence_file }];
            delete data.evidence_file;
          }
          const action = actions[operation];
          if (!action) return false;
          const result = await execute(action, data);
          if (!result) return false;
          setOperation('');
          if (result.download_url) window.location.assign(result.download_url);
          else await load(result.name || row.name);
          return true;
        }}
      >
        {operation.endsWith('_review') && (
          <ProFormSelect
            name="decision"
            label="本次复核结论"
            rules={required}
            disabled={operation === 'refund_review' && ['Approved', 'Blocked'].includes(row?.status)}
            options={[
              { value: 'Approve', label: '同意' },
              { value: 'Return', label: '退回补充' },
            ]}
          />
        )}
        {operation === 'assign' && (
          <ProFormSelect
            name="responsible"
            label="核查责任人"
            rules={required}
            fieldProps={{ showSearch: true }}
            request={async ({ keyWords }) => people('billing', keyWords)}
          />
        )}
        {operation === 'conclude' && (
          <>
            <ProFormSelect
              name="conclusion"
              label="核查结论"
              rules={required}
              options={[
                { value: 'Resolved', label: '差异已有处理依据' },
                { value: 'Not Duplicate', label: '存在独立实际执行，非重复' },
              ]}
            />
            <ProFormSelect
              name="evidence"
              label="原始业务证据"
              rules={required}
              mode="multiple"
              request={async () =>
                (await C('preview', { menu: '02', action: 'difference.evidence', data: { name: row?.name } }))
                  .options
              }
            />
            <Form.Item name="evidence_file" label="补充受控 PDF 证据">
              <EvidenceUpload
                key={row?.name}
                record={row?.name || ''}
                expectedModified={row?.modified || ''}
                onBusyChange={setEvidenceBusy}
              />
            </Form.Item>
            <ProFormSelect
              name="reviewer"
              label="独立对账复核人"
              rules={required}
              fieldProps={{ showSearch: true }}
              request={async ({ keyWords }) => people('reconcile', keyWords)}
            />
          </>
        )}
        <ProFormTextArea
          name="reason"
          label="本次原因与依据"
          rules={required}
          readonly={operation === 'refund_review' && ['Approved', 'Blocked'].includes(row?.status)}
          fieldProps={{ maxLength: 2000, rows: 4 }}
        />
        {operation !== 'assign' && (
          <ProFormCheckbox name="confirmed" rules={confirm}>
            已核对原始证据、版本及业务影响
          </ProFormCheckbox>
        )}
      </ModalForm>
      <SourceEvidence open={!!source} onClose={() => setSource(undefined)} {...source} />
    </>
  );
}
