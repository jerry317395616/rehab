import { type ProColumns, ProTable } from '@ant-design/pro-components';
import { history } from '@umijs/max';
import { Alert, App, Button, Card, Empty, Select, Space, Spin, Tag, Tree } from 'antd';
import { useState } from 'react';
import { useRemote } from '../patient/shared';
import { api } from '../services/api';
import type { Row } from '../services/types';
import { statusNames } from '../spec/forms';
import { type Choice, TeamForm, TeamMemberForm, teamPeople, teamRoles } from './TeamForms';

type TeamNode = { name: string; team_name: string; enabled: number };
type TeamDetail = {
  team: {
    name: string;
    title: string;
    company: string;
    department: string;
    enabled: number;
    can_edit: boolean;
    team_lead?: string;
    lead_name?: string;
    version: string;
  };
  members: Row[];
  qualifications: Row[];
};

export function DepartmentTree({
  selected,
  onSelect,
}: {
  selected?: string;
  onSelect: (name?: string) => void;
}) {
  const departments = useRemote(() => api<string[]>('admin_team_api.departments'), []);
  return (
    <Spin spinning={departments.busy}>
      {departments.error && <Alert type="error" showIcon title={departments.error} />}
      <Tree
        blockNode
        height={480}
        defaultExpandedKeys={['all']}
        selectedKeys={[selected ? `department:${selected}` : 'all']}
        onSelect={(keys) => {
          const key = String(keys[0] || '');
          onSelect(key.startsWith('department:') ? key.slice(11) : undefined);
        }}
        treeData={[
          {
            title: '全部科室',
            key: 'all',
            children: (departments.data || []).map((name) => ({ title: name, key: `department:${name}` })),
          },
        ]}
      />
    </Spin>
  );
}

const dateColumn = (key: string, title: string): ProColumns<Row> => ({
  title,
  dataIndex: key,
  render: (_, row) => row[key]?.slice(0, 10) || '—',
});

const rosterColumns: ProColumns<Row>[] = [
  { title: '姓名', dataIndex: 'person' },
  { title: '人员号', dataIndex: 'practitioner' },
  {
    title: '组内角色',
    dataIndex: 'member_role',
    render: (_, row) => (row.is_lead ? <Tag color="processing">组长</Tag> : teamRoles[row.member_role]),
  },
  {
    title: '组内带教老师',
    dataIndex: 'mentor_name',
    render: (_, row) => row.mentor_name || (row.is_intern && row.status !== '已结束' ? '待指定' : '—'),
  },
  { title: '组内代号', dataIndex: 'public_alias' },
  dateColumn('valid_from', '成员生效日'),
  dateColumn('valid_to', '成员截止日'),
  {
    title: '成员状态',
    dataIndex: 'status',
    render: (_, row) => <Tag color={row.status === '当前成员' ? 'success' : 'default'}>{row.status}</Tag>,
  },
];

function TeamTables({
  name,
  company,
  refresh,
  canOpenOrganization,
  companies,
  departments,
  changed,
}: {
  name: string;
  company?: string;
  refresh: number;
  canOpenOrganization: boolean;
  companies: Choice[];
  departments: Choice[];
  changed: (name: string) => void;
}) {
  const { message, modal } = App.useApp();
  const [editingTeam, setEditingTeam] = useState(false);
  const [editingMember, setEditingMember] = useState<Row | null>();
  const details = useRemote(
    () => api<TeamDetail>('admin_team_api.detail', { name, company }),
    [name, company, refresh],
  );
  const { team, members, qualifications } = details.data || {};
  const memberColumns: ProColumns<Row>[] = [...rosterColumns];
  if (team?.enabled && team.can_edit)
    memberColumns.push({
      title: '操作',
      valueType: 'option',
      render: (_, row) =>
        row.status === '已结束' ? null : (
          <Space>
            <Button type="link" onClick={() => setEditingMember(row)}>
              编辑成员
            </Button>
            {!row.is_lead && (
              <Button
                danger
                type="link"
                onClick={() =>
                  modal.confirm({
                    title: '移除组内成员',
                    content: `${row.person}的组内关系将从今天起结束。`,
                    okText: '确认移除',
                    okButtonProps: { danger: true },
                    onOk: async () => {
                      try {
                        await api(
                          'admin_team_api.change_member',
                          { name: team.name, expected: team.version, member: row.name, action: 'remove' },
                          true,
                        );
                        changed(team.name);
                        message.success('组员已移除');
                      } catch (error) {
                        message.error((error as Error).message);
                        throw error;
                      }
                    },
                  })
                }
              >
                移除成员
              </Button>
            )}
          </Space>
        ),
    });
  const qualificationColumns: ProColumns<Row>[] = [
    { title: '姓名', dataIndex: 'person' },
    {
      title: '资质项目',
      dataIndex: 'therapy_type',
      render: (_, row) =>
        row.source !== '人员资质档案' || !canOpenOrganization ? (
          row.therapy_type
        ) : (
          <Button
            type="link"
            className="admin-row-link"
            onClick={() => {
              const query = new URLSearchParams({
                view: '12-01-05',
                record: row.name,
                company: team?.company || '',
              });
              history.push(`/12/01?${query}`);
            }}
          >
            {row.therapy_type || '查看资质'}
          </Button>
        ),
    },
    { title: '来源', dataIndex: 'source' },
    { title: '资质依据', dataIndex: 'evidence_reference' },
    { title: '依据起始时间', dataIndex: 'valid_from' },
    { title: '依据截止时间', dataIndex: 'valid_to' },
    {
      title: '资质状态',
      dataIndex: 'status',
      render: (_, row) => (
        <Tag color={row.status === 'Active' ? 'success' : row.status === 'Expired' ? 'warning' : 'default'}>
          {statusNames[row.status] || row.status}
        </Tag>
      ),
    },
  ];
  return (
    <div className="admin11-team-tables">
      {details.error && <Alert type="error" showIcon title={details.error} />}
      {team && (
        <Card size="small">
          <Space wrap>
            <strong>{team.title}</strong>
            <Tag color={team.enabled ? 'success' : 'default'}>{team.enabled ? '已启用' : '已停用'}</Tag>
            <span>
              {team.company} / {team.department}
            </span>
            <span>组长 {team.lead_name || '待指定'}</span>
            {team.can_edit && <Button onClick={() => setEditingTeam(true)}>编辑治疗组与组长</Button>}
            <Button
              onClick={() =>
                history.push(
                  `/04/01?${new URLSearchParams({ view: 'dispatch', team: team.name, company: team.company })}`,
                )
              }
            >
              查看待分派
            </Button>
            {team.can_edit && (
              <Button
                danger={!!team.enabled}
                onClick={() =>
                  modal.confirm({
                    title: team.enabled ? '停用治疗组' : '重新启用治疗组',
                    content: team.enabled
                      ? '组内待分派任务将回收给当前组长。若仍有未关闭的治疗预约，请先处理预约。'
                      : '治疗组将恢复接收新的派工。已经回收的任务仍由对应组长处理。',
                    okText: team.enabled ? '确认停用' : '确认启用',
                    okButtonProps: { danger: !!team.enabled },
                    onOk: async () => {
                      try {
                        const result = await api<{ returned: number }>(
                          'team_dispatch.set_team_enabled',
                          { name: team.name, expected: team.version, enabled: team.enabled ? 0 : 1 },
                          true,
                        );
                        changed(team.name);
                        message.success(
                          team.enabled ? `已停用，回收 ${result.returned} 条待分派任务` : '治疗组已启用',
                        );
                      } catch (error) {
                        message.error((error as Error).message);
                        throw error;
                      }
                    },
                  })
                }
              >
                {team.enabled ? '停用治疗组' : '重新启用'}
              </Button>
            )}
          </Space>
        </Card>
      )}
      <ProTable<Row>
        className="admin-team-roster"
        headerTitle="治疗组人员"
        rowKey="name"
        search={false}
        options={false}
        columns={memberColumns}
        loading={details.busy}
        dataSource={members || []}
        pagination={{ defaultPageSize: 10, showSizeChanger: false }}
        scroll={{ x: 'max-content' }}
        locale={{ emptyText: '当前治疗组暂无人员记录' }}
        toolBarRender={() =>
          team?.enabled && team.can_edit
            ? [
                <Button key="add" type="primary" onClick={() => setEditingMember(null)}>
                  添加成员
                </Button>,
              ]
            : []
        }
      />
      {team && editingTeam && (
        <TeamForm
          team={team}
          members={members || []}
          companies={companies}
          departments={departments}
          initial={{}}
          close={() => setEditingTeam(false)}
          saved={(name) => {
            setEditingTeam(false);
            changed(name);
          }}
        />
      )}
      {team && editingMember !== undefined && (
        <TeamMemberForm
          team={team}
          member={editingMember || undefined}
          mentors={(members || [])
            .filter((row) => row.status !== '已结束' && row.member_role === 'Mentor' && !row.is_intern)
            .map((row) => ({ value: row.therapist, label: row.person }))}
          close={() => setEditingMember(undefined)}
          saved={() => {
            setEditingMember(undefined);
            changed(team.name);
          }}
        />
      )}
      <ProTable<Row>
        className="admin-team-qualifications"
        headerTitle="人员资质"
        rowKey="name"
        search={false}
        options={false}
        columns={qualificationColumns}
        loading={details.busy}
        dataSource={qualifications || []}
        pagination={{ defaultPageSize: 10, showSizeChanger: false }}
        scroll={{ x: 'max-content' }}
        locale={{ emptyText: '当前治疗组暂无可查资质' }}
      />
    </div>
  );
}

export default function TeamManagement({
  initialCompany,
  refresh,
  canOpenOrganization,
}: {
  initialCompany?: string;
  refresh: number;
  canOpenOrganization: boolean;
}) {
  const [company, setCompany] = useState(initialCompany);
  const [department, setDepartment] = useState<string>();
  const [lead, setLead] = useState<string>();
  const [leadSearch, setLeadSearch] = useState('');
  const [created, setCreated] = useState(false);
  const [revision, setRevision] = useState(0);
  const [selected, setSelected] = useState<string>();
  const filters = JSON.stringify([company, department, lead]);
  const directory = useRemote(
    async () => ({
      filters,
      rows: await api<TeamNode[]>('admin_team_api.directory', { company, department, team_lead: lead }),
    }),
    [filters, refresh, revision],
  );
  const options = useRemote(
    () => api<{ companies: Choice[]; departments: string[]; can_edit: boolean }>('admin_team_api.options'),
    [],
  );
  const leads = useRemote(() => teamPeople(company, leadSearch), [company, leadSearch]);
  const companies = options.data?.companies || [];
  const departments = (options.data?.departments || []).map((value) => ({ value, label: value }));
  const teams = directory.data?.filters === filters ? directory.data?.rows || [] : [];
  const active = teams.some((team) => team.name === selected) ? selected : teams[0]?.name;
  const changed = (name: string) => {
    setSelected(name);
    setRevision((value) => value + 1);
  };
  return (
    <div className="admin11-tree-layout" data-testid="admin-team-management">
      <Card
        title="治疗组"
        className="admin11-tree"
        extra={
          options.data?.can_edit && (
            <Button type="primary" size="small" onClick={() => setCreated(true)}>
              新建治疗组
            </Button>
          )
        }
      >
        {options.error && <Alert type="error" showIcon title={options.error} />}
        <Space orientation="vertical">
          <Select
            aria-label="筛选治疗组机构"
            placeholder="所属机构"
            allowClear
            showSearch
            value={company}
            options={companies}
            onChange={(next) => {
              setCompany(next);
              setLead(undefined);
              setLeadSearch('');
            }}
          />
          <Select
            aria-label="筛选治疗组科室"
            placeholder="所属科室"
            allowClear
            showSearch
            value={department}
            options={departments}
            onChange={setDepartment}
          />
          <Select
            aria-label="筛选治疗组长"
            placeholder={company ? '组长' : '选择机构后筛选组长'}
            disabled={!company}
            allowClear
            showSearch={{ filterOption: false, onSearch: setLeadSearch }}
            value={lead}
            options={leads.data || []}
            loading={leads.busy}
            onChange={setLead}
          />
        </Space>
        <Spin spinning={directory.busy}>
          {directory.error && <Alert type="error" showIcon title={directory.error} />}
          {teams.length > 0 ? (
            <Tree
              blockNode
              height={480}
              selectedKeys={active ? [active] : []}
              onSelect={(keys) => keys[0] && setSelected(String(keys[0]))}
              treeData={teams.map((team) => ({
                key: team.name,
                title: team.enabled ? (
                  team.team_name
                ) : (
                  <span>
                    {team.team_name} <Tag>停用</Tag>
                  </span>
                ),
              }))}
            />
          ) : (
            !directory.busy &&
            !directory.error && (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="当前范围暂无治疗组" />
            )
          )}
        </Spin>
      </Card>
      {active ? (
        <TeamTables
          key={active}
          name={active}
          company={company}
          refresh={refresh + revision}
          canOpenOrganization={canOpenOrganization}
          companies={companies}
          departments={departments}
          changed={changed}
        />
      ) : (
        <Card>
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="请选择治疗组查看人员与资质" />
        </Card>
      )}
      {created && (
        <TeamForm
          members={[]}
          companies={companies}
          departments={departments}
          initial={{ company, department }}
          close={() => setCreated(false)}
          saved={(name) => {
            setCreated(false);
            setLead(undefined);
            changed(name);
          }}
        />
      )}
    </div>
  );
}
