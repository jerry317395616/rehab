import { DeleteOutlined, EditOutlined, EyeOutlined, PlusOutlined } from '@ant-design/icons';
import { type ProColumns, ProTable } from '@ant-design/pro-components';
import {
  Alert,
  App,
  Button,
  Card,
  Form,
  Input,
  InputNumber,
  Modal,
  Select,
  Space,
  Switch,
  Tag,
  Tree,
} from 'antd';
import { useState } from 'react';
import { useRemote } from '../patient/shared';
import { api } from '../services/api';
import SimultaneousTreatment from './SimultaneousTreatment';
import TherapyProjectFields, {
  type TherapyOptions,
  type TherapySettings,
  therapyDefaults,
} from './TherapyProjectFields';

export type Catalog = 'order' | 'therapy';

type ProjectValues = {
  label: string;
  code?: string;
  description?: string;
  enabled: boolean;
  item_group?: string;
  duration?: number;
  therapy_type?: string;
  order_term?: string;
  sessions?: number;
  reference_amount?: number;
  settings?: TherapySettings;
};

type Project = ProjectValues & { name: string; version: string; billable?: boolean };
type CatalogPage = {
  rows: Project[];
  has_more: boolean;
  total?: number;
  categories?: string[];
  actions: { create: boolean; write: boolean; delete: boolean };
};
type Option = { value: string; label: string };

const terms = [
  { value: 'Long Term', label: '长期' },
  { value: 'Temporary', label: '临时' },
];
const title = { order: '医嘱项目', therapy: '治疗项目' };

function ProjectEditor({
  catalog,
  project,
  readOnly,
  categories,
  references,
  onClose,
  onSaved,
}: {
  catalog: Catalog;
  project?: Project;
  readOnly: boolean;
  categories: string[];
  references?: TherapyOptions;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [form] = Form.useForm<ProjectValues>();
  const { message } = App.useApp();
  const [saving, setSaving] = useState(false);
  const isOrder = catalog === 'order';
  const options = useRemote(
    () =>
      isOrder || !project ? api<Option[]>('admin_project_api.options', { catalog }) : Promise.resolve([]),
    [catalog, project?.name],
  );
  const choices = options.data || [];
  const prior = project?.therapy_type;
  const therapyOptions =
    prior && !choices.some((item) => item.value === prior)
      ? [{ value: prior, label: prior }, ...choices]
      : choices;
  return (
    <Modal
      open
      title={`${readOnly ? '查看' : project ? '编辑' : '新增'}${title[catalog]}`}
      width={isOrder ? 560 : 970}
      okText="保存"
      cancelText={readOnly ? '关闭' : '取消'}
      confirmLoading={saving}
      okButtonProps={{
        disabled: options.busy || !!options.error,
        style: readOnly ? { display: 'none' } : undefined,
      }}
      onOk={() => form.submit()}
      onCancel={() => !saving && onClose()}
    >
      {options.error && <Alert type="error" showIcon title={options.error} />}
      <Form<ProjectValues>
        form={form}
        layout="vertical"
        disabled={readOnly}
        initialValues={
          isOrder
            ? project || { enabled: true }
            : {
                enabled: true,
                ...project,
                settings: { ...therapyDefaults, ...project?.settings },
              }
        }
        onFinish={async (values) => {
          setSaving(true);
          try {
            await api(
              'admin_project_api.save_item',
              {
                catalog,
                name: project?.name,
                expected_version: project?.version,
                values,
              },
              true,
            );
            message.success(`${title[catalog]}已保存`);
            onSaved();
          } catch (error) {
            message.error((error as Error).message);
          } finally {
            setSaving(false);
          }
        }}
      >
        <div className={isOrder ? undefined : 'admin11-project-fields'}>
          <Form.Item
            name="label"
            label={isOrder ? '项目名称' : '治疗项目名称'}
            rules={[{ required: true, whitespace: true, message: '请输入项目名称' }]}
          >
            <Input maxLength={100} />
          </Form.Item>
          <Form.Item
            name="code"
            label="项目编码"
            rules={
              project
                ? []
                : [
                    {
                      required: true,
                      pattern: /^[A-Z0-9][A-Z0-9_-]{1,39}$/i,
                      message: '请输入 2 至 40 位字母、数字、下划线或连字符',
                    },
                  ]
            }
          >
            <Input maxLength={40} disabled={!!project} />
          </Form.Item>
          {isOrder ? (
            <>
              <Form.Item
                name="therapy_type"
                label="关联治疗项目"
                rules={[{ required: true, message: '请选择关联治疗项目' }]}
              >
                <Select
                  showSearch={{ optionFilterProp: 'label' }}
                  options={therapyOptions}
                  loading={options.busy}
                />
              </Form.Item>
              <Form.Item name="order_term" label="默认医嘱类型">
                <Select allowClear options={terms} />
              </Form.Item>
              <Form.Item name="sessions" label="默认治疗次数">
                <InputNumber min={1} max={10000} precision={0} style={{ width: '100%' }} />
              </Form.Item>
              <Form.Item name="reference_amount" label="目录参考金额">
                <InputNumber min={0} max={99999999} precision={2} style={{ width: '100%' }} />
              </Form.Item>
            </>
          ) : (
            <>
              {!project && (
                <Form.Item
                  name="item_group"
                  label="ERP 项目组"
                  rules={[{ required: true, message: '请选择 ERP 项目组' }]}
                >
                  <Select
                    showSearch={{ optionFilterProp: 'label' }}
                    options={choices}
                    loading={options.busy}
                  />
                </Form.Item>
              )}
              <Form.Item
                name="duration"
                label="默认治疗时长（分钟）"
                rules={[{ required: true, message: '请输入默认治疗时长' }]}
              >
                <InputNumber min={1} max={1440} precision={0} style={{ width: '100%' }} />
              </Form.Item>
            </>
          )}
          <Form.Item name="description" label="项目说明">
            <Input.TextArea rows={3} maxLength={500} disabled={!!project?.billable} />
          </Form.Item>
          <Form.Item name="enabled" label="启用状态" valuePropName="checked">
            <Switch disabled={!!project?.billable} />
          </Form.Item>
        </div>
        {!isOrder && (
          <TherapyProjectFields
            form={form}
            categories={categories}
            references={references}
            readOnly={readOnly}
          />
        )}
      </Form>
    </Modal>
  );
}

export default function ProjectManagement({ catalog, refresh }: { catalog: Catalog; refresh: number }) {
  const [filters, setFilters] = useState<{ search?: string; category?: string; reservation?: string }>({});
  const [filterForm] = Form.useForm();
  const [typeSearch, setTypeSearch] = useState('');
  const [page, setPage] = useState(1);
  const [editor, setEditor] = useState<{ project?: Project; readOnly?: boolean }>();
  const [selected, setSelected] = useState<string[]>([]);
  const [combinationsOpen, setCombinationsOpen] = useState(false);
  const { message, modal } = App.useApp();
  const records = useRemote(
    () => api<CatalogPage>('admin_project_api.directory', { catalog, ...filters, page }),
    [catalog, filters, page, refresh],
  );
  const isOrder = catalog === 'order';
  const references = useRemote(
    () => (isOrder ? Promise.resolve(undefined) : api<TherapyOptions>('admin_project_api.therapy_options')),
    [catalog, refresh],
  );
  const categories = [
    ...new Set(references.data?.projects.map((row) => row.category) || records.data?.categories || []),
  ].sort();
  const actions = records.data?.actions;
  const refreshRows = () => {
    setSelected([]);
    records.reload();
    if (!isOrder) references.reload();
  };
  const query = (values: typeof filters) => {
    setPage(1);
    setSelected([]);
    setFilters({ ...values, search: values.search?.trim() });
  };
  const detailColumns: ProColumns<Project>[] = isOrder
    ? [
        { title: '关联治疗项目', dataIndex: 'therapy_type' },
        {
          title: '默认医嘱类型',
          dataIndex: 'order_term',
          valueEnum: { 'Long Term': '长期', Temporary: '临时' },
        },
        { title: '默认治疗次数', dataIndex: 'sessions' },
        { title: '目录参考金额', dataIndex: 'reference_amount' },
      ]
    : [
        { title: '默认时长（分钟）', dataIndex: 'duration' },
        {
          title: '是否预约',
          render: (_, row) =>
            row.settings?.reservation_required === undefined ? (
              <Tag>待配置</Tag>
            ) : (
              <Tag color={row.settings.reservation_required ? 'processing' : 'default'}>
                {row.settings.reservation_required ? '是' : '否'}
              </Tag>
            ),
        },
      ];
  const columns: ProColumns<Project>[] = [
    ...(!isOrder
      ? [
          {
            title: '序号',
            width: 60,
            render: (_: unknown, _row: Project, index: number) => (page - 1) * 20 + index + 1,
          },
          { title: '治疗类型', render: (_: unknown, row: Project) => row.settings?.category || '未分类' },
        ]
      : [{ title: '项目编码', dataIndex: 'code' }]),
    { title: isOrder ? '项目名称' : '治疗项目', dataIndex: 'label' },
    ...detailColumns,
    ...(isOrder ? [{ title: '项目说明', dataIndex: 'description', ellipsis: true, width: 220 }] : []),
    {
      title: '状态',
      render: (_, row) => (
        <Tag color={row.enabled ? 'success' : 'default'}>{row.enabled ? '启用' : '停用'}</Tag>
      ),
    },
    {
      title: '操作',
      valueType: 'option' as const,
      render: (_: unknown, row: Project) => (
        <Space size={0}>
          <Button
            type="link"
            icon={<EyeOutlined />}
            onClick={() => setEditor({ project: row, readOnly: true })}
          >
            查看
          </Button>
          {actions?.write && (
            <Button type="link" icon={<EditOutlined />} onClick={() => setEditor({ project: row })}>
              编辑
            </Button>
          )}
          {actions?.delete && !row.billable && (
            <Button
              type="link"
              icon={<DeleteOutlined />}
              danger
              onClick={() =>
                modal.confirm({
                  title: `删除${title[catalog]}「${row.label}」？`,
                  content: isOrder
                    ? '项目将退出开单目录，已开医嘱继续保留。'
                    : '有业务引用的治疗项目须先处理关联，或改为停用。',
                  okText: '删除',
                  cancelText: '取消',
                  okButtonProps: { danger: true },
                  onOk: async () => {
                    try {
                      await api(
                        'admin_project_api.delete_item',
                        { catalog, name: row.name, expected_version: row.version },
                        true,
                      );
                      message.success(`${title[catalog]}已删除`);
                      if (records.data?.rows.length === 1 && page > 1) setPage(page - 1);
                      refreshRows();
                    } catch (error) {
                      message.error((error as Error).message);
                      throw error;
                    }
                  },
                })
              }
            >
              删除
            </Button>
          )}
        </Space>
      ),
    },
  ];
  const listing = (
    <>
      {records.error && <Alert type="error" showIcon title={records.error} />}
      {!isOrder && (
        <Card size="small" className="admin11-therapy-filter">
          <Form form={filterForm} layout="inline" onFinish={query}>
            <Form.Item name="category" label="治疗类型">
              <Select
                allowClear
                placeholder="全部类型"
                options={categories.map((value) => ({ value, label: value }))}
                style={{ width: 148 }}
              />
            </Form.Item>
            <Form.Item name="search" label="治疗项目">
              <Input allowClear placeholder="输入项目名称或编码" />
            </Form.Item>
            <Form.Item name="reservation" label="是否预约">
              <Select
                allowClear
                placeholder="全部"
                style={{ width: 110 }}
                options={[
                  { value: 'yes', label: '是' },
                  { value: 'no', label: '否' },
                  { value: 'unset', label: '待配置' },
                ]}
              />
            </Form.Item>
            <Space>
              <Button type="primary" htmlType="submit">
                查询
              </Button>
              <Button
                onClick={() => {
                  filterForm.resetFields();
                  query({});
                }}
              >
                重置
              </Button>
            </Space>
          </Form>
        </Card>
      )}
      <ProTable<Project>
        headerTitle={`${title[catalog]}清单`}
        rowKey="name"
        columns={columns}
        dataSource={records.data?.rows || []}
        loading={records.busy}
        search={false}
        options={false}
        pagination={false}
        scroll={{ x: 'max-content' }}
        rowSelection={
          !isOrder && actions?.delete
            ? {
                selectedRowKeys: selected,
                getCheckboxProps: (row) => ({ disabled: row.billable }),
                onChange: (keys) => setSelected(keys.map(String)),
              }
            : undefined
        }
        toolBarRender={() => [
          ...(isOrder
            ? [
                <Input.Search
                  key="search"
                  allowClear
                  placeholder="搜索项目编码或名称"
                  onSearch={(value) => {
                    query({ search: value });
                  }}
                />,
              ]
            : []),
          ...(actions?.create
            ? [
                <Button key="create" type="primary" icon={<PlusOutlined />} onClick={() => setEditor({})}>
                  新增{title[catalog]}
                </Button>,
              ]
            : []),
          ...(!isOrder && actions?.delete
            ? [
                <Button
                  key="bulk"
                  danger
                  disabled={!selected.length}
                  onClick={() => {
                    const items = (records.data?.rows || []).filter((row) => selected.includes(row.name));
                    modal.confirm({
                      title: `删除选中的 ${items.length} 项治疗项目？`,
                      content: '系统会检查每个项目的业务引用。',
                      okText: '删除',
                      cancelText: '取消',
                      onOk: async () => {
                        try {
                          await api(
                            'admin_project_api.delete_therapy_items',
                            { items: items.map(({ name, version }) => ({ name, version })) },
                            true,
                          );
                          if (items.length === records.data?.rows.length && page > 1) setPage(page - 1);
                          refreshRows();
                          message.success('已删除所选治疗项目');
                        } catch (error) {
                          message.error((error as Error).message);
                          throw error;
                        }
                      },
                    });
                  }}
                >
                  批量删除
                </Button>,
              ]
            : []),
          ...(!isOrder
            ? [
                <Button key="simultaneous" onClick={() => setCombinationsOpen(true)}>
                  设置同时执行
                </Button>,
              ]
            : []),
        ]}
      />
      <div className="admin11-list-controls">
        <span>
          {records.data?.total === undefined ? '' : `共 ${records.data.total} 条 · `}第 {page} 页
        </span>
        <Space>
          <Button
            disabled={page === 1 || records.busy}
            onClick={() => {
              setSelected([]);
              setPage(page - 1);
            }}
          >
            上一页
          </Button>
          <Button
            disabled={!records.data?.has_more || records.busy}
            onClick={() => {
              setSelected([]);
              setPage(page + 1);
            }}
          >
            下一页
          </Button>
        </Space>
      </div>
      {editor && (
        <ProjectEditor
          catalog={catalog}
          project={editor.project}
          categories={categories}
          references={references.data}
          readOnly={!!editor.readOnly}
          onClose={() => setEditor(undefined)}
          onSaved={() => {
            setEditor(undefined);
            refreshRows();
          }}
        />
      )}
      {combinationsOpen && <SimultaneousTreatment onClose={() => setCombinationsOpen(false)} />}
    </>
  );
  if (isOrder) return listing;
  return (
    <div className="admin11-tree-layout">
      <Card title="治疗类型" size="small" className="admin11-tree">
        <Input
          allowClear
          value={typeSearch}
          placeholder="输入关键字过滤"
          onChange={(event) => setTypeSearch(event.target.value)}
        />
        <Tree
          blockNode
          selectedKeys={[filters.category ? `category:${filters.category}` : 'all']}
          onSelect={(keys) => {
            const key = String(keys[0] || 'all');
            const category = key === 'all' ? undefined : key.slice(9);
            filterForm.setFieldValue('category', category);
            query({ ...filters, category });
          }}
          treeData={[
            { key: 'all', title: '全部' },
            ...categories
              .filter((value) => value.toLowerCase().includes(typeSearch.trim().toLowerCase()))
              .map((value) => ({
                key: `category:${value}`,
                title: value,
              })),
          ]}
        />
      </Card>
      <div className="admin11-therapy-project-main">{listing}</div>
    </div>
  );
}
