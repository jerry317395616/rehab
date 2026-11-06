import {
  ModalForm,
  ProFormDatePicker,
  ProFormDependency,
  ProFormSelect,
  ProFormText,
} from '@ant-design/pro-components';
import { App, Form } from 'antd';
import dayjs from 'dayjs';
import { api } from '../services/api';
import type { Row } from '../services/types';

export type Choice = { value: string; label: string };
export const teamRoles: Record<string, string> = {
  Member: '治疗师',
  Coordinator: '协调员',
  Mentor: '带教老师',
};
const required = [{ required: true, message: '请填写或选择此项' }];

export async function teamPeople(company?: string, search?: string) {
  return company ? api<Choice[]>('admin_team_api.people', { company, search }) : [];
}

export function TeamForm({
  team,
  members,
  companies,
  departments,
  initial,
  close,
  saved,
}: {
  team?: Row;
  members: Row[];
  companies: Choice[];
  departments: Choice[];
  initial: Row;
  close: () => void;
  saved: (name: string) => void;
}) {
  const { message } = App.useApp();
  const [form] = Form.useForm<Row>();
  const active = members
    .filter((row) => row.status === '当前成员')
    .map((row) => ({
      value: row.therapist as string,
      label: row.person as string,
    }));
  return (
    <ModalForm<Row>
      name="therapy-team-profile"
      form={form}
      title={team ? '编辑治疗组与组长' : '新建治疗组'}
      open
      modalProps={{ destroyOnHidden: true }}
      initialValues={team ? { ...team, team_name: team.title } : initial}
      onOpenChange={(open) => {
        if (!open) close();
      }}
      submitter={{ searchConfig: { submitText: '保存治疗组' } }}
      onValuesChange={(changed) => {
        if (!team && 'company' in changed) form.setFieldValue('team_lead', undefined);
      }}
      onFinish={async (values) => {
        try {
          const result = await api<{ name: string }>(
            'admin_team_api.save_team',
            { values, name: team?.name, expected: team?.version },
            true,
          );
          saved(result.name);
          message.success('治疗组已保存');
          return true;
        } catch (error) {
          message.error((error as Error).message);
          return false;
        }
      }}
    >
      <ProFormText name="team_name" label="组名" rules={required} fieldProps={{ maxLength: 140 }} />
      <ProFormSelect
        name="company"
        label="所属机构"
        options={companies}
        rules={required}
        fieldProps={{ disabled: !!team, showSearch: true, 'aria-label': '治疗组所属机构' }}
      />
      <ProFormSelect
        name="department"
        label="所属科室"
        options={departments}
        rules={required}
        fieldProps={{ disabled: !!team, showSearch: true, 'aria-label': '治疗组所属科室' }}
      />
      {team ? (
        <ProFormSelect
          name="team_lead"
          label="组长"
          options={active}
          rules={required}
          fieldProps={{ showSearch: true, 'aria-label': '选择组长' }}
        />
      ) : (
        <ProFormDependency name={['company']}>
          {({ company }) => (
            <ProFormSelect
              name="team_lead"
              label="组长"
              params={{ company }}
              rules={required}
              request={({ company, keyWords }) => teamPeople(company, keyWords)}
              fieldProps={{ showSearch: { filterOption: false }, 'aria-label': '选择组长' }}
            />
          )}
        </ProFormDependency>
      )}
    </ModalForm>
  );
}

export function TeamMemberForm({
  team,
  member,
  mentors,
  close,
  saved,
}: {
  team: Row;
  member?: Row;
  mentors: Choice[];
  close: () => void;
  saved: () => void;
}) {
  const { message } = App.useApp();
  return (
    <ModalForm<Row>
      name="therapy-team-member"
      title={member ? '编辑组内成员' : '添加组内成员'}
      open
      modalProps={{ destroyOnHidden: true }}
      initialValues={member || { member_role: 'Member', valid_from: dayjs().format('YYYY-MM-DD') }}
      onOpenChange={(open) => {
        if (!open) close();
      }}
      submitter={{ searchConfig: { submitText: '保存成员' } }}
      onFinish={async (values) => {
        try {
          await api(
            'admin_team_api.change_member',
            {
              name: team.name,
              expected: team.version,
              action: member ? 'edit' : 'add',
              member: member?.name,
              values:
                member?.is_intern || member?.mentor ? { ...values, mentor: values.mentor || '' } : values,
            },
            true,
          );
          saved();
          message.success('成员已保存');
          return true;
        } catch (error) {
          message.error((error as Error).message);
          return false;
        }
      }}
    >
      {member ? (
        <ProFormText label="治疗师" fieldProps={{ value: member.person, readOnly: true }} />
      ) : (
        <ProFormSelect
          name="therapist"
          label="治疗师"
          rules={required}
          request={({ keyWords }) => teamPeople(team.company, keyWords)}
          fieldProps={{ showSearch: { filterOption: false }, 'aria-label': '选择组员' }}
        />
      )}
      <ProFormText name="public_alias" label="大屏人员代号" rules={required} fieldProps={{ maxLength: 40 }} />
      <ProFormSelect
        name="member_role"
        label="组内角色"
        rules={required}
        options={Object.entries(teamRoles).map(([value, label]) => ({ value, label }))}
        fieldProps={{ 'aria-label': '组内角色' }}
      />
      {(member?.is_intern || member?.mentor) && (
        <ProFormSelect
          name="mentor"
          label="组内带教老师"
          options={mentors}
          fieldProps={{
            allowClear: true,
            showSearch: { optionFilterProp: 'label' },
            'aria-label': '组内带教老师',
          }}
        />
      )}
      <ProFormDatePicker name="valid_from" label="成员生效日" rules={required} disabled={!!member} />
      <ProFormDatePicker name="valid_to" label="成员截止日" />
    </ModalForm>
  );
}
