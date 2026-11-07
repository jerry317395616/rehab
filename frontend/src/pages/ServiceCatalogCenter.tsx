import {
  type ActionType,
  ModalForm,
  PageContainer,
  type ProColumns,
  ProDescriptions,
  ProFormDatePicker,
  ProFormText,
  ProFormTextArea,
  ProLayout,
  ProTable,
} from '@ant-design/pro-components';
import { history, useLocation, useModel } from '@umijs/max';
import { Alert, App, Button, Drawer, Form, Result, Skeleton, Space, Tabs, Tag, Typography } from 'antd';
import { useRef, useState } from 'react';
import { EducationWorkspace } from '../catalog/Education';
import { KnowledgeCatalog } from '../catalog/Knowledge';
import { ProtocolCatalog } from '../catalog/Protocols';
import { navigation, navigationHref } from '../components/navigation';
import { api } from '../services/api';
import type { Bootstrap, Row } from '../services/types';

const required = [{ required: true, message: '请填写' }];
const states: Record<string, string> = {
  Draft: '草稿',
  Active: '进行中',
  Closed: '已结束',
  'In Review': '待审核',
  Published: '已发布',
  Superseded: '已替代',
  Withdrawn: '已撤回',
  Deleted: '已移除',
  Discarded: '已废弃',
};
const definitions: Record<string, Row> = {
  '/rehab/06/02': {
    title: '家庭训练',
    group: '患者服务',
    permission: '/desk/rehab-menu-guide/v3-06-02',
    endpoint: 'patient_home_api',
    list: 'queue',
    key: 'rows',
    detail: 'get_plan',
    record: 'plan',
  },
  '/rehab/06/03': {
    title: '宣教管理',
    group: '患者服务',
    permission: '/desk/rehab-menu-guide/v3-06-03',
    endpoint: 'knowledge_api',
    list: 'get_catalog',
    key: 'articles',
    detail: 'get_article',
    record: 'article',
  },
  '/rehab/11/02': {
    title: '诊疗模板',
    group: '知识与模板',
    permission: '/desk/rehab-menu-guide/v3-11-02',
    endpoint: 'protocol_api',
    list: 'get_catalog',
    key: 'protocols',
    detail: 'get_protocol',
    record: 'protocol',
  },
  '/rehab/11/03': {
    title: '专业知识库',
    group: '知识与模板',
    permission: '/desk/rehab-knowledge',
    page: 'rehab-knowledge',
    record: 'article',
    audience: 'Professional',
  },
};

function Workspace() {
  const { initialState, loading, error } = useModel('@@initialState');
  const location = useLocation();
  const pathname = `/rehab${location.pathname.replace(/^\/rehab/, '').replace(/\/$/, '')}`;
  const definition = definitions[pathname] || {};
  const boot = initialState as Bootstrap;
  const { message } = App.useApp();
  const action = useRef<ActionType>(undefined);
  const [detail, setDetail] = useState<Row>();
  const [editor, setEditor] = useState<Row>();
  const [busy, setBusy] = useState(false);
  const [form] = Form.useForm();
  const home = definition?.record === 'plan';
  const education = definition?.record === 'article';
  const protocol = definition?.record === 'protocol';
  const availableStates = home
    ? ['Draft', 'Active', 'Closed']
    : ['Draft', 'In Review', 'Published', 'Superseded', 'Withdrawn', education ? 'Discarded' : 'Deleted'];
  const call = (method: string, args: Row = {}, write = false) =>
    api<Row>(`${definition.endpoint}.${method}`, args, write);
  const notice = (error: unknown) =>
    message.error(error instanceof Error ? error.message : '操作未完成，请重试');
  if (!boot)
    return error && !loading ? (
      <Result
        status="error"
        title="工作区加载失败"
        extra={<Button onClick={() => window.location.reload()}>重新加载</Button>}
      />
    ) : (
      <Skeleton active />
    );
  const allowed =
    Boolean(definition.permission) &&
    boot.capabilities.desk_pages?.includes(definition.page || 'rehab-menu-guide') &&
    (!boot.capabilities.visible_desk_paths ||
      boot.capabilities.visible_desk_paths.includes(definition.permission));
  const record = detail?.[definition?.record];
  const loadDetail = async (row: Row) => {
    if (busy) {
      message.info('正在处理，请稍候');
      return;
    }
    setBusy(true);
    try {
      setDetail(await call(definition.detail, { name: row.name }, home));
    } catch (error) {
      notice(error);
    } finally {
      setBusy(false);
    }
  };
  const edit = (value: Row) => {
    form.resetFields();
    form.setFieldsValue(home ? value.plan : value.content);
    setEditor(value);
  };
  const columns: ProColumns<Row>[] = [
    { title: home ? '计划名称' : '名称', dataIndex: 'title', ellipsis: true },
    ...(home
      ? [
          { title: '患者', dataIndex: 'patient_name', search: false },
          { title: '就诊标识', dataIndex: 'encounter_key', search: false, ellipsis: true },
        ]
      : [
          { title: '分类', dataIndex: 'category', search: false },
          { title: '版本', dataIndex: 'version', search: false },
        ]),
    { title: '机构', dataIndex: 'company', search: false, ellipsis: true },
    {
      title: '状态',
      dataIndex: 'status',
      valueType: 'select',
      valueEnum: Object.fromEntries(availableStates.map((key) => [key, { text: states[key] }])),
    },
    {
      title: home ? '开始日期' : '复审日期',
      dataIndex: home ? 'starts_on' : 'review_due_on',
      valueType: 'date',
      search: false,
    },
    {
      title: '操作',
      valueType: 'option',
      render: (_, row) => [
        <Button key="detail" type="link" loading={busy} onClick={() => loadDetail(row)}>
          查看
        </Button>,
      ],
    },
  ];
  return (
    <ProLayout
      title="康复诊疗平台"
      logo="/assets/rehab/images/rehab.svg"
      layout="mix"
      route={{ routes: navigation(boot) }}
      location={{ pathname: location.pathname.replace(/^\/rehab/, '') }}
      menuItemRender={(item, dom) => (
        <a
          href={navigationHref(item.path || '/')}
          onClick={(event) => {
            event.preventDefault();
            const target = navigationHref(item.path || '/');
            if (target.startsWith('/desk/')) window.location.assign(target);
            else history.push(target.replace(/^\/rehab/, ''));
          }}
        >
          {dom}
        </a>
      )}
      avatarProps={{ title: boot.full_name }}
    >
      <PageContainer
        title={definition?.title}
        breadcrumb={{ items: [{ title: definition?.group }, { title: definition?.title }] }}
      >
        {!allowed ? (
          <Result status="403" title="当前岗位无此菜单权限" />
        ) : protocol ? (
          <ProtocolCatalog />
        ) : education ? (
          definition.audience === 'Professional' ? (
            <KnowledgeCatalog key={pathname} audience="Professional" />
          ) : (
            <EducationWorkspace />
          )
        ) : (
          <>
            <Alert
              type="info"
              showIcon
              title={
                home
                  ? '训练计划按患者及本次就诊授权读取；确认、反馈与结束保留操作历史。'
                  : education
                    ? '宣教草稿须经独立审核，未发布资料不会公开给患者。'
                    : '模板草稿与发布版本分开管理；使用模板不会绕过医嘱审核或签章。'
              }
            />
            <ProTable<Row>
              key={location.pathname}
              actionRef={action}
              rowKey="name"
              columns={columns}
              pagination={{ defaultPageSize: 20, showSizeChanger: true }}
              search={{ defaultCollapsed: false }}
              request={async (params) => {
                try {
                  const rows: Row[] = [];
                  let expected: number | undefined;
                  for (let page = 1; page <= 100; page++) {
                    const value = await call(
                      definition.list,
                      {
                        search: params.title || '',
                        status: params.status || '',
                        ...(education ? { audience: 'Education' } : {}),
                        page,
                      },
                      education,
                    );
                    if (expected !== undefined && value.total !== undefined && expected !== value.total)
                      throw new Error('列表已变化，请刷新后重试');
                    expected = value.total;
                    rows.push(...(value[definition.key] || []));
                    if (new Set(rows.map((row) => row.name)).size !== rows.length)
                      throw new Error('列表顺序已变化，请刷新');
                    if (!value.has_more)
                      return {
                        data: rows.slice(
                          ((params.current || 1) - 1) * (params.pageSize || 20),
                          (params.current || 1) * (params.pageSize || 20),
                        ),
                        total: rows.length,
                        success: true,
                      };
                  }
                  throw new Error('记录超过完整查询范围，请缩小检索条件');
                } catch (error) {
                  notice(error);
                  return { data: [], total: 0, success: false };
                }
              }}
            />
          </>
        )}
        <Drawer
          open={Boolean(detail)}
          width={960}
          title={`${definition.title}详情`}
          onClose={() => setDetail(undefined)}
          extra={
            <Space>
              {detail?.can_edit && (
                <Button type="primary" onClick={() => edit(detail)}>
                  编辑草稿
                </Button>
              )}
              {!home && record && (
                <Button
                  onClick={() =>
                    window.location.assign(
                      `/desk/${education ? 'rehab-knowledge/article' : 'rehab-protocols/detail'}/${encodeURIComponent(record.name)}`,
                    )
                  }
                >
                  完整编辑与审核
                </Button>
              )}
              {home && record && (
                <Button
                  onClick={() =>
                    window.location.assign(
                      `/desk/rehab-patients/${encodeURIComponent(record.patient)}?plan=${encodeURIComponent(record.name)}`,
                    )
                  }
                >
                  患者档案与反馈
                </Button>
              )}
            </Space>
          }
        >
          {record && (
            <>
              <ProDescriptions
                column={2}
                dataSource={record}
                columns={[
                  { title: '名称', dataIndex: 'title', span: 2 },
                  { title: '编号', dataIndex: 'name' },
                  {
                    title: '状态',
                    dataIndex: 'status',
                    render: (_, r) => <Tag>{states[r.status] || r.status}</Tag>,
                  },
                  { title: '机构', dataIndex: 'company' },
                  { title: home ? '患者编号' : '版本', dataIndex: home ? 'patient' : 'version' },
                  { title: '更新时间', dataIndex: 'modified' },
                ]}
              />
              {home ? (
                <Tabs
                  items={[
                    {
                      key: 'content',
                      label: '训练计划',
                      children: (
                        <ProDescriptions
                          column={1}
                          dataSource={record}
                          columns={['instructions', 'frequency', 'precautions', 'starts_on', 'ends_on'].map(
                            (key, index) => ({
                              title: ['训练内容', '频次', '注意事项', '开始日期', '结束日期'][index],
                              dataIndex: key,
                            }),
                          )}
                        />
                      ),
                    },
                    {
                      key: 'records',
                      label: '训练反馈',
                      children: (
                        <ProTable
                          rowKey="name"
                          search={false}
                          options={false}
                          dataSource={detail.records || []}
                          columns={[
                            { title: '时间', dataIndex: 'reported_at' },
                            { title: '来源', dataIndex: 'reporter' },
                            { title: '反馈内容', dataIndex: 'report' },
                            { title: '不适情况', dataIndex: 'adverse_event' },
                          ]}
                        />
                      ),
                    },
                    {
                      key: 'history',
                      label: '操作历史',
                      children: (
                        <ProTable
                          rowKey={(_, i) => String(i)}
                          search={false}
                          options={false}
                          dataSource={detail.history || []}
                          columns={[
                            { title: '时间', dataIndex: 'event_time' },
                            { title: '操作', dataIndex: 'action' },
                            { title: '说明', dataIndex: 'reason' },
                          ]}
                        />
                      ),
                    },
                  ]}
                />
              ) : (
                <>
                  <ProDescriptions
                    column={1}
                    dataSource={detail.content}
                    columns={(education
                      ? [
                          ['摘要', 'summary'],
                          ['权属依据', 'rights_note'],
                        ]
                      : [
                          ['适用说明', 'description'],
                          ['功能障碍', 'impairment'],
                          ['来源依据', 'reference'],
                        ]
                    ).map(([title, dataIndex]) => ({ title, dataIndex }))}
                  />
                  {education ? (
                    (detail.content.blocks || []).map((block: Row) => (
                      <Typography.Paragraph key={block.key}>
                        {block.text || (block.items || []).join('；')}
                      </Typography.Paragraph>
                    ))
                  ) : (
                    <ProTable
                      rowKey="key"
                      search={false}
                      options={false}
                      dataSource={detail.content.items || []}
                      columns={[
                        { title: '项目', dataIndex: 'title' },
                        { title: '类别', dataIndex: 'kind' },
                        { title: '治疗项目', dataIndex: 'therapy_type' },
                        { title: '说明', dataIndex: 'clinical_notes' },
                      ]}
                    />
                  )}
                </>
              )}
            </>
          )}
        </Drawer>
        <ModalForm
          form={form}
          title={`编辑${definition.title}草稿`}
          open={Boolean(editor)}
          onOpenChange={(open) => {
            if (!open && !busy) setEditor(undefined);
          }}
          modalProps={{ destroyOnHidden: true, maskClosable: false, confirmLoading: busy }}
          submitter={{ searchConfig: { submitText: '保存草稿' } }}
          onFinish={async (values) => {
            if (busy) return false;
            setBusy(true);
            try {
              let saved: Row;
              if (home)
                saved = await call(
                  'update_plan',
                  { name: editor?.plan.name, expected_modified: editor?.plan.modified, ...values },
                  true,
                );
              else {
                const content = { ...editor?.content, ...values };
                saved = await call(
                  education ? 'update_article' : 'update_protocol',
                  {
                    name: editor?.[definition.record].name,
                    expected_modified: editor?.[definition.record].modified,
                    content,
                  },
                  true,
                );
              }
              setDetail(saved);
              setEditor(undefined);
              message.success('草稿已保存，列表和详情已刷新');
              action.current?.reload();
              return true;
            } catch (error) {
              notice(error);
              return false;
            } finally {
              setBusy(false);
            }
          }}
        >
          <ProFormText
            name="title"
            label="名称"
            rules={required}
            fieldProps={{ maxLength: home ? 140 : 200 }}
          />
          {home ? (
            <>
              <ProFormTextArea name="instructions" label="训练内容" rules={required} />
              <ProFormText name="frequency" label="频次" rules={required} />
              <ProFormTextArea name="precautions" label="注意事项" rules={required} />
              <ProFormDatePicker name="starts_on" label="开始日期" rules={required} />
              <ProFormDatePicker name="ends_on" label="结束日期" />
            </>
          ) : (
            <>
              <ProFormText name="category" label="分类" rules={required} />
              <ProFormTextArea
                name={education ? 'summary' : 'description'}
                label={education ? '摘要' : '适用说明'}
                rules={required}
              />
              <ProFormTextArea
                name={education ? 'rights_note' : 'reference'}
                label="来源与权属依据"
                rules={required}
              />
              <ProFormDatePicker name="review_due_on" label="复审日期" rules={required} />
              <Alert
                type="info"
                title="此处修改基本信息；正文、项目及审核请使用详情中的完整编辑与审核入口。"
              />
            </>
          )}
        </ModalForm>
      </PageContainer>
    </ProLayout>
  );
}

export default function ServiceCatalogCenter() {
  return (
    <App>
      <Workspace />
    </App>
  );
}
