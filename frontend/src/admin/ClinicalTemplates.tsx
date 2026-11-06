import { PlusOutlined } from '@ant-design/icons';
import {
  type ActionType,
  DrawerForm,
  ModalForm,
  type ProColumns,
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
import { Alert, App, Button, Form, Space, Tag } from 'antd';
import { useRef, useState } from 'react';
import { useRemote } from '../patient/shared';
import { api } from '../services/api';

type Choice = { value: string; label: string; disabled?: boolean };
type Options = {
  companies: Choice[];
  projects: Choice[];
  categories: (Choice & { company: string })[];
  can_create: boolean;
};
type Field = {
  field_key?: string;
  field_label: string;
  value_type: string;
  is_required?: boolean | number;
  unit?: string;
  use_bounds?: boolean | number;
  minimum_value?: number;
  maximum_value?: number;
  choices?: string;
};
type Values = {
  company?: string;
  therapy_type?: string;
  category?: string;
  template_title?: string;
  clinical_reference?: string;
  form_fields?: Field[];
};
type Template = Values & {
  name: string;
  modified: string;
  revision: number;
  status: string;
  category_name?: string;
  review_note?: string;
  reviewed_by_name?: string;
  reviewed_at?: string;
  can_edit?: boolean;
  can_discard?: boolean;
  can_clone?: boolean;
  can_publish?: boolean;
  can_withdraw?: boolean;
};

const service = 'care_template_api';
const required = [{ required: true, message: '请填写或选择此项' }];
const statuses: Record<string, string> = {
  Draft: '草稿',
  Published: '已发布',
  Superseded: '历史版本',
  Withdrawn: '已停用',
  Discarded: '已作废',
};
const fieldTypes = [
  { value: 'Text', label: '文本' },
  { value: 'Number', label: '数值' },
  { value: 'Choice', label: '单选' },
  { value: 'Check', label: '是／否' },
  { value: 'Acupoints', label: '穴位' },
];
const starterFields: Field[] = [
  { field_label: '器具及规格', value_type: 'Text' },
  { field_label: '治疗手法', value_type: 'Text' },
  { field_label: '用药及处方依据', value_type: 'Text' },
  { field_label: '实际操作时长', value_type: 'Number', unit: '分钟' },
];
const actions = { publish: '审核发布', withdraw: '停用模板', discard: '作废草稿' };
type Review = keyof typeof actions;

export default function ClinicalTemplates({
  initialProject,
  refresh,
}: {
  initialProject?: string;
  refresh: number;
}) {
  const { message } = App.useApp();
  const actionRef = useRef<ActionType | null>(null);
  const options = useRemote(() => api<Options>(`${service}.options`), [refresh]);
  const refs = options.data;
  const [editing, setEditing] = useState<Template | null>();
  const [review, setReview] = useState<Review>();
  const [dirty, setDirty] = useState(false);
  const [working, setWorking] = useState(false);
  const [form] = Form.useForm<Values>();
  const company = Form.useWatch('company', form);
  const readOnly = !!editing && !editing.can_edit;
  const projectChoices = refs?.projects.map(({ value, label }) => ({ value, label }));
  const activeProjects = refs?.projects.filter((p) => !p.disabled || p.value === editing?.therapy_type);
  const categories = refs?.categories.filter((c) => c.company === (company || editing?.company));
  const load = async (name: string) => {
    try {
      setEditing(await api<Template>(`${service}.detail`, { name }));
    } catch (error) {
      message.error((error as Error).message);
    }
  };
  const command = async (action: Review | 'clone', note?: string) => {
    if (!editing || working) return false;
    setWorking(true);
    try {
      const result = await api<Template>(
        `${service}.transition`,
        {
          name: editing.name,
          expected_modified: editing.modified,
          action,
          note,
        },
        true,
      );
      setReview(undefined);
      setDirty(false);
      form.setFieldsValue(result);
      setEditing(result);
      actionRef.current?.reload();
      message.success(action === 'clone' ? '已建立新版本草稿' : '模板状态已更新');
      return true;
    } catch (error) {
      message.error((error as Error).message);
      return false;
    } finally {
      setWorking(false);
    }
  };
  const columns: ProColumns<Template>[] = [
    { title: '模板名称', dataIndex: 'search', hideInTable: true, fieldProps: { maxLength: 100 } },
    { title: '模板名称', dataIndex: 'template_title', search: false },
    {
      title: '机构',
      dataIndex: 'company',
      valueType: 'select',
      fieldProps: { options: refs?.companies, showSearch: true },
    },
    {
      title: '治疗项目',
      dataIndex: 'therapy_type',
      valueType: 'select',
      fieldProps: {
        options: projectChoices,
        showSearch: { optionFilterProp: 'label' },
        popupMatchSelectWidth: 400,
      },
    },
    { title: '中医分类', dataIndex: 'category_name', search: false },
    { title: '版本', dataIndex: 'revision', search: false },
    {
      title: '状态',
      dataIndex: 'status',
      valueType: 'select',
      valueEnum: statuses,
      render: (_, row) => (
        <Tag color={row.status === 'Published' ? 'success' : 'default'}>{statuses[row.status]}</Tag>
      ),
    },
    {
      title: '操作',
      valueType: 'option',
      render: (_, row) => (
        <Button type="link" onClick={() => load(row.name)}>
          查看模板
        </Button>
      ),
    },
  ];
  return (
    <>
      {options.error && <Alert type="error" showIcon title={options.error} />}
      <ProTable<Template>
        actionRef={actionRef}
        headerTitle="中医专项字段模板"
        rowKey="name"
        columns={columns}
        params={{ refresh }}
        form={{ initialValues: { therapy_type: initialProject } }}
        search={{ labelWidth: 'auto' }}
        request={async ({ current, pageSize, search, company, therapy_type, status }) => {
          const result = await api<{ rows: Template[]; total: number }>(`${service}.directory`, {
            page: current,
            page_size: pageSize,
            search,
            company,
            therapy_type,
            status,
          });
          return { data: result.rows, total: result.total, success: true };
        }}
        onRequestError={(error) => message.error(error.message)}
        pagination={{ defaultPageSize: 20, pageSizeOptions: [10, 20, 50], showSizeChanger: true }}
        toolBarRender={() =>
          refs?.can_create
            ? [
                <Button key="new" type="primary" icon={<PlusOutlined />} onClick={() => setEditing(null)}>
                  新增模板
                </Button>,
              ]
            : []
        }
      />
      {editing !== undefined && (
        <DrawerForm<Values>
          key={editing?.name || 'new'}
          open
          title={editing ? `专项字段模板 · ${statuses[editing.status]}` : '新增专项字段模板'}
          form={form}
          width={860}
          drawerProps={{ destroyOnHidden: true }}
          clearOnDestroy
          disabled={readOnly}
          initialValues={editing || { therapy_type: initialProject, form_fields: starterFields }}
          onOpenChange={(open) => {
            if (!open) {
              setDirty(false);
              setEditing(undefined);
            }
          }}
          onValuesChange={(changed) => {
            setDirty(true);
            if ('company' in changed) form.setFieldValue('category', undefined);
          }}
          submitter={{
            searchConfig: { submitText: '保存草稿' },
            render: (_, buttons) => [
              ...(editing?.can_publish
                ? [
                    <Button key="publish" disabled={dirty || working} onClick={() => setReview('publish')}>
                      审核发布
                    </Button>,
                  ]
                : []),
              ...(editing?.can_clone
                ? [
                    <Button key="clone" disabled={working} loading={working} onClick={() => command('clone')}>
                      复制为新版本
                    </Button>,
                  ]
                : []),
              ...(editing?.can_withdraw
                ? [
                    <Button key="withdraw" danger disabled={working} onClick={() => setReview('withdraw')}>
                      停用模板
                    </Button>,
                  ]
                : []),
              ...(editing?.can_discard
                ? [
                    <Button
                      key="discard"
                      danger
                      disabled={dirty || working}
                      onClick={() => setReview('discard')}
                    >
                      作废草稿
                    </Button>,
                  ]
                : []),
              ...(readOnly
                ? [
                    <Button key="close" disabled={working} onClick={() => setEditing(undefined)}>
                      关闭
                    </Button>,
                  ]
                : buttons),
            ],
          }}
          onFinish={async (values) => {
            try {
              const result = await api<Template>(
                `${service}.save`,
                {
                  values,
                  name: editing?.name,
                  expected_modified: editing?.modified,
                },
                true,
              );
              setDirty(false);
              form.setFieldsValue(result);
              setEditing(result);
              actionRef.current?.reload();
              message.success('草稿已保存');
              return false;
            } catch (error) {
              message.error((error as Error).message);
              return false;
            }
          }}
        >
          {editing?.review_note && (
            <Alert
              showIcon
              type="info"
              title={editing.review_note}
              description={[editing.reviewed_by_name, editing.reviewed_at].filter(Boolean).join(' · ')}
            />
          )}
          <ProFormText
            name="template_title"
            label="模板名称"
            rules={required}
            fieldProps={{ maxLength: 140 }}
          />
          <ProFormGroup>
            <ProFormSelect
              name="company"
              label="所属机构"
              width="md"
              options={refs?.companies}
              rules={required}
              disabled={!!editing}
              fieldProps={{ 'aria-label': '所属机构' }}
              showSearch
            />
            <ProFormSelect
              name="therapy_type"
              label="治疗项目"
              width="md"
              options={activeProjects}
              rules={required}
              disabled={!!editing}
              fieldProps={{ 'aria-label': '治疗项目' }}
              showSearch
            />
            <ProFormSelect
              name="category"
              label="中医分类"
              width="md"
              options={categories}
              rules={required}
              fieldProps={{ 'aria-label': '中医分类' }}
              showSearch
            />
          </ProFormGroup>
          <ProFormTextArea
            name="clinical_reference"
            label="院内表单依据"
            fieldProps={{ maxLength: 4000, rows: 2 }}
          />
          <ProFormList
            name="form_fields"
            label="专项采集字段"
            min={1}
            max={100}
            alwaysShowItemLabel
            copyIconProps={false}
            deleteIconProps={readOnly ? false : undefined}
            creatorButtonProps={readOnly ? false : { creatorButtonText: '新增采集字段' }}
            creatorRecord={{ value_type: 'Text' }}
          >
            <ProFormText name="field_key" hidden />
            <ProFormGroup>
              <ProFormText
                name="field_label"
                label="字段名称"
                width="md"
                rules={required}
                fieldProps={{ maxLength: 120 }}
              />
              <ProFormSelect
                name="value_type"
                label="录入类型"
                width="sm"
                options={fieldTypes}
                rules={required}
                fieldProps={{ 'aria-label': '录入类型' }}
              />
              <ProFormSwitch name="is_required" label="必填" />
            </ProFormGroup>
            <ProFormDependency name={['value_type', 'use_bounds']}>
              {({ value_type, use_bounds }) =>
                value_type === 'Number' ? (
                  <ProFormGroup>
                    <ProFormText name="unit" label="单位" width="xs" fieldProps={{ maxLength: 40 }} />
                    <ProFormSwitch name="use_bounds" label="校验范围" />
                    {use_bounds && (
                      <>
                        <ProFormDigit
                          name="minimum_value"
                          label="最小值"
                          width="xs"
                          min={-1000000000}
                          max={1000000000}
                          rules={required}
                        />
                        <ProFormDigit
                          name="maximum_value"
                          label="最大值"
                          width="xs"
                          min={-1000000000}
                          max={1000000000}
                          rules={required}
                        />
                      </>
                    )}
                  </ProFormGroup>
                ) : value_type === 'Choice' ? (
                  <ProFormTextArea
                    name="choices"
                    label="单选选项（每行一项）"
                    rules={required}
                    fieldProps={{ rows: 2 }}
                  />
                ) : null
              }
            </ProFormDependency>
          </ProFormList>
        </DrawerForm>
      )}
      {review && (
        <ModalForm<{ note: string }>
          open
          title={actions[review]}
          onOpenChange={(open) => {
            if (!open) setReview(undefined);
          }}
          onFinish={({ note }) => command(review, note)}
          submitter={{ searchConfig: { submitText: actions[review] } }}
        >
          <Space orientation="vertical">
            {review === 'publish' && (
              <Alert type="info" showIcon title="发布后供本机构该项目的新治疗记录使用。" />
            )}
            {review !== 'publish' && <Alert type="info" showIcon title="操作后保留原版本及历史记录。" />}
          </Space>
          <ProFormTextArea name="note" label="办理说明" rules={required} fieldProps={{ maxLength: 2000 }} />
        </ModalForm>
      )}
    </>
  );
}
