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
  ProFormDigit,
  ProFormGroup,
  ProFormList,
  ProFormSelect,
  ProFormSwitch,
  ProFormText,
  ProFormTextArea,
  ProTable,
} from '@ant-design/pro-components';
import { Alert, App, Button, Collapse, Drawer, Form, Select, Space, Tabs, Tag } from 'antd';
import { useEffect, useRef, useState } from 'react';
import { ApiError, api, newRequestID } from '../services/api';
import type { Row } from '../services/types';

const required = [{ required: true, message: '请填写或选择' }];
const confirmed = [
  {
    validator: (_: unknown, value: boolean) =>
      value ? Promise.resolve() : Promise.reject(new Error('请先核对并勾选确认')),
  },
];
const states: Record<string, string> = {
  Draft: '草稿',
  'In Review': '待独立审核',
  Published: '已发布',
  Superseded: '已替代',
  Withdrawn: '已撤回',
  Deleted: '已删除（保留历史）',
};
const kinds = [
  { value: 'Recommendation', label: '治疗方案推荐' },
  { value: 'Order Set', label: '评估与治疗组套' },
];
const businesses = [
  { value: 'Treatment', label: '治疗' },
  { value: 'Assessment', label: '评估' },
  { value: 'Mixed', label: '评估与治疗' },
];
const stages = [
  { value: 'Initial', label: '初评' },
  { value: 'Interim', label: '阶段复评' },
  { value: 'Final', label: '末评' },
];
const roles = [
  { value: 'Rehab Physician', label: '康复医师' },
  { value: 'Rehab Therapist', label: '治疗师' },
  { value: 'Rehab Nurse', label: '康复护士' },
];
const weekdays = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'].map((label, value) => ({
  label,
  value,
}));
const events: Record<string, string> = {
  created: '建立草稿',
  edited: '修改草稿',
  submit: '提交审核',
  publish: '审核发布',
  return: '退回修改',
  delete: '删除版本',
  withdraw: '撤回发布',
  superseded: '新版本替代',
  applied: '使用方案',
};
const emptyDefaults = () => ({
  duration_min: null,
  duration_max: null,
  period_kind: '',
  period_days: null,
  period_limit: null,
  gap_minutes: null,
  weekdays: [],
  equipment: '',
});
const call = <T = Row>(method: string, args: Row = {}, write = false) =>
  api<T>(`protocol_api.${method}`, args, write);
const optionRows = (rows: Row[] = []) => rows.map((row) => ({ value: row.name, label: row.name }));
const emptyContent = () => ({
  schema: 'rehab-protocol-v1',
  title: '',
  kind: 'Order Set',
  category: '',
  impairment: '',
  description: '',
  reference: '',
  review_due_on: '',
  recommend_enabled: false,
  recommend_default: false,
  combination: 'Select',
  business_type: 'Treatment',
  assessment_dispatch: false,
  treatment_dispatch: false,
  rule: null,
  items: [
    {
      kind: 'Treatment',
      title: '',
      default_selected: false,
      therapy_type: '',
      sessions_planned: null,
      frequency: '',
      clinical_notes: '',
      order_term: '',
      defaults: emptyDefaults(),
    },
  ],
});
const numberOrNull = (value: unknown) =>
  value === undefined || value === null || value === '' ? null : Number(value);

function contentValues(values: Row, options: Row, editor: Row): Row {
  const previous = editor.source?.content;
  const templateDigest = (template: string, old: Row | undefined) => {
    if (!values.rebind_templates && old?.template === template && old?.template_digest)
      return old.template_digest;
    const selected = (options.templates || []).find((row: Row) => row.name === template);
    if (!selected) throw new Error('所选量表的当前版本不可用，请刷新量表选项后核对');
    return selected.template_digest;
  };
  const result: Row = { schema: 'rehab-protocol-v1' };
  for (const key of [
    'title',
    'kind',
    'category',
    'impairment',
    'description',
    'reference',
    'review_due_on',
    'combination',
    'business_type',
  ])
    result[key] = values[key];
  for (const key of ['assessment_dispatch', 'treatment_dispatch']) result[key] = Boolean(values[key]);
  result.recommend_enabled = values.kind === 'Recommendation' && Boolean(values.recommend_enabled);
  result.recommend_default = values.kind === 'Recommendation' && Boolean(values.recommend_default);
  result.rule =
    values.kind === 'Recommendation'
      ? {
          template: values.rule?.template,
          template_digest: templateDigest(values.rule?.template, previous?.rule),
          minimum: values.rule?.minimum,
          maximum: values.rule?.maximum,
        }
      : null;
  result.items = (values.items || []).map((row: Row, index: number) => {
    const item: Row = {
      key: row.key || `i_${editor.request.replaceAll('-', '').slice(0, 16)}_${index}`,
      kind: row.kind,
      title: row.title,
      default_selected: Boolean(row.default_selected),
    };
    if (row.kind === 'Assessment')
      Object.assign(item, {
        template: row.template,
        template_digest: templateDigest(
          row.template,
          previous?.items.find((old: Row) => old.key === row.key),
        ),
        stage: row.stage,
        role: row.role,
      });
    else {
      const defaults: Row = emptyDefaults();
      for (const key of ['duration_min', 'duration_max', 'period_days', 'period_limit', 'gap_minutes'])
        defaults[key] = numberOrNull(row.defaults?.[key]);
      for (const key of ['period_kind', 'equipment']) defaults[key] = row.defaults?.[key] || '';
      defaults.weekdays = row.defaults?.weekdays || [];
      Object.assign(item, {
        therapy_type: row.therapy_type,
        sessions_planned: numberOrNull(row.sessions_planned),
        frequency: row.frequency || '',
        clinical_notes: row.clinical_notes || '',
        order_term: row.order_term || '',
        defaults,
      });
    }
    return item;
  });
  return result;
}

export function ProtocolCatalog() {
  const { message } = App.useApp();
  const action = useRef<ActionType>(null);
  const writing = useRef(false);
  const [busy, setBusy] = useState(false);
  const [options, setOptions] = useState<Row>({});
  const [formOptions, setFormOptions] = useState<Row>({});
  const [detail, setDetail] = useState<Row>();
  const [editor, setEditor] = useState<Row>();
  const [operation, setOperation] = useState<Row>();
  const [matching, setMatching] = useState(false);
  const [matches, setMatches] = useState<Row>();
  const [sources, setSources] = useState<Row[]>([]);
  const [sourceLoading, setSourceLoading] = useState(false);
  const [form] = Form.useForm();
  const [operationForm] = Form.useForm();
  const [matchForm] = Form.useForm();
  const sourceCompany = Form.useWatch('company', matchForm);
  const sourceSequence = useRef(0);
  const sourcePage = useRef({ company: '', search: '', page: 0, hasMore: false, loading: false });
  const showError = (error: unknown) => {
    if (error instanceof ApiError && [401, 403].includes(error.status)) {
      setDetail(undefined);
      setMatches(undefined);
      setSources([]);
    }
    message.error(error instanceof Error ? error.message : '操作未完成，请重试');
  };
  useEffect(() => {
    let active = true;
    void call('get_options')
      .then((value) => {
        if (active) setOptions(value);
      })
      .catch((error) => {
        if (active) message.error(error instanceof Error ? error.message : '配置加载失败，请刷新页面重试');
      });
    return () => {
      active = false;
    };
  }, [message]);
  const read = async (name: string) => {
    if (busy) {
      message.info('正在读取，请稍候');
      return;
    }
    setBusy(true);
    try {
      setDetail(await call('get_protocol', { name }));
    } catch (error) {
      showError(error);
    } finally {
      setBusy(false);
    }
  };
  const openEditor = async (source?: Row, copy = false) => {
    if (busy || writing.current) {
      message.info('正在处理，请稍候');
      return;
    }
    setBusy(true);
    try {
      const value = await call('get_options', { company: source?.protocol.company || '' });
      setFormOptions(value);
      form.resetFields();
      form.setFieldsValue({
        ...structuredClone(source?.content || emptyContent()),
        company: source?.protocol.company || undefined,
        rebind_templates: false,
      });
      setEditor({ source, copy, request: newRequestID() });
    } catch (error) {
      showError(error);
    } finally {
      setBusy(false);
    }
  };
  const beginOperation = async (actionName: string) => {
    if (!detail) return;
    setBusy(true);
    try {
      setFormOptions(await call('get_options', { company: detail.protocol.company }));
      operationForm.resetFields();
      setOperation({ action: actionName, source: detail });
    } catch (error) {
      showError(error);
    } finally {
      setBusy(false);
    }
  };
  const execute = async (task: () => Promise<Row>, done: (value: Row) => void) => {
    if (writing.current) {
      message.info('正在提交，请稍候');
      return false;
    }
    writing.current = true;
    setBusy(true);
    try {
      done(await task());
      action.current?.reload();
      return true;
    } catch (error) {
      showError(error);
      return false;
    } finally {
      writing.current = false;
      setBusy(false);
    }
  };
  const columns: ProColumns<Row>[] = [
    { title: '名称', dataIndex: 'title', ellipsis: true },
    {
      title: '用途',
      dataIndex: 'kind',
      valueType: 'select',
      valueEnum: Object.fromEntries(kinds.map((row) => [row.value, { text: row.label }])),
    },
    { title: '类型', dataIndex: 'category' },
    { title: '功能障碍', dataIndex: 'impairment' },
    {
      title: '机构',
      dataIndex: 'company',
      valueType: 'select',
      fieldProps: { options: optionRows(options.companies) },
    },
    {
      title: '状态',
      dataIndex: 'status',
      valueType: 'select',
      valueEnum: Object.fromEntries(Object.entries(states).map(([value, text]) => [value, { text }])),
    },
    { title: '版本', dataIndex: 'version', search: false, width: 70 },
    { title: '复审日期', dataIndex: 'review_due_on', valueType: 'date', search: false },
    {
      title: '操作',
      valueType: 'option',
      render: (_, row) => [
        <Button key="view" type="link" disabled={busy} onClick={() => read(row.name)}>
          查看
        </Button>,
      ],
    },
  ];
  const titles: Record<string, string> = {
    submit: '提交独立审核',
    publish: '审核发布',
    return: '退回修改',
    delete: '删除当前版本',
    withdraw: '撤回发布',
  };
  const review = operation?.source?.protocol;
  const reloadSources = async (company: string, search = '', page = 1) => {
    if (page > 1 && sourcePage.current.loading) return;
    const sequence = page === 1 ? ++sourceSequence.current : sourceSequence.current;
    sourcePage.current = { company, search, page, hasMore: false, loading: true };
    setSourceLoading(true);
    if (page === 1) setSources([]);
    try {
      const result = await call('recommendation_sources', { company, search, page });
      if (sequence !== sourceSequence.current) return;
      setSources((previous) =>
        page === 1
          ? result.rows || []
          : [
              ...previous,
              ...(result.rows || []).filter((row: Row) => !previous.some((old) => old.name === row.name)),
            ],
      );
      sourcePage.current = { company, search, page, hasMore: Boolean(result.has_more), loading: false };
      if (result.unavailable) message.info('部分历史评估的当前来源待核对，未作为推荐依据列出');
    } catch (error) {
      if (sequence === sourceSequence.current) {
        sourcePage.current.loading = false;
        showError(error);
      }
    } finally {
      if (sequence === sourceSequence.current) setSourceLoading(false);
    }
  };
  return (
    <>
      <ProTable<Row>
        rowKey="name"
        actionRef={action}
        columns={columns}
        search={{ defaultCollapsed: false }}
        pagination={{ defaultPageSize: 20, showSizeChanger: false }}
        toolBarRender={() => [
          <Button
            key="match"
            onClick={() => {
              matchForm.resetFields();
              setSources([]);
              setMatches(undefined);
              setMatching(true);
            }}
          >
            按评估结果匹配
          </Button>,
          <Button
            key="new"
            type="primary"
            icon={<PlusOutlined />}
            disabled={!options.can_create || busy}
            onClick={() => openEditor()}
          >
            新建模板
          </Button>,
        ]}
        request={async (params) => {
          try {
            const result = await call('get_catalog', {
              search: params.title || '',
              kind: params.kind || '',
              company: params.company || '',
              category: params.category || '',
              impairment: params.impairment || '',
              status: params.status || '',
              page: params.current || 1,
              include_deleted: false,
            });
            return { data: result.protocols, total: result.total, success: true };
          } catch (error) {
            showError(error);
            return { data: [], total: 0, success: false };
          }
        }}
      />
      <Drawer
        width={1000}
        open={Boolean(detail)}
        onClose={() => {
          if (!busy) setDetail(undefined);
        }}
        title="诊疗模板详情"
        extra={
          <Space wrap>
            {detail?.can_edit && (
              <Button disabled={busy} type="primary" onClick={() => openEditor(detail)}>
                编辑模板
              </Button>
            )}
            {detail?.can_copy && (
              <Button disabled={busy} onClick={() => openEditor(detail, true)}>
                复制为新版本
              </Button>
            )}
            {detail?.can_edit && (
              <Button disabled={busy} onClick={() => beginOperation('submit')}>
                提交审核
              </Button>
            )}
            {detail?.can_review && (
              <>
                <Button disabled={busy} onClick={() => beginOperation('return')}>
                  退回修改
                </Button>
                <Button disabled={busy} type="primary" onClick={() => beginOperation('publish')}>
                  审核发布
                </Button>
              </>
            )}
            {detail?.can_remove && detail?.protocol.status === 'Published' && (
              <Button disabled={busy} onClick={() => beginOperation('withdraw')}>
                撤回发布
              </Button>
            )}
            {detail?.can_remove && (
              <Button disabled={busy} danger onClick={() => beginOperation('delete')}>
                删除版本
              </Button>
            )}
            <Button disabled={busy || !detail} onClick={() => read(detail?.protocol.name)}>
              刷新详情
            </Button>
          </Space>
        }
      >
        {detail && (
          <Tabs
            defaultActiveKey="content"
            items={[
              {
                key: 'content',
                label: '模板信息',
                children: (
                  <>
                    {detail.review_overdue && (
                      <Alert type="warning" showIcon title="复审日期已过，不能用于新的推荐或分派" />
                    )}
                    <ProDescriptions
                      column={2}
                      dataSource={{ ...detail.protocol, ...detail.content }}
                      columns={[
                        { title: '名称', dataIndex: 'title', span: 2 },
                        {
                          title: '用途',
                          dataIndex: 'kind',
                          valueEnum: Object.fromEntries(kinds.map((r) => [r.value, r.label])),
                        },
                        {
                          title: '状态',
                          dataIndex: 'status',
                          render: (_, row) => <Tag>{states[row.status]}</Tag>,
                        },
                        { title: '机构', dataIndex: 'company' },
                        { title: '版本', dataIndex: 'version' },
                        { title: '类型', dataIndex: 'category' },
                        { title: '功能障碍', dataIndex: 'impairment' },
                        { title: '复审日期', dataIndex: 'review_due_on' },
                        {
                          title: '业务类型',
                          dataIndex: 'business_type',
                          valueEnum: Object.fromEntries(businesses.map((r) => [r.value, r.label])),
                        },
                        {
                          title: '组合方式',
                          dataIndex: 'combination',
                          valueEnum: { Select: '按需选择', All: '全部组合' },
                        },
                        {
                          title: '推荐',
                          dataIndex: 'recommend_enabled',
                          render: (_, row) => (row.recommend_enabled ? '启用' : '关闭'),
                        },
                        {
                          title: '默认推荐',
                          dataIndex: 'recommend_default',
                          render: (_, row) => (row.recommend_default ? '是' : '否'),
                        },
                        {
                          title: '允许评估分派',
                          dataIndex: 'assessment_dispatch',
                          render: (_, row) => (row.assessment_dispatch ? '是' : '否'),
                        },
                        {
                          title: '允许治疗医嘱草稿',
                          dataIndex: 'treatment_dispatch',
                          render: (_, row) => (row.treatment_dispatch ? '是' : '否'),
                        },
                        ...['created_by', 'last_edited_by', 'reviewer', 'reviewed_by'].map(
                          (dataIndex, index) => ({
                            title: ['作者', '最近编辑人', '指定审核人', '实际审核人'][index],
                            dataIndex,
                            render: (_: unknown, row: Row) => detail.people?.[row[dataIndex]] || '尚未登记',
                          }),
                        ),
                        { title: '适用范围', dataIndex: 'description', span: 2 },
                        { title: '临床依据与权属', dataIndex: 'reference', span: 2 },
                        { title: '最近审核/变更说明', dataIndex: 'review_note', span: 2 },
                      ]}
                    />
                    {detail.content.rule && (
                      <ProDescriptions
                        title="评估结果映射"
                        column={2}
                        dataSource={detail.content.rule}
                        columns={[
                          { title: '量表', dataIndex: 'template', span: 2 },
                          { title: '最低总分（含）', dataIndex: 'minimum' },
                          { title: '最高总分（含）', dataIndex: 'maximum' },
                          { title: '冻结版本', dataIndex: 'template_digest', span: 2 },
                        ]}
                      />
                    )}
                  </>
                ),
              },
              {
                key: 'items',
                label: '项目与默认值',
                children: (
                  <ProTable<Row>
                    rowKey="key"
                    search={false}
                    options={false}
                    pagination={false}
                    dataSource={detail.content.items}
                    columns={[
                      { title: '项目显示名称', dataIndex: 'title' },
                      {
                        title: '业务',
                        dataIndex: 'kind',
                        valueEnum: { Assessment: '评估', Treatment: '治疗' },
                      },
                      { title: '量表/治疗项目', render: (_, row) => row.template || row.therapy_type },
                      { title: '默认选择', render: (_, row) => (row.default_selected ? '是' : '否') },
                    ]}
                    expandable={{
                      expandedRowRender: (row) => (
                        <ProDescriptions
                          column={2}
                          dataSource={{ ...row, ...row.defaults }}
                          columns={
                            row.kind === 'Assessment'
                              ? [
                                  {
                                    title: '评估阶段',
                                    dataIndex: 'stage',
                                    valueEnum: Object.fromEntries(stages.map((r) => [r.value, r.label])),
                                  },
                                  {
                                    title: '执行角色',
                                    dataIndex: 'role',
                                    valueEnum: Object.fromEntries(roles.map((r) => [r.value, r.label])),
                                  },
                                  { title: '量表冻结版本', dataIndex: 'template_digest', span: 2 },
                                ]
                              : [
                                  { title: '次数', dataIndex: 'sessions_planned' },
                                  { title: '频次', dataIndex: 'frequency' },
                                  { title: '医嘱内容', dataIndex: 'clinical_notes', span: 2 },
                                  { title: '最短分钟', dataIndex: 'duration_min' },
                                  { title: '最长分钟', dataIndex: 'duration_max' },
                                  {
                                    title: '周期间隔口径',
                                    dataIndex: 'period_kind',
                                    valueEnum: { Calendar: '自然周期', Rolling: '滚动周期' },
                                  },
                                  { title: '周期天数', dataIndex: 'period_days' },
                                  { title: '周期次数上限', dataIndex: 'period_limit' },
                                  { title: '结束后间隔分钟', dataIndex: 'gap_minutes' },
                                  {
                                    title: '设备',
                                    dataIndex: 'equipment',
                                    valueEnum: { Required: '必需', Optional: '可选' },
                                  },
                                  {
                                    title: '星期',
                                    dataIndex: 'weekdays',
                                    render: (_, r) =>
                                      (r.weekdays || [])
                                        .map((day: number) => weekdays[day]?.label)
                                        .join('、') || '未限定',
                                  },
                                ]
                          }
                        />
                      ),
                    }}
                  />
                ),
              },
              {
                key: 'history',
                label: '操作历史',
                children: (
                  <ProTable<Row>
                    rowKey="name"
                    key={detail.protocol.modified}
                    search={false}
                    options={{ reload: true, density: false, setting: false }}
                    pagination={{ pageSize: 50, showSizeChanger: false }}
                    request={async (params) => {
                      try {
                        const result = await call('get_history', {
                          name: detail.protocol.name,
                          page: params.current || 1,
                        });
                        return { data: result.events, total: result.total, success: true };
                      } catch (error) {
                        showError(error);
                        return { data: [], success: false };
                      }
                    }}
                    columns={[
                      { title: '时间', dataIndex: 'event_time', valueType: 'dateTime' },
                      {
                        title: '操作',
                        dataIndex: 'action',
                        render: (_, row) => events[row.action] || row.action,
                      },
                      { title: '人员', dataIndex: 'actor_name' },
                      { title: '说明', dataIndex: 'reason' },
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
          name="protocol_editor"
          form={form}
          open
          title={editor.copy ? '复制为新版本' : editor.source ? '编辑诊疗模板' : '新建诊疗模板'}
          width={1000}
          onValuesChange={(changed) => {
            if (changed.recommend_enabled === false) form.setFieldValue('recommend_default', false);
          }}
          drawerProps={{ destroyOnHidden: true, maskClosable: false, closable: !busy, keyboard: !busy }}
          onOpenChange={(open) => {
            if (!open && !busy) setEditor(undefined);
          }}
          submitter={{ searchConfig: { submitText: '保存模板草稿' }, submitButtonProps: { loading: busy } }}
          onFinish={async (values) =>
            execute(
              async () => {
                const content = contentValues(values, formOptions, editor);
                if (editor.source && !editor.copy)
                  return call(
                    'update_protocol',
                    {
                      name: editor.source.protocol.name,
                      expected_modified: editor.source.protocol.modified,
                      content,
                    },
                    true,
                  );
                return call(
                  'create_protocol',
                  {
                    company: values.company,
                    content,
                    request_id: editor.request,
                    ...(editor.copy ? { copy_from: editor.source.protocol.name } : {}),
                  },
                  true,
                );
              },
              (saved) => {
                setDetail(saved);
                setEditor(undefined);
                message.success('模板草稿已保存，请核对项目并提交独立审核');
              },
            )
          }
        >
          <Tabs
            items={[
              {
                key: 'base',
                label: '基本信息',
                forceRender: true,
                children: (
                  <>
                    <ProFormGroup>
                      <ProFormSelect
                        name="company"
                        label="所属机构"
                        options={optionRows(options.companies)}
                        width="md"
                        rules={required}
                        disabled={Boolean(editor.source)}
                      />
                      <ProFormSelect
                        name="kind"
                        label="模板用途"
                        options={kinds}
                        width="md"
                        rules={required}
                        disabled={Boolean(editor.source)}
                      />
                    </ProFormGroup>
                    <ProFormText
                      name="title"
                      label="模板名称"
                      rules={required}
                      fieldProps={{ maxLength: 200 }}
                    />
                    <ProFormGroup>
                      <ProFormText name="category" label="方案类型" width="md" rules={required} />
                      <ProFormText name="impairment" label="功能障碍分类" width="md" rules={required} />
                    </ProFormGroup>
                    <ProFormTextArea
                      name="description"
                      label="适用范围与使用说明"
                      rules={required}
                      fieldProps={{ maxLength: 4000 }}
                    />
                    <ProFormTextArea
                      name="reference"
                      label="临床依据与使用权属"
                      rules={required}
                      fieldProps={{ maxLength: 4000 }}
                    />
                    <ProFormGroup>
                      <ProFormDatePicker name="review_due_on" label="复审日期" rules={required} />
                      <ProFormSelect
                        name="business_type"
                        label="业务类型"
                        options={businesses}
                        rules={required}
                      />
                      <ProFormSelect
                        name="combination"
                        label="组合方式"
                        options={[
                          { value: 'Select', label: '按需选择' },
                          { value: 'All', label: '全部组合' },
                        ]}
                        rules={required}
                      />
                    </ProFormGroup>
                    <ProFormGroup>
                      <ProFormSwitch name="assessment_dispatch" label="允许分派评估" />
                      <ProFormSwitch name="treatment_dispatch" label="允许创建治疗医嘱草稿" />
                    </ProFormGroup>
                    <Alert
                      type="info"
                      showIcon
                      title="模板不包含患者签章、风险结论或实际治疗结果；生成的医嘱仍需完成独立临床流程。"
                    />
                  </>
                ),
              },
              {
                key: 'items',
                label: '项目与默认值',
                forceRender: true,
                children: (
                  <ProFormList
                    name="items"
                    label="模板项目"
                    min={1}
                    max={30}
                    alwaysShowItemLabel
                    copyIconProps={false}
                    creatorButtonProps={{ creatorButtonText: '添加项目' }}
                    creatorRecord={{ kind: 'Treatment', default_selected: false, defaults: emptyDefaults() }}
                  >
                    <ProFormText name="key" hidden />
                    <ProFormGroup>
                      <ProFormSelect
                        name="kind"
                        label="项目业务"
                        options={businesses.filter((row) => row.value !== 'Mixed')}
                        width="sm"
                        rules={required}
                      />
                      <ProFormText name="title" label="项目显示名称" width="md" rules={required} />
                      <ProFormSwitch name="default_selected" label="默认勾选" />
                    </ProFormGroup>
                    <ProFormDependency name={['kind']}>
                      {({ kind }) =>
                        kind === 'Assessment' ? (
                          <>
                            <ProFormSelect
                              name="template"
                              label="评估量表"
                              showSearch
                              options={optionRows(formOptions.templates)}
                              rules={required}
                            />
                            <ProFormText name="template_digest" hidden />
                            <ProFormGroup>
                              <ProFormSelect
                                name="stage"
                                label="评估阶段"
                                options={stages}
                                width="md"
                                rules={required}
                              />
                              <ProFormSelect
                                name="role"
                                label="执行岗位"
                                options={roles}
                                width="md"
                                rules={required}
                              />
                            </ProFormGroup>
                          </>
                        ) : (
                          <>
                            <ProFormSelect
                              name="therapy_type"
                              label="治疗项目"
                              showSearch
                              options={optionRows(formOptions.therapies)}
                              rules={required}
                            />
                            <ProFormGroup>
                              <ProFormDigit
                                name="sessions_planned"
                                label="默认治疗次数"
                                min={1}
                                max={10000}
                                fieldProps={{ precision: 0 }}
                              />
                              <ProFormText name="frequency" label="默认频次" width="md" />
                              <ProFormSelect
                                name="order_term"
                                label="默认医嘱期限"
                                allowClear
                                options={[
                                  { value: 'Long Term', label: '长期医嘱' },
                                  { value: 'Temporary', label: '临时医嘱' },
                                ]}
                              />
                            </ProFormGroup>
                            <ProFormTextArea
                              name="clinical_notes"
                              label="默认医嘱内容"
                              fieldProps={{ maxLength: 2000 }}
                            />
                            <Collapse
                              items={[
                                {
                                  key: 'defaults',
                                  label: '排程默认值（可选）',
                                  forceRender: true,
                                  children: (
                                    <>
                                      <ProFormGroup>
                                        <ProFormDigit
                                          name={['defaults', 'duration_min']}
                                          label="单次最短分钟"
                                          min={1}
                                          max={720}
                                          fieldProps={{ precision: 0 }}
                                        />
                                        <ProFormDigit
                                          name={['defaults', 'duration_max']}
                                          label="单次最长分钟"
                                          min={1}
                                          max={720}
                                          fieldProps={{ precision: 0 }}
                                        />
                                        <ProFormDigit
                                          name={['defaults', 'gap_minutes']}
                                          label="结束后最少间隔分钟"
                                          min={0}
                                          max={100000}
                                          fieldProps={{ precision: 0 }}
                                        />
                                      </ProFormGroup>
                                      <ProFormGroup>
                                        <ProFormSelect
                                          name={['defaults', 'period_kind']}
                                          label="周期口径"
                                          allowClear
                                          options={[
                                            { value: 'Calendar', label: '自然周期' },
                                            { value: 'Rolling', label: '滚动周期' },
                                          ]}
                                        />
                                        <ProFormDigit
                                          name={['defaults', 'period_days']}
                                          label="周期天数"
                                          min={1}
                                          max={366}
                                          fieldProps={{ precision: 0 }}
                                        />
                                        <ProFormDigit
                                          name={['defaults', 'period_limit']}
                                          label="周期次数上限"
                                          min={1}
                                          max={10000}
                                          fieldProps={{ precision: 0 }}
                                        />
                                      </ProFormGroup>
                                      <ProFormGroup>
                                        <ProFormSelect
                                          name={['defaults', 'equipment']}
                                          label="设备需求"
                                          allowClear
                                          options={[
                                            { value: 'Required', label: '必需' },
                                            { value: 'Optional', label: '可选' },
                                          ]}
                                        />
                                        <ProFormSelect
                                          name={['defaults', 'weekdays']}
                                          label="限定星期"
                                          mode="multiple"
                                          options={weekdays}
                                          width="md"
                                        />
                                      </ProFormGroup>
                                    </>
                                  ),
                                },
                              ]}
                            />
                          </>
                        )
                      }
                    </ProFormDependency>
                  </ProFormList>
                ),
              },
              {
                key: 'recommendation',
                label: '评估结果与推荐',
                forceRender: true,
                children: (
                  <>
                    <ProFormDependency name={['kind']}>
                      {({ kind }) =>
                        kind === 'Recommendation' ? (
                          <>
                            <ProFormSelect
                              name={['rule', 'template']}
                              label="推荐依据量表"
                              showSearch
                              options={optionRows(formOptions.templates)}
                              rules={required}
                            />
                            <ProFormText name={['rule', 'template_digest']} hidden />
                            <ProFormGroup>
                              <ProFormDigit
                                name={['rule', 'minimum']}
                                label="最低总分（含）"
                                min={-100000}
                                max={100000}
                                rules={required}
                                fieldProps={{ precision: 0 }}
                              />
                              <ProFormDigit
                                name={['rule', 'maximum']}
                                label="最高总分（含）"
                                min={-100000}
                                max={100000}
                                rules={required}
                                fieldProps={{ precision: 0 }}
                              />
                            </ProFormGroup>
                            <ProFormGroup>
                              <ProFormSwitch name="recommend_enabled" label="启用推荐" />
                              <ProFormDependency name={['recommend_enabled']}>
                                {({ recommend_enabled }) => (
                                  <ProFormSwitch
                                    name="recommend_default"
                                    label="设为默认推荐"
                                    disabled={!recommend_enabled}
                                  />
                                )}
                              </ProFormDependency>
                            </ProFormGroup>
                            <Alert
                              type="info"
                              title="按量表冻结版本、总分区间、类型及功能障碍精确匹配；默认推荐须由临床人员核对。"
                            />
                          </>
                        ) : (
                          <Alert type="info" title="评估与治疗组套不使用评估结果自动推荐规则。" />
                        )
                      }
                    </ProFormDependency>
                    <ProFormSwitch
                      name="rebind_templates"
                      label="已核对并重新绑定当前量表版本"
                      tooltip="量表发生变化后，须核对评分范围和内容，再勾选以更新模板内量表版本；不改变历史患者评估。"
                    />
                  </>
                ),
              },
            ]}
          />
        </DrawerForm>
      )}
      {operation && (
        <ModalForm
          name="protocol_operation"
          form={operationForm}
          open
          title={titles[operation.action]}
          modalProps={{ destroyOnHidden: true, maskClosable: false, closable: !busy }}
          onOpenChange={(open) => {
            if (!open && !busy) setOperation(undefined);
          }}
          submitter={{
            searchConfig: { submitText: titles[operation.action] },
            submitButtonProps: { loading: busy, danger: ['delete', 'withdraw'].includes(operation.action) },
          }}
          onFinish={async (values) =>
            execute(
              () =>
                call(
                  'change_protocol',
                  {
                    name: review.name,
                    expected_modified: review.modified,
                    action: operation.action,
                    ...values,
                  },
                  true,
                ),
              (saved) => {
                setDetail(saved);
                setOperation(undefined);
                message.success(`${titles[operation.action]}已保存`);
              },
            )
          }
        >
          {operation.action === 'submit' && (
            <ProFormSelect
              name="assigned_reviewer"
              label="独立临床审核人"
              showSearch
              options={(formOptions.reviewers || [])
                .filter((row: Row) => ![review.created_by, review.last_edited_by].includes(row.name))
                .map((row: Row) => ({ value: row.name, label: row.full_name || '姓名未登记' }))}
              rules={required}
            />
          )}
          {operation.action === 'publish' && (
            <>
              <ProFormCheckbox name="clinical_confirmed" rules={confirmed}>
                已核对临床适用范围及全部默认值
              </ProFormCheckbox>
              <ProFormCheckbox name="rights_confirmed" rules={confirmed}>
                已核对内容依据与使用权属
              </ProFormCheckbox>
            </>
          )}
          {['delete', 'withdraw'].includes(operation.action) && (
            <Alert
              type="warning"
              showIcon
              title="该版本将退出可用范围，既有历史版本、使用记录与医嘱来源继续保留。"
            />
          )}
          <ProFormTextArea
            name="reason"
            label="审核或变更说明"
            rules={required}
            fieldProps={{ maxLength: 2000 }}
          />
        </ModalForm>
      )}
      {matching && (
        <ModalForm
          name="protocol_match"
          form={matchForm}
          open
          title="按已归档评估匹配治疗方案"
          width={900}
          modalProps={{ destroyOnHidden: true, maskClosable: false }}
          onValuesChange={(changed, values) => {
            setMatches(undefined);
            if (Object.hasOwn(changed, 'company')) {
              matchForm.setFieldValue('source_assessment', undefined);
              setSources([]);
              if (values.company) void reloadSources(String(values.company));
            }
          }}
          onOpenChange={(open) => {
            if (!open) {
              sourceSequence.current += 1;
              setMatching(false);
              setMatches(undefined);
              setSources([]);
              setSourceLoading(false);
            }
          }}
          submitter={{ searchConfig: { submitText: '匹配治疗方案' } }}
          onFinish={async (values) => {
            try {
              setMatches(
                await call('get_recommendations', {
                  source_assessment: values.source_assessment,
                  category: values.category,
                  impairment: values.impairment,
                }),
              );
              message.success('已按当前有效版本完成匹配');
            } catch (error) {
              showError(error);
            }
            return false;
          }}
        >
          <Form.Item name="company" label="评估所属机构" rules={required}>
            <Select options={optionRows(options.companies)} showSearch optionFilterProp="label" />
          </Form.Item>
          <Form.Item name="source_assessment" label="已归档评估" rules={required}>
            <Select
              disabled={!sourceCompany}
              showSearch
              options={sources.map((row) => ({
                value: row.name,
                label: `${row.patient_name} · ${row.assessment_template} · ${row.total_score}分 · ${row.name}`,
              }))}
              loading={sourceLoading}
              filterOption={false}
              onSearch={(search) => {
                const company = matchForm.getFieldValue('company');
                if (company) void reloadSources(company, search);
              }}
              onPopupScroll={(event) => {
                const node = event.currentTarget;
                const state = sourcePage.current;
                if (
                  node.scrollTop + node.clientHeight >= node.scrollHeight - 24 &&
                  state.hasMore &&
                  !state.loading
                )
                  void reloadSources(state.company, state.search, state.page + 1);
              }}
              placeholder="可检索患者姓名、患者编号或评估编号"
            />
          </Form.Item>
          <ProFormGroup>
            <ProFormText name="category" label="方案类型" rules={required} />
            <ProFormText name="impairment" label="本次功能障碍" rules={required} />
          </ProFormGroup>
          {matches && (
            <>
              <ProDescriptions
                column={2}
                dataSource={matches.source}
                columns={[
                  { title: '来源评估', dataIndex: 'name', span: 2 },
                  { title: '归档总分', dataIndex: 'total_score' },
                  { title: '归档时间', dataIndex: 'submitted_at' },
                  { title: '量表', dataIndex: 'assessment_template', span: 2 },
                ]}
              />
              <ProTable<Row>
                rowKey="name"
                search={false}
                options={false}
                dataSource={matches.recommendations}
                columns={[
                  { title: '匹配方案', dataIndex: 'title' },
                  {
                    title: '默认推荐',
                    dataIndex: 'default',
                    render: (_, row) => (row.default ? '是' : '否'),
                  },
                  { title: '适用说明', dataIndex: 'description' },
                  {
                    title: '操作',
                    valueType: 'option',
                    render: (_, row) => [
                      <Button
                        key="open"
                        type="link"
                        onClick={() => {
                          setMatching(false);
                          setMatches(undefined);
                          void read(row.name);
                        }}
                      >
                        查看方案
                      </Button>,
                    ],
                  },
                ]}
                locale={{ emptyText: '没有匹配的有效方案，请核对类型、功能障碍、量表版本及分数区间' }}
              />
            </>
          )}
        </ModalForm>
      )}
    </>
  );
}
