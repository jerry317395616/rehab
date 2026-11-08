import {
  type ActionType,
  DrawerForm,
  ModalForm,
  PageContainer,
  type ProColumns,
  ProDescriptions,
  ProFormCheckbox,
  ProFormDependency,
  type ProFormInstance,
  ProFormList,
  ProFormSelect,
  ProFormSwitch,
  ProFormText,
  ProFormTextArea,
  ProLayout,
  ProTable,
} from '@ant-design/pro-components';
import { history, useLocation, useModel } from '@umijs/max';
import { Alert, App, Button, Drawer, Empty, Result, Skeleton, Space, Tabs, Tag, Typography } from 'antd';
import { useEffect, useRef, useState } from 'react';
import { navigation, navigationHref } from '../components/navigation';
import { useFollowupCommands } from '../followup/commands';
import { QuestionFields, questionForAPI, questionForForm, questionKinds } from '../followup/QuestionFields';
import { api } from '../services/api';
import type { Bootstrap, Row } from '../services/types';

const Q = 'Rehab Followup Question',
  N = 'Rehab Followup Questionnaire',
  E = 'Rehab Followup Bank Event';
const statusNames: Row = { Draft: '草稿', Published: '已发布', Retired: '已停用' };
const eventNames: Row = {
  Created: '新建草稿',
  Updated: '修改草稿',
  Published: '发布版本',
  Retired: '停用版本',
  Deleted: '删除未引用草稿',
};
const required = [{ required: true, message: '请填写或选择' }];
const confirmed = [
  {
    validator: (_: unknown, value: boolean) =>
      value ? Promise.resolve() : Promise.reject(new Error('请核对并确认')),
  },
];
const fields = (pairs: [string, string][]) => pairs.map(([dataIndex, title]) => ({ dataIndex, title }));
const call = (method: string, data: Row = {}) => api<Row>('followup_workspace_api.' + method, data);
const status = (value: string) => (
  <Tag color={value === 'Published' ? 'success' : 'default'}>{statusNames[value] || value}</Tag>
);

function BankWorkspace() {
  const { initialState, loading, error } = useModel('@@initialState');
  const boot = initialState as Bootstrap | undefined;
  const location = useLocation();
  const scope = new URLSearchParams(location.search).get('company') || '';
  const { message, modal } = App.useApp();
  const commands = useFollowupCommands();
  const action = useRef<ActionType>(undefined);
  const searchForm = useRef<ProFormInstance>(undefined);
  const [view, setView] = useState(() => {
    const initial = new URLSearchParams(location.search).get('view');
    return initial && ['questions', 'questionnaires', 'events'].includes(initial) ? initial : 'questions';
  });
  const [options, setOptions] = useState<Row>();
  const [detail, setDetail] = useState<Row>();
  const [editor, setEditor] = useState<Row>();
  const [operation, setOperation] = useState<Row>();
  const [dirty, setDirty] = useState(false);
  const [reading, setReading] = useState(false);
  const readingRef = useRef(false);
  const [tableError, setTableError] = useState('');
  const [fatal, setFatal] = useState('');
  const allowed =
    boot?.capabilities.desk_pages?.includes('rehab-followup-bank') &&
    (!boot.capabilities.visible_desk_paths ||
      boot.capabilities.visible_desk_paths.includes('/desk/rehab-followup-bank'));
  const locked = reading || commands.busy || Boolean(commands.pending);
  const unavailable = locked || Boolean(editor) || Boolean(operation);
  const fail = (e: unknown) => message.error(e instanceof Error ? e.message : '本次办理未完成，请核对原业务');
  const person = (name: string, value?: Row) =>
    value?.people?.[name] || options?.people?.[name] || (name === boot?.user ? boot.full_name : name) || '—';

  useEffect(() => {
    if (!boot || !allowed) return;
    let active = true;
    call('bank_options')
      .then((value) => {
        if (active) setOptions(value);
      })
      .catch((e) => {
        if (active) setFatal(e.message);
      });
    const revoke = () => {
      setDetail(undefined);
      setEditor(undefined);
      setOperation(undefined);
      setOptions(undefined);
      setFatal('资料访问范围已变化，请重新核对当前权限。');
    };
    window.addEventListener('rehab-authority-changed', revoke);
    return () => {
      active = false;
      window.removeEventListener('rehab-authority-changed', revoke);
    };
  }, [boot, allowed]);

  useEffect(() => {
    if (!options || !allowed) return;
    const query = new URLSearchParams(location.search),
      name = query.get('record'),
      doctype = query.get('doctype') || Q;
    if (!name) return;
    let active = true;
    setReading(true);
    readingRef.current = true;
    call('detail', { doctype, name })
      .then((data) => {
        if (active) setDetail({ doctype: data.event ? E : doctype, data });
      })
      .catch((e) => {
        if (active) setFatal(e.message);
      })
      .finally(() => {
        if (active) {
          setReading(false);
          readingRef.current = false;
        }
      });
    return () => {
      active = false;
      readingRef.current = false;
    };
  }, [options, allowed, location.search]);

  async function load(doctype: string, name: string) {
    if (readingRef.current || unavailable) return;
    readingRef.current = true;
    setReading(true);
    try {
      const data = await call('detail', { doctype, name });
      setDetail({ doctype: data.event ? E : doctype, data });
    } catch (e) {
      setDetail(undefined);
      fail(e);
    } finally {
      readingRef.current = false;
      setReading(false);
    }
  }

  function edit(kind: string, original?: Row, copy = false) {
    if (unavailable) return;
    const doc = original?.[kind];
    setEditor({
      kind,
      original,
      copy,
      openKey: crypto.randomUUID(),
      initialValues: {
        ...doc,
        company: doc?.company || searchForm.current?.getFieldValue('company') || scope || undefined,
        department: doc?.department || searchForm.current?.getFieldValue('department'),
        diagnoses: doc?.diagnoses || [],
        ...(kind === 'question'
          ? questionForForm(original?.definition || { required: false })
          : {
              items: (original?.items || []).map((r: Row) => ({
                question: r.question,
                required: r.required,
              })),
            }),
      },
    });
    setDirty(false);
  }

  function closeEditor() {
    if (commands.busy || commands.pending) {
      message.warning('请先查询原操作回执。');
      return;
    }
    if (dirty)
      modal.confirm({
        title: '放弃未保存的题库修改？',
        content: '已保存的版本和历史仍会保留。',
        onOk: () => {
          setEditor(undefined);
          setDirty(false);
        },
      });
    else setEditor(undefined);
  }

  const applied = (saved: Row) => {
    setDetail({ doctype: saved.event ? E : saved.question ? Q : N, data: saved });
    setEditor(undefined);
    setOperation(undefined);
    setDirty(false);
    action.current?.reload();
  };
  const feedback = commands.pending && (
    <Alert
      type="warning"
      showIcon
      title="原操作回执待确认"
      description={
        <Space wrap>
          <Typography.Text copyable>{commands.pending.request_id}</Typography.Text>
          <Button disabled={commands.busy} loading={commands.busy} onClick={commands.recover}>
            查询原请求
          </Button>
          {commands.retryAllowed && (
            <Button disabled={commands.busy} loading={commands.busy} onClick={commands.retry}>
              重试原请求
            </Button>
          )}
        </Space>
      }
    />
  );
  const kind = detail?.doctype === Q ? 'question' : 'questionnaire';
  const current = detail?.data;
  const doc = current?.[detail?.doctype === E ? 'event' : kind];
  const columns: ProColumns<Row>[] = [
    {
      title: '题目 / 问卷检索',
      dataIndex: 'search',
      hideInTable: true,
      fieldProps: { placeholder: '输入名称或版本号' },
    },
    {
      title: '机构',
      dataIndex: 'company',
      valueType: 'select',
      initialValue: scope || undefined,
      valueEnum: Object.fromEntries((options?.companies || []).map((r: Row) => [r.name, { text: r.name }])),
    },
    {
      title: '维护科室',
      dataIndex: 'department',
      valueType: 'select',
      valueEnum: Object.fromEntries((options?.departments || []).map((r: Row) => [r.name, { text: r.name }])),
    },
    {
      title: '关联病种',
      dataIndex: 'diagnosis',
      valueType: 'select',
      hideInTable: true,
      fieldProps: { showSearch: true, filterOption: false, disabled: !options?.diagnosis_available },
      request: async ({ keyWords }) =>
        (await call('bank_options', { entity: 'diagnosis', search: keyWords || '' })).options,
    },
    { title: '名称', dataIndex: 'title', search: false },
    {
      title: view === 'events' ? '操作时状态' : '状态',
      dataIndex: 'status',
      valueType: 'select',
      valueEnum: Object.fromEntries(Object.entries(statusNames).map(([k, v]) => [k, { text: v as string }])),
      render: (_, r) => status(r.status),
    },
    ...(view === 'events'
      ? [
          {
            title: '操作',
            dataIndex: 'action',
            valueType: 'select' as const,
            valueEnum: eventNames,
            render: (_: unknown, r: Row) => eventNames[r.action],
          },
          {
            title: '操作人',
            dataIndex: 'actor',
            search: false,
            render: (_: unknown, r: Row) => person(r.actor, r),
          },
          { title: '操作时间', dataIndex: 'event_time', search: false },
          { title: '原版本号', dataIndex: 'target_name', search: false },
        ]
      : [
          ...(view === 'questions'
            ? [{ title: '题型', dataIndex: 'kind', valueType: 'select' as const, valueEnum: questionKinds }]
            : [{ title: '题目数量', dataIndex: 'question_count', search: false }]),
          { title: '版本', dataIndex: 'version', search: false },
          {
            title: '维护人',
            dataIndex: 'created_by',
            search: false,
            render: (_: unknown, r: Row) => person(r.created_by, r),
          },
        ]),
    {
      title: '操作',
      valueType: 'option',
      render: (_, r) => [
        <Button
          key="read"
          type="link"
          disabled={unavailable}
          onClick={() => load(view === 'questions' ? Q : view === 'events' ? E : N, r.name)}
        >
          查看与办理
        </Button>,
      ],
    },
  ];
  const openOperation = (actionName: string) => {
    if (unavailable || !doc) return;
    setOperation({ action: actionName, kind, name: doc.name, expected_modified: doc.modified });
  };

  if (!boot)
    return error && !loading ? (
      <Result
        status="error"
        title="题库工作台加载失败"
        extra={<Button onClick={() => window.location.reload()}>重新加载</Button>}
      />
    ) : (
      <Skeleton active />
    );
  return (
    <ProLayout
      title="康复诊疗平台"
      logo="/assets/rehab/images/rehab.svg"
      layout="mix"
      route={{ routes: navigation(boot) }}
      location={{ pathname: '/06/05' }}
      avatarProps={{ title: boot.full_name }}
      menuItemRender={(item, dom) => (
        <a
          href={navigationHref(item.path || '/')}
          onClick={(event) => {
            event.preventDefault();
            if (unavailable) {
              message.warning('请先完成当前表单或原请求核对。');
              return;
            }
            const path = navigationHref(item.path || '/');
            if (path.startsWith('/desk/')) window.location.assign(path);
            else history.push(path.replace(/^\/rehab/, ''));
          }}
        >
          {dom}
        </a>
      )}
    >
      <PageContainer title="随访题库" breadcrumb={{ items: [{ title: '患者服务' }, { title: '随访题库' }] }}>
        {!allowed || fatal ? (
          <Result
            status="403"
            title={fatal || '当前岗位没有随访题库菜单权限'}
            extra={<Button onClick={() => window.location.reload()}>重新核对权限</Button>}
          />
        ) : !options ? (
          <Skeleton active />
        ) : (
          <>
            {feedback}
            {tableError && <Alert type="error" showIcon title="查询未完成" description={tableError} />}
            <ProTable<Row>
              key={view}
              actionRef={action}
              formRef={searchForm}
              rowKey="name"
              columns={columns}
              scroll={{ x: 'max-content' }}
              pagination={tableError ? false : { defaultPageSize: 30, showSizeChanger: false }}
              toolbar={{
                menu: {
                  type: 'tab',
                  activeKey: view,
                  items: [
                    { key: 'questions', label: '题目维护' },
                    { key: 'questionnaires', label: '问卷组合' },
                    { key: 'events', label: '操作历史' },
                  ],
                  onChange: (key) => {
                    if (!unavailable) {
                      setView(String(key || 'questions'));
                      setTableError('');
                    }
                  },
                },
              }}
              toolBarRender={() =>
                options.can_author && view !== 'events'
                  ? [
                      <Button
                        key="new"
                        type="primary"
                        disabled={unavailable}
                        onClick={() => edit(view === 'questions' ? 'question' : 'questionnaire')}
                      >
                        {view === 'questions' ? '新增题目' : '新增问卷'}
                      </Button>,
                    ]
                  : []
              }
              request={async (params) => {
                try {
                  const values: Row = {};
                  for (const k of [
                    'search',
                    'company',
                    'department',
                    'diagnosis',
                    'status',
                    'kind',
                    'action',
                  ])
                    if (params[k]) values[k] = params[k];
                  const r = await call('bank_queue', { view, values, page: params.current || 1 });
                  setTableError('');
                  return {
                    data: r.rows.map((row: Row) => ({ ...row, people: r.people })),
                    total: r.total,
                    success: true,
                  };
                } catch (e) {
                  setTableError(e instanceof Error ? e.message : '查询失败，请重新筛选或刷新');
                  return { data: [], total: 0, success: false };
                }
              }}
            />
          </>
        )}

        <Drawer
          title={
            detail?.doctype === E ? '题库操作历史' : detail?.doctype === Q ? '题目版本详情' : '问卷版本详情'
          }
          open={Boolean(detail)}
          width={1050}
          destroyOnHidden
          onClose={() => {
            if (!unavailable) setDetail(undefined);
          }}
          extra={
            <Button disabled={unavailable} onClick={() => detail && doc && load(detail.doctype, doc.name)}>
              刷新原业务
            </Button>
          }
        >
          {feedback}
          {reading ? (
            <Skeleton active />
          ) : (
            current &&
            doc && (
              <>
                {detail?.doctype !== E && (
                  <ProDescriptions
                    column={2}
                    dataSource={doc}
                    columns={[
                      ...fields([
                        ['title', '名称'],
                        ['company', '机构'],
                        ['department', '维护科室'],
                        ['version', '版本'],
                        ['reference', '内容依据'],
                      ]),
                      { title: '状态', dataIndex: 'status', render: () => status(doc.status) },
                      {
                        title: '维护人',
                        dataIndex: 'created_by',
                        render: () => person(doc.created_by, current),
                      },
                      {
                        title: '关联病种',
                        dataIndex: 'diagnoses',
                        render: () => doc.diagnoses?.join('、') || '通用',
                      },
                      {
                        title: '发布人',
                        dataIndex: 'published_by',
                        render: () => person(doc.published_by, current),
                      },
                      ...fields([
                        ['published_at', '发布时间'],
                        ['review_note', '发布依据'],
                        ['retirement_reason', '停用原因'],
                      ]),
                    ]}
                  />
                )}
                {detail?.doctype === E ? (
                  <>
                    <ProDescriptions
                      dataSource={doc}
                      columns={[
                        ...fields([
                          ['title', '原对象名称'],
                          ['company', '机构'],
                          ['department', '维护科室'],
                        ]),
                        {
                          title: '操作',
                          dataIndex: 'action',
                          render: () => eventNames[doc.action] || doc.action,
                        },
                        { title: '操作人', dataIndex: 'actor', render: () => person(doc.actor, current) },
                        ...fields([
                          ['reason', '操作依据'],
                          ['event_time', '操作时间'],
                          ['target_name', '原版本号'],
                        ]),
                      ]}
                    />
                    {current.after.deleted && (
                      <Alert type="success" title="未引用草稿已实际删除，操作历史保留。" />
                    )}
                    <Tabs
                      items={[
                        { key: 'after', label: '操作后', children: <BankSnapshot value={current.after} /> },
                        { key: 'before', label: '操作前', children: <BankSnapshot value={current.before} /> },
                      ]}
                    />
                  </>
                ) : (
                  <>
                    <Space wrap>
                      {current.can_edit && (
                        <Button type="primary" disabled={unavailable} onClick={() => edit(kind, current)}>
                          编辑草稿
                        </Button>
                      )}
                      {options?.can_author && (
                        <Button disabled={unavailable} onClick={() => edit(kind, current, true)}>
                          复制新版本
                        </Button>
                      )}
                      {current.can_publish && (
                        <Button disabled={unavailable} onClick={() => openOperation('publish')}>
                          发布版本
                        </Button>
                      )}
                      {current.can_change && (
                        <Button danger disabled={unavailable} onClick={() => openOperation('retire')}>
                          停用版本
                        </Button>
                      )}
                      {current.can_edit && (
                        <Button danger disabled={unavailable} onClick={() => openOperation('delete')}>
                          删除未引用草稿
                        </Button>
                      )}
                    </Space>
                    {current.definition && <QuestionDetails definition={current.definition} />}
                    {current.items && <QuestionnaireDetails items={current.items} />}
                    {current.can_history && (
                      <ProTable<Row>
                        key={detail?.doctype + doc.name + doc.modified}
                        rowKey="name"
                        headerTitle="版本操作历史"
                        search={false}
                        options={false}
                        onRequestError={fail}
                        pagination={{ defaultPageSize: 30, showSizeChanger: false }}
                        request={async (params) => {
                          const r = await call('bank_history', {
                            doctype: detail?.doctype,
                            name: doc.name,
                            page: params.current || 1,
                          });
                          return {
                            data: r.rows.map((row: Row) => ({ ...row, people: r.people })),
                            total: r.total,
                            success: true,
                          };
                        }}
                        columns={[
                          { title: '时间', dataIndex: 'event_time' },
                          {
                            title: '操作',
                            dataIndex: 'action',
                            render: (_, r) => eventNames[r.action] || r.action,
                          },
                          { title: '操作人', dataIndex: 'actor', render: (_, r) => person(r.actor, r) },
                          { title: '依据', dataIndex: 'reason' },
                          {
                            title: '详情',
                            valueType: 'option',
                            render: (_, r) => (
                              <Button type="link" disabled={unavailable} onClick={() => load(E, r.name)}>
                                查看操作
                              </Button>
                            ),
                          },
                        ]}
                      />
                    )}
                  </>
                )}
              </>
            )
          )}
        </Drawer>

        <DrawerForm<Row>
          key={editor?.openKey || 'closed'}
          name="followupBankEditor"
          initialValues={editor?.initialValues}
          title={`${editor?.copy ? '复制新版本' : editor?.original ? '编辑草稿' : '新增'} · ${editor?.kind === 'question' ? '题目' : '问卷'}`}
          open={Boolean(editor)}
          onOpenChange={(open) => {
            if (!open) closeEditor();
          }}
          width={1000}
          drawerProps={{ destroyOnHidden: true, maskClosable: false }}
          disabled={commands.busy || Boolean(commands.pending)}
          onValuesChange={() => setDirty(true)}
          submitter={{
            searchConfig: { submitText: '保存草稿' },
            submitButtonProps: { loading: commands.busy, disabled: Boolean(commands.pending) },
            resetButtonProps: { disabled: commands.busy || Boolean(commands.pending) },
          }}
          onFinish={async (values) => {
            if (!editor) return false;
            const original = editor.original?.[editor.kind];
            const data: Row = { diagnoses: values.diagnoses || [], reference: values.reference };
            if (editor.kind === 'question') data.definition = questionForAPI(values, false);
            else
              Object.assign(data, {
                title: values.title,
                items: (values.items || []).map((r: Row) => ({
                  question: r.question,
                  required: Boolean(r.required),
                })),
              });
            const update = original && !editor.copy;
            if (update) Object.assign(data, { name: original.name, expected_modified: original.modified });
            else
              Object.assign(data, {
                company: values.company,
                department: values.department,
                ...(editor.copy ? { copy_from: original.name } : {}),
              });
            await commands.execute(`${update ? 'update' : 'create'}_${editor.kind}`, data, applied);
            return false;
          }}
        >
          {feedback}
          <ProFormSelect
            name="company"
            label="机构"
            rules={required}
            disabled={Boolean(editor?.original)}
            options={(options?.companies || []).map((r: Row) => ({ label: r.name, value: r.name }))}
          />
          <ProFormSelect
            name="department"
            label="维护科室"
            rules={required}
            disabled={Boolean(editor?.original)}
            options={(options?.departments || []).map((r: Row) => ({ label: r.name, value: r.name }))}
          />
          <ProFormSelect
            name="diagnoses"
            label="关联病种"
            mode="multiple"
            disabled={!options?.diagnosis_available}
            debounceTime={300}
            fieldProps={{ showSearch: true, filterOption: false }}
            request={async ({ keyWords }) =>
              (await call('bank_options', { entity: 'diagnosis', search: keyWords || '' })).options
            }
          />
          {editor?.kind === 'question' ? (
            <QuestionFields />
          ) : (
            <>
              <ProFormText name="title" label="问卷名称" rules={required} width="xl" />
              <ProFormDependency name={['company', 'department']}>
                {({ company, department }) => (
                  <ProFormList
                    name="items"
                    label="问卷题目"
                    min={1}
                    max={40}
                    creatorRecord={{ required: false }}
                    creatorButtonProps={{ creatorButtonText: '增加题目' }}
                  >
                    <ProFormSelect
                      name="question"
                      label="题目版本"
                      rules={required}
                      width="xl"
                      params={{ company, department }}
                      debounceTime={300}
                      fieldProps={{
                        showSearch: true,
                        filterOption: false,
                        disabled: !company || !department,
                      }}
                      request={async ({ keyWords }) => {
                        const r = await call('bank_options', {
                          company,
                          department,
                          entity: 'question',
                          search: keyWords || '',
                        });
                        const selected = (editor?.original?.items || []).filter(
                          (q: Row) => !r.options.some((v: Row) => v.value === q.question),
                        );
                        return [
                          ...r.options,
                          ...selected.map((q: Row) => ({
                            value: q.question,
                            label: q.definition.label + '（原使用版本）',
                          })),
                        ];
                      }}
                    />
                    <ProFormSwitch name="required" label="本问卷必答" />
                  </ProFormList>
                )}
              </ProFormDependency>
              <Alert
                type="info"
                title="问卷仅引用已发布题目；保存时保留题目快照，并合并所选题目的关联病种。"
              />
            </>
          )}
          <ProFormTextArea name="reference" label="内容依据与用途" rules={required} width="xl" />
        </DrawerForm>

        <ModalForm<Row>
          key={operation ? `${operation.kind}-${operation.name}-${operation.action}` : 'closed'}
          name="followupBankOperation"
          title={
            operation?.action === 'publish'
              ? '发布版本'
              : operation?.action === 'retire'
                ? '停用版本'
                : '删除未引用草稿'
          }
          open={Boolean(operation)}
          onOpenChange={(open) => {
            if (!open && !commands.busy && !commands.pending) setOperation(undefined);
          }}
          modalProps={{ destroyOnHidden: true, maskClosable: false }}
          disabled={commands.busy || Boolean(commands.pending)}
          submitter={{
            submitButtonProps: { loading: commands.busy, disabled: Boolean(commands.pending) },
            resetButtonProps: { disabled: commands.busy || Boolean(commands.pending) },
          }}
          onFinish={async (values) => {
            if (!operation) return false;
            const deleting = operation.action === 'delete';
            const data = {
              name: operation.name,
              expected_modified: operation.expected_modified,
              reason: values.reason,
              ...(!deleting ? { action: operation.action } : {}),
            };
            return commands.execute(`${deleting ? 'delete' : 'change'}_${operation.kind}`, data, applied);
          }}
        >
          {feedback}
          <Alert
            type="info"
            title={
              operation?.action === 'delete'
                ? '只删除未被引用的草稿；发布及已引用版本请使用停用，历史不会删除。'
                : operation?.action === 'publish'
                  ? '发布后冻结此版本内容；后续修改请复制新版本。'
                  : '停用阻止新的引用，既有计划及归档内容保留原始版本。'
            }
          />
          <ProFormTextArea name="reason" label="本次依据 / 原因" rules={required} />
          <ProFormCheckbox name="confirmed" rules={confirmed}>
            已核对版本、范围及本次操作影响
          </ProFormCheckbox>
        </ModalForm>
      </PageContainer>
    </ProLayout>
  );
}

function QuestionDetails({ definition: q }: { definition: Row }) {
  return (
    <ProDescriptions
      column={2}
      dataSource={q}
      columns={[
        { title: '问题内容', dataIndex: 'label' },
        { title: '题型', dataIndex: 'kind', render: () => (questionKinds as Row)[q.kind] },
        { title: '必答', dataIndex: 'required', render: () => (q.required ? '是' : '否') },
        { title: '选项', dataIndex: 'choices', render: () => q.choices.join('、') || '—' },
        ...(q.scale
          ? fields([
              ['minimum', '最低分'],
              ['maximum', '最高分'],
              ['step', '步长'],
              ['unit', '单位'],
              ['lower_label', '最低分含义'],
              ['upper_label', '最高分含义'],
            ]).map((c) => ({ ...c, render: () => q.scale[c.dataIndex] }))
          : []),
      ]}
    />
  );
}

function BankSnapshot({ value }: { value: Row }) {
  if (!Object.keys(value).length) return <Empty description="创建前没有旧版本内容" />;
  if (value.deleted) return <Alert type="info" title="草稿已删除" description={value.title} />;
  return (
    <>
      <ProDescriptions
        dataSource={value}
        columns={[
          ...fields([
            ['title', '名称'],
            ['company', '机构'],
            ['department', '维护科室'],
            ['version', '版本'],
            ['reference', '内容依据'],
          ]),
          { title: '状态', dataIndex: 'status', render: () => status(value.status) },
          { title: '关联病种', dataIndex: 'diagnoses', render: () => value.diagnoses?.join('、') || '通用' },
        ]}
      />
      {value.definition && <QuestionDetails definition={value.definition} />}
      {value.items && <QuestionnaireDetails items={value.items} />}
    </>
  );
}

function QuestionnaireDetails({ items }: { items: Row[] }) {
  return (
    <ProTable<Row>
      rowKey="question"
      headerTitle="本版问卷题目"
      dataSource={items}
      search={false}
      options={false}
      pagination={false}
      columns={[
        { title: '顺序', valueType: 'index' },
        { title: '问题内容', render: (_, r) => (r.definition || r.snapshot).label },
        { title: '题型', render: (_, r) => (questionKinds as Row)[(r.definition || r.snapshot).kind] },
        { title: '必答', dataIndex: 'required', render: (_, r) => (r.required ? '是' : '否') },
        {
          title: '选项 / 评分',
          render: (_, r) => {
            const q = r.definition || r.snapshot;
            return q.scale
              ? `${q.scale.minimum} 至 ${q.scale.maximum} ${q.scale.unit} · 步长 ${q.scale.step}`
              : q.choices.join('、') || '—';
          },
        },
      ]}
    />
  );
}

export default function FollowupBankCenter() {
  return (
    <App>
      <BankWorkspace />
    </App>
  );
}
