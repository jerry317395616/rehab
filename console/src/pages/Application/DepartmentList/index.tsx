import {
  ApartmentOutlined,
  BankOutlined,
  ClusterOutlined,
  FolderOpenOutlined,
  MoreOutlined,
  PlusOutlined,
  ReloadOutlined,
  SearchOutlined,
  TeamOutlined,
} from '@ant-design/icons';
import { ProCard, type ProColumns, ProTable } from '@ant-design/pro-components';
import {
  Badge,
  Button,
  Drawer,
  Dropdown,
  Empty,
  Grid,
  Input,
  Result,
  Segmented,
  Select,
  Skeleton,
} from 'antd';
import { useEffect, useState } from 'react';
import { statusOf } from '@/services/rehab/auth';
import DepartmentActionModal, {
  type DepartmentAction,
} from './DepartmentActionModal';
import styles from './DepartmentDirectory.module.css';
import DepartmentEditorDrawer, {
  type DepartmentEditor,
} from './DepartmentEditorDrawer';
import DepartmentNavigation, {
  type DepartmentScope,
} from './DepartmentNavigation';
import {
  type DepartmentNode,
  type DepartmentOptions,
  type DepartmentRow,
  getDepartmentOptions,
  getDepartments,
  getDepartmentTree,
} from './service';

export default function DepartmentList() {
  const screens = Grid.useBreakpoint();
  const compact = !screens.md;
  const [directory, setDirectory] = useState<{
    options: DepartmentOptions;
    nodes: DepartmentNode[];
    version: number;
  }>();
  const [scope, setScope] = useState<DepartmentScope>({});
  const [input, setInput] = useState('');
  const [keyword, setKeyword] = useState('');
  const [status, setStatus] = useState('');
  const [kind, setKind] = useState<string>();
  const [editor, setEditor] = useState<DepartmentEditor>();
  const [action, setAction] = useState<DepartmentAction>();
  const [treeOpen, setTreeOpen] = useState(false);
  const [failure, setFailure] = useState<'403' | '500'>();
  const [attempt, setAttempt] = useState(0);
  const refresh = () => setAttempt((previous) => previous + 1);

  useEffect(() => {
    let active = true;
    Promise.all([getDepartmentOptions(), getDepartmentTree()])
      .then(([options, tree]) => {
        if (!active) return;
        setScope((previous) => {
          const node = tree.nodes.find(
            (row) => row.name === previous.department,
          );
          if (node)
            return {
              department: node.name,
              company: node.company || undefined,
            };
          if (
            previous.company &&
            tree.nodes.some((row) => row.company === previous.company)
          )
            return { company: previous.company };
          return {};
        });
        setDirectory({ options, nodes: tree.nodes, version: attempt });
        setFailure(undefined);
      })
      .catch((reason) => {
        if (!active) return;
        const code = statusOf(reason);
        setFailure(code === 401 || code === 403 ? '403' : '500');
        if (code === 401)
          window.dispatchEvent(new Event('rehab:session-expired'));
      });
    return () => {
      active = false;
    };
  }, [attempt]);
  useEffect(() => {
    const timer = window.setTimeout(() => setKeyword(input.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [input]);
  function resetFilters() {
    setInput('');
    setKeyword('');
    setStatus('');
    setKind(undefined);
  }
  if (failure)
    return (
      <Result
        status={failure}
        title={
          failure === '403'
            ? '当前账号没有查看部门的权限'
            : '暂时无法读取部门列表'
        }
        extra={<Button onClick={refresh}>重新加载</Button>}
      />
    );
  if (!directory)
    return (
      <ProCard>
        <Skeleton active paragraph={{ rows: 5 }} />
      </ProCard>
    );

  const { options, nodes } = directory;
  const readable = new Set(options.read_fields);
  const labels = new Map(
    nodes.map((row) => [row.name, row.department_name || row.name]),
  );
  const selected = nodes.find((row) => row.name === scope.department);
  const childParent =
    selected?.company && selected.is_group && !selected.disabled
      ? selected.name
      : undefined;
  const heading =
    selected?.department_name || selected?.name || scope.company || '全部部门';
  const filtered = Boolean(keyword || status || kind);
  const showStatus = readable.has('disabled');
  const showKind = readable.has('is_group');
  const selectScope = (next: DepartmentScope) => {
    setScope(next);
    setTreeOpen(false);
  };
  const navigation = (
    <DepartmentNavigation
      nodes={nodes}
      scope={scope}
      onScope={selectScope}
      showCompany={readable.has('company')}
    />
  );
  const columns: ProColumns<DepartmentRow>[] = [
    {
      title: '部门名称',
      dataIndex: 'name',
      sorter: true,
      render: (_, row) => (
        <div className={styles.identity}>
          <span
            className={styles.rowIcon}
            data-group={Boolean(row.is_group)}
            aria-hidden="true"
          >
            {row.is_group ? <FolderOpenOutlined /> : <TeamOutlined />}
          </span>
          <div>
            <button
              className={styles.name}
              type="button"
              onClick={() => setEditor({ kind: 'view', department: row.name })}
            >
              {row.department_name || row.name}
            </button>
            {row.department_name && row.department_name !== row.name && (
              <small>{row.name}</small>
            )}
          </div>
        </div>
      ),
    },
    {
      title: '组织归属',
      key: 'hierarchy',
      hideInTable:
        compact ||
        (!readable.has('company') && !readable.has('parent_department')),
      render: (_, row) => (
        <div className={styles.affiliation}>
          {readable.has('company') && <span>{row.company || '公共部门'}</span>}
          {readable.has('parent_department') && row.parent_department && (
            <small title={row.parent_department}>
              上级 ·{' '}
              {labels.get(row.parent_department) || row.parent_department}
            </small>
          )}
        </div>
      ),
    },
    {
      title: '部门类型',
      dataIndex: 'is_group',
      width: 94,
      hideInTable: compact || !showKind,
      render: (_, row) => (
        <span className={styles.kind} data-group={Boolean(row.is_group)}>
          {row.is_group ? '分组部门' : '普通部门'}
        </span>
      ),
    },
    {
      title: '状态',
      dataIndex: 'disabled',
      width: compact ? 60 : 78,
      hideInTable: !showStatus,
      render: (_, row) => (
        <Badge
          status={row.disabled ? 'default' : 'success'}
          text={row.disabled ? '停用' : '启用'}
        />
      ),
    },
    {
      title: '更新时间',
      dataIndex: 'modified',
      sorter: true,
      defaultSortOrder: 'descend',
      hideInTable: compact,
      width: 138,
      render: (_, row) => (
        <time className={styles.time} title={row.modified}>
          {row.modified.replace('T', ' ').slice(0, 16)}
        </time>
      ),
    },
    {
      title: '操作',
      valueType: 'option',
      fixed: compact ? undefined : 'right',
      width: compact ? 76 : 105,
      render: (_, row) => {
        const menu = [
          ...(options.can_create && row.company && row.is_group && !row.disabled
            ? [{ key: 'child', label: '新增下级部门' }]
            : []),
          ...(row.can_rename ? [{ key: 'rename', label: '重命名' }] : []),
          ...(row.can_delete
            ? [{ key: 'delete', label: '删除', danger: true }]
            : []),
        ];
        return (
          <div className={styles.actions}>
            <Button
              size="small"
              type="link"
              onClick={() =>
                setEditor({
                  kind: row.can_edit ? 'edit' : 'view',
                  department: row.name,
                })
              }
            >
              {row.can_edit ? '编辑' : '查看'}
            </Button>
            {menu.length > 0 && (
              <Dropdown
                trigger={['click']}
                menu={{
                  items: menu,
                  onClick: ({ key }) => {
                    if (key === 'child')
                      setEditor({
                        kind: 'create',
                        company: row.company || undefined,
                        parent: row.name,
                      });
                    else
                      setAction({
                        kind: key === 'rename' ? 'rename' : 'delete',
                        department: row.name,
                      });
                  },
                }}
              >
                <Button
                  size="small"
                  type="text"
                  aria-label={`更多操作 ${row.name}`}
                  icon={<MoreOutlined />}
                />
              </Dropdown>
            )}
          </div>
        );
      },
    },
  ];
  return (
    <section aria-label="部门目录" className={styles.workspace}>
      {screens.lg && <ProCard className={styles.sidebar}>{navigation}</ProCard>}
      <ProCard className={styles.panel}>
        <header className={styles.header}>
          <div className={styles.heading}>
            <span className={styles.scopeIcon} aria-hidden="true">
              {selected ? (
                <ClusterOutlined />
              ) : scope.company ? (
                <BankOutlined />
              ) : (
                <ApartmentOutlined />
              )}
            </span>
            <div className={styles.titleBlock}>
              <div className={styles.path}>
                部门目录
                {scope.company && selected && (
                  <>
                    {' '}
                    /{' '}
                    <button
                      type="button"
                      onClick={() => selectScope({ company: scope.company })}
                    >
                      {scope.company}
                    </button>
                  </>
                )}
              </div>
              <h2>
                {heading}
                {selected && Boolean(selected.is_group) && (
                  <small>含下级</small>
                )}
              </h2>
            </div>
          </div>
          <div className={styles.tools}>
            {!screens.lg && (
              <Button
                icon={<ApartmentOutlined aria-hidden="true" />}
                onClick={() => setTreeOpen(true)}
              >
                组织结构
              </Button>
            )}
            <Button
              aria-label="刷新部门目录"
              title="刷新部门目录"
              icon={<ReloadOutlined />}
              onClick={refresh}
            />
            {options.can_create && (
              <Button
                type="primary"
                icon={<PlusOutlined aria-hidden="true" />}
                onClick={() =>
                  setEditor({
                    kind: 'create',
                    company: scope.company,
                    parent: childParent,
                  })
                }
              >
                {childParent ? '新增下级部门' : '新增部门'}
              </Button>
            )}
          </div>
        </header>
        <div className={styles.filters}>
          <Input
            className={styles.search}
            prefix={<SearchOutlined aria-hidden="true" />}
            aria-label="搜索部门"
            placeholder="搜索部门名称或编号"
            allowClear
            maxLength={120}
            value={input}
            onChange={(event) => setInput(event.target.value)}
            onPressEnter={() => setKeyword(input.trim())}
          />
          {showKind && (
            <Select
              className={styles.typeFilter}
              aria-label="筛选部门类型"
              placeholder="全部类型"
              allowClear
              value={kind}
              options={[
                { value: '1', label: '分组部门' },
                { value: '0', label: '普通部门' },
              ]}
              onChange={setKind}
            />
          )}
          {showStatus && (
            <Segmented
              aria-label="筛选部门状态"
              value={status}
              onChange={setStatus}
              options={[
                { value: '', label: '全部状态' },
                { value: '0', label: '启用' },
                { value: '1', label: '停用' },
              ]}
            />
          )}
        </div>
        <ProTable<DepartmentRow>
          rowKey="name"
          className={styles.table}
          size="middle"
          columns={columns}
          request={getDepartments}
          params={{
            company: scope.company,
            department: scope.department,
            keyword,
            disabled: showStatus ? status : undefined,
            is_group: showKind ? kind : undefined,
            version: directory.version,
          }}
          cardProps={false}
          search={false}
          toolBarRender={false}
          pagination={{
            defaultPageSize: 20,
            showSizeChanger: !compact,
            pageSizeOptions: [10, 20, 50, 100],
            showTotal: (total) => `共 ${total} 个部门`,
            simple: compact,
          }}
          scroll={compact ? undefined : { x: 790 }}
          dateFormatter="string"
          locale={{
            emptyText: (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description={
                  filtered ? '没有符合筛选条件的部门' : '当前范围暂无可见部门'
                }
              >
                {filtered && <Button onClick={resetFilters}>清除筛选</Button>}
              </Empty>
            ),
          }}
          onRequestError={(reason) => {
            const code = statusOf(reason);
            setFailure(code === 401 || code === 403 ? '403' : '500');
            if (code === 401)
              window.dispatchEvent(new Event('rehab:session-expired'));
          }}
        />
      </ProCard>
      <Drawer
        title="选择组织范围"
        open={treeOpen && !screens.lg}
        size="min(360px, 100%)"
        onClose={() => setTreeOpen(false)}
      >
        {navigation}
      </Drawer>
      <DepartmentEditorDrawer
        editor={editor}
        onClose={() => setEditor(undefined)}
        onSaved={refresh}
      />
      <DepartmentActionModal
        action={action}
        onClose={() => setAction(undefined)}
        onSaved={refresh}
      />
    </section>
  );
}
