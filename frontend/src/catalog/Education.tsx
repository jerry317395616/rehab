import { PlusOutlined, SendOutlined } from '@ant-design/icons';
import {
  type ActionType,
  ModalForm,
  type ProColumns,
  ProDescriptions,
  ProFormCheckbox,
  ProFormTextArea,
  ProTable,
} from '@ant-design/pro-components';
import { Alert, App, Button, Drawer, Form, Result, Select, Space, Tabs, Tag } from 'antd';
import { useEffect, useRef, useState } from 'react';
import { ApiError, api, newRequestID } from '../services/api';
import type { Row } from '../services/types';
import { KnowledgeCatalog } from './Knowledge';
import { KnowledgeBody } from './KnowledgeBody';

export const educationStates: Record<string, string> = {
  Draft: '草稿',
  Available: '已发送，待查阅',
  Opened: '已打开',
  Acknowledged: '已确认收到',
  Withdrawn: '已撤回',
  Deleted: '已删除（保留历史）',
};
const eventNames: Record<string, string> = {
  created: '建立草稿',
  edited: '修改草稿',
  sent: '发送到患者服务',
  opened: '首次打开',
  acknowledged: '确认收到',
  withdraw: '撤回发送',
  delete: '删除草稿',
};
const required = [{ required: true, message: '请填写或选择' }];
const confirm = [
  {
    validator: (_: unknown, value: boolean) =>
      value ? Promise.resolve() : Promise.reject(new Error('请核对并勾选确认')),
  },
];
const call = <T = Row>(method: string, args: Row = {}, write = false) =>
  api<T>(`education_api.${method}`, args, write);

function Assignments() {
  const { message } = App.useApp();
  const action = useRef<ActionType>(undefined);
  const [options, setOptions] = useState<Row>({});
  const [detail, setDetail] = useState<Row>();
  const [edit, setEdit] = useState<Row>();
  const [operation, setOperation] = useState<string>();
  const [directory, setDirectory] = useState<Row>({ recipients: [], articles: [] });
  const [busy, setBusy] = useState(false);
  const [revoked, setRevoked] = useState(false);
  const [company, setCompany] = useState<string>();
  const [patientSearch, setPatientSearch] = useState('');
  const [articleSearch, setArticleSearch] = useState('');
  const [articleCategory, setArticleCategory] = useState('');
  const [articleImpairment, setArticleImpairment] = useState('');
  const personSequence = useRef(0);
  const articleSequence = useRef(0);
  const [form] = Form.useForm();
  const [opForm] = Form.useForm();
  const row = detail?.record;
  const fail = (error: unknown) => {
    if (error instanceof ApiError && error.status === 403) {
      setDetail(undefined);
      setEdit(undefined);
      setOperation(undefined);
      setDirectory({ recipients: [], articles: [] });
      setRevoked(true);
    }
    message.error(error instanceof Error ? error.message : '操作未完成');
  };
  useEffect(() => {
    let active = true;
    call('get_options')
      .then((value) => {
        if (active) setOptions(value);
      })
      .catch((error) => {
        if (active) message.error(error instanceof Error ? error.message : '目录读取失败');
      });
    return () => {
      active = false;
    };
  }, [message]);
  useEffect(() => {
    const clear = () => {
      setDetail(undefined);
      setEdit(undefined);
      setOperation(undefined);
      setDirectory({ recipients: [], articles: [] });
      setRevoked(true);
    };
    window.addEventListener('rehab-authority-changed', clear);
    return () => window.removeEventListener('rehab-authority-changed', clear);
  }, []);
  const run = async (work: () => Promise<void>) => {
    if (busy) return false;
    setBusy(true);
    try {
      await work();
      return true;
    } catch (error) {
      fail(error);
      return false;
    } finally {
      setBusy(false);
    }
  };
  const loadPeople = async (value: string, search = '', page = 1, append = false) => {
    const sequence = ++personSequence.current;
    try {
      const next = await call('get_options', { company: value, search, page });
      if (sequence === personSequence.current)
        setDirectory((previous) => ({
          ...previous,
          recipients: append ? [...previous.recipients, ...next.recipients] : next.recipients,
          people_page: page,
          people_more: next.has_more,
        }));
    } catch (error) {
      fail(error);
    }
  };
  const loadArticles = async (
    value: string,
    search = '',
    page = 1,
    append = false,
    category = articleCategory,
    impairment = articleImpairment,
  ) => {
    const sequence = ++articleSequence.current;
    try {
      const next = await call('get_articles', { company: value, search, page, category, impairment });
      if (sequence === articleSequence.current)
        setDirectory((previous) => ({
          ...previous,
          articles: append ? [...previous.articles, ...next.articles] : next.articles,
          article_page: page,
          article_more: next.has_more,
          categories: next.categories,
          impairments: next.impairments,
        }));
    } catch (error) {
      fail(error);
    }
  };
  const open = (value: Row) =>
    run(async () => {
      setDetail(await call('get_assignment', { name: value.name }));
    });
  const begin = (batch = false) => {
    form.resetFields();
    setCompany(undefined);
    setDirectory({ recipients: [], articles: [] });
    setPatientSearch('');
    setArticleSearch('');
    setArticleCategory('');
    setArticleImpairment('');
    setEdit({ batch, request_id: newRequestID() });
  };
  const columns: ProColumns<Row>[] = [
    { title: '患者 / 资料检索', dataIndex: 'search', hideInTable: true },
    { title: '患者', dataIndex: 'patient_name', search: false },
    { title: '宣教资料', dataIndex: 'title', search: false, ellipsis: true },
    { title: '分类', dataIndex: 'category', search: false },
    {
      title: '机构',
      dataIndex: 'company',
      valueType: 'select',
      fieldProps: {
        options: (options.companies || []).map((item: Row) => ({ value: item.name, label: item.name })),
      },
    },
    {
      title: '状态',
      dataIndex: 'status',
      valueEnum: Object.fromEntries(
        Object.entries(educationStates).map(([value, text]) => [value, { text }]),
      ),
      render: (_, record) => <Tag>{educationStates[record.receipt_state]}</Tag>,
    },
    { title: '发送时间', dataIndex: 'sent_at', valueType: 'dateTime', search: false },
    { title: '首次打开', dataIndex: 'opened_at', valueType: 'dateTime', search: false },
    { title: '确认收到', dataIndex: 'acknowledged_at', valueType: 'dateTime', search: false },
    {
      title: '操作',
      valueType: 'option',
      render: (_, record) => [
        <Button key="view" type="link" loading={busy} onClick={() => void open(record)}>
          查看
        </Button>,
      ],
    },
  ];
  if (revoked)
    return (
      <Result
        status="403"
        title="当前宣教权限已变化，内容已清除"
        extra={<Button onClick={() => window.location.reload()}>重新核对权限</Button>}
      />
    );
  return (
    <>
      <ProTable<Row>
        actionRef={action}
        form={{ name: 'education_assignment_query' }}
        rowKey="name"
        columns={columns}
        search={{ defaultCollapsed: false }}
        pagination={{ pageSize: 20, showSizeChanger: false }}
        request={async (params) => {
          try {
            const value = await call('get_queue', {
              company: params.company,
              search: params.search,
              status: params.status,
              page: params.current || 1,
            });
            return { data: value.rows, total: value.total, success: true };
          } catch (error) {
            fail(error);
            return { data: [], total: 0, success: false };
          }
        }}
        toolBarRender={() => [
          <Button
            key="new"
            type="primary"
            icon={<PlusOutlined />}
            disabled={!options.can_create || busy}
            onClick={() => begin()}
          >
            新建患者宣教
          </Button>,
          <Button
            key="batch"
            icon={<SendOutlined />}
            disabled={!options.can_create || busy}
            onClick={() => begin(true)}
          >
            批量创建并发送
          </Button>,
        ]}
      />
      <Drawer
        closable={!busy}
        maskClosable={!busy}
        keyboard={!busy}
        title={row?.title || '患者宣教'}
        open={Boolean(detail)}
        width="80%"
        destroyOnHidden
        onClose={() => {
          if (!busy) setDetail(undefined);
        }}
        extra={
          <Space wrap>
            {detail?.can_edit && (
              <>
                <Button
                  disabled={busy}
                  onClick={() => {
                    form.resetFields();
                    form.setFieldsValue({
                      company: row.company,
                      access_name: row.access,
                      article: row.article,
                      staff_note: row.staff_note,
                    });
                    setCompany(row.company);
                    setArticleCategory('');
                    setArticleImpairment('');
                    setDirectory({
                      recipients: [{ name: row.access, patient_name: row.patient_name }],
                      articles: [{ name: row.article, title: row.title }],
                    });
                    setEdit({ record: row, request_id: newRequestID() });
                    void loadArticles(row.company, '', 1, false, '', '');
                  }}
                >
                  编辑草稿
                </Button>
                <Button
                  type="primary"
                  disabled={busy}
                  onClick={() => {
                    opForm.resetFields();
                    setOperation('send');
                  }}
                >
                  发送到患者服务
                </Button>
                <Button
                  danger
                  disabled={busy}
                  onClick={() => {
                    opForm.resetFields();
                    setOperation('delete');
                  }}
                >
                  删除草稿
                </Button>
              </>
            )}
            {detail?.can_withdraw && (
              <Button
                danger
                disabled={busy}
                onClick={() => {
                  opForm.resetFields();
                  setOperation('withdraw');
                }}
              >
                撤回发送
              </Button>
            )}
          </Space>
        }
      >
        {row && (
          <Tabs
            defaultActiveKey="body"
            items={[
              {
                key: 'body',
                label: '资料与回执',
                children: (
                  <>
                    {!detail?.publication_current && (
                      <Alert
                        type="warning"
                        showIcon
                        title="原资料已停止有效发布，患者入口停止展示正文；本页保留原发送历史。"
                      />
                    )}
                    <ProDescriptions
                      column={3}
                      dataSource={row}
                      columns={[
                        { title: '患者', dataIndex: 'patient_name' },
                        { title: '机构', dataIndex: 'company' },
                        { title: '状态', render: () => educationStates[row.receipt_state] },
                        {
                          title: '建立人',
                          render: () => detail?.people?.[row.created_by] || '姓名未授权或尚未登记',
                        },
                        {
                          title: '发送人',
                          render: () =>
                            row.sent_by
                              ? detail?.people?.[row.sent_by] || '姓名未授权或尚未登记'
                              : '尚未发送',
                        },
                        { title: '发送时间', dataIndex: 'sent_at', valueType: 'dateTime' },
                        { title: '首次打开', dataIndex: 'opened_at', valueType: 'dateTime' },
                        { title: '确认收到', dataIndex: 'acknowledged_at', valueType: 'dateTime' },
                        { title: '患者可见说明', dataIndex: 'staff_note', span: 3 },
                      ]}
                    />
                    <KnowledgeBody content={detail.content} media={detail.media} />
                  </>
                ),
              },
              {
                key: 'history',
                label: '操作历史',
                children: (
                  <ProTable<Row>
                    rowKey="name"
                    search={false}
                    params={{ name: row.name, revision: row.modified }}
                    pagination={{ pageSize: 50, showSizeChanger: false }}
                    request={async (params) => {
                      try {
                        const value = await call('get_history', {
                          name: row.name,
                          page: params.current || 1,
                        });
                        return {
                          data: value.events.map((item: Row) => ({
                            ...item,
                            actor_name: value.people[item.actor] || '姓名未授权或尚未登记',
                          })),
                          total: value.total,
                          success: true,
                        };
                      } catch (error) {
                        fail(error);
                        return { data: [], total: 0, success: false };
                      }
                    }}
                    columns={[
                      { title: '时间', dataIndex: 'event_time', valueType: 'dateTime' },
                      { title: '操作人', dataIndex: 'actor_name' },
                      {
                        title: '操作',
                        dataIndex: 'action',
                        render: (_, item) => eventNames[item.action] || item.action,
                      },
                      { title: '说明', dataIndex: 'reason' },
                    ]}
                  />
                ),
              },
            ]}
          />
        )}
      </Drawer>
      {edit && (
        <ModalForm
          name="education_editor"
          title={edit.batch ? '批量创建并发送' : edit.record ? '编辑宣教草稿' : '新建患者宣教'}
          form={form}
          open
          modalProps={{ destroyOnHidden: true, maskClosable: false, closable: !busy, keyboard: !busy }}
          onOpenChange={(value) => {
            if (!value && !busy) setEdit(undefined);
          }}
          submitter={{
            searchConfig: { submitText: edit.batch ? '确认批量发送' : '保存宣教草稿' },
            submitButtonProps: { loading: busy },
            resetButtonProps: { disabled: busy },
          }}
          onFinish={async (values) =>
            run(async () => {
              if (edit.batch) {
                const value = await call(
                  'batch_send',
                  {
                    accesses: values.accesses,
                    article: values.article,
                    staff_note: values.staff_note,
                    request_id: edit.request_id,
                    confirmed: values.confirmed,
                  },
                  true,
                );
                message.success(`已在 ${value.count} 位患者的服务入口发布，等待本人查看`);
              } else {
                const value = edit.record
                  ? await call(
                      'update_assignment',
                      {
                        name: edit.record.name,
                        expected_modified: edit.record.modified,
                        article: values.article,
                        staff_note: values.staff_note,
                      },
                      true,
                    )
                  : await call(
                      'create_assignment',
                      {
                        access_name: values.access_name,
                        article: values.article,
                        staff_note: values.staff_note,
                        request_id: edit.request_id,
                      },
                      true,
                    );
                setDetail(value);
                message.success('患者宣教草稿已保存，尚未发送');
              }
              setEdit(undefined);
              action.current?.reload();
            })
          }
        >
          <Form.Item name="company" label="机构" rules={required}>
            <Select
              disabled={Boolean(edit.record)}
              options={(options.companies || []).map((item: Row) => ({ value: item.name, label: item.name }))}
              onChange={(value) => {
                setCompany(value);
                setArticleCategory('');
                setArticleImpairment('');
                form.setFieldsValue({
                  access_name: undefined,
                  accesses: [],
                  article: undefined,
                  source_category: undefined,
                  source_impairment: undefined,
                });
                setDirectory({ recipients: [], articles: [] });
                void loadPeople(value);
                void loadArticles(value, '', 1, false, '', '');
              }}
            />
          </Form.Item>
          <Form.Item
            name={edit.batch ? 'accesses' : 'access_name'}
            label={edit.batch ? '患者（最多20位）' : '患者'}
            rules={required}
          >
            <Select
              mode={edit.batch ? 'multiple' : undefined}
              disabled={!company || Boolean(edit.record)}
              showSearch={{
                filterOption: false,
                onSearch: (value) => {
                  setPatientSearch(value);
                  if (company) void loadPeople(company, value);
                },
              }}
              options={directory.recipients.map((item: Row) => ({
                value: item.name,
                label: `${item.patient_name}${item.ready === false ? ' · 服务状态待核对' : ''}`,
                disabled: edit.batch && !item.ready,
              }))}
              onPopupScroll={(event) => {
                const target = event.target as HTMLElement;
                if (
                  company &&
                  directory.people_more &&
                  target.scrollTop + target.offsetHeight >= target.scrollHeight - 20
                )
                  void loadPeople(company, patientSearch, (directory.people_page || 1) + 1, true);
              }}
            />
          </Form.Item>
          <Form.Item name="source_category" label="病种 / 主题分类（可选）">
            <Select
              allowClear
              disabled={!company}
              options={(directory.categories || []).map((value: string) => ({ value, label: value }))}
              onChange={(value) => {
                setArticleCategory(value || '');
                form.setFieldValue('article', undefined);
                if (company)
                  void loadArticles(company, articleSearch, 1, false, value || '', articleImpairment);
              }}
            />
          </Form.Item>
          <Form.Item name="source_impairment" label="功能障碍分类（可选）">
            <Select
              allowClear
              disabled={!company}
              options={(directory.impairments || []).map((value: string) => ({ value, label: value }))}
              onChange={(value) => {
                setArticleImpairment(value || '');
                form.setFieldValue('article', undefined);
                if (company)
                  void loadArticles(company, articleSearch, 1, false, articleCategory, value || '');
              }}
            />
          </Form.Item>
          <Form.Item name="article" label="已审核的宣教资料" rules={required}>
            <Select
              disabled={!company}
              showSearch={{
                filterOption: false,
                onSearch: (value) => {
                  setArticleSearch(value);
                  if (company) void loadArticles(company, value);
                },
              }}
              options={directory.articles.map((item: Row) => ({ value: item.name, label: item.title }))}
              onPopupScroll={(event) => {
                const target = event.target as HTMLElement;
                if (
                  company &&
                  directory.article_more &&
                  target.scrollTop + target.offsetHeight >= target.scrollHeight - 20
                )
                  void loadArticles(company, articleSearch, (directory.article_page || 1) + 1, true);
              }}
            />
          </Form.Item>
          <ProFormTextArea
            name="staff_note"
            label="患者可见的发送说明"
            rules={required}
            fieldProps={{ maxLength: 1000 }}
          />
          {edit.batch && (
            <ProFormCheckbox name="confirmed" rules={confirm}>
              已核对所选患者、资料内容及本人宣教服务状态
            </ProFormCheckbox>
          )}
        </ModalForm>
      )}
      {operation && row && (
        <ModalForm
          name="education_operation"
          title={operation === 'send' ? '发送到患者服务' : operation === 'delete' ? '删除草稿' : '撤回发送'}
          form={opForm}
          open
          modalProps={{ destroyOnHidden: true, maskClosable: false, closable: !busy, keyboard: !busy }}
          onOpenChange={(value) => {
            if (!value && !busy) setOperation(undefined);
          }}
          submitter={{
            resetButtonProps: { disabled: busy },
            submitButtonProps: { loading: busy, disabled: operation === 'send' && !detail?.can_send },
          }}
          onFinish={async (values) =>
            run(async () => {
              const value = await call(
                'change_assignment',
                {
                  name: row.name,
                  expected_modified: row.modified,
                  action: operation,
                  reason: values.reason,
                  confirmed: values.confirmed,
                },
                true,
              );
              setDetail(value);
              setOperation(undefined);
              action.current?.reload();
              message.success(
                operation === 'send' ? '已在患者服务入口发布，等待本人查看' : '办理已保存，历史持续保留',
              );
            })
          }
        >
          {operation === 'send' && !detail?.can_send && (
            <Alert
              type="warning"
              showIcon
              title={detail?.send_reason || '请先核对资料发布及患者本人服务状态。'}
            />
          )}
          {operation === 'send' && (
            <ProFormCheckbox name="confirmed" rules={confirm}>
              已核对患者、宣教资料及患者可见说明
            </ProFormCheckbox>
          )}
          <ProFormTextArea name="reason" label="办理说明" rules={required} fieldProps={{ maxLength: 1000 }} />
        </ModalForm>
      )}
    </>
  );
}

export function EducationWorkspace() {
  return (
    <Tabs
      defaultActiveKey="library"
      items={[
        { key: 'library', label: '宣教资料库', children: <KnowledgeCatalog audience="Education" /> },
        { key: 'patients', label: '患者宣教与回执', children: <Assignments /> },
      ]}
    />
  );
}
