import {
  ArrowLeftOutlined,
  DownOutlined,
  PlusOutlined,
  TeamOutlined,
} from '@ant-design/icons';
import {
  type ActionType,
  type ProColumns,
  ProTable,
} from '@ant-design/pro-components';
import { Link } from '@umijs/max';
import {
  Alert,
  Badge,
  Button,
  Dropdown,
  Grid,
  Input,
  Segmented,
  Space,
  Typography,
} from 'antd';
import { type ReactNode, useRef, useState } from 'react';
import { errorMessage } from '../ChargeCatalog/feedback';
import type { PersonnelAccountActions } from '../UserList';
import { DirectoryPane, StaffName, staffColumns } from './DirectoryPane';
import styles from './DirectoryPane.module.css';
import PersonnelDrawer from './PersonnelDrawer';
import PersonnelJobsDrawer from './PersonnelJobsDrawer';
import {
  listPeople,
  type PersonnelResult,
  type PersonnelRights,
  type PersonnelRow,
  type PersonnelSearch,
  type PersonnelView,
} from './service';

type Source = Exclude<PersonnelView, 'all'>;
const sources: Source[] = ['user', 'employee', 'practitioner'];
const title = {
  all: '全部人员',
  user: '有账号',
  employee: '员工',
  practitioner: '医务人员',
};
const directories = {
  user: '用户管理',
  employee: '员工管理',
  practitioner: '医务人员管理',
};
const kinds: Record<string, string> = {
  Doctor: '医生',
  Therapist: '治疗师',
  Nurse: '护士',
  Other: '其他医务人员',
};
const employeeStatus: Record<string, string> = {
  Active: '在职',
  Inactive: '停用',
  Suspended: '停职',
  Left: '离职',
};
const muted = (label: string) => (
  <Typography.Text type="secondary">{label}</Typography.Text>
);
const columns: ProColumns<PersonnelRow>[] = [
  {
    title: '姓名',
    dataIndex: 'display_name',
    search: false,
    width: 170,
    render: (_, row) => (
      <StaffName
        name={row.display_name}
        detail={row.employee_number ? `工号 ${row.employee_number}` : undefined}
      />
    ),
  },
  {
    title: '机构 / 科室',
    dataIndex: 'company',
    search: false,
    width: 220,
    render: (_, row) => (
      <div>
        {row.company || '—'}
        {(row.medical_department || row.department) && (
          <div>
            {muted(
              [row.department, row.medical_department]
                .filter((v, i, a) => v && a.indexOf(v) === i)
                .join(' / '),
            )}
          </div>
        )}
      </div>
    ),
  },
];

type Props = {
  initialView: PersonnelView;
  projectRoute?: string;
  teamRoute?: string;
  renderDirectory: (
    source: Source,
    keyword: string | undefined,
    actions: PersonnelAccountActions,
  ) => ReactNode;
};

export default function Personnel({
  initialView,
  projectRoute,
  teamRoute,
  renderDirectory,
}: Props) {
  const table = useRef<ActionType>(undefined);
  const [view, setView] = useState<PersonnelView>(initialView);
  const [query, setQuery] = useState('');
  const [keyword, setKeyword] = useState('');
  const [total, setTotal] = useState<number>();
  const wide = Grid.useBreakpoint().md;
  const [rights, setRights] = useState<PersonnelRights>();
  const [drawer, setDrawer] = useState<{ person?: PersonnelRow }>();
  const [directory, setDirectory] = useState<{
    source: Source;
    keyword?: string;
  }>();
  const [failure, setFailure] = useState('');
  const [lastSaved, setLastSaved] = useState<PersonnelResult>();
  const [roleUser, setRoleUser] = useState<string>();
  const visible = sources.filter((source) => rights?.[`can_read_${source}`]);
  const canCreate = sources.some((source) => rights?.[`can_create_${source}`]);

  if (directory) {
    return (
      <div className={styles.workspace}>
        <Button
          className={styles.back}
          icon={<ArrowLeftOutlined />}
          onClick={() => setDirectory(undefined)}
        >
          返回人员名册
        </Button>
        {renderDirectory(directory.source, directory.keyword, {
          onCreate: rights?.can_create_user
            ? () => {
                setDirectory(undefined);
                setView('user');
                setDrawer({});
              }
            : undefined,
          onEdit: rights?.can_edit_user_roles
            ? (user) => {
                setDirectory(undefined);
                setRoleUser(user);
              }
            : undefined,
        })}
      </div>
    );
  }

  const statusColumns: ProColumns<PersonnelRow>[] = [];
  if (visible.includes('user')) {
    statusColumns.push({
      title: '用户名',
      dataIndex: 'username',
      width: 150,
      ellipsis: true,
      search: false,
    });
    statusColumns.push({
      title: '登录账号',
      dataIndex: 'user',
      width: 220,
      search: false,
      render: (_, row) =>
        row.user ? (
          <div>
            <span>{row.user}</span>
            <div>
              {row.user_enabled && row.user_type === 'Website User' ? (
                <Badge status="warning" text="待工作台授权" />
              ) : row.user_enabled == null ? (
                muted('已关联')
              ) : (
                <Badge
                  status={row.user_enabled ? 'success' : 'default'}
                  text={row.user_enabled ? '启用' : '停用'}
                />
              )}
            </div>
          </div>
        ) : (
          muted('—')
        ),
    });
  }
  if (visible.includes('employee'))
    statusColumns.push({
      title: '员工状态',
      dataIndex: 'employee_status',
      width: 105,
      search: false,
      render: (_, row) =>
        row.employee ? (
          <Badge
            status={row.employee_status === 'Active' ? 'success' : 'default'}
            text={employeeStatus[row.employee_status || ''] || '已关联'}
          />
        ) : (
          muted('—')
        ),
    });
  if (visible.includes('practitioner'))
    statusColumns.push({
      title: '医务身份',
      dataIndex: 'kind',
      width: 140,
      search: false,
      render: (_, row) =>
        row.practitioner ? (
          <Badge
            status={
              row.practitioner_status === 'Active' ? 'processing' : 'default'
            }
            text={[
              kinds[row.kind || ''] || '医务人员',
              row.practitioner_status === 'Disabled' ? '停用' : '',
            ]
              .filter(Boolean)
              .join(' · ')}
          />
        ) : (
          muted('—')
        ),
    });

  return (
    <div className={styles.workspace}>
      {lastSaved && (
        <Alert
          type="success"
          showIcon
          closable
          onClose={() => setLastSaved(undefined)}
          style={{ marginBottom: 16 }}
          title="人员资料已保存"
          description={
            lastSaved.kind === 'Therapist' && (projectRoute || teamRoute) ? (
              <Space wrap>
                {projectRoute && (
                  <Link to={projectRoute}>配置人员项目对照</Link>
                )}
                {teamRoute && <Link to={teamRoute}>管理治疗组</Link>}
              </Space>
            ) : undefined
          }
        />
      )}
      {failure && (
        <Alert
          showIcon
          type="error"
          title={failure}
          style={{ marginBottom: 12 }}
          action={
            <Button size="small" onClick={() => table.current?.reload()}>
              重试
            </Button>
          }
        />
      )}
      <DirectoryPane
        title="人员名册"
        icon={<TeamOutlined />}
        detail={
          total != null && !failure ? `当前范围共 ${total} 人` : undefined
        }
        actions={
          <>
            <Dropdown
              key="directories"
              trigger={['click']}
              menu={{
                items: visible.map((key) => ({
                  key,
                  label: directories[key],
                  onClick: () => setDirectory({ source: key }),
                })),
              }}
              disabled={!visible.length}
            >
              <Button>
                专项管理 <DownOutlined aria-hidden="true" />
              </Button>
            </Dropdown>
            {canCreate && (
              <Button
                key="add"
                type="primary"
                icon={<PlusOutlined />}
                onClick={() => setDrawer({})}
              >
                新增人员
              </Button>
            )}
          </>
        }
      >
        <Segmented<PersonnelView>
          aria-label="人员范围"
          value={view}
          options={(['all', ...visible] as PersonnelView[]).map((value) => ({
            value,
            label: title[value],
          }))}
          onChange={(next) => {
            setView(next);
            table.current?.setPageInfo?.({ current: 1 });
          }}
        />
        <Input.Search
          className={styles.search}
          aria-label="搜索人员"
          placeholder="姓名、工号、用户名或邮箱"
          maxLength={120}
          value={query}
          allowClear
          onChange={(e) => {
            setQuery(e.target.value);
            if (!e.target.value) {
              setKeyword('');
              table.current?.setPageInfo?.({ current: 1 });
            }
          }}
          onSearch={(value) => {
            setKeyword(value.trim());
            table.current?.setPageInfo?.({ current: 1 });
          }}
        />
      </DirectoryPane>
      <ProTable<PersonnelRow, PersonnelSearch>
        rowKey="key"
        className={styles.records}
        actionRef={table}
        params={{ view, keyword }}
        headerTitle="人员清单"
        search={false}
        pagination={{ defaultPageSize: 20, showSizeChanger: true }}
        scroll={{ x: 'max-content' }}
        request={async (params) => {
          try {
            const response = await listPeople(params);
            setRights(response.rights);
            setTotal(response.total);
            setFailure('');
            return response;
          } catch (reason) {
            setFailure(errorMessage(reason));
            setRights(undefined);
            setDrawer(undefined);
            setRoleUser(undefined);
            return { data: [], total: 0, success: true };
          }
        }}
        columns={staffColumns<PersonnelRow>([
          ...columns,
          ...statusColumns,
          {
            title: '操作',
            valueType: 'option',
            width: 168,
            fixed: wide ? 'right' : undefined,
            render: (_, row) => {
              const existing = visible.filter((source) => row[source]);
              const missing = sources.filter(
                (source) => !row[source] && rights?.[`can_create_${source}`],
              );
              return (
                <Space size="small">
                  {row.user && rights?.can_edit_user_roles && (
                    <Button
                      type="link"
                      size="small"
                      onClick={() => setRoleUser(row.user)}
                    >
                      配置康复岗位
                    </Button>
                  )}
                  {missing.length > 0 && row.user_type !== 'Website User' && (
                    <Button
                      size="small"
                      type="link"
                      onClick={() => setDrawer({ person: row })}
                    >
                      {missing.length === 1
                        ? {
                            user: '开通账号',
                            employee: '补建员工档案',
                            practitioner: '补建医务档案',
                          }[missing[0]]
                        : '补全档案'}
                    </Button>
                  )}
                  {existing.length > 0 && (
                    <Dropdown
                      trigger={['click']}
                      menu={{
                        items: existing.map((source) => ({
                          key: source,
                          label: directories[source],
                          onClick: () =>
                            setDirectory({ source, keyword: row[source] }),
                        })),
                      }}
                    >
                      <Button type="link" size="small">
                        查看档案
                      </Button>
                    </Dropdown>
                  )}
                </Space>
              );
            },
          },
        ])}
      />
      {rights && drawer && (
        <PersonnelDrawer
          open
          person={drawer.person}
          initialView={view}
          rights={rights}
          onClose={() => setDrawer(undefined)}
          onSaved={(saved) => {
            setDrawer(undefined);
            setLastSaved(saved);
            void table.current?.reload();
          }}
        />
      )}
      {roleUser && (
        <PersonnelJobsDrawer
          key={roleUser}
          user={roleUser}
          onClose={() => setRoleUser(undefined)}
          onSaved={() => {
            setRoleUser(undefined);
            void table.current?.reload();
          }}
        />
      )}
    </div>
  );
}
