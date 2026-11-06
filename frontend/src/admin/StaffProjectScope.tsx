import { PlusOutlined } from '@ant-design/icons';
import {
  type ActionType,
  DrawerForm,
  ModalForm,
  type ProColumns,
  ProFormDependency,
  type ProFormInstance,
  ProFormSelect,
  ProFormText,
  ProFormTextArea,
  ProTable,
} from '@ant-design/pro-components';
import { Alert, App, Button, Space, Tag } from 'antd';
import { useRef, useState } from 'react';
import { useRemote } from '../patient/shared';
import { api } from '../services/api';

type Choice = { value: string; label: string };
type Target = { company: string; therapist: string; therapy_type?: string; note?: string };
type Query = Partial<Pick<Target, 'company' | 'therapist' | 'therapy_type'>> & { refresh?: number };
type Relation = Target & {
  name: string;
  person: string;
  project: string;
  status: 'Allowed' | 'Removed' | 'Restricted';
  sources: string[];
  modified?: string;
};
type Profile = {
  company: string;
  therapist: string;
  person: Choice;
  scope_mode: 'Exceptions' | 'Restricted';
  mentor?: string;
  mentor_choice?: Choice;
  projects: Choice[];
  version?: string;
};
type ScopeValues = { scope_mode: Profile['scope_mode']; mentor?: string; projects?: string[]; note: string };
const service = 'staff_project_api';
const required = [{ required: true, message: '请填写或选择此项' }];
const statusNames = { Allowed: '范围内', Removed: '已解除', Restricted: '范围外' };
const sourceNames: Record<string, string> = {
  Scope: '项目对照',
  Shift: '已核验班次',
  Qualification: '已核验资质',
  Mentor: '带教范围',
};
const selectSearch = { showSearch: { filterOption: false } } as const;

async function choices(
  company: string | undefined,
  kind: 'staff' | 'project',
  search?: string,
  activeOnly = false,
) {
  if (!company) return [];
  return api<Choice[]>(`${service}.choices`, { company, kind, search, active_only: activeOnly ? 1 : 0 });
}

export default function StaffProjectScope({ refresh }: { refresh: number }) {
  const { message } = App.useApp();
  const actionRef = useRef<ActionType | null>(null);
  const formRef = useRef<ProFormInstance<Query> | undefined>(undefined);
  const targetForm = useRef<ProFormInstance<Target> | undefined>(undefined);
  const [company, setCompany] = useState<string>();
  const [target, setTarget] = useState<'add' | 'scope'>();
  const [removing, setRemoving] = useState<Relation>();
  const [profile, setProfile] = useState<Profile>();
  const options = useRemote(
    () => api<{ companies: Choice[]; can_edit: boolean }>(`${service}.options`),
    [refresh],
  );
  const companies = options.data?.companies;

  function failure(error: unknown) {
    message.error((error as Error).message);
    return false;
  }

  async function read(target: Target) {
    return api<Profile>(`${service}.detail`, { company: target.company, therapist: target.therapist });
  }

  async function change(target: Target, action: 'allow' | 'remove', expected?: string) {
    const result = await api<{ allowed: boolean }>(
      `${service}.change_project`,
      { ...target, action, expected },
      true,
    );
    if (action === 'allow' && !result.allowed) {
      message.warning('对照已保存。该项目当前仍受带教范围限制。');
    } else {
      message.success(action === 'allow' ? '对照已保存' : '已解除项目对照');
    }
    actionRef.current?.reload();
  }

  const columns: ProColumns<Relation>[] = [
    {
      title: '机构',
      dataIndex: 'company',
      hideInTable: true,
      valueType: 'select',
      fieldProps: { options: companies, showSearch: true, 'aria-label': '筛选机构' },
    },
    {
      title: '治疗师',
      dataIndex: 'therapist',
      hideInTable: true,
      valueType: 'select',
      params: { company },
      request: ({ company, keyWords }) => choices(company, 'staff', keyWords),
      fieldProps: { ...selectSearch, 'aria-label': '筛选治疗师' },
    },
    {
      title: '治疗项目',
      dataIndex: 'therapy_type',
      hideInTable: true,
      valueType: 'select',
      params: { company },
      request: ({ company, keyWords }) => choices(company, 'project', keyWords),
      fieldProps: { ...selectSearch, 'aria-label': '筛选治疗项目' },
    },
    { title: '治疗师', dataIndex: 'person', search: false },
    { title: '治疗项目', dataIndex: 'project', search: false },
    {
      title: '对照来源',
      dataIndex: 'sources',
      search: false,
      render: (_, row) => row.sources.map((source) => sourceNames[source] || source).join('、'),
    },
    {
      title: '业务范围',
      dataIndex: 'status',
      search: false,
      render: (_, row) => (
        <Tag color={row.status === 'Allowed' ? 'success' : 'default'}>{statusNames[row.status]}</Tag>
      ),
    },
    {
      title: '操作',
      valueType: 'option',
      hideInTable: !options.data?.can_edit,
      render: (_, row) => (
        <Space>
          <Button type="link" onClick={() => void read(row).then(setProfile).catch(failure)}>
            配置范围
          </Button>
          {row.status !== 'Removed' && (
            <Button type="link" danger onClick={() => setRemoving(row)}>
              解除
            </Button>
          )}
        </Space>
      ),
    },
  ];

  return (
    <>
      {options.error && <Alert type="error" showIcon title={options.error} />}
      <ProTable<Relation, Query>
        actionRef={actionRef}
        formRef={formRef}
        rowKey="name"
        columns={columns}
        params={{ refresh }}
        search={{ labelWidth: 'auto', defaultCollapsed: false }}
        form={{
          onValuesChange: (changed) => {
            if ('company' in changed) {
              setCompany(changed.company);
              formRef.current?.setFieldsValue({ therapist: undefined, therapy_type: undefined });
            }
          },
        }}
        onReset={() => setCompany(undefined)}
        request={async ({ current, pageSize, company, therapist, therapy_type }) => {
          if (!company) return { data: [], total: 0, success: true };
          const result = await api<{ rows: Relation[]; total: number }>(`${service}.directory`, {
            company,
            therapist,
            therapy_type,
            page: current,
            page_size: pageSize,
          });
          return { data: result.rows, total: result.total, success: true };
        }}
        onRequestError={(error) => message.error(error.message)}
        pagination={{ defaultPageSize: 20, pageSizeOptions: [10, 20, 50], showSizeChanger: true }}
        locale={{ emptyText: company ? '暂无符合条件的项目对照' : '请选择机构后查询人员项目对照' }}
        toolBarRender={() =>
          options.data?.can_edit
            ? [
                <Button key="scope" onClick={() => setTarget('scope')}>
                  配置人员范围
                </Button>,
                <Button key="add" type="primary" icon={<PlusOutlined />} onClick={() => setTarget('add')}>
                  新增对照
                </Button>,
              ]
            : []
        }
      />
      {target && (
        <ModalForm<Target>
          key={target}
          name="staff-project-target"
          title={target === 'add' ? '新增对照' : '选择范围维护人员'}
          open
          initialValues={{ company }}
          modalProps={{ destroyOnHidden: true }}
          onOpenChange={(open) => {
            if (!open) setTarget(undefined);
          }}
          onValuesChange={(changed) => {
            if ('company' in changed)
              targetForm.current?.setFieldsValue({ therapist: undefined, therapy_type: undefined });
          }}
          formRef={targetForm}
          submitter={{ searchConfig: { submitText: target === 'add' ? '保存对照' : '继续' } }}
          onFinish={async (values) => {
            try {
              const current = await read(values);
              if (target === 'scope') setProfile(current);
              else await change(values, 'allow', current.version);
              setTarget(undefined);
              return true;
            } catch (error) {
              return failure(error);
            }
          }}
        >
          <ProFormSelect
            name="company"
            label="机构"
            options={companies}
            rules={required}
            fieldProps={{ showSearch: true, 'aria-label': '所属机构' }}
          />
          <ProFormDependency name={['company']}>
            {({ company }) => (
              <>
                <ProFormSelect
                  name="therapist"
                  label="治疗师"
                  rules={required}
                  params={{ company }}
                  request={({ company, keyWords }) => choices(company, 'staff', keyWords)}
                  fieldProps={{ ...selectSearch, 'aria-label': '选择治疗师' }}
                />
                {target === 'add' && (
                  <ProFormSelect
                    name="therapy_type"
                    label="治疗项目"
                    rules={required}
                    params={{ company }}
                    request={({ company, keyWords }) => choices(company, 'project', keyWords, true)}
                    fieldProps={{ ...selectSearch, 'aria-label': '选择治疗项目' }}
                  />
                )}
              </>
            )}
          </ProFormDependency>
          {target === 'add' && (
            <ProFormTextArea name="note" label="变更原因" rules={required} fieldProps={{ maxLength: 1000 }} />
          )}
        </ModalForm>
      )}
      {removing && (
        <ModalForm<{ note: string }>
          name="staff-project-remove"
          title="解除项目对照"
          open
          modalProps={{ destroyOnHidden: true }}
          onOpenChange={(open) => {
            if (!open) setRemoving(undefined);
          }}
          submitter={{ searchConfig: { submitText: '确认解除' } }}
          onFinish={async ({ note }) => {
            try {
              await change(
                {
                  company: removing.company,
                  therapist: removing.therapist,
                  therapy_type: removing.therapy_type,
                  note,
                },
                'remove',
                removing.modified,
              );
              setRemoving(undefined);
              return true;
            } catch (error) {
              return failure(error);
            }
          }}
        >
          <Alert
            type="warning"
            showIcon
            title={`${removing.person} · ${removing.project}`}
            description="解除后，新的派工和排程会即时校验该项目范围。"
          />
          <ProFormTextArea name="note" label="解除原因" rules={required} fieldProps={{ maxLength: 1000 }} />
        </ModalForm>
      )}
      {profile && (
        <DrawerForm<ScopeValues>
          name="staff-project-profile"
          title={`业务范围 · ${profile.person.label}`}
          open
          width={600}
          drawerProps={{ destroyOnHidden: true }}
          initialValues={{
            scope_mode: profile.scope_mode,
            mentor: profile.mentor,
            projects: profile.projects.map((item) => item.value),
          }}
          onOpenChange={(open) => {
            if (!open) setProfile(undefined);
          }}
          submitter={{ searchConfig: { submitText: '保存范围' } }}
          onFinish={async (values) => {
            try {
              await api(
                `${service}.configure`,
                {
                  values: { ...values, company: profile.company, therapist: profile.therapist },
                  expected: profile.version,
                },
                true,
              );
              setProfile(undefined);
              actionRef.current?.reload();
              message.success('业务范围已生效');
              return true;
            } catch (error) {
              return failure(error);
            }
          }}
        >
          <ProFormText label="机构" fieldProps={{ value: profile.company, readOnly: true }} />
          <ProFormSelect
            name="scope_mode"
            label="范围方式"
            rules={required}
            options={[
              { value: 'Exceptions', label: '按资质和班次，应用已设对照' },
              { value: 'Restricted', label: '只允许指定项目' },
            ]}
          />
          <ProFormSelect
            name="mentor"
            label="带教老师"
            tooltip="实习人员的可执行项目同时受带教老师项目范围限制。"
            request={async ({ keyWords }) => {
              const rows = await choices(profile.company, 'staff', keyWords);
              const existing = profile.mentor_choice;
              if (existing && !rows.some((row) => row.value === existing.value)) rows.unshift(existing);
              return rows.filter((row) => row.value !== profile.therapist);
            }}
            fieldProps={{ ...selectSearch, 'aria-label': '带教老师' }}
          />
          <ProFormSelect
            name="projects"
            label="指定项目"
            mode="multiple"
            request={async ({ keyWords }) => {
              const rows = await choices(profile.company, 'project', keyWords, true);
              return [...new Map([...rows, ...profile.projects].map((row) => [row.value, row])).values()];
            }}
            fieldProps={{ ...selectSearch, 'aria-label': '指定项目', maxTagCount: 4 }}
          />
          <ProFormTextArea name="note" label="变更原因" rules={required} fieldProps={{ maxLength: 1000 }} />
        </DrawerForm>
      )}
    </>
  );
}
