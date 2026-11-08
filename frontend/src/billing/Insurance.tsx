import { PlusOutlined } from '@ant-design/icons';
import {
  type ActionType,
  DrawerForm,
  ModalForm,
  type ProColumns,
  ProDescriptions,
  ProFormCheckbox,
  ProFormDatePicker,
  ProFormDependency,
  ProFormSelect,
  ProFormText,
  ProFormTextArea,
  ProTable,
} from '@ant-design/pro-components';
import { useLocation } from '@umijs/max';
import { Alert, App, Button, Drawer, Form, Popconfirm, Result, Space, Tabs, Tag, Typography } from 'antd';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from '../services/api';
import EvidenceUpload from './EvidenceUpload';
import {
  cleanRows,
  editorRows,
  InsuranceRows,
  kinds,
  periods,
  required,
  sourceChoices,
} from './InsuranceEditors';
import { C, type Row, useBilling } from './shared';

const states: Record<string, string> = {
  Draft: '草稿',
  Returned: '退回修改',
  PendingReview: '待独立审核',
  Published: '已发布',
  Suspended: '已停用',
  Cancelled: '已作废',
  Completed: '已完成',
  Risk: '风险提醒',
  Blocked: '已阻断',
  Unknown: '来源待核对',
  Pass: '通过',
  NotAssessed: '未评估',
};
const tag = (v: string) => <Tag>{states[v] || v || '—'}</Tag>;
const confirm = [
  {
    validator: (_: unknown, v: boolean) =>
      v ? Promise.resolve() : Promise.reject(new Error('请核对并明确确认')),
  },
];
const definition = (row?: Row): Row => row?.content?.definition || {};
const titles: Record<string, string> = {
  submit: '提交独立医保审核',
  review: '独立医保审核',
  trial: '按封存样本试算',
  disposition: '试算差异处理方案',
  retire: '申请停止后续使用',
  exception: '医保异常复核',
  discard: '作废未发布草稿',
};

/** Native official UI; permissions and all durable transitions remain server-side. */
export default function Insurance({ company, refresh }: { company: string; refresh: number }) {
  const ui = useBilling();
  const { message, modal } = App.useApp();
  const location = useLocation();
  const linked = new URLSearchParams(location.search).get('record');
  const table = useRef<ActionType>(undefined);
  const optionsValue = useRef<Row | undefined>(undefined);
  const optionsRequest = useRef<Promise<Row> | undefined>(undefined);
  const [tab, setTab] = useState('rules');
  const [meta, setMeta] = useState<Row>({});
  const [detail, setDetail] = useState<Row>();
  const [editor, setEditor] = useState<Row>();
  const [operation, setOperation] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [evidenceBusy, setEvidenceBusy] = useState(false);
  const [revoked, setRevoked] = useState(false);
  const [form] = Form.useForm();
  const [opForm] = Form.useForm();
  const locked = busy || evidenceBusy || ui.writing || !!ui.pending;
  const recovery =
    ui.pending && ui.recover ? (
      <Button key="recover" loading={ui.writing} disabled={busy || evidenceBusy} onClick={ui.recover}>
        查询原请求
      </Button>
    ) : null;
  const value = detail?.content || {};
  const d = definition(detail);
  const clear = useCallback(() => {
    setDetail(undefined);
    setEditor(undefined);
    setOperation(undefined);
  }, []);
  const failure = useCallback(
    (error: unknown) => {
      if (error instanceof ApiError && error.status === 403) {
        clear();
        setRevoked(true);
      }
      message.error(error instanceof Error ? error.message : '操作未完成，请重新核对。');
    },
    [clear, message],
  );
  useEffect(() => {
    const cancel = () => {
      clear();
      setRevoked(true);
    };
    window.addEventListener('rehab-authority-changed', cancel);
    return () => window.removeEventListener('rehab-authority-changed', cancel);
  }, [clear]);
  useEffect(() => {
    if (!linked) return;
    let active = true;
    C('detail', { menu: '04', name: linked })
      .then((row) => {
        if (row.company !== company) throw new Error('链接记录不属于当前机构，请切换机构。');
        if (active) setDetail(row);
      })
      .catch((error) => {
        if (active) failure(error);
      });
    return () => {
      active = false;
    };
  }, [linked, company, failure]);
  const read = async (name: string) => {
    const row = await C('detail', { menu: '04', name });
    if (row.company !== company) throw new Error('当前机构与记录不同，请切换机构后重新核对。');
    setDetail(row);
    return row;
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
    const saved = await ui.perform(action, { company, ...data });
    ui.setDirty(false);
    table.current?.reload();
    return saved;
  };
  const loadOptions = async (force = true) => {
    if (!force && optionsValue.current) return optionsValue.current;
    if (optionsRequest.current) return optionsRequest.current;
    const pending = C('preview', { menu: '04', action: 'insurance.options', data: { company } });
    optionsRequest.current = pending;
    try {
      const result = await pending;
      optionsValue.current = result;
      setMeta(result);
      return result;
    } finally {
      optionsRequest.current = undefined;
    }
  };
  const open = (kind: string, row?: Row, next = false) => {
    form.resetFields();
    const body = definition(row);
    form.setFieldsValue({
      ...body,
      ...(kind === 'InsuranceCode'
        ? { catalog: editorRows(body.catalog) }
        : { rules: editorRows(body.rules), excluded_items: [] }),
    });
    setEditor({ kind, record: next ? undefined : row, previous: next ? row : undefined });
  };
  const closeEditor = () => {
    if (locked) return;
    if (ui.dirty)
      modal.confirm({
        title: '放弃尚未保存的医保草稿修改？',
        onOk: () => {
          ui.setDirty(false);
          setEditor(undefined);
        },
      });
    else setEditor(undefined);
  };
  const begin = (action: string) => {
    opForm.resetFields();
    setOperation(action);
  };
  const closeOperation = () => {
    if (locked) return;
    if (!ui.dirty) {
      setOperation(undefined);
      return;
    }
    modal.confirm({
      title: '放弃尚未提交的医保办理内容？',
      content: '已上传的私有证据保留，可在原业务继续选择。',
      onOk: async () => {
        await run(async () => {
          ui.setDirty(false);
          setOperation(undefined);
          if (detail) await read(detail.name);
        });
      },
    });
  };
  const people = async (search = '') =>
    (await C('directory', { company, capability: 'insurance_review', search })).options;
  const ready = (trial: Row) => {
    const body = trial.content;
    const approved = new Set(
      (detail?.related || [])
        .filter(
          (row: Row) =>
            row.kind === 'InsuranceDisposition' &&
            row.status === 'Published' &&
            row.content.trial === trial.name,
        )
        .map((row: Row) => row.content.check),
    );
    return (
      body.rule_digest === detail?.content_digest &&
      body.rows?.length &&
      body.rows.every(
        (row: Row) =>
          !row.missing && row.after.status !== 'Unknown' && (!row.changed || approved.has(row.check)),
      )
    );
  };
  const trialOptions = (detail?.related || [])
    .filter((row: Row) => row.kind === 'InsuranceTrial' && ready(row))
    .map((row: Row) => ({ value: row.name, label: row.name + ' · ' + row.content.rows.length + ' 个样本' }));
  const columns: ProColumns<Row>[] = [
    { title: '检索', dataIndex: 'search', hideInTable: true, fieldProps: { placeholder: '名称或业务编号' } },
    { title: '名称', dataIndex: 'title', search: false, ellipsis: true },
    { title: '版本', dataIndex: 'revision', search: false, width: 70 },
    {
      title: '状态',
      dataIndex: 'status',
      valueType: 'select',
      valueEnum: Object.fromEntries(
        (tab === 'exceptions'
          ? ['Risk', 'Blocked', 'Unknown']
          : tab === 'trials'
            ? ['Completed', 'PendingReview', 'Published', 'Returned']
            : tab === 'codes'
              ? ['Draft', 'Returned', 'PendingReview', 'Published', 'Cancelled']
              : ['Draft', 'Returned', 'PendingReview', 'Published', 'Suspended', 'Cancelled']
        ).map((key) => [key, { text: states[key] }]),
      ),
      render: (_, row) => tag(row.status),
    },
    {
      title: '统筹地区',
      search: false,
      render: (_, row) => definition(row).jurisdiction || row.policy?.jurisdiction || '—',
    },
    { title: '登记人', dataIndex: 'author_name', search: false },
    { title: '审核人', dataIndex: 'reviewer_name', search: false },
    { title: '患者', dataIndex: 'patient_name', search: false, hideInTable: tab !== 'exceptions' },
    {
      title: '操作',
      valueType: 'option',
      render: (_, row) => (
        <Button
          type="link"
          disabled={locked}
          onClick={() =>
            void run(async () => {
              await read(row.name);
            })
          }
        >
          查看
        </Button>
      ),
    },
  ];
  const codes: ProColumns<Row>[] = [
    { title: '标识', dataIndex: 'key' },
    { title: '治疗项目', dataIndex: 'therapy_type' },
    { title: '原生收费项目', dataIndex: 'item_code' },
    { title: '医保编码', dataIndex: 'code_value' },
    { title: '医保单位', dataIndex: 'unit' },
    { title: '换算量', dataIndex: 'units_per_basis' },
    { title: '计量依据', dataIndex: 'unit_basis' },
  ];
  const rules: ProColumns<Row>[] = [
    { title: '条件', dataIndex: 'title' },
    { title: '类型', render: (_, row) => kinds[row.kind] },
    { title: '启用', render: (_, row) => (row.enabled === false ? '停用' : '启用') },
    { title: '核验环节', render: (_, row) => (row.stages || []).join(' / ') },
    {
      title: '统计范围',
      render: (_, row) =>
        row.params?.period === 'Encounter'
          ? '单次就诊'
          : periods.find((period) => period.value === row.params?.period)?.label || '—',
    },
    { title: '上限或间隔', render: (_, row) => row.params?.maximum ?? row.params?.minutes ?? '—' },
    { title: '提前提醒余量', render: (_, row) => row.ahead?.remaining ?? '未启用' },
    { title: '级别', render: (_, row) => (row.severity === 'Block' ? '阻断' : '提醒') },
  ];
  const related: ProColumns<Row>[] = [
    { title: '业务', dataIndex: 'title' },
    { title: '状态', render: (_, row) => tag(row.status) },
    { title: '办理人', dataIndex: 'author_name' },
    { title: '审核人', dataIndex: 'reviewer_name' },
    {
      title: '操作',
      valueType: 'option',
      render: (_, row) => (
        <Button
          type="link"
          disabled={locked}
          onClick={() =>
            void run(async () => {
              await read(row.name);
            })
          }
        >
          查看
        </Button>
      ),
    },
  ];
  if (revoked)
    return (
      <Result
        status="403"
        title="当前授权已变化，医保内容已清除"
        extra={<Button onClick={() => window.location.reload()}>重新核对权限</Button>}
      />
    );
  return (
    <>
      <Tabs
        activeKey={tab}
        onChange={(next) => {
          setTab(next);
          clear();
        }}
        items={[
          { key: 'rules', label: '规则库' },
          { key: 'codes', label: '项目编码' },
          { key: 'exceptions', label: '校验异常' },
          { key: 'history', label: '发布历史' },
          { key: 'trials', label: '试算与处置' },
        ]}
      />
      <ProTable<Row>
        key={tab}
        actionRef={table}
        rowKey="name"
        columns={columns}
        params={{ company, tab, refresh }}
        pagination={{ pageSize: 20, showSizeChanger: false }}
        search={{ defaultCollapsed: false }}
        request={async (params) => {
          try {
            await loadOptions(false);
            const result = await C('queue', {
              menu: '04',
              filters: { company, tab, search: params.search || '', status: params.status || '' },
              page: params.current || 1,
            });
            return { data: result.rows, total: result.total, success: true };
          } catch (error) {
            failure(error);
            return { data: [], total: 0, success: false };
          }
        }}
        toolBarRender={() =>
          meta.can_edit
            ? [
                <Button
                  key="rule"
                  type="primary"
                  icon={<PlusOutlined />}
                  disabled={locked}
                  onClick={() => open('InsuranceRule')}
                >
                  新建规则版本
                </Button>,
                <Button
                  key="code"
                  icon={<PlusOutlined />}
                  disabled={locked}
                  onClick={() => open('InsuranceCode')}
                >
                  新建编码映射
                </Button>,
              ]
            : []
        }
      />
      <Drawer
        title={detail?.title || '医保业务详情'}
        open={!!detail}
        width="85%"
        destroyOnHidden
        closable={!locked}
        maskClosable={!locked}
        keyboard={!locked}
        onClose={() => setDetail(undefined)}
        extra={
          <Space wrap>
            {recovery}
            {detail?.can_edit && (
              <>
                <Button disabled={locked} onClick={() => open(detail.kind, detail)}>
                  编辑草稿
                </Button>
                <Button disabled={locked} onClick={() => begin('submit')}>
                  提交独立审核
                </Button>
                <Button danger disabled={locked} onClick={() => begin('discard')}>
                  作废草稿
                </Button>
              </>
            )}
            {detail?.can_edit && detail.kind === 'InsuranceRule' && (
              <Button disabled={locked} onClick={() => begin('trial')}>
                按样本试算
              </Button>
            )}
            {meta.can_edit &&
              ['InsuranceCode', 'InsuranceRule'].includes(detail?.kind) &&
              detail?.status === 'Published' && (
                <Button disabled={locked} onClick={() => open(detail.kind, detail, true)}>
                  新建下一版本
                </Button>
              )}
            {detail?.can_review && (
              <Button type="primary" disabled={locked} onClick={() => begin('review')}>
                独立医保审核
              </Button>
            )}
            {meta.can_edit && detail?.kind === 'InsuranceRule' && detail.status === 'Published' && (
              <Button disabled={locked} onClick={() => begin('retire')}>
                申请停用
              </Button>
            )}
            {meta.can_edit &&
              detail?.kind === 'InsuranceTrial' &&
              value.rows?.some((row: Row) => row.changed) && (
                <Button disabled={locked} onClick={() => begin('disposition')}>
                  登记差异处理方案
                </Button>
              )}
            {value.check && detail?.kind !== 'Exception' && (
              <Button
                disabled={locked}
                onClick={() =>
                  void run(async () => {
                    await read(value.check);
                  })
                }
              >
                查看本次校验
              </Button>
            )}
            {value.rule && (
              <Button
                disabled={locked}
                onClick={() =>
                  void run(async () => {
                    await read(value.rule);
                  })
                }
              >
                查看关联规则
              </Button>
            )}
            {detail?.kind === 'Exception' && meta.can_review && (
              <>
                <Button
                  disabled={locked}
                  onClick={() =>
                    void run(async () => {
                      const saved = await write('insurance.exception.current_check', { check: detail.name });
                      await read(saved.name);
                    })
                  }
                >
                  按当前适用规则核验
                </Button>
                <Button disabled={locked} onClick={() => begin('exception')}>
                  登记复核意见
                </Button>
                <Popconfirm
                  title="按原规则重新采集来源并保存新结论？"
                  disabled={locked}
                  onConfirm={() =>
                    run(async () => {
                      const saved = await write('insurance.exception.recheck', { check: detail.name });
                      await read(saved.name);
                    })
                  }
                >
                  <Button disabled={locked}>按原规则重检</Button>
                </Popconfirm>
              </>
            )}
          </Space>
        }
      >
        {detail && (
          <Tabs
            items={[
              {
                key: 'content',
                label: '内容与来源',
                children: (
                  <>
                    {detail.kind === 'Exception' && detail.source_current === false && (
                      <Alert
                        type="warning"
                        showIcon
                        title="原封存来源已有更新"
                        description="原结果持续保留；继续办理前请按当前适用规则重新核验。"
                      />
                    )}
                    <ProDescriptions
                      column={3}
                      dataSource={detail}
                      columns={[
                        { title: '机构', dataIndex: 'company' },
                        { title: '状态', render: () => tag(detail.status) },
                        { title: '版本', dataIndex: 'revision' },
                        { title: '登记人', dataIndex: 'author_name' },
                        { title: '独立审核人', dataIndex: 'reviewer_name' },
                        { title: '患者', dataIndex: 'patient_name' },
                      ]}
                    />
                    {d.title && (
                      <ProDescriptions
                        column={2}
                        dataSource={d}
                        columns={[
                          { title: '支付方', dataIndex: 'payor' },
                          { title: '统筹地区', dataIndex: 'jurisdiction' },
                          { title: '开始日期', dataIndex: 'valid_from' },
                          { title: '结束日期', dataIndex: 'valid_to' },
                          { title: '复核截止', dataIndex: 'review_due_on' },
                          { title: '来源版本', dataIndex: 'source_version' },
                          { title: '政策或编码来源', dataIndex: 'source_reference', span: 2 },
                        ]}
                      />
                    )}
                    {value.activation && (
                      <ProDescriptions
                        column={2}
                        dataSource={value.activation}
                        columns={[
                          { title: '已审核机构适用范围', dataIndex: 'scope' },
                          { title: '原规则系列', dataIndex: 'family' },
                          { title: '替换的原生版本', dataIndex: 'replaces' },
                        ]}
                      />
                    )}
                    {d.catalog && (
                      <ProTable<Row>
                        rowKey="key"
                        headerTitle="原生项目与编码"
                        search={false}
                        options={false}
                        dataSource={d.catalog}
                        columns={codes}
                        pagination={{ pageSize: 10 }}
                      />
                    )}
                    {value.policy?.rules && (
                      <ProTable<Row>
                        rowKey="key"
                        headerTitle="本版明确条件"
                        search={false}
                        options={false}
                        dataSource={value.policy.rules}
                        columns={rules}
                        pagination={{ pageSize: 10 }}
                      />
                    )}
                    {value.rows && (
                      <ProTable<Row>
                        rowKey="check"
                        headerTitle="试算样本与差异"
                        search={false}
                        options={false}
                        dataSource={value.rows}
                        pagination={{ pageSize: 20 }}
                        columns={[
                          { title: '封存样本', dataIndex: 'check' },
                          { title: '原版结果', render: (_, row) => tag(row.before.status) },
                          { title: '本版结果', render: (_, row) => tag(row.after.status) },
                          { title: '差异', render: (_, row) => (row.changed ? '须独立处理' : '一致') },
                          { title: '来源', render: (_, row) => (row.missing ? '资料不完整' : '已核对') },
                        ]}
                      />
                    )}
                    {value.result?.findings && (
                      <ProTable<Row>
                        rowKey={(row, index) => `${row.rule}:${row.entry}:${index}`}
                        headerTitle="逐项核验结果"
                        search={false}
                        options={false}
                        dataSource={value.result.findings}
                        pagination={{ pageSize: 20 }}
                        columns={[
                          { title: '条件', dataIndex: 'rule' },
                          { title: '结论', dataIndex: 'message' },
                          { title: '状态', render: (_, row) => tag(row.status) },
                          { title: '已用数量', dataIndex: 'observed' },
                          { title: '上限', dataIndex: 'maximum' },
                          { title: '剩余', dataIndex: 'remaining' },
                        ]}
                      />
                    )}
                    {value.input_snapshot && (
                      <ProTable<Row>
                        rowKey="id"
                        headerTitle="原始输入快照"
                        search={false}
                        options={false}
                        dataSource={value.input_snapshot}
                        pagination={{ pageSize: 20 }}
                        columns={[
                          { title: '原来源', dataIndex: 'id' },
                          { title: '项目', dataIndex: 'therapy_type' },
                          { title: '服务时间', dataIndex: 'service_at' },
                          { title: '分钟', dataIndex: 'minutes' },
                          { title: '次数', dataIndex: 'sessions' },
                        ]}
                      />
                    )}
                    {(value.reason || value.plan || value.impact || value.conclusion) && (
                      <ProDescriptions
                        column={1}
                        dataSource={value}
                        columns={[
                          { title: '依据', dataIndex: 'reason' },
                          { title: '处理方案', dataIndex: 'plan' },
                          { title: '影响与替代安排', dataIndex: 'impact' },
                          { title: '复核结论', dataIndex: 'conclusion' },
                        ]}
                      />
                    )}
                    {value.file?.url && (
                      <Typography.Link href={value.file.url} target="_blank">
                        查看本次原始私有证据
                      </Typography.Link>
                    )}
                    {(detail.related || detail.reviews) && (
                      <ProTable<Row>
                        rowKey="name"
                        headerTitle="关联试算、处置与复核"
                        search={false}
                        options={false}
                        dataSource={detail.related || detail.reviews}
                        columns={related}
                        pagination={{ pageSize: 20 }}
                      />
                    )}
                    <Typography.Paragraph type="secondary">
                      按本系统可核对的完整来源计算。规则发布、试算和复核均不直接产生治疗执行或收费。
                    </Typography.Paragraph>
                  </>
                ),
              },
              {
                key: 'history',
                label: '版本与操作历史',
                children: (
                  <>
                    <ProTable<Row>
                      rowKey="name"
                      search={false}
                      options={false}
                      dataSource={detail.versions || []}
                      columns={[{ title: '版本', dataIndex: 'revision' }, ...related]}
                      pagination={{ pageSize: 20 }}
                    />
                    <ProTable<Row>
                      rowKey="name"
                      search={false}
                      options={false}
                      dataSource={detail.events || []}
                      columns={[
                        { title: '操作', dataIndex: 'action' },
                        { title: '办理人', dataIndex: 'actor_name' },
                        { title: '时间', dataIndex: 'creation', valueType: 'dateTime' },
                        { title: '依据', dataIndex: 'note' },
                      ]}
                      pagination={{ pageSize: 20 }}
                    />
                  </>
                ),
              },
              {
                key: 'attachments',
                label: '私有证据附件',
                children: (
                  <ProTable<Row>
                    rowKey="name"
                    search={false}
                    options={false}
                    dataSource={detail.attachments || []}
                    pagination={{ pageSize: 20 }}
                    columns={[
                      { title: '文件', dataIndex: 'file_name' },
                      { title: '上传人', dataIndex: 'author_name' },
                      { title: '摘要', dataIndex: 'sha256', copyable: true, ellipsis: true },
                      { title: '时间', dataIndex: 'creation', valueType: 'dateTime' },
                      {
                        title: '操作',
                        valueType: 'option',
                        render: (_, row) => (
                          <Typography.Link href={row.url} target="_blank">
                            查看原始文件
                          </Typography.Link>
                        ),
                      },
                    ]}
                  />
                ),
              },
            ]}
          />
        )}
      </Drawer>
      {editor && (
        <DrawerForm
          name="insurance_editor"
          title={`${editor.record ? '编辑' : editor.previous ? '新建下一版本' : '新建'}${editor.kind === 'InsuranceCode' ? '编码映射' : '医保规则'}`}
          form={form}
          open
          width="90%"
          drawerProps={{
            destroyOnHidden: true,
            maskClosable: false,
            closable: !locked,
            keyboard: !locked,
            extra: recovery,
          }}
          onOpenChange={(open) => {
            if (!open) closeEditor();
          }}
          onValuesChange={() => ui.setDirty(true)}
          submitter={{
            searchConfig: { submitText: '保存医保草稿' },
            submitButtonProps: { loading: locked },
            resetButtonProps: { disabled: locked },
          }}
          onFinish={(values) =>
            run(async () => {
              const body = { ...values };
              if (editor.kind === 'InsuranceCode') body.catalog = cleanRows(values.catalog);
              else {
                body.rules = cleanRows(values.rules);
                body.excluded_items = [];
              }
              const saved = await write(
                editor.kind === 'InsuranceCode' ? 'insurance.code.save' : 'insurance.rule.save',
                {
                  content: body,
                  ...(editor.record ? { name: editor.record.name, expected: editor.record.modified } : {}),
                  ...(editor.previous ? { previous: editor.previous.name } : {}),
                },
              );
              setEditor(undefined);
              setTab(editor.kind === 'InsuranceCode' ? 'codes' : 'rules');
              await loadOptions();
              await read(saved.name);
            })
          }
        >
          <ProFormText name="title" label="版本名称" rules={required} fieldProps={{ maxLength: 160 }} />
          <ProFormSelect
            name="payor"
            label="医保类型或支付方"
            rules={required}
            params={{ company }}
            request={async ({ keyWords }) =>
              sourceChoices(company, 'Insurance Payor', keyWords, { selected: form.getFieldValue('payor') })
            }
            fieldProps={{ showSearch: { filterOption: false } }}
          />
          <ProFormText
            name="jurisdiction"
            label="统筹地区"
            rules={required}
            fieldProps={{ maxLength: 200 }}
          />
          <ProFormTextArea
            name="source_reference"
            label="政策或编码的原始来源与依据"
            rules={required}
            fieldProps={{ maxLength: 2000 }}
          />
          <ProFormDatePicker name="valid_from" label="适用开始日期" rules={required} />
          <ProFormDatePicker name="valid_to" label="适用结束日期" rules={required} />
          {editor.kind === 'InsuranceCode' ? (
            <>
              <ProFormText name="source_version" label="原始编码来源版本" rules={required} />
              <InsuranceRows
                form={form}
                company={company}
                field="catalog"
                locked={locked}
                onDirty={() => ui.setDirty(true)}
              />
            </>
          ) : (
            <>
              <ProFormDatePicker name="review_due_on" label="院方复核截止日期" rules={required} />
              <ProFormSelect
                name="scope_anchor"
                label="已独立审核的机构适用范围"
                rules={required}
                options={meta.scopes || []}
                fieldProps={{ showSearch: true }}
              />
              <ProFormSelect
                name="codes"
                label="已独立审核的编码版本"
                mode="multiple"
                rules={required}
                options={(meta.codes || []).map((row: Row) => ({
                  value: row.name,
                  label: `${row.title} · ${definition(row).jurisdiction} · V${row.revision}`,
                }))}
                fieldProps={{ showSearch: true }}
              />
              <ProFormDependency name={['codes']}>
                {({ codes: chosen = [] }) => (
                  <InsuranceRows
                    form={form}
                    company={company}
                    field="rules"
                    locked={locked}
                    onDirty={() => ui.setDirty(true)}
                    entries={(meta.codes || [])
                      .filter((row: Row) => chosen.includes(row.name))
                      .flatMap((row: Row) =>
                        (definition(row).catalog || []).map((item: Row) => ({
                          value: item.key,
                          label: item.key + ' · ' + item.therapy_type,
                        })),
                      )}
                  />
                )}
              </ProFormDependency>
            </>
          )}
        </DrawerForm>
      )}
      {operation && detail && (
        <ModalForm
          name="insurance_operation"
          title={titles[operation]}
          form={opForm}
          open
          width={760}
          modalProps={{ destroyOnHidden: true, maskClosable: false, closable: !locked, keyboard: !locked }}
          onOpenChange={(open) => {
            if (!open) closeOperation();
          }}
          onValuesChange={() => ui.setDirty(true)}
          submitter={{
            submitButtonProps: { loading: locked },
            resetButtonProps: { disabled: locked },
            render: (_, dom) => [...dom, recovery],
          }}
          onFinish={(values) =>
            run(async () => {
              const action =
                operation === 'submit'
                  ? detail.kind === 'InsuranceCode'
                    ? 'insurance.code.submit'
                    : 'insurance.rule.submit'
                  : operation === 'trial'
                    ? 'insurance.rule.trial'
                    : operation === 'disposition'
                      ? 'insurance.trial.disposition'
                      : operation === 'retire'
                        ? 'insurance.rule.retire'
                        : operation === 'discard'
                          ? detail.kind === 'InsuranceCode'
                            ? 'insurance.code.discard'
                            : 'insurance.rule.discard'
                          : operation === 'exception'
                            ? 'insurance.exception.review'
                            : (
                                {
                                  InsuranceCode: 'insurance.code.review',
                                  InsuranceRule: 'insurance.rule.review',
                                  InsuranceDisposition: 'insurance.disposition.review',
                                  InsuranceRetirement: 'insurance.retirement.review',
                                } as Record<string, string>
                              )[detail.kind];
              if (!action) throw new Error('当前医保业务不支持此审核动作。');
              const saved = await write(action, {
                name: detail.name,
                expected: detail.modified,
                ...values,
                ...(operation === 'exception' ? { check: detail.name } : {}),
              });
              setOperation(undefined);
              await loadOptions();
              await read(saved.name);
            })
          }
        >
          {['submit', 'disposition', 'retire'].includes(operation) && (
            <ProFormSelect
              name="reviewer"
              label="独立医保专业审核人"
              rules={required}
              params={{ company }}
              request={async ({ keyWords }) => people(keyWords)}
              fieldProps={{ showSearch: { filterOption: false } }}
            />
          )}
          {operation === 'submit' && detail.kind === 'InsuranceRule' && (
            <>
              {!trialOptions.length && (
                <Alert
                  type="warning"
                  showIcon
                  title="本版尚无可提交的完整试算"
                  description="先试算；差异须提交处理方案并独立审核。规则修改后需重新试算。"
                />
              )}
              <ProFormSelect
                name="trial"
                label="本版完整试算及已审核差异"
                rules={required}
                options={trialOptions}
              />
            </>
          )}
          {operation === 'trial' && (
            <ProFormSelect
              name="checks"
              label="本机构封存的原生校验样本"
              mode="multiple"
              rules={required}
              params={{ company }}
              request={async ({ keyWords }) =>
                (
                  await C('preview', {
                    menu: '04',
                    action: 'insurance.checks',
                    data: { company, search: keyWords || '' },
                  })
                ).rows
              }
              fieldProps={{
                showSearch: { filterOption: false },
                placeholder: '按患者姓名或校验编号检索，默认最近20条',
              }}
            />
          )}
          {operation === 'disposition' && (
            <>
              <ProFormSelect
                name="check"
                label="本批存在差异的样本"
                rules={required}
                options={(value.rows || [])
                  .filter((row: Row) => row.changed)
                  .map((row: Row) => ({ value: row.check, label: row.check }))}
              />
              <ProFormTextArea
                name="plan"
                label="差异处理方案"
                rules={required}
                fieldProps={{ maxLength: 4000 }}
              />
            </>
          )}
          {operation === 'retire' && (
            <ProFormTextArea
              name="impact"
              label="影响与替代安排"
              rules={required}
              fieldProps={{ maxLength: 4000 }}
            />
          )}
          {operation === 'review' && (
            <>
              <ProFormSelect
                name="decision"
                label="独立审核结论"
                rules={required}
                options={[
                  { value: 'approve', label: '同意' },
                  { value: 'return', label: '退回修改' },
                ]}
              />
              <ProFormCheckbox name="confirmed" rules={confirm}>
                已核对原始来源、试算、差异及本次结论
              </ProFormCheckbox>
            </>
          )}
          {operation === 'exception' && (
            <>
              <ProFormSelect
                name="conclusion"
                label="本次复核处置"
                rules={required}
                options={[
                  { value: 'CorrectData', label: '补正原始数据' },
                  { value: 'MaintainBlock', label: '保留原阻断或风险' },
                  { value: 'PolicyException', label: '引用已独立审核的例外方案' },
                ]}
              />
              <ProFormDependency name={['conclusion']}>
                {({ conclusion }) =>
                  conclusion === 'PolicyException' && (
                    <ProFormText
                      name="approved_plan"
                      label="针对本次校验的已审核处理方案编号"
                      rules={required}
                    />
                  )
                }
              </ProFormDependency>
            </>
          )}
          {['review', 'disposition', 'retire', 'exception', 'discard'].includes(operation) && (
            <ProFormTextArea
              name="reason"
              label="本次办理依据"
              rules={required}
              fieldProps={{ maxLength: 2000 }}
            />
          )}
          {['disposition', 'exception'].includes(operation) && (
            <ProFormDependency name={['file']}>
              {({ file }) => (
                <>
                  <ProFormSelect
                    name="file"
                    label="本业务私有证据"
                    rules={required}
                    options={[
                      ...(detail.attachments || []).map((row: Row) => ({
                        value: row.file,
                        label: `${row.file_name} · ${row.author_name} · ${String(row.creation).slice(0, 19)}`,
                      })),
                      ...(file && !(detail.attachments || []).some((row: Row) => row.file === file)
                        ? [{ value: file, label: '本次已确认的上传证据' }]
                        : []),
                    ]}
                  />
                  <EvidenceUpload
                    record={detail.name}
                    expectedModified={detail.modified}
                    value={file}
                    onChange={(next) => opForm.setFieldValue('file', next)}
                    onBusyChange={setEvidenceBusy}
                  />
                </>
              )}
            </ProFormDependency>
          )}
        </ModalForm>
      )}
    </>
  );
}
