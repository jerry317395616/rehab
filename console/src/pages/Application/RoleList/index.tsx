import {
  PlusOutlined,
  ReloadOutlined,
  SearchOutlined,
  TeamOutlined,
} from '@ant-design/icons';
import { ProCard } from '@ant-design/pro-components';
import { history, useLocation } from '@umijs/max';
import {
  Alert,
  Button,
  Empty,
  Input,
  Pagination,
  Result,
  Segmented,
  Select,
  Skeleton,
} from 'antd';
import { useEffect, useState } from 'react';
import { statusOf } from '@/services/rehab/auth';
import RolePermissions from '../RolePermissions';
import RoleActionModal, { type RoleAction } from './RoleActionModal';
import RoleCard from './RoleCard';
import RoleDetailsDrawer from './RoleDetailsDrawer';
import styles from './RoleDirectory.module.css';
import RoleEditorDrawer, { type RoleEditor } from './RoleEditorDrawer';
import {
  getRoleOptions,
  getRoles,
  type ManagedRoleRow,
  type RoleOptions,
} from './service';

const sorts = [
  {
    value: 'nameAsc',
    label: '名称正序',
    field: 'role_name',
    direction: 'ascend',
  },
  {
    value: 'nameDesc',
    label: '名称倒序',
    field: 'role_name',
    direction: 'descend',
  },
  {
    value: 'recent',
    label: '最近修改优先',
    field: 'modified',
    direction: 'descend',
  },
  {
    value: 'oldest',
    label: '最早修改优先',
    field: 'modified',
    direction: 'ascend',
  },
] as const;

const initialFilters = {
  keyword: '',
  disabled: '',
  desk: '',
  sort: 'nameAsc',
  current: 1,
  pageSize: 12,
};

export default function RoleList() {
  const location = useLocation();
  const params = new URLSearchParams(location.search);
  const permissionRole = params.get('permission_role');
  function showPermissions(name?: string) {
    if (name) params.set('permission_role', name);
    else params.delete('permission_role');
    history.push({
      pathname: location.pathname,
      search: params.size ? `?${params}` : '',
    });
  }
  const [filters, setFilters] = useState(initialFilters);
  const [search, setSearch] = useState('');
  const [role, setRole] = useState<string>();
  const [editor, setEditor] = useState<RoleEditor>();
  const [action, setAction] = useState<RoleAction>();
  const [options, setOptions] = useState<RoleOptions>();
  const [optionsFailed, setOptionsFailed] = useState(false);
  const [version, setVersion] = useState(0);
  const [listing, setListing] = useState<{
    data: ManagedRoleRow[];
    total: number;
  }>();
  const [loading, setLoading] = useState(true);
  const [failure, setFailure] = useState<'403' | '500'>();
  const refresh = () => setVersion((value) => value + 1);
  const filter = (patch: Partial<typeof filters>) =>
    setFilters((previous) => ({ ...previous, current: 1, ...patch }));
  const reset = () => {
    setSearch('');
    setFilters((previous) => ({
      ...initialFilters,
      pageSize: previous.pageSize,
    }));
  };
  useEffect(() => {
    const keyword = search.trim();
    if (keyword === filters.keyword) return;
    const timer = window.setTimeout(
      () => setFilters((previous) => ({ ...previous, current: 1, keyword })),
      250,
    );
    return () => window.clearTimeout(timer);
  }, [search, filters.keyword]);
  useEffect(() => {
    let active = true;
    setOptions(undefined);
    setOptionsFailed(false);
    getRoleOptions()
      .then((value) => {
        if (active) setOptions(value);
      })
      .catch(() => {
        if (active) setOptionsFailed(true);
      });
    return () => {
      active = false;
    };
  }, [version]);
  useEffect(() => {
    if (permissionRole) return;
    let active = true;
    const order = sorts.find((item) => item.value === filters.sort) ?? sorts[0];
    setLoading(true);
    setFailure(undefined);
    getRoles(
      { ...filters, desk_access: filters.desk },
      { [order.field]: order.direction },
    )
      .then((result) => {
        if (!active) return;
        const last = Math.max(1, Math.ceil(result.total / filters.pageSize));
        if (filters.current > last)
          setFilters((previous) => ({ ...previous, current: last }));
        else setListing(result);
      })
      .catch((error) => {
        if (!active) return;
        const status = statusOf(error);
        setListing(undefined);
        setFailure(status === 401 || status === 403 ? '403' : '500');
        if (status === 401)
          window.dispatchEvent(new Event('rehab:session-expired'));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [filters, version, permissionRole]);

  if (permissionRole)
    return (
      <RolePermissions
        key={permissionRole}
        role={permissionRole}
        onClose={() => showPermissions()}
      />
    );
  if (failure)
    return (
      <Result
        status={failure}
        title={
          failure === '403'
            ? '当前账号没有读取角色列表的权限'
            : '暂时无法读取角色列表'
        }
        extra={<Button onClick={refresh}>重新加载</Button>}
      />
    );
  const filtered = Boolean(filters.keyword || filters.disabled || filters.desk);
  return (
    <section className={styles.directory} aria-label="角色目录">
      <ProCard className={styles.panel}>
        <div className={styles.header}>
          <div className={styles.heading}>
            <span className={styles.directoryIcon}>
              <TeamOutlined />
            </span>
            <h2>角色目录</h2>
            {!loading && listing && (
              <span className={styles.count}>{listing.total} 个角色</span>
            )}
          </div>
          <div className={styles.tools}>
            <Button
              icon={<ReloadOutlined />}
              aria-label="刷新角色目录"
              title="刷新角色目录"
              onClick={refresh}
            />
            {options?.can_create && (
              <Button
                type="primary"
                icon={<PlusOutlined />}
                onClick={() => setEditor({ kind: 'create' })}
              >
                新增角色
              </Button>
            )}
          </div>
        </div>
        <div className={styles.filters}>
          <Segmented
            aria-label="角色状态"
            value={filters.disabled}
            options={[
              { label: '全部', value: '' },
              { label: '启用', value: '0' },
              { label: '停用', value: '1' },
            ]}
            onChange={(disabled) => filter({ disabled })}
          />
          <Input
            className={styles.search}
            prefix={<SearchOutlined />}
            aria-label="搜索角色"
            placeholder="搜索角色名称或标识"
            maxLength={120}
            allowClear
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <Select
            aria-label="桌面访问筛选"
            className={styles.select}
            value={filters.desk}
            onChange={(desk) => filter({ desk })}
            options={[
              { value: '', label: '全部桌面权限' },
              { value: '1', label: '允许桌面访问' },
              { value: '0', label: '禁止桌面访问' },
            ]}
          />
          <Select
            aria-label="角色排序"
            className={styles.select}
            value={filters.sort}
            onChange={(sort) => filter({ sort })}
            options={sorts.map(({ value, label }) => ({ value, label }))}
          />
          {filtered && (
            <Button type="link" onClick={reset}>
              清除筛选
            </Button>
          )}
        </div>
      </ProCard>
      {optionsFailed && (
        <Alert
          type="warning"
          showIcon
          title="角色操作权限加载失败"
          action={
            <Button size="small" onClick={refresh}>
              重试
            </Button>
          }
        />
      )}
      {loading ? (
        <div className={styles.grid} role="status" aria-label="正在读取角色">
          {['a', 'b', 'c'].map((key) => (
            <div className={styles.card} key={key}>
              <Skeleton active paragraph={{ rows: 3 }} />
            </div>
          ))}
        </div>
      ) : listing?.data.length ? (
        <div className={styles.grid}>
          {listing.data.map((row) => (
            <RoleCard
              key={row.name}
              row={row}
              onView={() => setRole(row.name)}
              onEdit={() => setEditor({ kind: 'edit', role: row.name })}
              onAction={setAction}
              onPermissions={
                options?.can_configure_permissions
                  ? () => showPermissions(row.name)
                  : undefined
              }
            />
          ))}
        </div>
      ) : (
        <div className={styles.empty}>
          <Empty description={filtered ? '没有匹配的角色' : '暂无可见角色'}>
            {filtered && <Button onClick={reset}>显示全部角色</Button>}
          </Empty>
        </div>
      )}
      {listing && listing.total > 0 && (
        <Pagination
          align="end"
          current={filters.current}
          total={listing.total}
          pageSize={filters.pageSize}
          hideOnSinglePage={listing.total <= 12}
          showSizeChanger
          pageSizeOptions={[12, 24, 48, 96]}
          responsive
          onChange={(current, pageSize) =>
            filter({
              current: pageSize === filters.pageSize ? current : 1,
              pageSize,
            })
          }
        />
      )}
      <RoleDetailsDrawer role={role} onClose={() => setRole(undefined)} />
      <RoleEditorDrawer
        editor={editor}
        onClose={() => setEditor(undefined)}
        onSaved={refresh}
      />
      <RoleActionModal
        action={action}
        onClose={() => setAction(undefined)}
        onSaved={refresh}
      />
    </section>
  );
}
