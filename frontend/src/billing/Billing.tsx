import { PlusOutlined } from '@ant-design/icons';
import {
  type ActionType,
  ModalForm,
  type ProColumns,
  ProDescriptions,
  ProFormCheckbox,
  ProFormSelect,
  ProFormTextArea,
  ProTable,
} from '@ant-design/pro-components';
import { useLocation } from '@umijs/max';
import { Alert, App, Button, Checkbox, Drawer, Form, Result, Space, Tabs, Tag } from 'antd';
import { type Key, useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from '../services/api';
import { SourceEvidence } from './SourceEvidence';
import { C, content, feeContent, money, type Row, State, t, useBilling } from './shared';

const required = [{ required: true, message: '请填写此项' }];
const confirm = [
  {
    validator: (_: unknown, value: boolean) =>
      value ? Promise.resolve() : Promise.reject(new Error('请核对后确认')),
  },
];
const options = (values: string[]) => values.map((value) => ({ value, label: t(value) }));

/** Official ProTable owns search, pagination, refresh and column settings. */
export function Billing({ company, refresh }: { company: string; refresh: number }) {
  const ui = useBilling();
  const { message, modal } = App.useApp();
  const location = useLocation();
  const table = useRef<ActionType>(undefined);
  const serial = useRef(0);
  const filters = useRef<Row>({});
  const [view, setView] = useState('fees');
  const [meta, setMeta] = useState<Row>({});
  const [detail, setDetail] = useState<Row>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [operation, setOperation] = useState('');
  const [source, setSource] = useState(false);
  const [batch, setBatch] = useState<Row>();
  const [selected, setSelected] = useState<Key[]>([]);
  const [batchConfirmed, setBatchConfirmed] = useState(false);
  const [form] = Form.useForm();
  const locked = busy || ui.writing || !!ui.pending;
  const record = detail?.record;
  const value = { ...feeContent(detail?.fee), ...feeContent(record) };
  const check = detail?.checks || {};
  const recovery =
    ui.pending && ui.recover ? (
      <Button key="recover" loading={ui.writing} onClick={ui.recover}>
        查询原请求
      </Button>
    ) : null;
  const clear = useCallback(() => {
    serial.current++;
    setDetail(undefined);
    setOperation('');
    setBatch(undefined);
    setSource(false);
    setBusy(false);
  }, []);
  const failure = useCallback(
    (e: unknown) => {
      const text = e instanceof Error ? e.message : '操作未完成，请重新核对';
      message.error(text);
      if (e instanceof ApiError && e.status === 403) {
        clear();
      }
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
        const row = await C('detail', { menu: '01', name });
        if (row.record.company !== company) throw new Error('原记录不属于当前机构');
        if (version === serial.current) setDetail(row);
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
  const begin = (name: string) => {
    form.resetFields();
    form.setFieldsValue({ decision: 'Approve' });
    setOperation(name);
  };
  const people = async (capability: string, search = '') =>
    (await C('directory', { company, capability, search })).options;
  const permission = detail?.permissions || {};
  const candidate = record?.kind === 'Execution';
  const columns: ProColumns<Row>[] = [
    {
      title: '检索',
      dataIndex: 'search',
      hideInTable: true,
      fieldProps: { placeholder: '患者姓名 / 流水 / 执行号' },
    },
    {
      title: '科室',
      dataIndex: 'department',
      hideInTable: true,
      valueType: 'select',
      request: async () => (await C('options', { company })).departments,
    },
    { title: '业务日期', dataIndex: 'date', hideInTable: true, valueType: 'date' },
    { title: '业务号', dataIndex: 'name', search: false, copyable: true },
    { title: '患者', dataIndex: 'patient_name', search: false },
    { title: '原就诊', dataIndex: 'encounter_key', search: false },
    {
      title: '项目',
      key: 'project',
      search: false,
      render: (_, row) => feeContent(row).therapy_type || row.therapy_type || '—',
    },
    {
      title: '数量',
      key: 'quantity',
      search: false,
      render: (_, row) => feeContent(row).quantity || row.quantity || '—',
    },
    { title: '金额（元）', key: 'amount', search: false, render: (_, row) => money(feeContent(row).amount) },
    {
      title: '状态',
      dataIndex: 'status',
      valueType: 'select',
      fieldProps: {
        options: options([
          'Eligible',
          'Prepared',
          'Pending Receipt',
          'Unknown',
          'Posted',
          'Failed',
          'Not Posted',
          'Blocked',
          'Pending Review',
          'Returned',
        ]),
      },
      render: (_, row) => <State value={row.status} />,
    },
    {
      title: '数据范围',
      key: 'scope',
      search: false,
      render: (_, row) =>
        content(row).result?.scope === 'Demonstration' || row.patient_name?.startsWith('【演示】') ? (
          <Tag>演示</Tag>
        ) : (
          '业务数据'
        ),
    },
    {
      title: '操作',
      valueType: 'option',
      render: (_, row) => [
        <Button key="detail" type="link" disabled={locked} onClick={() => load(row.name)}>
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
        request={async (params) => {
          const { current, pageSize: _size, ...query } = params;
          filters.current = query;
          const result = await C('queue', { menu: '01', filters: query, page: current || 1 });
          setMeta(result);
          return { data: result.rows, total: result.total, success: true };
        }}
        onRequestError={failure}
        pagination={{ pageSize: 20, showSizeChanger: false }}
        scroll={{ x: 'max-content' }}
        toolbar={{
          menu: {
            type: 'tab',
            activeKey: view,
            onChange: (key) => {
              if (!locked) setView(String(key));
            },
            items: [
              { key: 'fees', label: '费用流水' },
              { key: 'candidates', label: '未计费执行' },
              { key: 'corrections', label: '补偿复核' },
              { key: 'batches', label: '批次记录' },
            ],
          },
        }}
        toolBarRender={() => [
          recovery,
          <Button
            key="batch"
            icon={<PlusOutlined />}
            disabled={locked || !meta.capabilities?.billing}
            onClick={async () => {
              setBusy(true);
              try {
                const result = await C('preview', {
                  menu: '01',
                  action: 'billing.batch',
                  data: filters.current,
                });
                setBatch({ ...result, ...filters.current });
                setSelected([]);
                setBatchConfirmed(false);
              } catch (e) {
                failure(e);
              } finally {
                setBusy(false);
              }
            }}
          >
            生成待计费批次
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
        title="费用核对与处理"
        open={!!detail}
        loading={busy}
        width={1040}
        onClose={() => close(() => setDetail(undefined))}
        maskClosable={!locked}
        keyboard={!locked}
        extra={
          <Space>
            {recovery}
            <Button disabled={locked} onClick={() => record && load(record.name)}>
              刷新原记录
            </Button>
          </Space>
        }
      >
        {record && (
          <>
            {detail.provider?.scope === 'Demonstration' && (
              <Alert
                type="info"
                showIcon
                title="【演示】本地软件验证与沙盒账本"
                description={detail.provider.message}
              />
            )}
            <ProDescriptions
              title="原业务"
              column={2}
              dataSource={{
                ...record,
                ...value,
                provider_receipt: value.result?.provider_receipt,
                scope: detail.provider?.scope === 'Demonstration' ? '【演示】软件沙盒' : '医院接口',
              }}
              columns={[
                { title: '业务号', dataIndex: 'name', copyable: true },
                { title: '患者', dataIndex: 'patient_name' },
                { title: '原就诊', dataIndex: 'encounter_key' },
                {
                  title: '状态',
                  dataIndex: 'status',
                  render: () => <State value={record.status || (check.eligible ? 'Eligible' : 'Blocked')} />,
                },
                { title: '原医嘱', dataIndex: 'order' },
                { title: '原执行', dataIndex: 'execution' },
                { title: '项目', dataIndex: 'therapy_type' },
                { title: '数量', dataIndex: 'quantity' },
                { title: '金额（元）', dataIndex: 'amount', renderText: money },
                { title: '映射版本', dataIndex: 'mapping' },
                { title: '原请求', dataIndex: 'request_name' },
                { title: '原回执', dataIndex: 'provider_receipt' },
                { title: '数据范围', dataIndex: 'scope' },
              ]}
            />
            <Tabs
              items={[
                {
                  key: 'checks',
                  label: '当前前置核对',
                  children: (
                    <>
                      <ProTable<Row>
                        rowKey={(row) => row.label || row.title}
                        search={false}
                        options={false}
                        pagination={false}
                        dataSource={check.checks || []}
                        columns={[
                          { title: '核对项', dataIndex: 'label' },
                          {
                            title: '状态',
                            dataIndex: 'status',
                            render: (_, row) => <State value={row.status} />,
                          },
                          { title: '说明', dataIndex: 'message' },
                        ]}
                      />
                      {(check.blockers || []).map((text: string) => (
                        <Alert key={text} type="warning" showIcon title={text} />
                      ))}
                    </>
                  ),
                },
                {
                  key: 'requests',
                  label: '原请求与回执',
                  children: (
                    <ProTable<Row>
                      rowKey="name"
                      search={false}
                      options={false}
                      pagination={false}
                      dataSource={detail.requests || []}
                      columns={[
                        { title: '原请求号', dataIndex: 'name', copyable: true },
                        { title: '业务类型', dataIndex: 'kind', renderText: t },
                        {
                          title: '状态',
                          dataIndex: 'status',
                          render: (_, row) => <State value={row.status} />,
                        },
                        {
                          title: '原回执',
                          render: (_, row) =>
                            content(row).response?.provider_receipt ||
                            content(row).receipt?.provider_receipt ||
                            '待取得',
                        },
                      ]}
                    />
                  ),
                },
                {
                  key: 'history',
                  label: '办理记录',
                  children: (
                    <ProTable<Row>
                      rowKey="name"
                      search={false}
                      options={false}
                      pagination={false}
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
                ...(record.kind === 'BillingBatch'
                  ? [
                      {
                        key: 'outcomes',
                        label: '逐笔处理结果',
                        children: (
                          <ProTable<Row>
                            rowKey={(row) => row.task || row.name}
                            search={false}
                            pagination={false}
                            dataSource={value.outcomes || value.items || []}
                            columns={[
                              { title: '患者', dataIndex: 'patient_name' },
                              { title: '原执行', dataIndex: 'execution' },
                              { title: '结果', dataIndex: 'status', renderText: t },
                              { title: '说明', dataIndex: 'message' },
                              {
                                title: '操作',
                                valueType: 'option',
                                render: (_, row) =>
                                  row.fee && (
                                    <Button type="link" disabled={locked} onClick={() => load(row.fee)}>
                                      打开费用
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
              {record.kind !== 'BillingBatch' && (
                <Button onClick={() => setSource(true)}>查看原执行及签署依据</Button>
              )}
              {(candidate || ['Prepared', 'Not Configured', 'Blocked'].includes(record.status)) &&
                record.kind !== 'FeeCorrection' && (
                  <Button
                    type="primary"
                    disabled={
                      locked ||
                      !(candidate ? check.can_prepare : check.can_send) ||
                      (record.status === 'Blocked' && !permission.can_resume)
                    }
                    onClick={() => begin(candidate ? 'prepare' : 'send')}
                  >
                    {candidate ? '生成费用' : record.status === 'Blocked' ? '恢复原未发送请求' : '发送费用'}
                  </Button>
                )}
              {['Unknown', 'Pending Receipt', 'Pending', 'Sent'].includes(record.status) && (
                <Button
                  disabled={locked}
                  onClick={async () => {
                    if (await execute('billing.query', { name: record.name })) await load(record.name);
                  }}
                >
                  查询原请求结果
                </Button>
              )}
              {record.kind === 'Fee' && permission.billing && (
                <Button disabled={locked} onClick={() => begin('manual')}>
                  发起人工核查
                </Button>
              )}
              {record.kind === 'Fee' && ['Failed', 'Not Posted'].includes(record.status) && (
                <Button disabled={locked || !permission.billing} onClick={() => begin('correct')}>
                  提交修正复核
                </Button>
              )}
              {record.kind === 'FeeCorrection' && record.status === 'Pending Review' && (
                <Button disabled={locked || !permission.can_review} onClick={() => begin('review')}>
                  独立补偿复核
                </Button>
              )}
              {record.kind === 'Fee' && (
                <Button disabled={locked || !permission.billing} onClick={() => begin('remind')}>
                  提醒责任人
                </Button>
              )}
            </Space>
          </>
        )}
      </Drawer>
      <ModalForm<Row>
        disabled={locked}
        title={
          {
            prepare: '核对并生成费用',
            send: '核对并发送原费用',
            manual: '原费用人工核查',
            correct: '费用修正申请',
            review: '独立补偿复核',
            remind: '提醒责任人',
          }[operation]
        }
        open={!!operation}
        onOpenChange={(open) => {
          if (!open) close(() => setOperation(''));
        }}
        form={form}
        modalProps={{
          destroyOnHidden: true,
          maskClosable: false,
          keyboard: !locked,
        }}
        onValuesChange={(changed) => {
          ui.setDirty(true);
          if (!Object.hasOwn(changed, 'confirmed')) form.setFieldValue('confirmed', false);
        }}
        submitter={{
          submitButtonProps: { disabled: locked },
          resetButtonProps: { disabled: locked },
          render: (_, dom) => [...dom, recovery],
        }}
        onFinish={async (fields) => {
          if (!record) return false;
          let action = 'billing.remind';
          let args: Row = { name: record.name, expected_modified: record.modified, ...fields };
          if (operation === 'prepare') {
            action = 'billing.prepare';
            args = { task: record.name, expected_digest: check.expected_digest, confirmed: fields.confirmed };
          }
          if (operation === 'send') {
            action = 'billing.send';
            args.expected_digest = check.expected_digest;
          }
          if (operation === 'manual') action = 'difference.manual';
          if (operation === 'correct') action = 'billing.correct';
          if (operation === 'review') action = 'billing.correction_review';
          const result = await execute(action, args);
          if (!result) return false;
          setOperation('');
          if (operation === 'manual')
            ui.go(`/08/02?company=${encodeURIComponent(company)}&record=${encodeURIComponent(result.name)}`);
          else await load(result.name || record.name);
          return true;
        }}
      >
        {['prepare', 'send'].includes(operation) && (
          <ProDescriptions
            column={1}
            dataSource={check}
            columns={[
              { title: '原执行', dataIndex: 'execution' },
              { title: '数量', dataIndex: 'billing_quantity' },
              { title: '金额（元）', dataIndex: 'amount', renderText: money },
              { title: '签署核对', dataIndex: 'signature_message' },
            ]}
          />
        )}
        {operation === 'review' && (
          <ProFormSelect
            name="decision"
            label="复核结论"
            rules={required}
            options={[
              { value: 'Approve', label: '同意补偿' },
              { value: 'Return', label: '退回补充' },
            ]}
          />
        )}
        {!['prepare', 'send'].includes(operation) && (
          <ProFormTextArea
            name="reason"
            label="本次原因与依据"
            rules={required}
            fieldProps={{ maxLength: 2000, rows: 4 }}
          />
        )}
        {operation === 'manual' && (
          <ProFormSelect
            name="responsible"
            label="核查责任人"
            rules={required}
            request={async ({ keyWords }) => people('billing', keyWords)}
            fieldProps={{ showSearch: true }}
          />
        )}
        {operation === 'correct' && (
          <>
            <ProFormSelect
              name="mapping"
              label="已生效收费映射"
              rules={required}
              options={check.mappings || []}
            />
            <ProFormSelect
              name="reviewer"
              label="独立补偿复核人"
              rules={required}
              request={async ({ keyWords }) => people('compensation', keyWords)}
              fieldProps={{ showSearch: true }}
            />
          </>
        )}
        {operation !== 'remind' && (
          <ProFormCheckbox name="confirmed" rules={confirm}>
            已核对原业务、当前版本及影响范围
          </ProFormCheckbox>
        )}
      </ModalForm>
      <Drawer
        title="待计费批次核对"
        open={!!batch}
        width={1100}
        onClose={() => close(() => setBatch(undefined))}
        maskClosable={!locked}
        keyboard={!locked}
        extra={recovery}
      >
        {batch && (
          <>
            <ProTable<Row>
              rowKey={(row) => row.task || row.name}
              search={false}
              dataSource={batch.outcomes || batch.rows || []}
              pagination={{ pageSize: 20 }}
              scroll={{ x: 'max-content' }}
              rowSelection={
                batch.outcomes
                  ? undefined
                  : {
                      selectedRowKeys: selected,
                      onChange: (keys) => {
                        setSelected(keys);
                        setBatchConfirmed(false);
                      },
                      getCheckboxProps: () => ({ disabled: locked }),
                    }
              }
              columns={[
                { title: '患者', render: (_, row) => row.source?.patient_name || row.patient_name },
                { title: '项目', render: (_, row) => row.source?.therapy_type || row.therapy_type },
                { title: '原执行', render: (_, row) => row.source?.execution || row.execution || row.task },
                { title: '金额（元）', dataIndex: 'amount', renderText: money },
                {
                  title: '核对说明',
                  render: (_, row) =>
                    row.message || row.reason || row.blockers?.join('；') || '发送时再次核对',
                },
                { title: '状态', dataIndex: 'status', renderText: t },
                {
                  title: '操作',
                  valueType: 'option',
                  render: (_, row) =>
                    row.fee && (
                      <Button
                        type="link"
                        disabled={locked}
                        onClick={() => {
                          setBatch(undefined);
                          void load(row.fee);
                        }}
                      >
                        打开费用
                      </Button>
                    ),
                },
              ]}
            />
            {!batch.outcomes && (
              <Space wrap>
                <Checkbox
                  checked={batchConfirmed}
                  disabled={locked}
                  onChange={(e) => setBatchConfirmed(e.target.checked)}
                >
                  已核对所选 {selected.length} 项，发送时逐笔重新校验
                </Checkbox>
                <Button
                  type="primary"
                  disabled={locked || !batchConfirmed || !selected.length || selected.length > 100}
                  onClick={async () => {
                    const rows = batch.rows.filter((row: Row) => selected.includes(row.task || row.name));
                    const result = await execute('billing.batch_send', {
                      company,
                      date: batch.date,
                      department: batch.department,
                      confirmed: true,
                      items: rows.map((row: Row) => ({
                        task: row.task,
                        expected_digest: row.expected_digest,
                        mapping: row.mapping?.mapping,
                      })),
                    });
                    if (result)
                      setBatch({
                        ...batch,
                        outcomes: result.outcomes || content(result.record).outcomes || [],
                      });
                  }}
                >
                  确认发送所选项
                </Button>
              </Space>
            )}
          </>
        )}
      </Drawer>
      <SourceEvidence
        open={source}
        onClose={() => setSource(false)}
        task={check.task || value.task || (candidate ? record?.name : undefined)}
      />
    </>
  );
}
