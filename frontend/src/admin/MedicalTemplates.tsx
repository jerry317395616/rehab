import {
  type ActionType,
  DrawerForm,
  ModalForm,
  type ProColumns,
  ProFormDependency,
  ProFormSelect,
  ProFormText,
  ProFormTextArea,
  ProTable,
} from '@ant-design/pro-components';
import { Alert, App, Button, Form, Tabs, Tag } from 'antd';
import { useRef, useState } from 'react';
import { medicalTemplateKinds } from '../components/MedicalTemplateInput';
import { useRemote } from '../patient/shared';
import { api } from '../services/api';
import type { Row } from '../services/types';

const service = 'medical_templates';
const required = [{ required: true, message: '请填写或选择此项' }];
const scopes = { Personal: '个人级', Department: '科室级' };
const states: Record<string, string> = {
  Draft: '草稿',
  'In Review': '待审核',
  Rejected: '已驳回',
  Published: '已发布',
  Superseded: '历史版本',
  Withdrawn: '已停用',
  Discarded: '已作废',
};
const verbs: Record<string, string> = {
  submit: '提交审核',
  approve: '审核通过',
  reject: '审核驳回',
  publish: '发布个人模板',
  revise: '新建版本',
  discard: '作废草稿',
  withdraw: '停用版本',
};
type Option = { value: string; label: string };
type Catalog = {
  companies: Option[];
  departments: Option[];
  categories: Row[];
  placeholders: Record<string, string>;
  can_manage_categories: boolean;
};
type Editor = { row?: Row; copy?: Row };

export function MedicalTemplates({ refresh }: { refresh: number }) {
  const { message, modal } = App.useApp();
  const catalog = useRemote(() => api<Catalog>(`${service}.options`), [refresh]);
  const data = catalog.data;
  const categories = data?.categories || [];
  const categoriesById = new Map(categories.map((row) => [row.name, row]));
  const label = (row: Row) =>
    [categoriesById.get(row.parent_category)?.category_title, row.category_title].filter(Boolean).join(' / ');
  const [editor, setEditor] = useState<Editor>();
  const [category, setCategory] = useState<Row | null>();
  const [review, setReview] = useState<'approve' | 'reject'>();
  const [dirty, setDirty] = useState(false);
  const table = useRef<ActionType | undefined>(undefined);
  const [form] = Form.useForm<Row>();
  const row = editor?.row;
  const readOnly = !!row && !row.can_edit;

  const read = async (name: string) => {
    try {
      setEditor({ row: await api<Row>(`${service}.detail`, { name }) });
      setDirty(false);
    } catch (error) {
      message.error((error as Error).message);
    }
  };
  const command = async (action: string, note?: string) => {
    if (!row) return false;
    try {
      const updated = await api<Row>(
        `${service}.transition`,
        { name: row.name, expected: row.modified, action, note },
        true,
      );
      setEditor({ row: updated });
      setDirty(false);
      setReview(undefined);
      table.current?.reload();
      message.success(`${verbs[action]}已完成`);
      return true;
    } catch (error) {
      message.error((error as Error).message);
      return false;
    }
  };
  const confirm = (action: string) =>
    modal.confirm({
      title: verbs[action],
      content: row?.template_title,
      okText: '确认',
      onOk: async () => {
        if (!(await command(action))) throw new Error('模板状态未更新');
      },
    });
  const statusColumn: ProColumns<Row> = {
    title: '状态',
    dataIndex: 'status',
    valueType: 'select',
    valueEnum: states,
    render: (_, item) => (
      <Tag color={item.status === 'Published' ? 'success' : 'default'}>{states[item.status]}</Tag>
    ),
  };
  const columns: ProColumns<Row>[] = [
    { title: '模板名称', dataIndex: 'search', hideInTable: true, fieldProps: { maxLength: 100 } },
    { title: '模板名称', dataIndex: 'template_title', search: false },
    {
      title: '所属机构',
      dataIndex: 'company',
      valueType: 'select',
      fieldProps: { options: data?.companies },
    },
    {
      title: '文档分类',
      dataIndex: 'category_name',
      valueType: 'select',
      fieldProps: {
        options: categories.map((item) => ({ value: item.name, label: label(item) })),
        showSearch: { optionFilterProp: 'label' },
      },
      render: (_, item) => {
        const selected = categoriesById.get(item.category);
        return selected ? label(selected) : item.category;
      },
    },
    { title: '适用范围', dataIndex: 'scope', valueType: 'select', valueEnum: scopes },
    { title: '文书用途', dataIndex: 'document_kind', valueType: 'select', valueEnum: medicalTemplateKinds },
    { title: '科室', dataIndex: 'department', search: false },
    { title: '版本', dataIndex: 'revision', search: false, render: (_, item) => `V${item.revision}` },
    statusColumn,
    {
      title: '操作',
      valueType: 'option',
      fixed: 'right',
      width: 100,
      render: (_, item) => (
        <Button type="link" onClick={() => read(item.name)}>
          查看模板
        </Button>
      ),
    },
  ];
  const categoryColumns: ProColumns<Row>[] = [
    { title: '分类名称', dataIndex: 'category_title' },
    { title: '所属机构', dataIndex: 'company' },
    {
      title: '状态',
      dataIndex: 'enabled',
      render: (_, item) => (
        <Tag color={item.enabled ? 'success' : 'default'}>{item.enabled ? '启用' : '停用'}</Tag>
      ),
    },
    {
      title: '操作',
      valueType: 'option',
      render: (_, item) =>
        data?.can_manage_categories && (
          <Button type="link" onClick={() => setCategory(item)}>
            编辑分类
          </Button>
        ),
    },
  ];
  const roots: Row[] = categories
    .filter((item) => !item.parent_category)
    .map((item) => ({
      ...item,
      children: categories.filter((child) => child.parent_category === item.name),
    }));
  const initial = editor?.copy
    ? { ...editor.copy, template_title: `${editor.copy.template_title}（副本）` }
    : row || { scope: 'Personal', document_kind: 'Communication' };
  const operations = row
    ? [
        ...(row.can_edit ? [row.scope === 'Personal' ? 'publish' : 'submit', 'discard'] : []),
        ...(row.can_revise ? ['revise'] : []),
        ...(row.can_withdraw ? ['withdraw'] : []),
        ...(row.can_review ? ['approve', 'reject'] : []),
      ]
    : [];
  return (
    <>
      {catalog.error && <Alert showIcon type="error" title={catalog.error} />}
      <Tabs
        items={[
          {
            key: 'templates',
            label: '模板列表',
            children: (
              <ProTable<Row>
                headerTitle="病历模板"
                rowKey="name"
                columns={columns}
                actionRef={table}
                request={async ({ current, pageSize, ...params }) => {
                  const result = await api<{ rows: Row[]; total: number }>(`${service}.directory`, {
                    ...params,
                    page: current,
                    page_size: pageSize,
                  });
                  return { data: result.rows, total: result.total, success: true };
                }}
                onRequestError={(error) => message.error(error.message)}
                pagination={{ defaultPageSize: 20, pageSizeOptions: [10, 20, 50, 100] }}
                scroll={{ x: 'max-content' }}
                toolBarRender={() => [
                  <Button key="new" type="primary" onClick={() => setEditor({})}>
                    新建病历模板
                  </Button>,
                ]}
              />
            ),
          },
          {
            key: 'categories',
            label: '文档分类',
            children: (
              <ProTable<Row>
                headerTitle="文档分类"
                rowKey="name"
                columns={categoryColumns}
                loading={catalog.busy}
                dataSource={roots}
                search={false}
                pagination={false}
                toolBarRender={() =>
                  data?.can_manage_categories
                    ? [
                        <Button key="new" type="primary" onClick={() => setCategory(null)}>
                          新增分类
                        </Button>,
                      ]
                    : []
                }
              />
            ),
          },
        ]}
      />
      {editor && (
        <DrawerForm<Row>
          key={row?.name || (editor.copy ? `copy:${editor.copy.name}` : 'new')}
          open
          width={760}
          form={form}
          title={row ? `病历模板 · V${row.revision}` : editor.copy ? '复制为独立模板' : '新建病历模板'}
          drawerProps={{ destroyOnHidden: true }}
          clearOnDestroy
          initialValues={initial}
          onOpenChange={(open) => {
            if (!open) {
              setEditor(undefined);
              setDirty(false);
            }
          }}
          onValuesChange={(changed) => {
            setDirty(true);
            if ('company' in changed) form.setFieldValue('category', undefined);
          }}
          submitter={{
            searchConfig: { submitText: '保存草稿' },
            render: (_, defaults) => [
              ...(row
                ? [
                    <Button
                      key="copy"
                      onClick={() => {
                        setEditor({ copy: row });
                        setDirty(false);
                      }}
                    >
                      复制为独立模板
                    </Button>,
                  ]
                : []),
              ...operations.map((action) => (
                <Button
                  key={action}
                  disabled={dirty}
                  onClick={() =>
                    action === 'approve' || action === 'reject' ? setReview(action) : confirm(action)
                  }
                >
                  {verbs[action]}
                </Button>
              )),
              ...(readOnly
                ? [
                    <Button key="close" onClick={() => setEditor(undefined)}>
                      关闭
                    </Button>,
                  ]
                : defaults),
            ],
          }}
          onFinish={async (values) => {
            try {
              const updated = await api<Row>(
                `${service}.save`,
                { values, name: row?.name, expected: row?.modified, copied_from: editor.copy?.name },
                true,
              );
              setEditor({ row: updated });
              setDirty(false);
              table.current?.reload();
              message.success('模板草稿已保存');
              return false;
            } catch (error) {
              message.error((error as Error).message);
              return false;
            }
          }}
        >
          {row?.review_note && (
            <Alert
              showIcon
              type="info"
              title={row.review_note}
              description={[row.reviewed_by_name, row.reviewed_at].filter(Boolean).join(' · ')}
            />
          )}
          <ProFormText
            name="template_title"
            label="模板名称"
            rules={required}
            disabled={readOnly}
            fieldProps={{ maxLength: 140 }}
          />
          <ProFormSelect
            name="company"
            label="所属机构"
            options={data?.companies}
            rules={required}
            disabled={!!row}
          />
          <ProFormSelect name="scope" label="适用范围" valueEnum={scopes} rules={required} disabled={!!row} />
          <ProFormSelect
            name="document_kind"
            label="文书用途"
            valueEnum={medicalTemplateKinds}
            rules={required}
            disabled={!!row}
            fieldProps={{ 'aria-label': '文书用途' }}
          />
          <ProFormDependency name={['company', 'scope']}>
            {({ company, scope }) => (
              <>
                {scope === 'Department' && (
                  <ProFormSelect
                    name="department"
                    label="适用科室"
                    options={data?.departments}
                    rules={required}
                    disabled={!!row}
                  />
                )}
                <ProFormSelect
                  name="category"
                  label="文档分类"
                  rules={required}
                  disabled={readOnly}
                  options={categories
                    .filter(
                      (item) => item.company === company && (item.enabled || item.name === row?.category),
                    )
                    .map((item) => ({ value: item.name, label: label(item) }))}
                />
              </>
            )}
          </ProFormDependency>
          <ProFormTextArea
            name="body"
            label="模板正文"
            rules={required}
            disabled={readOnly}
            fieldProps={{ rows: 6, maxLength: 8000 }}
            extra={Object.entries(data?.placeholders || {})
              .map(([key, description]) => `${description} {{${key}}}`)
              .join('　')}
          />
          {!!row?.history?.length && (
            <ProTable<Row>
              headerTitle="版本记录"
              rowKey="name"
              search={false}
              options={false}
              pagination={false}
              dataSource={row.history}
              columns={[
                { title: '版本', dataIndex: 'revision' },
                statusColumn,
                {
                  title: '操作',
                  valueType: 'option',
                  render: (_, item) => (
                    <Button type="link" onClick={() => read(item.name)}>
                      查看此版本
                    </Button>
                  ),
                },
              ]}
            />
          )}
        </DrawerForm>
      )}
      {review && (
        <ModalForm<Row>
          title={verbs[review]}
          open
          onOpenChange={(open) => !open && setReview(undefined)}
          submitter={{ searchConfig: { submitText: verbs[review] } }}
          onFinish={({ note }) => command(review, note)}
        >
          <ProFormTextArea name="note" label="审核意见" rules={required} fieldProps={{ maxLength: 2000 }} />
        </ModalForm>
      )}
      {category !== undefined && (
        <ModalForm<Row>
          title={category ? '编辑文档分类' : '新增文档分类'}
          open
          onOpenChange={(open) => !open && setCategory(undefined)}
          initialValues={category || { enabled: 1 }}
          submitter={{ searchConfig: { submitText: '保存分类' } }}
          onFinish={async (values) => {
            try {
              await api(
                `${service}.save_category`,
                { values, name: category?.name, expected: category?.modified },
                true,
              );
              setCategory(undefined);
              catalog.reload();
              message.success('文档分类已保存');
              return true;
            } catch (error) {
              message.error((error as Error).message);
              return false;
            }
          }}
        >
          <ProFormSelect
            name="company"
            label="所属机构"
            options={data?.companies}
            rules={required}
            disabled={!!category}
          />
          <ProFormText
            name="category_title"
            label="分类名称"
            rules={required}
            fieldProps={{ maxLength: 140 }}
          />
          <ProFormDependency name={['company']}>
            {({ company }) => (
              <ProFormSelect
                name="parent_category"
                label="上级分类"
                disabled={!!category}
                placeholder="留空表示一级分类"
                options={roots
                  .filter((item) => item.company === company)
                  .map((item) => ({ value: item.name, label: item.category_title }))}
              />
            )}
          </ProFormDependency>
          <ProFormSelect
            name="enabled"
            label="状态"
            rules={required}
            options={[
              { value: 1, label: '启用' },
              { value: 0, label: '停用' },
            ]}
          />
        </ModalForm>
      )}
    </>
  );
}
