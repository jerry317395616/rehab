import { DeleteOutlined, EditOutlined, EyeOutlined, PlusOutlined } from '@ant-design/icons';
import {
  type ActionType,
  ModalForm,
  type ProColumns,
  type ProFormInstance,
  ProTable,
} from '@ant-design/pro-components';
import { Alert, App, Button, Card, Form, Input, InputNumber, Select, Space, Switch, Tag, Tree } from 'antd';
import { useRef, useState } from 'react';
import { navigationHref } from '../components/navigation';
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

type Project = ProjectValues & {
  name: string;
  version: string;
  billable?: boolean;
  native_disabled?: boolean;
  tcm_labels?: { name: string; label: string; company: string; enabled: boolean }[];
};
type CatalogPage = {
  rows: Project[];
  total: number;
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
    <ModalForm<ProjectValues>
      open
      form={form}
      title={`${readOnly ? '查看' : project ? '编辑' : '新增'}${title[catalog]}`}
      width={isOrder ? 560 : 970}
      disabled={readOnly}
      submitter={
        readOnly
          ? false
          : {
              searchConfig: { submitText: '保存' },
              submitButtonProps: { disabled: options.busy || !!options.error },
            }
      }
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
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
          return true;
        } catch (error) {
          message.error((error as Error).message);
          return false;
        }
      }}
    >
      {options.error && <Alert type="error" showIcon title={options.error} />}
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
                <Select showSearch={{ optionFilterProp: 'label' }} options={choices} loading={options.busy} />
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
          <Switch disabled={!isOrder && !!project} />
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
    </ModalForm>
  );
}

export default function ProjectManagement({
  catalog,
  refresh,
  canViewChargeMapping,
  canViewClinicalTemplates,
}: {
  catalog: Catalog;
  refresh: number;
  canViewChargeMapping: boolean;
  canViewClinicalTemplates: boolean;
}) {
  const table = useRef<ActionType>(undefined);
  const filterForm = useRef<ProFormInstance>(undefined);
  const [category, setCategory] = useState<string>();
  const [typeSearch, setTypeSearch] = useState('');
  const [editor, setEditor] = useState<{ project?: Project; readOnly?: boolean }>();
  const [availability, setAvailability] = useState<Project>();
  const [selected, setSelected] = useState<Project[]>([]);
  const [actions, setActions] = useState<CatalogPage['actions']>();
  const [combinationsOpen, setCombinationsOpen] = useState(false);
  const { message, modal } = App.useApp();
  const isOrder = catalog === 'order';
  const references = useRemote(
    () => (isOrder ? Promise.resolve(undefined) : api<TherapyOptions>('admin_project_api.therapy_options')),
    [catalog, refresh],
  );
  const categories = [...new Set(references.data?.projects.map((row) => row.category))].sort();
  const refreshRows = () => {
    setSelected([]);
    table.current?.reload(true);
    if (!isOrder) references.reload();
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
          title: '中医分类标签',
          render: (_, row) =>
            row.tcm_labels?.length ? (
              <Space size={4} wrap>
                {row.tcm_labels.map((item) => (
                  <Tag key={item.name} title={item.company} color={item.enabled ? 'processing' : 'default'}>
                    {item.label}
                    {!item.enabled && '（停用）'}
                  </Tag>
                ))}
              </Space>
            ) : (
              '—'
            ),
        },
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
            valueType: 'index' as const,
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
          {!isOrder && actions?.write && !(row.native_disabled && row.billable) && (
            <Button type="link" danger={row.enabled} onClick={() => setAvailability(row)}>
              {row.enabled ? '停用' : '恢复使用'}
            </Button>
          )}
          {!isOrder && row.billable && canViewChargeMapping && (
            <Button
              type="link"
              href={navigationHref(`/08/03?${new URLSearchParams({ therapy_type: row.name })}`)}
            >
              收费项目对照
            </Button>
          )}
          {!isOrder && !!row.tcm_labels?.length && canViewClinicalTemplates && (
            <Button
              type="link"
              href={navigationHref(`/12/11?${new URLSearchParams({ therapy_type: row.name })}`)}
            >
              专项字段模板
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
      <ProTable<Project>
        headerTitle={`${title[catalog]}清单`}
        rowKey="name"
        actionRef={table}
        formRef={filterForm}
        params={{ refresh }}
        columns={[
          { title: '项目名称或编码', dataIndex: 'search', hideInTable: true },
          ...(!isOrder
            ? [
                {
                  title: '治疗类型',
                  dataIndex: 'category',
                  hideInTable: true,
                  valueType: 'select' as const,
                  fieldProps: { options: categories.map((value) => ({ value, label: value })) },
                },
                {
                  title: '是否预约',
                  dataIndex: 'reservation',
                  hideInTable: true,
                  valueEnum: { yes: '是', no: '否', unset: '待配置' },
                },
                {
                  title: '状态',
                  dataIndex: 'status',
                  hideInTable: true,
                  valueType: 'select' as const,
                  valueEnum: { enabled: '启用', disabled: '停用' },
                },
              ]
            : []),
          ...columns.map((column) => ({ ...column, hideInSearch: true })),
        ]}
        request={async ({ current, pageSize, search, category, reservation, status }) => {
          setSelected([]);
          const result = await api<CatalogPage>('admin_project_api.directory', {
            catalog,
            page: current,
            page_size: pageSize,
            search,
            category,
            reservation,
            status,
          });
          setActions(result.actions);
          return { data: result.rows, total: result.total, success: true };
        }}
        onRequestError={(error) => message.error(error.message)}
        onSubmit={(values) => setCategory(values.category)}
        onReset={() => setCategory(undefined)}
        pagination={{ defaultPageSize: 20, pageSizeOptions: [10, 20], showSizeChanger: true }}
        scroll={{ x: 'max-content' }}
        rowSelection={
          !isOrder && actions?.delete
            ? {
                selectedRowKeys: selected.map((row) => row.name),
                getCheckboxProps: (row) => ({ disabled: row.billable }),
                onChange: (_, rows) => setSelected(rows),
              }
            : undefined
        }
        toolBarRender={() => [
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
                    const items = selected;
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
      {availability && (
        <ModalForm<{ reason: string }>
          open
          width={520}
          title={`${availability.enabled ? '停用' : '恢复'}治疗项目 · ${availability.label}`}
          onOpenChange={(open) => {
            if (!open) setAvailability(undefined);
          }}
          submitter={{
            searchConfig: { submitText: availability.enabled ? '确认停用' : '确认恢复' },
            submitButtonProps: { danger: availability.enabled },
          }}
          onFinish={async ({ reason }) => {
            try {
              await api(
                'admin_project_api.set_therapy_availability',
                {
                  name: availability.name,
                  expected_version: availability.version,
                  enabled: !availability.enabled,
                  reason,
                },
                true,
              );
              message.success(availability.enabled ? '治疗项目已停用' : '治疗项目已恢复');
              setAvailability(undefined);
              refreshRows();
              return true;
            } catch (error) {
              message.error((error as Error).message);
              return false;
            }
          }}
        >
          {availability.enabled && (
            <Alert type="info" showIcon title="新医嘱、套餐与组套将不再提供该项目，历史记录继续保留。" />
          )}
          <Form.Item
            name="reason"
            label="办理原因"
            rules={[{ required: true, whitespace: true, message: '请填写原因' }]}
          >
            <Input.TextArea maxLength={500} rows={3} />
          </Form.Item>
        </ModalForm>
      )}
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
          selectedKeys={[category ? `category:${category}` : 'all']}
          onSelect={(keys) => {
            const key = String(keys[0] || 'all');
            const category = key === 'all' ? undefined : key.slice(9);
            filterForm.current?.setFieldValue('category', category);
            filterForm.current?.submit();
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
