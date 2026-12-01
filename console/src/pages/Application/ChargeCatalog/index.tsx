import {
  BookOutlined,
  DollarOutlined,
  FolderOpenOutlined,
  MoreOutlined,
  PlusOutlined,
  ReloadOutlined,
  SearchOutlined,
} from '@ant-design/icons';
import {
  type ActionType,
  ProCard,
  type ProColumns,
  ProTable,
} from '@ant-design/pro-components';
import {
  Alert,
  App,
  Badge,
  Button,
  DatePicker,
  Drawer,
  Dropdown,
  Empty,
  Grid,
  Input,
  Result,
  Segmented,
  Select,
  Skeleton,
  Tag,
} from 'antd';
import type { Dayjs } from 'dayjs';
import { useEffect, useRef, useState } from 'react';
import { statusOf } from '@/services/rehab/auth';
import CatalogGroups from './CatalogGroups';
import styles from './ChargeCatalog.module.css';
import { errorMessage } from './feedback';
import ItemEditor, { type ItemEditorState } from './ItemEditor';
import {
  type ChargeItem,
  type ChargeOptions,
  type Group,
  getGroups,
  getItems,
  getOptions,
  type LinkOption,
  post,
  searchPriceOptions,
} from './service';

type Status = 'all' | 'enabled' | 'disabled';
const sortOptions = [
  { label: '最近更新', value: 'modified:descend' },
  { label: '编码升序', value: 'name:ascend' },
  { label: '编码降序', value: 'name:descend' },
  { label: '名称升序', value: 'item_name:ascend' },
  { label: '名称降序', value: 'item_name:descend' },
];
const priceFields = [
  'item_code',
  'price_list',
  'uom',
  'currency',
  'price_list_rate',
  'valid_from',
  'valid_upto',
];
const amountFormat = new Intl.NumberFormat('zh-CN', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 20,
});

function effectivePrice(price: ChargeItem['price']) {
  if (price?.status === 'ambiguous')
    return <Tag color="warning">价格有效期冲突</Tag>;
  if (price?.status === 'missing')
    return <span className={styles.secondary}>未定价</span>;
  if (price?.amount == null || price.status !== 'priced') return '—';
  return (
    <span className={styles.price}>
      <strong>{amountFormat.format(price.amount)}</strong> {price.currency} /{' '}
      {price.uom}
    </span>
  );
}

export default function ChargeCatalog() {
  const actionRef = useRef<ActionType>(undefined);
  const [options, setOptions] = useState<ChargeOptions>();
  const [groups, setGroups] = useState<Group[]>([]);
  const [group, setGroup] = useState<string>();
  const [priceList, setPriceList] = useState<string>();
  const [date, setDate] = useState<Dayjs | null>(null);
  const [priceOptions, setPriceOptions] = useState<LinkOption[]>([]);
  const [priceQuery, setPriceQuery] = useState('');
  const [priceAttempt, setPriceAttempt] = useState(0);
  const [priceLoading, setPriceLoading] = useState(false);
  const [status, setStatus] = useState<Status>('all');
  const [sort, setSort] = useState('modified:descend');
  const [sortField, sortOrder] = sort.split(':');
  const [search, setSearch] = useState('');
  const [keyword, setKeyword] = useState('');
  const [editor, setEditor] = useState<ItemEditorState>();
  const [treeOpen, setTreeOpen] = useState(false);
  const [failure, setFailure] = useState<'403' | '500'>();
  const [attempt, setAttempt] = useState(0);
  const [error, setError] = useState<string>();
  const [listError, setListError] = useState<string>();
  const { modal, message } = App.useApp();
  const screens = Grid.useBreakpoint();
  const compact = !screens.md;
  const readable = new Set(options?.item.read_fields);
  const canGroup = options?.can_read_groups && readable.has('item_group');
  const canQuote = Boolean(
    options?.price.can_read &&
      readable.has('stock_uom') &&
      priceFields.every((f) => options.price.read_fields.includes(f)),
  );
  useEffect(() => {
    let active = true;
    const load = async () => {
      const permissions = await getOptions();
      const rows =
        permissions.item.can_read &&
        permissions.can_read_groups &&
        permissions.item.read_fields.includes('item_group')
          ? (await getGroups()).nodes
          : [];
      if (active) {
        setGroups(rows);
        setOptions(permissions);
        if (!permissions.item.can_read) setFailure('403');
      }
    };
    void load().catch((reason) => {
      if (active) {
        errorMessage(reason);
        setFailure(
          statusOf(reason) === 401 || statusOf(reason) === 403 ? '403' : '500',
        );
      }
    });
    return () => {
      active = false;
    };
  }, [attempt]);
  useEffect(() => {
    if (!canQuote) return;
    let active = true;
    const timer = window.setTimeout(
      () => {
        setPriceLoading(true);
        searchPriceOptions('price_list', priceQuery)
          .then((rows) => {
            if (active) setPriceOptions(rows);
          })
          .catch((reason) => {
            if (active) {
              setPriceOptions([]);
              setError(errorMessage(reason));
            }
          })
          .finally(() => {
            if (active) setPriceLoading(false);
          });
      },
      priceQuery ? 200 : 0,
    );
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [canQuote, priceQuery, priceAttempt]);
  useEffect(() => {
    const timer = window.setTimeout(() => setKeyword(search.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [search]);
  function selectGroup(value?: string) {
    setGroup(value);
    setTreeOpen(false);
  }
  function resetFilters() {
    setKeyword('');
    setSearch('');
    setStatus('all');
    setGroup(undefined);
  }
  function remove(row: ChargeItem) {
    let typed = '';
    const dialog = modal.confirm({
      title: '删除收费项目',
      content: (
        <>
          <p>
            请输入完整收费编码 <strong>{row.name}</strong>{' '}
            确认删除。已有关联记录的项目可在编辑中停用。
          </p>
          <Input
            aria-label="确认删除收费编码"
            autoComplete="off"
            onChange={(event) => {
              typed = event.target.value;
              dialog.update({
                okButtonProps: { danger: true, disabled: typed !== row.name },
              });
            }}
          />
        </>
      ),
      okText: '删除收费项目',
      cancelText: '取消',
      okButtonProps: { danger: true, disabled: true },
      onOk: async () => {
        try {
          await post('charge_catalog_api', 'delete_item', {
            item_code: row.name,
            modified: row.modified,
            confirm_name: typed,
          });
          void message.success('收费项目已删除。');
          void actionRef.current?.reload();
        } catch (reason) {
          setError(errorMessage(reason));
          throw reason;
        }
      },
    });
  }
  const filtered = Boolean(keyword || group || status !== 'all');
  const columns: ProColumns<ChargeItem>[] = [
    {
      title: '收费项目',
      dataIndex: readable.has('item_name') ? 'item_name' : 'name',
      render: (_, row) => (
        <div className={styles.identity}>
          <button
            type="button"
            className={styles.itemName}
            onClick={() => setEditor({ kind: 'view', itemCode: row.name })}
          >
            {row.item_name || row.name}
          </button>
          {row.item_name && (
            <small className={styles.itemCode}>{row.name}</small>
          )}
          {compact && row.item_group && <small>{row.item_group}</small>}
          {compact && readable.has('disabled') && (
            <Badge
              status={row.disabled ? 'default' : 'success'}
              text={row.disabled ? '停用' : '启用'}
            />
          )}
        </div>
      ),
    },
    ...(readable.has('item_group') && !compact
      ? [
          {
            title: '项目分组',
            dataIndex: 'item_group',
            width: 140,
            ellipsis: true,
          },
        ]
      : []),
    ...(readable.has('stock_uom') && !compact
      ? [{ title: '计价单位', dataIndex: 'stock_uom', width: 90 }]
      : []),
    ...(canQuote && priceList
      ? [
          {
            title: '有效价格',
            dataIndex: 'price',
            width: compact ? 125 : 175,
            render: (_: unknown, row: ChargeItem) => effectivePrice(row.price),
          },
        ]
      : []),
    ...(readable.has('disabled') && !compact
      ? [
          {
            title: '状态',
            dataIndex: 'disabled',
            width: 85,
            render: (_: unknown, row: ChargeItem) => (
              <Badge
                status={row.disabled ? 'default' : 'success'}
                text={row.disabled ? '停用' : '启用'}
              />
            ),
          },
        ]
      : []),
    {
      title: '操作',
      valueType: 'option',
      width: compact ? 62 : 148,
      render: (_, row) => {
        const more = [
          ...(compact && row.can_edit
            ? [{ key: 'edit', label: '编辑项目' }]
            : []),
          ...(compact && options?.price.can_read
            ? [{ key: 'prices', label: '价格记录' }]
            : []),
          ...(row.can_delete
            ? [{ key: 'delete', label: '删除项目', danger: true }]
            : []),
        ];
        return (
          <div className={styles.rowActions}>
            {!compact && row.can_edit && (
              <Button
                size="small"
                type="link"
                onClick={() => setEditor({ kind: 'edit', itemCode: row.name })}
              >
                编辑
              </Button>
            )}
            {!compact && options?.price.can_read && (
              <Button
                size="small"
                type="link"
                onClick={() =>
                  setEditor({ kind: 'prices', itemCode: row.name })
                }
              >
                价格
              </Button>
            )}
            {more.length > 0 && (
              <Dropdown
                trigger={['click']}
                menu={{
                  items: more,
                  onClick: ({ key }) => {
                    if (key === 'delete') remove(row);
                    else if (key === 'edit' || key === 'prices')
                      setEditor({ kind: key, itemCode: row.name });
                  },
                }}
              >
                <Button
                  size="small"
                  type="text"
                  icon={<MoreOutlined />}
                  aria-label={`更多操作 ${row.name}`}
                />
              </Dropdown>
            )}
            {!more.length &&
              (compact || (!row.can_edit && !options?.price.can_read)) && (
                <Button
                  size="small"
                  type="link"
                  onClick={() =>
                    setEditor({ kind: 'view', itemCode: row.name })
                  }
                >
                  查看
                </Button>
              )}
          </div>
        );
      },
    },
  ];
  if (failure)
    return (
      <Result
        status={failure}
        title={
          failure === '403'
            ? '当前账号没有收费项目查看权限'
            : '暂时无法读取收费项目'
        }
        extra={
          <Button
            onClick={() => {
              setFailure(undefined);
              setOptions(undefined);
              setAttempt((a) => a + 1);
            }}
          >
            重新加载
          </Button>
        }
      />
    );
  if (!options)
    return (
      <ProCard>
        <Skeleton active />
      </ProCard>
    );
  const navigation = (
    <CatalogGroups rows={groups} selected={group} onSelect={selectGroup} />
  );
  return (
    <section aria-label="收费项目目录">
      {(error || listError) && (
        <Alert
          type="error"
          showIcon
          title={error || listError}
          closable={{
            onClose: () => {
              setError(undefined);
              setListError(undefined);
            },
          }}
          className={styles.notice}
        />
      )}
      <ProCard className={styles.catalog}>
        <header className={styles.header}>
          <div className={styles.heading}>
            <span className={styles.brand}>
              <BookOutlined />
            </span>
            <h2>收费项目目录</h2>
          </div>
          {options.item.can_create && (
            <Button
              type="primary"
              aria-label="新增收费项目"
              icon={<PlusOutlined />}
              onClick={() =>
                setEditor({
                  kind: 'create',
                  group: groups.some(
                    (row) => row.name === group && !row.is_group,
                  )
                    ? group
                    : undefined,
                })
              }
            >
              新增收费项目
            </Button>
          )}
        </header>
        <div
          className={styles.workspace}
          data-sidebar={Boolean(screens.lg && canGroup)}
        >
          {screens.lg && canGroup && (
            <aside className={styles.sidebar}>{navigation}</aside>
          )}
          <div className={styles.main}>
            <div className={styles.filters}>
              <Input
                className={styles.search}
                aria-label="搜索收费项目"
                prefix={<SearchOutlined />}
                placeholder="搜索名称、收费编码或对照码"
                maxLength={140}
                value={search}
                allowClear
                onChange={(e) => setSearch(e.target.value)}
                onPressEnter={() => setKeyword(search.trim())}
              />
              {readable.has('disabled') && (
                <Segmented
                  aria-label="按项目状态筛选"
                  value={status}
                  onChange={setStatus}
                  options={[
                    { label: '全部', value: 'all' },
                    { label: '启用', value: 'enabled' },
                    { label: '停用', value: 'disabled' },
                  ]}
                />
              )}
              {!screens.lg && canGroup && (
                <Button
                  icon={<FolderOpenOutlined />}
                  aria-label={group ? `项目分组，当前为${group}` : '项目分组'}
                  onClick={() => setTreeOpen(true)}
                >
                  {group || '项目分组'}
                </Button>
              )}
            </div>
            {canQuote && (
              <section aria-label="核价条件" className={styles.pricing}>
                <span className={styles.priceHeading}>
                  <DollarOutlined /> 价格查询
                </span>
                <Select
                  className={styles.priceSelect}
                  aria-label="收费价目表"
                  placeholder="选择销售价目表"
                  allowClear
                  loading={priceLoading}
                  options={priceOptions}
                  value={priceList}
                  showSearch={{ filterOption: false, onSearch: setPriceQuery }}
                  onOpenChange={(open) => {
                    if (open) {
                      setPriceQuery('');
                      if (!priceOptions.length && !priceLoading)
                        setPriceAttempt((value) => value + 1);
                    }
                  }}
                  onChange={(value) => {
                    setPriceList(value);
                    setPriceQuery('');
                    if (!value) setDate(null);
                  }}
                />
                {priceList ? (
                  <label className={styles.date} htmlFor="charge-quote-date">
                    核价日期
                    <DatePicker
                      id="charge-quote-date"
                      aria-label="核价日期"
                      value={date}
                      onChange={setDate}
                      placeholder="当天"
                      allowClear
                    />
                  </label>
                ) : (
                  <span className={styles.priceHint}>
                    选择价目表可查看有效价格
                  </span>
                )}
              </section>
            )}
            <ProTable<ChargeItem>
              key={JSON.stringify([priceList, date?.format('YYYY-MM-DD')])}
              className={styles.table}
              actionRef={actionRef}
              rowKey="name"
              columns={columns}
              request={getItems}
              params={{
                item_group: group,
                keyword,
                sort_field: sortField,
                sort_order: sortOrder,
                disabled:
                  status === 'all' ? undefined : Number(status === 'disabled'),
                price_list: canQuote ? priceList : undefined,
                on_date:
                  canQuote && priceList
                    ? date?.format('YYYY-MM-DD')
                    : undefined,
              }}
              headerTitle={group || '全部收费项目'}
              search={false}
              size="middle"
              cardBordered={false}
              options={
                compact
                  ? false
                  : { density: true, setting: true, reload: false }
              }
              toolBarRender={() => [
                <Select
                  key="sort"
                  aria-label="项目排序"
                  variant="borderless"
                  value={sort}
                  options={sortOptions.filter(
                    (option) =>
                      readable.has('item_name') ||
                      !option.value.startsWith('item_name'),
                  )}
                  onChange={setSort}
                />,
                <Button
                  key="refresh"
                  type="text"
                  aria-label="刷新项目"
                  title="刷新项目"
                  icon={<ReloadOutlined />}
                  onClick={() => void actionRef.current?.reload()}
                />,
              ]}
              scroll={compact ? undefined : { x: priceList ? 815 : 660 }}
              pagination={{
                defaultPageSize: 20,
                showSizeChanger: !compact,
                pageSizeOptions: [10, 20, 50, 100],
                showTotal: (total) => `共 ${total} 项`,
              }}
              locale={{
                emptyText: (
                  <Empty
                    image={Empty.PRESENTED_IMAGE_SIMPLE}
                    description={
                      listError ||
                      (filtered
                        ? '未找到符合条件的收费项目'
                        : '暂无可见收费项目')
                    }
                  >
                    {listError && (
                      <Button onClick={() => void actionRef.current?.reload()}>
                        重新查询
                      </Button>
                    )}
                    {!listError && filtered && (
                      <Button onClick={resetFilters}>清除筛选</Button>
                    )}
                  </Empty>
                ),
              }}
              onRequestError={(reason) => {
                setListError(errorMessage(reason));
              }}
              onLoad={() => setListError(undefined)}
            />
          </div>
        </div>
      </ProCard>
      {canGroup && !screens.lg && (
        <Drawer
          open={treeOpen}
          title="选择项目分组"
          size="min(350px, 100%)"
          onClose={() => setTreeOpen(false)}
        >
          {navigation}
        </Drawer>
      )}
      <ItemEditor
        editor={editor}
        options={options}
        onClose={() => setEditor(undefined)}
        onSaved={() => {
          void actionRef.current?.reload();
        }}
      />
    </section>
  );
}
