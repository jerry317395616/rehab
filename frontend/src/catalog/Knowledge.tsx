import { PlusOutlined, UploadOutlined } from '@ant-design/icons';
import {
  type ActionType,
  DrawerForm,
  ModalForm,
  type ProColumns,
  ProDescriptions,
  ProFormCheckbox,
  ProFormDatePicker,
  ProFormDependency,
  ProFormList,
  ProFormSelect,
  ProFormSwitch,
  ProFormText,
  ProFormTextArea,
  ProFormUploadButton,
  ProTable,
} from '@ant-design/pro-components';
import {
  Alert,
  App,
  Button,
  Drawer,
  Empty,
  Form,
  Image,
  List,
  Modal,
  Result,
  Select,
  Space,
  Tabs,
  Tag,
  Typography,
} from 'antd';
import { useEffect, useRef, useState } from 'react';
import { ApiError, api, newRequestID } from '../services/api';
import type { Row } from '../services/types';

const required = [{ required: true, message: '请填写或选择' }];
const confirmed = [
  {
    validator: (_: unknown, value: boolean) =>
      value ? Promise.resolve() : Promise.reject(new Error('请核对并勾选确认')),
  },
];
const states: Record<string, string> = {
  Draft: '草稿',
  'In Review': '待独立审核',
  Published: '已发布',
  Superseded: '已替代',
  Withdrawn: '已撤回',
  Discarded: '已删除（保留历史）',
};
const actions: Record<string, string> = {
  created: '建立草稿',
  edited: '编辑草稿',
  assign_editor: '分配编辑负责人',
  submit: '提交审核',
  return: '退回修改',
  publish: '审核发布',
  superseded: '新版本替代',
  withdraw: '撤回发布',
  discard: '删除草稿',
  media_uploaded: '上传素材',
};
actions.batch_submit = '批量提交审核';
const rights = [
  { value: 'Original', label: '原创' },
  { value: 'Permission', label: '已获授权' },
  { value: 'Reference', label: '来源引用' },
];
const kinds = [
  { value: 'Heading', label: '小标题' },
  { value: 'Paragraph', label: '段落' },
  { value: 'Bullets', label: '要点列表' },
  { value: 'Media', label: '图片、视频或 PDF' },
];
const call = <T = Row>(method: string, args: Row = {}, write = false) =>
  api<T>(`knowledge_api.${method}`, args, write);
const options = (values: string[] = []) => values.map((value) => ({ value, label: value }));
const mediaKinds: Record<string, string> = { Image: '图片', Video: '视频', Document: 'PDF 文档' };
const contentForEditor = (content: Row) => ({
  ...content,
  blocks: content.blocks.map((block: Row) => ({ ...block, bullet_text: block.items?.join('\n') })),
});
function cleanContent(values: Row, audience: string, prefix: string) {
  return {
    schema: 'rehab-knowledge-v1',
    audience,
    title: values.title,
    category: values.category,
    impairment: values.impairment || '',
    tags: values.tags || [],
    summary: values.summary,
    rights_basis: values.rights_basis,
    rights_note: values.rights_note,
    public_access: audience === 'Education' && Boolean(values.public_access),
    review_due_on: values.review_due_on,
    references: (values.references || []).map((row: Row) => ({
      title: row.title,
      url: row.url,
      note: row.note || '',
    })),
    blocks: (values.blocks || []).map((block: Row, index: number) => ({
      key: block.key || `b${prefix.replaceAll('-', '').slice(0, 12)}_${index}`,
      kind: block.kind,
      ...(block.kind === 'Bullets'
        ? {
            items: (block.bullet_text || '')
              .split(/\r?\n/)
              .map((line: string) => line.trim())
              .filter(Boolean),
          }
        : block.kind === 'Media'
          ? { media: block.media, caption: block.caption }
          : { text: block.text }),
    })),
  };
}

async function upload(file: File, args: Row) {
  const body = new FormData();
  body.set('file', file);
  for (const [key, value] of Object.entries(args)) body.set(key, String(value));
  const token = document.querySelector<HTMLMetaElement>('meta[name="frappe-csrf-token"]')?.content || '';
  let response: Response;
  try {
    response = await fetch('/api/method/rehab.knowledge_api.upload_media', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'X-Frappe-CSRF-Token': token },
      body,
    });
  } catch {
    throw new ApiError('上传回执尚未确认，请保留当前文件，使用相同请求重试。', 0);
  }
  if (response.status === 401)
    window.location.assign(`/login?redirect-to=${encodeURIComponent(window.location.pathname)}`);
  const result = await response.json().catch(() => ({}));
  if (!response.ok || result.exc) {
    let text = '素材未保存，请核对文件、权属及草稿版本。';
    try {
      text = JSON.parse(JSON.parse(result._server_messages)[0]).message.replace(/<[^>]+>/g, '');
    } catch {
      /* retain safe error */
    }
    throw new ApiError(text, response.status);
  }
  if (!result.message?.media?.name) throw new ApiError('未取得素材回执，请先刷新素材清单核对。', 0);
  return result.message;
}

/** Article business composition; all controls retain the official Ant appearance. */
export function KnowledgeCatalog({ audience }: { audience: 'Professional' | 'Education' }) {
  const { message } = App.useApp();
  const action = useRef<ActionType>(undefined);
  const materialAction = useRef<ActionType>(undefined);
  const [catalog, setCatalog] = useState<Row>({});
  const [detail, setDetail] = useState<Row>();
  const [materials, setMaterials] = useState<Row[]>([]);
  const [editor, setEditor] = useState<Row>();
  const [operation, setOperation] = useState<string>();
  const [uploading, setUploading] = useState<Row>();
  const [preview, setPreview] = useState<Row>();
  const [directory, setDirectory] = useState<Row>({ reviewers: [] });
  const [personSearch, setPersonSearch] = useState('');
  const [personLoading, setPersonLoading] = useState(false);
  const personSequence = useRef(0);
  const [busy, setBusy] = useState(false);
  const [selection, setSelection] = useState<Row[]>([]);
  const [revoked, setRevoked] = useState(false);
  const [form] = Form.useForm();
  const [opForm] = Form.useForm();
  const [uploadForm] = Form.useForm();
  const [tab, setTab] = useState('content');
  const selected = detail?.article;
  const notice = (error: unknown) => {
    if (error instanceof ApiError && error.status === 403) {
      setDetail(undefined);
      setEditor(undefined);
      setMaterials([]);
      setOperation(undefined);
      setPreview(undefined);
      setUploading(undefined);
      setSelection([]);
      setRevoked(true);
    }
    message.error(error instanceof Error ? error.message : '操作未完成，请重试');
  };
  useEffect(() => {
    let current = true;
    call('catalog_options', { audience })
      .then((value) => {
        if (current) setCatalog(value);
      })
      .catch((error) => {
        if (current) message.error(error instanceof Error ? error.message : '目录加载失败');
      });
    return () => {
      current = false;
    };
  }, [audience, message]);
  useEffect(() => {
    const clear = () => {
      setDetail(undefined);
      setEditor(undefined);
      setMaterials([]);
      setPreview(undefined);
      setOperation(undefined);
      setUploading(undefined);
      setSelection([]);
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
      notice(error);
      return false;
    } finally {
      setBusy(false);
    }
  };
  const loadMaterials = async (name: string) => {
    const value = await call('get_materials', { name });
    setMaterials(value.media || []);
  };
  const open = (row: Row) =>
    run(async () => {
      const value = await call('get_article', { name: row.name });
      setDetail(value);
      setTab('content');
      setMaterials([]);
      await loadMaterials(row.name);
    });
  const edit = async (copy = false) => {
    if (!detail) return;
    await run(async () => {
      const value = await call('get_article', { name: detail.article.name });
      setDetail(value);
      await loadMaterials(value.article.name);
      const content = contentForEditor(value.content);
      form.resetFields();
      form.setFieldsValue({ ...content, company: value.article.company });
      setEditor({ ...value, copy, request_id: newRequestID() });
    });
  };
  const people = (id: string) => detail?.people?.[id] || (id ? '姓名未授权或尚未登记' : '未指定');
  const getPeople = async (
    search = '',
    page = 1,
    append = false,
    kind = operation,
    company = kind === 'batch_submit' ? selection[0]?.company : selected?.company,
  ) => {
    if (!company) return;
    const sequence = ++personSequence.current;
    setPersonLoading(true);
    try {
      const value = await call('get_options', {
        company,
        reviewer_page: page,
        reviewer_search: search,
        directory: kind === 'assign_editor' ? 'editor' : 'reviewer',
      });
      if (sequence === personSequence.current)
        setDirectory((previous) => ({
          ...value,
          reviewers: append ? [...previous.reviewers, ...value.reviewers] : value.reviewers,
        }));
    } catch (error) {
      if (sequence === personSequence.current) notice(error);
    } finally {
      if (sequence === personSequence.current) setPersonLoading(false);
    }
  };
  const begin = (kind: string) => {
    opForm.resetFields();
    setOperation(kind);
    setDirectory({ reviewers: [] });
    setPersonSearch('');
    if (['submit', 'batch_submit', 'assign_editor'].includes(kind)) void getPeople('', 1, false, kind);
  };
  const renderMedia = (item?: Row) =>
    !item ? (
      <Empty description="素材不可用" />
    ) : item.media_kind === 'Image' ? (
      <Image src={item.url} alt={item.title} width="100%" style={{ maxWidth: 480 }} />
    ) : item.media_kind === 'Video' ? (
      <video controls preload="metadata" src={item.url} style={{ maxWidth: '100%', width: 640 }}>
        <track kind="captions" />
      </video>
    ) : (
      <Button href={item.url} target="_blank" rel="noopener noreferrer">
        打开 PDF 原文
      </Button>
    );
  const columns: ProColumns<Row>[] = [
    {
      title: '全文检索',
      dataIndex: 'search',
      hideInTable: true,
      fieldProps: { placeholder: '标题、正文、要点、标签或素材说明' },
    },
    { title: '标题', dataIndex: 'title', search: false, ellipsis: true },
    {
      title: '机构',
      dataIndex: 'company',
      valueType: 'select',
      fieldProps: {
        options: (catalog.companies || []).map((row: Row) => ({ value: row.name, label: row.name })),
      },
    },
    {
      title: '分类',
      dataIndex: 'category',
      valueType: 'select',
      fieldProps: { options: options(catalog.categories) },
    },
    {
      title: '疾病 / 功能主题',
      dataIndex: 'impairment',
      valueType: 'select',
      fieldProps: { options: options(catalog.impairments) },
    },
    {
      title: '状态',
      dataIndex: 'status',
      valueEnum: Object.fromEntries(Object.entries(states).map(([key, text]) => [key, { text }])),
    },
    { title: '版本', dataIndex: 'version', search: false, width: 70 },
    { title: '复审日期', dataIndex: 'review_due_on', valueType: 'date', search: false },
    { title: '仅本人待审核', dataIndex: 'only_my_reviews', valueType: 'switch', hideInTable: true },
    {
      title: '操作',
      valueType: 'option',
      render: (_, row) => [
        <Button key="view" type="link" loading={busy} onClick={() => void open(row)}>
          查看
        </Button>,
      ],
    },
  ];
  if (revoked)
    return (
      <Result
        status="403"
        title="当前读取或操作权限已变化，页面内容已清除"
        extra={<Button onClick={() => window.location.reload()}>重新核对权限</Button>}
      />
    );
  return (
    <>
      <ProTable<Row>
        actionRef={action}
        rowKey="name"
        columns={columns}
        search={{ defaultCollapsed: false }}
        rowSelection={{
          selectedRowKeys: selection.map((row) => row.name),
          onChange: (_, rows) => setSelection(rows),
          getCheckboxProps: (row) => ({ disabled: !row.can_submit || busy }),
        }}
        tableAlertOptionRender={() => (
          <Button
            disabled={busy || !selection.length}
            onClick={() => {
              if (selection.length > 20 || new Set(selection.map((row) => row.company)).size !== 1) {
                message.warning('每批选择同一机构的 1 至 20 条可编辑草稿');
                return;
              }
              begin('batch_submit');
            }}
          >
            批量提交审核
          </Button>
        )}
        pagination={{ defaultPageSize: 20, pageSize: 20, showSizeChanger: false }}
        request={async (params) => {
          try {
            const value = await call(
              'get_catalog',
              {
                audience,
                search: params.search || '',
                company: params.company || '',
                category: params.category || '',
                impairment: params.impairment || '',
                status: params.status || '',
                page: params.current || 1,
                only_my_reviews: Boolean(params.only_my_reviews),
                include_discarded: false,
              },
              true,
            );
            return { data: value.articles, total: value.total, success: true };
          } catch (error) {
            notice(error);
            return { data: [], total: 0, success: false };
          }
        }}
        toolBarRender={() => [
          <Button
            key="new"
            type="primary"
            icon={<PlusOutlined />}
            disabled={!catalog.can_create || busy}
            onClick={() => {
              form.resetFields();
              form.setFieldsValue({
                company: catalog.companies?.length === 1 ? catalog.companies[0].name : undefined,
                tags: [],
                rights_basis: 'Original',
                public_access: false,
                blocks: [{ key: 'intro', kind: 'Paragraph', text: '' }],
                references: [],
              });
              setMaterials([]);
              setEditor({ request_id: newRequestID() });
            }}
          >
            新建资料
          </Button>,
        ]}
      />
      <Drawer
        title={selected?.title || '资料详情'}
        open={Boolean(detail)}
        width="80%"
        destroyOnHidden
        closable={!busy}
        maskClosable={!busy}
        keyboard={!busy}
        onClose={() => {
          if (!busy) {
            setDetail(undefined);
            setMaterials([]);
          }
        }}
        extra={
          <Space wrap>
            {detail?.can_edit && (
              <Button onClick={() => void edit()} disabled={busy}>
                编辑草稿
              </Button>
            )}
            {detail?.can_copy && (
              <Button onClick={() => void edit(true)} disabled={busy}>
                复制新版本
              </Button>
            )}
            {detail?.can_assign_editor && (
              <Button onClick={() => begin('assign_editor')} disabled={busy}>
                分配编辑
              </Button>
            )}
            {detail?.can_edit && (
              <Button onClick={() => begin('submit')} disabled={busy}>
                提交审核
              </Button>
            )}
            {detail?.can_review && (
              <>
                <Button onClick={() => begin('return')} disabled={busy}>
                  退回修改
                </Button>
                <Button type="primary" onClick={() => begin('publish')} disabled={busy}>
                  审核发布
                </Button>
              </>
            )}
            {detail?.can_withdraw && (
              <Button danger onClick={() => begin('withdraw')} disabled={busy}>
                撤回发布
              </Button>
            )}
            {detail?.can_edit && (
              <Button danger onClick={() => begin('discard')} disabled={busy}>
                删除草稿
              </Button>
            )}
          </Space>
        }
      >
        {selected && (
          <Tabs
            activeKey={tab}
            onChange={setTab}
            items={[
              {
                key: 'content',
                label: '正文与来源',
                children: (
                  <>
                    {detail?.review_overdue && (
                      <Alert type="warning" showIcon title="资料已到复审期限，不能作为有效发布内容使用。" />
                    )}
                    <ProDescriptions
                      column={3}
                      dataSource={selected}
                      columns={[
                        { title: '机构', dataIndex: 'company' },
                        {
                          title: '状态',
                          dataIndex: 'status',
                          render: (_, row) => <Tag>{states[row.status]}</Tag>,
                        },
                        { title: '版本', dataIndex: 'version' },
                        { title: '分类', dataIndex: 'category' },
                        { title: '疾病 / 功能主题', dataIndex: 'impairment' },
                        { title: '复审日期', dataIndex: 'review_due_on', valueType: 'date' },
                        {
                          title: '作者',
                          dataIndex: 'created_by',
                          render: (_, row) => people(row.created_by),
                        },
                        {
                          title: '编辑负责人',
                          dataIndex: 'draft_editor',
                          render: (_, row) => people(row.draft_editor),
                        },
                        { title: '审核人', dataIndex: 'reviewer', render: (_, row) => people(row.reviewer) },
                        {
                          title: '公开范围',
                          render: () => (detail?.content.public_access ? '经审核后可公开' : '机构内部'),
                        },
                      ]}
                    />
                    <Typography.Paragraph>{detail?.content.summary}</Typography.Paragraph>
                    <Space wrap>
                      {detail?.content.tags.map((tag: string) => (
                        <Tag key={tag}>{tag}</Tag>
                      ))}
                    </Space>
                    {detail?.content.blocks.map((block: Row) => (
                      <Space key={block.key} direction="vertical" style={{ display: 'flex' }}>
                        {block.kind === 'Heading' ? (
                          <Typography.Title level={4}>{block.text}</Typography.Title>
                        ) : block.kind === 'Paragraph' ? (
                          <Typography.Paragraph>{block.text}</Typography.Paragraph>
                        ) : block.kind === 'Bullets' ? (
                          <List
                            size="small"
                            dataSource={block.items}
                            renderItem={(item: string, index) => (
                              <List.Item>
                                {index + 1}. {item}
                              </List.Item>
                            )}
                          />
                        ) : (
                          <>
                            {renderMedia(detail.media.find((item: Row) => item.name === block.media))}
                            <Typography.Paragraph>{block.caption}</Typography.Paragraph>
                          </>
                        )}
                      </Space>
                    ))}
                    <ProDescriptions
                      title="来源与权属"
                      column={1}
                      dataSource={detail?.content}
                      columns={[
                        {
                          title: '权属类型',
                          dataIndex: 'rights_basis',
                          render: (_, row) => rights.find((item) => item.value === row.rights_basis)?.label,
                        },
                        { title: '权属说明', dataIndex: 'rights_note' },
                        {
                          title: '参考来源',
                          render: () => (
                            <List
                              dataSource={detail?.content.references}
                              locale={{ emptyText: '尚未登记引用来源' }}
                              renderItem={(row: Row) => (
                                <List.Item>
                                  <Space direction="vertical">
                                    <Typography.Link href={row.url} target="_blank" rel="noopener noreferrer">
                                      {row.title}
                                    </Typography.Link>
                                    <Typography.Text>{row.note}</Typography.Text>
                                  </Space>
                                </List.Item>
                              )}
                            />
                          ),
                        },
                      ]}
                    />
                  </>
                ),
              },
              {
                key: 'materials',
                label: '素材',
                children: (
                  <ProTable<Row>
                    rowKey="name"
                    search={false}
                    actionRef={materialAction}
                    params={{ article: selected.name }}
                    request={async (params) => {
                      try {
                        const value = await call('get_materials', { name: selected.name });
                        const rows: Row[] = value.media || [];
                        setMaterials(rows);
                        const start = ((params.current || 1) - 1) * (params.pageSize || 10);
                        return {
                          data: rows.slice(start, start + (params.pageSize || 10)),
                          total: rows.length,
                          success: true,
                        };
                      } catch (error) {
                        notice(error);
                        return { data: [], total: 0, success: false };
                      }
                    }}
                    pagination={{ defaultPageSize: 10 }}
                    toolBarRender={() =>
                      detail?.can_edit
                        ? [
                            <Button
                              key="upload"
                              icon={<UploadOutlined />}
                              onClick={() => {
                                uploadForm.resetFields();
                                setUploading({ request_id: newRequestID() });
                              }}
                            >
                              上传素材
                            </Button>,
                          ]
                        : []
                    }
                    columns={[
                      { title: '文件名', dataIndex: 'title' },
                      {
                        title: '类型',
                        dataIndex: 'media_kind',
                        render: (_, row) => mediaKinds[row.media_kind] || row.media_kind,
                      },
                      {
                        title: '大小',
                        dataIndex: 'byte_size',
                        render: (_, row) => `${Math.ceil(row.byte_size / 1024)} KB`,
                      },
                      {
                        title: '正文引用',
                        render: (_, row) =>
                          detail?.media.some((item: Row) => item.name === row.name)
                            ? '当前版本已引用'
                            : '系列素材，当前版本未引用',
                      },
                      {
                        title: '操作',
                        valueType: 'option',
                        render: (_, row) => [
                          <Button key="preview" type="link" onClick={() => setPreview(row)}>
                            预览
                          </Button>,
                        ],
                      },
                    ]}
                  />
                ),
              },
              {
                key: 'history',
                label: '操作历史',
                children: (
                  <ProTable<Row>
                    rowKey="name"
                    search={false}
                    pagination={{ pageSize: 50, showSizeChanger: false }}
                    params={{
                      article: selected.name,
                      revision: selected.modified,
                      media_count: materials.length,
                    }}
                    request={async (params) => {
                      try {
                        const value = await call('get_history', {
                          name: selected.name,
                          page: params.current || 1,
                        });
                        return {
                          data: value.events.map((row: Row) => ({
                            ...row,
                            actor_name: value.people[row.actor] || '姓名未授权或尚未登记',
                          })),
                          total: value.total,
                          success: true,
                        };
                      } catch (error) {
                        notice(error);
                        return { data: [], total: 0, success: false };
                      }
                    }}
                    columns={[
                      { title: '时间', dataIndex: 'event_time', valueType: 'dateTime' },
                      { title: '操作人', dataIndex: 'actor_name' },
                      {
                        title: '操作',
                        dataIndex: 'action',
                        render: (_, row) => actions[row.action] || row.action,
                      },
                      {
                        title: '变更前',
                        dataIndex: 'before_status',
                        render: (_, row) => states[row.before_status] || '—',
                      },
                      {
                        title: '变更后',
                        dataIndex: 'after_status',
                        render: (_, row) => states[row.after_status] || '—',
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
      {editor && (
        <DrawerForm
          name={`knowledge_editor_${audience}`}
          title={editor.article ? (editor.copy ? '复制新版本' : '编辑草稿') : '新建资料'}
          form={form}
          open
          width="80%"
          drawerProps={{ destroyOnHidden: true, maskClosable: false, closable: !busy, keyboard: !busy }}
          onOpenChange={(value) => {
            if (!value && !busy) setEditor(undefined);
          }}
          submitter={{
            searchConfig: { submitText: '保存资料草稿' },
            submitButtonProps: { loading: busy },
            resetButtonProps: { disabled: busy },
          }}
          onFinish={async (values) =>
            run(async () => {
              const content = cleanContent(values, audience, editor.request_id);
              const value =
                editor.article && !editor.copy
                  ? await call(
                      'update_article',
                      { name: editor.article.name, expected_modified: editor.article.modified, content },
                      true,
                    )
                  : await call(
                      'create_article',
                      {
                        company: values.company,
                        content,
                        request_id: editor.request_id,
                        ...(editor.copy ? { copy_from: editor.article.name } : {}),
                      },
                      true,
                    );
              setEditor(undefined);
              setDetail(value);
              setTab('content');
              await loadMaterials(value.article.name);
              action.current?.reload();
              setCatalog(await call('catalog_options', { audience }));
              message.success('草稿已保存，可在素材标签上传文件并在正文引用。');
            })
          }
        >
          <Tabs
            defaultActiveKey="basic"
            items={[
              {
                key: 'basic',
                label: '基本资料',
                forceRender: true,
                children: (
                  <>
                    <ProFormSelect
                      name="company"
                      label="机构"
                      options={(catalog.companies || []).map((row: Row) => ({
                        value: row.name,
                        label: row.name,
                      }))}
                      disabled={Boolean(editor.article)}
                      rules={required}
                    />
                    <ProFormText name="title" label="标题" rules={required} fieldProps={{ maxLength: 200 }} />
                    <ProFormText
                      name="category"
                      label="资料分类"
                      rules={required}
                      fieldProps={{ maxLength: 100 }}
                    />
                    <ProFormText name="impairment" label="疾病 / 功能主题" fieldProps={{ maxLength: 100 }} />
                    <ProFormSelect
                      name="tags"
                      label="标签"
                      mode="tags"
                      fieldProps={{ tokenSeparators: [',', '，'] }}
                    />
                    <ProFormTextArea
                      name="summary"
                      label="内容摘要"
                      rules={required}
                      fieldProps={{ maxLength: 1500, showCount: true }}
                    />
                    <ProFormDatePicker name="review_due_on" label="复审日期" rules={required} />
                    {audience === 'Education' && (
                      <ProFormSwitch
                        name="public_access"
                        label="经审核后允许公开访问"
                        extra="启用后，发布时仍需审核人另行确认公开范围。"
                      />
                    )}
                  </>
                ),
              },
              {
                key: 'body',
                label: '正文与图文视频',
                forceRender: true,
                children: (
                  <>
                    <Alert
                      type="info"
                      showIcon
                      title={
                        editor.article
                          ? '上传素材后，在正文新增“图片、视频或 PDF”内容并选择素材；保存草稿后生效。'
                          : '先保存文字草稿，再从详情的素材标签上传图片、视频或 PDF。'
                      }
                    />
                    <ProFormList
                      name="blocks"
                      label="正文内容"
                      min={1}
                      max={100}
                      copyIconProps={false}
                      creatorButtonProps={{ creatorButtonText: '添加内容' }}
                      creatorRecord={{ kind: 'Paragraph', text: '' }}
                    >
                      <ProFormText name="key" hidden />
                      <ProFormSelect
                        name="kind"
                        label="内容类型"
                        options={kinds.filter((item) => editor.article || item.value !== 'Media')}
                        rules={required}
                      />
                      <ProFormDependency name={['kind']}>
                        {({ kind }) =>
                          kind === 'Bullets' ? (
                            <ProFormTextArea
                              name="bullet_text"
                              label="要点（一行一条）"
                              rules={required}
                              fieldProps={{ autoSize: { minRows: 3, maxRows: 10 } }}
                            />
                          ) : kind === 'Media' ? (
                            <>
                              <ProFormSelect
                                name="media"
                                label="本系列素材"
                                options={materials.map((row) => ({
                                  value: row.name,
                                  label: `${row.title} · ${mediaKinds[row.media_kind] || row.media_kind}`,
                                }))}
                                rules={required}
                                showSearch
                              />
                              <ProFormTextArea
                                name="caption"
                                label="素材说明 / 替代文字"
                                rules={required}
                                fieldProps={{ maxLength: 1000 }}
                              />
                            </>
                          ) : (
                            <ProFormTextArea
                              name="text"
                              label={kind === 'Heading' ? '小标题' : '段落内容'}
                              rules={required}
                              fieldProps={{
                                maxLength: kind === 'Heading' ? 200 : 5000,
                                autoSize: { minRows: 2, maxRows: 12 },
                              }}
                            />
                          )
                        }
                      </ProFormDependency>
                    </ProFormList>
                  </>
                ),
              },
              {
                key: 'rights',
                label: '来源与权属',
                forceRender: true,
                children: (
                  <>
                    <ProFormSelect name="rights_basis" label="权属依据" options={rights} rules={required} />
                    <ProFormTextArea
                      name="rights_note"
                      label="权属说明"
                      rules={required}
                      fieldProps={{ maxLength: 2000, showCount: true }}
                    />
                    <ProFormList
                      name="references"
                      label="参考来源"
                      max={30}
                      creatorButtonProps={{ creatorButtonText: '添加来源' }}
                      creatorRecord={{ title: '', url: '', note: '' }}
                    >
                      <ProFormText
                        name="title"
                        label="来源名称"
                        rules={required}
                        fieldProps={{ maxLength: 300 }}
                      />
                      <ProFormText
                        name="url"
                        label="HTTPS 原文地址"
                        rules={[
                          ...required,
                          { type: 'url', message: '请输入有效 HTTPS 原文地址' },
                          { pattern: /^https:\/\//i, message: '来源须使用 HTTPS' },
                        ]}
                      />
                      <ProFormTextArea
                        name="note"
                        label="适用范围 / 版本 / 授权说明"
                        fieldProps={{ maxLength: 1000 }}
                      />
                    </ProFormList>
                  </>
                ),
              },
            ]}
          />
        </DrawerForm>
      )}
      {operation && (selected || operation === 'batch_submit') && (
        <ModalForm
          name={`knowledge_operation_${audience}`}
          title={actions[operation]}
          form={opForm}
          open
          modalProps={{ destroyOnHidden: true, maskClosable: false, closable: !busy, keyboard: !busy }}
          onOpenChange={(value) => {
            if (!value && !busy) setOperation(undefined);
          }}
          submitter={{
            searchConfig: { submitText: actions[operation] },
            submitButtonProps: { loading: busy, danger: ['discard', 'withdraw'].includes(operation) },
            resetButtonProps: { disabled: busy },
          }}
          onFinish={async (values) =>
            run(async () => {
              if (operation === 'batch_submit') {
                const value = await call(
                  'submit_for_review_batch',
                  {
                    items: selection.map((row) => ({ name: row.name, modified: row.modified })),
                    assigned_reviewer: values.assigned_reviewer,
                    reason: values.reason,
                    confirmed: values.confirmed,
                  },
                  true,
                );
                setSelection([]);
                setOperation(undefined);
                action.current?.reload();
                message.success(`已提交 ${value.count} 条草稿进行独立审核`);
                return;
              }
              if (!selected) throw new Error('请重新打开资料详情');
              const value = await call(
                'change_article',
                {
                  name: selected.name,
                  expected_modified: selected.modified,
                  action: operation,
                  reason: values.reason,
                  assigned_reviewer: values.assigned_reviewer,
                  assigned_editor: values.assigned_editor || null,
                  rights_confirmed: values.rights_confirmed,
                  clinical_confirmed: values.clinical_confirmed,
                  public_confirmed: values.public_confirmed,
                },
                true,
              );
              setOperation(undefined);
              setDetail(value);
              action.current?.reload();
              message.success(`${actions[operation]}已保存`);
            })
          }
        >
          {['discard', 'withdraw'].includes(operation) && (
            <Alert
              type="warning"
              showIcon
              title="资料及历史会持续保留；当前列表默认隐藏已删除草稿，可按状态查询。"
            />
          )}
          {['submit', 'batch_submit', 'assign_editor'].includes(operation) && (
            <>
              {directory.reviewers_available === false && (
                <Alert
                  type="warning"
                  showIcon
                  title={directory.reviewers_reason || '当前人员目录不可用，请核对机构及目录权限。'}
                />
              )}
              <Form.Item
                name={operation !== 'assign_editor' ? 'assigned_reviewer' : 'assigned_editor'}
                label={operation !== 'assign_editor' ? '独立审核人' : '编辑负责人（清空可解除）'}
                rules={operation !== 'assign_editor' ? required : []}
              >
                <Select
                  allowClear
                  showSearch={{
                    filterOption: false,
                    onSearch: (value) => {
                      setPersonSearch(value);
                      void getPeople(value);
                    },
                  }}
                  loading={personLoading}
                  options={(directory.reviewers || []).map((row: Row) => ({
                    value: row.name,
                    label: row.full_name,
                  }))}
                  onPopupScroll={(event) => {
                    const target = event.target as HTMLElement;
                    if (
                      target.scrollTop + target.offsetHeight >= target.scrollHeight - 20 &&
                      directory.reviewers_has_more &&
                      !personLoading
                    )
                      void getPeople(personSearch, (directory.reviewers_page || 1) + 1, true);
                  }}
                />
              </Form.Item>
            </>
          )}
          {operation === 'batch_submit' && (
            <ProFormCheckbox name="confirmed" rules={confirmed}>
              已核对所选 {selection.length} 条草稿及独立审核人
            </ProFormCheckbox>
          )}
          {operation === 'publish' && (
            <>
              <ProFormCheckbox name="rights_confirmed" rules={confirmed}>
                已核对文字、图文、视频及 PDF 的来源和权属
              </ProFormCheckbox>
              <ProFormCheckbox name="clinical_confirmed" rules={confirmed}>
                已核对内容、临床适用范围及复审日期
              </ProFormCheckbox>
              {detail?.content.public_access && (
                <ProFormCheckbox name="public_confirmed" rules={confirmed}>
                  已确认本资料可以向公众开放，且不含可识别患者信息
                </ProFormCheckbox>
              )}
            </>
          )}
          <ProFormTextArea
            name="reason"
            label="操作 / 审核说明"
            rules={required}
            fieldProps={{ maxLength: 2000 }}
          />
        </ModalForm>
      )}
      {uploading && selected && (
        <ModalForm
          name={`knowledge_upload_${audience}`}
          title="上传私有素材"
          form={uploadForm}
          open
          modalProps={{ destroyOnHidden: true, maskClosable: false, closable: !busy, keyboard: !busy }}
          onOpenChange={(value) => {
            if (!value && !busy) setUploading(undefined);
          }}
          submitter={{
            searchConfig: { submitText: '上传并保存素材' },
            submitButtonProps: { loading: busy },
            resetButtonProps: { disabled: busy },
          }}
          onFinish={async (values) =>
            run(async () => {
              const file = values.file?.[0]?.originFileObj;
              if (!file) throw new Error('请选择文件');
              if (file.size > catalog.max_file_bytes) throw new Error('文件超过本站上传大小限制');
              await upload(file, {
                name: selected.name,
                expected_modified: selected.modified,
                request_id: uploading.request_id,
                rights_basis: values.rights_basis,
                rights_note: values.rights_note,
                contains_patient_information: 'No',
                consent_reference: '',
              });
              await loadMaterials(selected.name);
              materialAction.current?.reload();
              setUploading(undefined);
              message.success('素材已保存；请编辑正文引用素材后保存草稿。');
            })
          }
        >
          <Alert
            type="info"
            showIcon
            title={`支持 PNG、JPEG、WebP、H.264 MP4、WebM 和 PDF；单文件最多 ${Math.floor((catalog.max_file_bytes || 0) / 1024 / 1024)} MB。`}
          />
          <ProFormUploadButton
            name="file"
            label="文件"
            max={1}
            rules={required}
            fieldProps={{ accept: '.png,.jpg,.jpeg,.webp,.mp4,.webm,.pdf', beforeUpload: () => false }}
          />
          <ProFormSelect name="rights_basis" label="素材权属" options={rights.slice(0, 2)} rules={required} />
          <ProFormTextArea
            name="rights_note"
            label="原创或授权依据"
            rules={required}
            fieldProps={{ maxLength: 2000 }}
          />
          <ProFormCheckbox name="deidentified" rules={confirmed}>
            已核对并去除可识别患者信息
          </ProFormCheckbox>
        </ModalForm>
      )}
      <Modal
        title={preview?.title || '素材预览'}
        open={Boolean(preview)}
        onCancel={() => setPreview(undefined)}
        footer={null}
        destroyOnHidden
        width={720}
      >
        {preview && renderMedia(preview)}
      </Modal>
    </>
  );
}
