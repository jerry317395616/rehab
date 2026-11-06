import { type ProColumns, ProTable } from '@ant-design/pro-components';
import { history } from '@umijs/max';
import { Alert, Button, Card, Empty, Space, Spin, Tag, Tree } from 'antd';
import { useState } from 'react';
import { useRemote } from '../patient/shared';
import { api } from '../services/api';
import type { Row } from '../services/types';
import { statusNames } from '../spec/forms';
import { AdminLookupControl } from './Panels';

type TeamNode = { name: string; team_name: string; enabled: number };
type TeamDetail = {
  team: {
    name: string;
    title: string;
    company: string;
    department: string;
    enabled: number;
    can_edit: boolean;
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
}: {
  name: string;
  company?: string;
  refresh: number;
  canOpenOrganization: boolean;
}) {
  const details = useRemote(
    () => api<TeamDetail>('admin_team_api.detail', { name, company }),
    [name, company, refresh],
  );
  const { team, members, qualifications } = details.data || {};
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
            {team.can_edit && canOpenOrganization && (
              <Button
                onClick={() => {
                  const query = new URLSearchParams({
                    view: '12-01-02',
                    source: 'teams',
                    native: team.name,
                    company: team.company,
                  });
                  history.push(`/12/01?${query}`);
                }}
              >
                维护治疗组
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
        columns={rosterColumns}
        loading={details.busy}
        dataSource={members || []}
        pagination={{ defaultPageSize: 10, showSizeChanger: false }}
        scroll={{ x: 'max-content' }}
        locale={{ emptyText: '当前治疗组暂无人员记录' }}
      />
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
  const [selected, setSelected] = useState<string>();
  const directory = useRemote(
    async () => ({ company, rows: await api<TeamNode[]>('admin_team_api.directory', { company }) }),
    [company, refresh],
  );
  const companies = useRemote(() => api<Row[]>('lookup', { module: '01', field: 'companies' }), []);
  const teams = directory.data?.company === company ? directory.data?.rows || [] : [];
  const active = teams.some((team) => team.name === selected) ? selected : teams[0]?.name;
  return (
    <div className="admin11-tree-layout" data-testid="admin-team-management">
      <Card title="治疗组" className="admin11-tree">
        <AdminLookupControl
          field={{ key: 'company', label: '院区 / 机构', type: 'select' }}
          module="01"
          options={{ companies: companies.data || [] }}
          disabled={false}
          value={company}
          onChange={(next) => {
            setSelected(undefined);
            setCompany(next);
          }}
        />
        <Spin spinning={directory.busy}>
          {directory.error && <Alert type="error" showIcon title={directory.error} />}
          {teams.length > 0 ? (
            <Tree
              blockNode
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
          refresh={refresh}
          canOpenOrganization={canOpenOrganization}
        />
      ) : (
        <Card>
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="请选择治疗组查看人员与资质" />
        </Card>
      )}
    </div>
  );
}
