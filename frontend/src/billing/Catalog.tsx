import { PlusOutlined, SyncOutlined } from '@ant-design/icons';
import {
  type ActionType,
  DrawerForm,
  ModalForm,
  type ProColumns,
  ProDescriptions,
  ProFormCheckbox,
  ProFormDateTimePicker,
  ProFormDependency,
  ProFormDigit,
  type ProFormInstance,
  ProFormSelect,
  ProFormSwitch,
  ProFormTextArea,
  ProTable,
} from '@ant-design/pro-components';
import { useLocation } from '@umijs/max';
import { Alert, App, Button, Drawer, Empty, Form, Popconfirm, Result, Space, Tabs, Tag } from 'antd';
import dayjs from 'dayjs';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from '../services/api';
import type { Row } from './shared';
import { C, useBilling } from './shared';

const required = [{ required: true, message: '请填写或选择' }];
const confirm = [
  {
    validator: (_: unknown, v: boolean) =>
      v ? Promise.resolve() : Promise.reject(new Error('请核对并明确确认')),
  },
];
const states: Record<string, string> = {
  Draft: '草稿',
  Returned: '退回修改',
  'Pending Review': '待独立审核',
  Published: '已发布',
  Cancelled: '已作废',
  Prepared: '待确认导入',
  Completed: '已导入',
  Partial: '部分成功',
  Effective: '已生效',
  Scheduled: '待生效',
  Suspended: '已停用',
  Superseded: '历史版本',
};
const body = (row?: Row): Row => row?.content?.row || row?.content || {};
const status = (v: string) => <Tag>{states[v] || v || '—'}</Tag>;
const operationTitles: Record<string, string> = {
  import: '核对并导入目录',
  submit: '提交独立审核',
  review: '收费审核',
  'clinical-review': '中医专业审核',
};

/** Financial catalogue business composition; every UI control is official Ant. */
export function Catalog({ company, refresh }: { company: string; refresh: number }) {
  const location = useLocation();
  const initialTherapy = new URLSearchParams(location.search).get('therapy_type') || undefined;
  const ui = useBilling();
  const { message, modal } = App.useApp();
  const table = useRef<ActionType>(undefined);
  const [tab, setTab] = useState(initialTherapy ? 'rehab' : 'catalog');
  const searchForm = useRef<ProFormInstance>(undefined);
  const [meta, setMeta] = useState<Row>({});
  const [detail, setDetail] = useState<Row>();
  const [editor, setEditor] = useState<Row>();
  const [operation, setOperation] = useState<string>();
  const [trial, setTrial] = useState<Row>();
  const [quote, setQuote] = useState<Row>();
  const [snapshot, setSnapshot] = useState<Row>();
  const [busy, setBusy] = useState(false);
  const [revoked, setRevoked] = useState(false);
  const [form] = Form.useForm();
  const [opForm] = Form.useForm();
  const [trialForm] = Form.useForm();
  const record = detail?.record;
  const content = body(record);
  const locked = busy || ui.writing || !!ui.pending;
  const mapping = tab === 'rehab' || tab === 'tcm';
  const clear = useCallback(() => {
    setDetail(undefined);
    setEditor(undefined);
    setOperation(undefined);
    setTrial(undefined);
    setQuote(undefined);
    setSnapshot(undefined);
  }, []);
  const failure = (error: unknown) => {
    if (error instanceof ApiError && error.status === 403) {
      clear();
      setRevoked(true);
    }
    message.error(error instanceof Error ? error.message : '操作未完成，请重试');
  };
  useEffect(() => {
    const revoke = () => {
      clear();
      setRevoked(true);
    };
    window.addEventListener('rehab-authority-changed', revoke);
    return () => window.removeEventListener('rehab-authority-changed', revoke);
  }, [clear]);
  const read = async (name: string) => {
    const value = await C('detail', { menu: '03', name });
    setDetail(value);
    return value;
  };
  const run = async (work: () => Promise<void>) => {
    if (locked) return false;
    setBusy(true);
    try {
      await work();
      return true;
    } catch (error) {
      failure(error);
      return false;
    } finally {
      setBusy(false);
    }
  };
  const write = async (action: string, data: Row) => {
    const value = await ui.perform(action, { company, ...data });
    ui.setDirty(false);
    table.current?.reload();
    return value;
  };
  const choices = async (
    kind: string,
    search = '',
    selected = '',
    therapy_type = '',
    billable_only = false,
  ) =>
    C<Row[]>('preview', {
      menu: '03',
      action: 'catalog.options',
      data: { company, kind, search, selected, therapy_type, billable_only },
    });
  const people = async (capability: string, search = '', department = '') =>
    (await C('directory', { company, capability, search, department })).options;
  const edit = (row?: Row, next = false) => {
    const v = body(row);
    form.resetFields();
    setQuote(undefined);
    setSnapshot(undefined);
    const now = dayjs(meta.server_now).add(2, 'hour');
    const nextStart =
      next && v.valid_from && dayjs(v.valid_from).isAfter(now) ? dayjs(v.valid_from).add(1, 'hour') : now;
    form.setFieldsValue({
      category: tab === 'tcm' ? 'TCM' : 'Rehab',
      therapy_type: searchForm.current?.getFieldValue('therapy_type') || initialTherapy,
      units_per_charge: 1,
      valid_from: nextStart.format('YYYY-MM-DD HH:mm:ss'),
      disabled: false,
      ...v,
      ...(next ? { valid_from: nextStart.format('YYYY-MM-DD HH:mm:ss'), valid_to: '' } : {}),
    });
    setEditor({ record: next ? undefined : row, previous: next ? row : undefined });
  };
  const begin = (action: string) => {
    opForm.resetFields();
    setOperation(action);
  };
  const closeEditor = () => {
    if (locked) return;
    if (ui.dirty)
      modal.confirm({
        title: '放弃尚未保存的映射修改？',
        onOk: () => {
          ui.setDirty(false);
          setEditor(undefined);
        },
      });
    else setEditor(undefined);
  };
  const openTrial = async (editing = false) => {
    try {
      const values = editing ? await form.validateFields() : undefined;
      trialForm.resetFields();
      trialForm.setFieldsValue({ amount: undefined, unit: values?.source_unit || content.source_unit });
      setTrial({ values, name: editing ? undefined : record?.name });
      setQuote(undefined);
    } catch (error) {
      failure(error);
    }
  };
  const sourceColumns: ProColumns<Row>[] = [
    { title: '行号', dataIndex: 'index', width: 70 },
    { title: '来源编码', render: (_, row) => row.row?.code || row.code },
    { title: '收费名称', render: (_, row) => row.row?.label || '—' },
    { title: '变更', dataIndex: 'change' },
    { title: '单位', render: (_, row) => row.row?.uom || '—' },
    { title: '单价', render: (_, row) => (row.row ? `${row.row.rate} ${row.row.currency}` : '—') },
    { title: '处理状态', dataIndex: 'status', render: (_, row) => status(row.status) },
    { title: '异常原因', dataIndex: 'reason' },
  ];
  const columns: ProColumns<Row>[] = [
    {
      title: '检索',
      dataIndex: 'search',
      hideInTable: true,
      fieldProps: { placeholder: '来源编码、名称或版本' },
    },
    { title: tab === 'sync' ? '同步批次' : '名称', dataIndex: 'title', search: false, ellipsis: true },
    { title: '来源编码', search: false, hideInTable: tab === 'sync', render: (_, row) => body(row).code },
    {
      title: '治疗项目',
      dataIndex: 'therapy_type',
      initialValue: initialTherapy,
      valueType: 'select',
      hideInTable: !mapping,
      search: mapping ? undefined : false,
      params: { company },
      request: async ({ keyWords }) => choices('therapy', keyWords, '', '', true),
      fieldProps: { showSearch: { filterOption: false } },
      render: (_, row) => body(row).therapy_type,
    },
    {
      title: '状态',
      dataIndex: 'status',
      valueEnum: Object.fromEntries(
        (tab === 'catalog'
          ? ['Published']
          : tab === 'sync'
            ? ['Prepared', 'Completed', 'Partial']
            : ['Draft', 'Returned', 'Pending Review', 'Published', 'Cancelled']
        ).map((value) => [value, { text: states[value] }]),
      ),
      render: (_, row) => (
        <Space>
          {status(row.status)}
          {row.effective_status && status(row.effective_status)}
        </Space>
      ),
    },
    {
      title: '版本范围',
      dataIndex: 'version_scope',
      valueType: 'select',
      initialValue: 'current',
      hideInTable: true,
      search: tab === 'catalog' ? undefined : false,
      valueEnum: { current: { text: '当前版本' }, all: { text: '全部版本' } },
    },
    {
      title: '目录时点',
      dataIndex: 'effective_on',
      valueType: 'dateTime',
      hideInTable: true,
      search: tab === 'catalog' ? undefined : false,
    },
    {
      title: '目录版本',
      search: false,
      render: (_, row) => body(row).source_version || body(row).catalog_version || body(row).source?.version,
    },
    {
      title: '计费单位 / 单价',
      search: false,
      hideInTable: tab === 'sync',
      render: (_, row) =>
        `${body(row).billing_unit || body(row).uom || '—'} / ${body(row).price ?? body(row).rate ?? '—'} ${body(row).currency || ''}`,
    },
    {
      title: '生效时间',
      search: false,
      hideInTable: tab === 'sync',
      render: (_, row) => body(row).valid_from || body(row).effective_from,
    },
    {
      title: '操作',
      valueType: 'option',
      render: (_, row) => [
        <Button
          key="view"
          type="link"
          loading={busy}
          onClick={() =>
            void run(async () => {
              await read(row.name);
            })
          }
        >
          查看
        </Button>,
      ],
    },
  ];
  if (revoked)
    return (
      <Result
        status="403"
        title="当前授权已变化，目录内容已清除"
        extra={<Button onClick={() => window.location.reload()}>重新核对权限</Button>}
      />
    );
  return (
    <>
      {meta.source_mode === 'Demonstration' && (
        <Alert
          type="info"
          showIcon
          title={meta.source_label}
          description="仅供独立演示机构的软件操作与审核演练；不代表医院HIS价格或医保支付依据。"
        />
      )}
      {meta.connected === false && (
        <Alert
          type="info"
          showIcon
          title="当前机构的收费目录来源尚未配置"
          description="已导入的历史目录和映射仍可查询。"
        />
      )}
      <Tabs
        activeKey={tab}
        onChange={(value) => {
          setTab(value);
          clear();
        }}
        items={[
          { key: 'catalog', label: '全部目录' },
          { key: 'rehab', label: '康复映射' },
          { key: 'tcm', label: '中医映射' },
          { key: 'sync', label: '同步记录' },
        ]}
      />
      <ProTable<Row>
        key={tab}
        actionRef={table}
        formRef={searchForm}
        rowKey="name"
        columns={columns}
        params={{ company, tab, refresh }}
        search={{ defaultCollapsed: false }}
        pagination={{ pageSize: 20, showSizeChanger: false }}
        request={async (params) => {
          try {
            const value = await C('queue', {
              menu: '03',
              filters: {
                company,
                tab,
                search: params.search || '',
                status: params.status || '',
                therapy_type: params.therapy_type || '',
                effective_on: params.effective_on || '',
                version_scope: params.version_scope || 'current',
              },
              page: params.current || 1,
            });
            setMeta(value);
            return { data: value.rows, total: value.total, success: true };
          } catch (error) {
            failure(error);
            return { data: [], total: 0, success: false };
          }
        }}
        toolBarRender={() => [
          <Button
            key="import"
            icon={<SyncOutlined />}
            disabled={locked || !meta.can_manage || meta.connected === false}
            onClick={() =>
              void run(async () => {
                const result = await write('catalog.import_preview', {});
                if (result.no_changes) return;
                await read(result.name);
                begin('import');
              })
            }
          >
            同步预览
          </Button>,
          <Button
            key="rehab"
            icon={<PlusOutlined />}
            disabled={locked || !meta.can_manage}
            onClick={() => {
              setTab('rehab');
              form.resetFields();
              edit();
              form.setFieldValue('category', 'Rehab');
            }}
          >
            新建康复映射
          </Button>,
          <Button
            key="tcm"
            icon={<PlusOutlined />}
            disabled={locked || !meta.can_manage}
            onClick={() => {
              setTab('tcm');
              form.resetFields();
              edit();
              form.setFieldValue('category', 'TCM');
            }}
          >
            新建中医映射
          </Button>,
        ]}
      />
      <Drawer
        title={record?.title || '目录详情'}
        open={!!detail}
        width="80%"
        destroyOnHidden
        closable={!locked}
        maskClosable={!locked}
        keyboard={!locked}
        onClose={() => setDetail(undefined)}
        extra={
          <Space wrap>
            {record?.kind === 'Mapping' && (
              <>
                {record.can_edit && (
                  <Button disabled={locked} onClick={() => edit(record)}>
                    编辑映射
                  </Button>
                )}
                {meta.can_manage && (
                  <Button disabled={locked} onClick={() => edit(record, true)}>
                    新建下一版本
                  </Button>
                )}
                <Button disabled={locked} onClick={() => void openTrial()}>
                  单位与金额试算
                </Button>
                {record.can_edit && (
                  <Button disabled={locked} onClick={() => begin('submit')}>
                    提交独立审核
                  </Button>
                )}
                {record.can_clinical_review && (
                  <Button disabled={locked} onClick={() => begin('clinical-review')}>
                    中医专业审核
                  </Button>
                )}
                {record.can_review && (
                  <Button disabled={locked} onClick={() => begin('review')}>
                    收费审核
                  </Button>
                )}
                {record.can_edit && (
                  <Popconfirm
                    title="作废未发布映射并保留全部历史？"
                    disabled={locked}
                    onConfirm={() =>
                      run(async () => {
                        await write('catalog.mapping_discard', {
                          name: record.name,
                          expected_modified: record.modified,
                        });
                        await read(record.name);
                      })
                    }
                  >
                    <Button danger disabled={locked}>
                      作废草稿
                    </Button>
                  </Popconfirm>
                )}
              </>
            )}
            {record?.kind === 'CatalogSync' && record.status === 'Prepared' && meta.can_manage && (
              <Button disabled={locked} onClick={() => begin('import')}>
                核对并导入目录
              </Button>
            )}
          </Space>
        }
      >
        {record && (
          <Tabs
            items={[
              {
                key: 'content',
                label: '内容与来源',
                children: (
                  <>
                    <ProDescriptions
                      column={3}
                      dataSource={record}
                      columns={[
                        { title: '机构', dataIndex: 'company' },
                        { title: '状态', render: () => status(record.status) },
                        { title: '版本', dataIndex: 'revision' },
                        { title: '作者', dataIndex: 'author_name' },
                        { title: '审核人', dataIndex: 'reviewer_name' },
                        { title: '科室范围', render: () => record.department || '全机构' },
                      ]}
                    />
                    {record.kind === 'Mapping' ? (
                      <>
                        <ProDescriptions
                          column={2}
                          dataSource={content}
                          columns={[
                            { title: '治疗项目', dataIndex: 'therapy_type' },
                            { title: '类别', render: () => (content.category === 'TCM' ? '中医' : '康复') },
                            { title: '收费编码', dataIndex: 'code' },
                            { title: '收费名称', dataIndex: 'label' },
                            { title: '来源目录版本', dataIndex: 'catalog_version' },
                            { title: '单价', render: () => `${content.price} ${content.currency}` },
                            { title: '来源单位', dataIndex: 'source_unit' },
                            { title: '计费单位', dataIndex: 'billing_unit' },
                            { title: '每计费单位对应实际量', dataIndex: 'units_per_charge' },
                            { title: '生效状态', render: () => status(record.effective_status) },
                            { title: '生效时间', dataIndex: 'valid_from', valueType: 'dateTime' },
                            { title: '结束时间', dataIndex: 'valid_to', valueType: 'dateTime' },
                            { title: '变更依据', dataIndex: 'reason', span: 2 },
                            {
                              title: '中医审核',
                              render: () =>
                                content.clinical_review
                                  ? `${content.clinical_review.actor_name} / ${content.clinical_review.at} / ${content.clinical_review.reason}`
                                  : content.category === 'TCM'
                                    ? '尚未完成'
                                    : '不适用',
                            },
                            {
                              title: '收费审核',
                              render: () =>
                                content.price_review
                                  ? `${content.price_review.actor_name} / ${content.price_review.at} / ${content.price_review.reason}`
                                  : '尚未完成',
                            },
                          ]}
                        />
                        <Button
                          onClick={() =>
                            void run(async () => {
                              setSnapshot(
                                await C('preview', {
                                  menu: '03',
                                  action: 'catalog.snapshot',
                                  data: { name: content.catalog_record },
                                }),
                              );
                            })
                          }
                        >
                          查看原始目录版本
                        </Button>
                      </>
                    ) : record.kind === 'CatalogItem' ? (
                      <ProDescriptions
                        column={3}
                        dataSource={content}
                        columns={[
                          { title: '来源编码', dataIndex: 'code' },
                          { title: '名称', dataIndex: 'label' },
                          { title: '原生收费物料', dataIndex: 'native_item' },
                          { title: '单位', dataIndex: 'uom' },
                          { title: '单价', dataIndex: 'rate' },
                          { title: '币种', dataIndex: 'currency' },
                          { title: '金额精度', dataIndex: 'amount_precision' },
                          { title: '舍入规则', dataIndex: 'rounding' },
                          { title: '来源版本', dataIndex: 'source_version' },
                          { title: '生效时间', dataIndex: 'effective_from' },
                          { title: '结束时间', dataIndex: 'effective_to' },
                        ]}
                      />
                    ) : (
                      <ProTable<Row>
                        rowKey="index"
                        search={false}
                        options={false}
                        dataSource={content.rows || []}
                        columns={sourceColumns}
                        pagination={{ pageSize: 20 }}
                      />
                    )}
                    <ProDescriptions
                      column={2}
                      dataSource={record.content?.source || detail.catalog?.content?.source || {}}
                      columns={[
                        { title: '来源系统', dataIndex: 'source_system' },
                        { title: '来源版本', dataIndex: 'version' },
                        { title: '来源回执', dataIndex: 'source_receipt' },
                        { title: '接收时间', dataIndex: 'received_at' },
                        { title: '来源摘要', dataIndex: 'source_hash', copyable: true },
                      ]}
                    />
                    {record.kind === 'CatalogSync' && (
                      <ProTable<Row>
                        headerTitle="受影响映射"
                        rowKey="name"
                        search={false}
                        options={false}
                        dataSource={content.impacts || []}
                        columns={[
                          { title: '项目', dataIndex: 'therapy_type' },
                          { title: '原版本', dataIndex: 'previous_catalog' },
                          { title: '新版本', dataIndex: 'next_catalog' },
                          { title: '生效时间', dataIndex: 'effective_from' },
                          { title: '影响', dataIndex: 'reason' },
                          { title: '历史费用', dataIndex: 'history' },
                        ]}
                      />
                    )}
                  </>
                ),
              },
              {
                key: 'history',
                label: '版本与操作历史',
                children: (
                  <>
                    {record.kind === 'Mapping' && (
                      <ProTable<Row>
                        rowKey="name"
                        search={false}
                        options={false}
                        dataSource={detail.versions || []}
                        columns={[
                          { title: '版本', dataIndex: 'revision' },
                          { title: '状态', render: (_, row) => status(row.status) },
                          { title: '来源版本', render: (_, row) => body(row).catalog_version },
                          { title: '生效时间', render: (_, row) => body(row).valid_from },
                          { title: '审核人', dataIndex: 'reviewer_name' },
                          {
                            title: '操作',
                            valueType: 'option',
                            render: (_, row) => (
                              <Button
                                type="link"
                                onClick={() =>
                                  void run(async () => {
                                    await read(row.name);
                                  })
                                }
                              >
                                查看版本
                              </Button>
                            ),
                          },
                        ]}
                      />
                    )}
                    <ProTable<Row>
                      rowKey="name"
                      search={false}
                      options={false}
                      dataSource={detail.events || []}
                      pagination={{ pageSize: 20 }}
                      columns={[
                        { title: '操作', render: (_, row) => row.action_label || row.action },
                        { title: '操作人', render: (_, row) => row.actor_name || row.actor },
                        { title: '时间', dataIndex: 'creation', valueType: 'dateTime' },
                        { title: '依据', dataIndex: 'note' },
                      ]}
                    />
                  </>
                ),
              },
              ...(record.kind === 'Mapping'
                ? [
                    {
                      key: 'references',
                      label: '历史费用引用',
                      children: (
                        <>
                          {detail.references?.limited && (
                            <Alert type="info" showIcon title={detail.references.notice} />
                          )}
                          <ProTable<Row>
                            rowKey="name"
                            search={false}
                            options={false}
                            dataSource={detail.references?.rows || []}
                            columns={[
                              { title: '原费用', dataIndex: 'name' },
                              { title: '患者', dataIndex: 'patient_name' },
                              { title: '状态', render: (_, row) => status(row.status) },
                              { title: '原任务', dataIndex: 'task' },
                              { title: '就诊', dataIndex: 'encounter' },
                              {
                                title: '操作',
                                valueType: 'option',
                                render: (_, row) => (
                                  <Button
                                    type="link"
                                    onClick={() =>
                                      ui.go(`/08/01?${new URLSearchParams({ company, record: row.name })}`)
                                    }
                                  >
                                    查看原费用
                                  </Button>
                                ),
                              },
                            ]}
                          />
                        </>
                      ),
                    },
                  ]
                : []),
            ]}
          />
        )}
      </Drawer>
      {editor && (
        <DrawerForm
          name="price_mapping_editor"
          title={editor.previous ? '新建映射下一版本' : editor.record ? '编辑映射' : '新建映射'}
          open
          form={form}
          width={800}
          drawerProps={{ destroyOnHidden: true, maskClosable: false, closable: !locked, keyboard: !locked }}
          onOpenChange={(value) => {
            if (!value) closeEditor();
          }}
          onValuesChange={(changed) => {
            if ('therapy_type' in changed) form.setFieldValue('catalog_record', undefined);
            ui.setDirty(true);
          }}
          submitter={{
            searchConfig: { submitText: '保存映射草稿' },
            submitButtonProps: { loading: locked },
            resetButtonProps: { disabled: locked },
          }}
          onFinish={(values) =>
            run(async () => {
              const saved = await write('catalog.mapping_save', {
                ...values,
                units_per_charge: String(values.units_per_charge),
                ...(editor.record
                  ? { name: editor.record.name, expected_modified: editor.record.modified }
                  : {}),
                ...(editor.previous ? { previous: editor.previous.name } : {}),
              });
              setEditor(undefined);
              setTab(saved.content.category === 'TCM' ? 'tcm' : 'rehab');
              await read(saved.name);
            })
          }
        >
          <ProFormSelect
            name="category"
            label="映射类别"
            rules={required}
            options={[
              { value: 'Rehab', label: '康复' },
              { value: 'TCM', label: '中医' },
            ]}
          />
          <ProFormSelect
            name="therapy_type"
            label="治疗项目"
            rules={required}
            disabled={!!editor.record || !!editor.previous}
            params={{ company }}
            request={async ({ keyWords }) =>
              choices('therapy', keyWords, form.getFieldValue('therapy_type'), '', true)
            }
            fieldProps={{ showSearch: { filterOption: false } }}
          />
          <ProFormDependency name={['therapy_type']}>
            {({ therapy_type }) => (
              <ProFormSelect
                name="catalog_record"
                label="来源目录版本"
                rules={required}
                params={{ company, therapy_type }}
                request={async ({ keyWords }) =>
                  therapy_type
                    ? choices('catalog', keyWords, form.getFieldValue('catalog_record'), therapy_type)
                    : []
                }
                fieldProps={{ showSearch: { filterOption: false } }}
              />
            )}
          </ProFormDependency>
          <ProFormSelect
            name="department"
            label="科室范围（留空为全机构）"
            disabled={!!editor.record || !!editor.previous}
            params={{ company }}
            request={async ({ keyWords }) =>
              choices('department', keyWords, form.getFieldValue('department'))
            }
            fieldProps={{ showSearch: { filterOption: false } }}
          />
          <ProFormSelect
            name="source_unit"
            label="实际量单位"
            rules={required}
            params={{ company }}
            request={async ({ keyWords }) => choices('unit', keyWords, form.getFieldValue('source_unit'))}
            fieldProps={{ showSearch: { filterOption: false } }}
          />
          <ProFormDigit
            name="units_per_charge"
            label="每一个计费单位对应的实际量"
            rules={required}
            min={0.000001}
            fieldProps={{ precision: 6 }}
          />
          <ProFormDateTimePicker name="valid_from" label="生效时间（院内时区）" rules={required} />
          <ProFormDateTimePicker name="valid_to" label="结束时间（留空为持续有效）" />
          <ProFormSwitch name="disabled" label="本版停用" />
          <ProFormTextArea name="reason" label="变更依据" rules={required} fieldProps={{ maxLength: 4000 }} />
          <Button disabled={locked} onClick={() => void openTrial(true)}>
            保存前试算单位与金额
          </Button>
        </DrawerForm>
      )}
      {operation && record && (
        <ModalForm
          name="price_mapping_operation"
          title={operationTitles[operation]}
          open
          form={opForm}
          width={operation === 'import' ? 1000 : 640}
          modalProps={{ destroyOnHidden: true, maskClosable: false, closable: !locked, keyboard: !locked }}
          onOpenChange={(value) => {
            if (!value && !locked) setOperation(undefined);
          }}
          submitter={{ submitButtonProps: { loading: locked }, resetButtonProps: { disabled: locked } }}
          onFinish={(values) =>
            run(async () => {
              const action =
                operation === 'import'
                  ? 'catalog.import_confirm'
                  : operation === 'submit'
                    ? 'catalog.mapping_submit'
                    : operation === 'clinical-review'
                      ? 'catalog.mapping_clinical_review'
                      : 'catalog.mapping_review';
              const saved = await write(action, {
                name: record.name,
                expected_modified: record.modified,
                ...values,
              });
              setOperation(undefined);
              await read(saved.name);
            })
          }
        >
          {operation === 'import' ? (
            <>
              <ProDescriptions
                column={2}
                dataSource={content.source || {}}
                columns={[
                  { title: '来源系统', dataIndex: 'source_system' },
                  { title: '来源版本', dataIndex: 'version' },
                  { title: '来源回执', dataIndex: 'source_receipt' },
                ]}
              />
              <ProTable<Row>
                rowKey="index"
                dataSource={content.rows || []}
                search={false}
                options={false}
                columns={sourceColumns}
                pagination={{ pageSize: 20 }}
              />
              <ProFormCheckbox name="confirmed" rules={confirm}>
                已核对新增、修改、停用及异常行；仅导入有效行
              </ProFormCheckbox>
            </>
          ) : operation === 'submit' ? (
            <>
              <ProFormSelect
                name="reviewer"
                label="独立收费审核人"
                rules={required}
                params={{ company, department: record.department }}
                request={async ({ keyWords }) => people('catalog_review', keyWords, record.department)}
                fieldProps={{ showSearch: { filterOption: false } }}
              />
              {content.category === 'TCM' && (
                <ProFormSelect
                  name="clinical_reviewer"
                  label="独立中医专业审核人"
                  rules={required}
                  params={{ company, department: record.department }}
                  request={async ({ keyWords }) => people('catalog_clinical', keyWords, record.department)}
                  fieldProps={{ showSearch: { filterOption: false } }}
                />
              )}
            </>
          ) : (
            <>
              <ProDescriptions
                column={2}
                dataSource={content}
                columns={[
                  { title: '项目', dataIndex: 'therapy_type' },
                  { title: '实际单位', dataIndex: 'source_unit' },
                  { title: '计费单位', dataIndex: 'billing_unit' },
                  { title: '计量关系', dataIndex: 'units_per_charge' },
                  { title: '生效时间', dataIndex: 'valid_from' },
                  { title: '依据', dataIndex: 'reason' },
                ]}
              />
              <ProFormSelect
                name="decision"
                label="审核结论"
                rules={required}
                options={[
                  { value: 'approve', label: '同意' },
                  { value: 'return', label: '退回修改' },
                ]}
              />
              <ProFormTextArea
                name="reason"
                label="审核依据"
                rules={required}
                fieldProps={{ maxLength: 4000 }}
              />
              <ProFormCheckbox name="confirmed" rules={confirm}>
                已核对来源、单位、范围及本次审核结论
              </ProFormCheckbox>
            </>
          )}
        </ModalForm>
      )}
      {trial && (
        <ModalForm
          name="price_mapping_trial"
          title="单位与金额试算"
          open
          form={trialForm}
          width={720}
          modalProps={{ destroyOnHidden: true, maskClosable: false, closable: !locked, keyboard: !locked }}
          onOpenChange={(value) => {
            if (!value && !locked) setTrial(undefined);
          }}
          submitter={{
            searchConfig: { submitText: '试算' },
            submitButtonProps: { loading: busy },
            resetButtonProps: { disabled: locked },
          }}
          onFinish={(values) =>
            run(async () => {
              setQuote(undefined);
              setQuote(
                await C('preview', {
                  menu: '03',
                  action: 'catalog.quantity',
                  data: {
                    company,
                    ...(trial.values || { name: trial.name }),
                    amount: String(values.amount),
                    unit: values.unit,
                    units_per_charge: trial.values ? String(trial.values.units_per_charge) : undefined,
                  },
                }),
              );
            }).then(() => false)
          }
        >
          <ProFormDigit name="amount" label="实际完成量" rules={required} min={0.000001} />
          <ProFormSelect
            name="unit"
            label="实际量单位"
            rules={required}
            params={{ company }}
            request={async ({ keyWords }) => choices('unit', keyWords, trialForm.getFieldValue('unit'))}
            fieldProps={{ showSearch: { filterOption: false } }}
          />
          {quote && (
            <>
              <ProDescriptions
                column={2}
                dataSource={quote.quote}
                columns={[
                  { title: '实际量', dataIndex: 'actual_quantity' },
                  { title: '实际单位', dataIndex: 'actual_unit' },
                  { title: '计费量', dataIndex: 'quantity' },
                  { title: '计费单位', dataIndex: 'unit' },
                  { title: '单价', dataIndex: 'price' },
                  { title: '金额', dataIndex: 'amount' },
                  { title: '币种', dataIndex: 'currency' },
                ]}
              />
              <Alert type="info" showIcon title={quote.notice} />
            </>
          )}
        </ModalForm>
      )}
      <Drawer
        title="原始收费目录版本"
        open={!!snapshot}
        width={640}
        destroyOnHidden
        onClose={() => setSnapshot(undefined)}
      >
        {snapshot ? (
          <ProDescriptions
            column={1}
            dataSource={snapshot.row}
            columns={[
              { title: '来源编码', dataIndex: 'code' },
              { title: '名称', dataIndex: 'label' },
              { title: '原生收费物料', dataIndex: 'native_item' },
              { title: '单位', dataIndex: 'uom' },
              { title: '单价', dataIndex: 'rate' },
              { title: '币种', dataIndex: 'currency' },
              { title: '来源版本', dataIndex: 'source_version' },
              { title: '生效时间', dataIndex: 'effective_from' },
              { title: '结束时间', dataIndex: 'effective_to' },
            ]}
          />
        ) : (
          <Empty />
        )}
      </Drawer>
    </>
  );
}
