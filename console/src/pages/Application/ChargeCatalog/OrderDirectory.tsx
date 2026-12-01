import {
  FileTextOutlined,
  LinkOutlined,
  PlusOutlined,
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
  Badge,
  Button,
  Empty,
  Grid,
  Input,
  Segmented,
  Select,
} from 'antd';
import { type RefObject, useEffect, useState } from 'react';
import shared from './ChargeCatalog.module.css';
import { errorMessage } from './feedback';
import {
  type ClassificationOptions,
  type DictionaryKind,
  type DictionaryOption,
  dictionaryOptions,
} from './OrderDictionaries';
import styles from './OrderDirectory.module.css';
import { getOrderItems, type OrderItem } from './service';

export type OrderEditorState =
  | { kind: 'create' }
  | { kind: 'edit' | 'view' | 'schemes' | 'legacy'; name: string };
export type OrderOptions = {
  can_create: boolean;
  read_fields: string[];
  write_fields: string[];
  charge_read_fields: string[];
  charge_write_fields: string[];
  can_select_items: boolean;
  can_read_prices: boolean;
};

function ClassificationFilter({
  kind,
  orderType,
  revision,
  value,
  onChange,
}: {
  kind: DictionaryKind;
  orderType?: string;
  revision: number;
  value?: string;
  onChange: (value?: string) => void;
}) {
  const [search, setSearch] = useState('');
  const [options, setOptions] = useState<DictionaryOption[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string>();
  useEffect(() => {
    if (kind === 'category' && (!orderType || orderType === '__unset__'))
      return;
    let active = true;
    const timer = window.setTimeout(
      () => {
        setLoading(true);
        setError(undefined);
        dictionaryOptions(kind, {
          order_type: orderType,
          keyWords: search,
          include_disabled: 1,
          revision,
        })
          .then((data) => {
            if (active) setOptions(data);
          })
          .catch((reason) => {
            if (active) {
              setOptions([]);
              setError(errorMessage(reason));
            }
          })
          .finally(() => {
            if (active) setLoading(false);
          });
      },
      search ? 200 : 0,
    );
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [kind, orderType, search, revision]);
  const title = kind === 'type' ? '医嘱类型' : '医嘱分类';
  return (
    <div className={styles.filterField}>
      <Select
        aria-label={title}
        placeholder={
          kind === 'category' && !orderType
            ? '先选类型查看分类'
            : `全部${title}`
        }
        allowClear
        value={value}
        loading={loading}
        showSearch={{ filterOption: false, onSearch: setSearch }}
        onOpenChange={(open) => {
          if (open) setSearch('');
        }}
        onChange={(v) => {
          setSearch('');
          onChange(v);
        }}
        options={[{ label: '未设置', value: '__unset__' }, ...options]}
      />
      {error && <span role="alert">{error}</span>}
    </div>
  );
}
export default function OrderDirectory({
  options,
  classification,
  revision,
  actionRef,
  onOpen,
}: {
  options: OrderOptions;
  classification?: ClassificationOptions;
  revision: number;
  actionRef: RefObject<ActionType | undefined>;
  onOpen: (editor: OrderEditorState) => void;
}) {
  const [text, setText] = useState('');
  const [keyword, setKeyword] = useState('');
  const [type, setType] = useState<string>();
  const [category, setCategory] = useState<string>();
  const [status, setStatus] = useState('all');
  const [error, setError] = useState<string>();
  const compact = !Grid.useBreakpoint().md;
  const fields = new Set(options.read_fields);
  const hasType = fields.has('order_type'),
    hasCategory = fields.has('order_category');
  const hasCharges = fields.has('charge_items');
  const showCount = options.charge_read_fields.includes('enabled');
  useEffect(() => {
    const t = window.setTimeout(() => setKeyword(text.trim()), 250);
    return () => window.clearTimeout(t);
  }, [text]);
  function reset() {
    setText('');
    setKeyword('');
    setType(undefined);
    setCategory(undefined);
    setStatus('all');
  }
  function classificationCell(row: OrderItem) {
    return (
      <div className={styles.classification}>
        {hasType && (
          <span>{row.order_type_label || row.order_type || '类型未设置'}</span>
        )}
        {hasCategory && (
          <small>
            {row.order_category_label || row.order_category || '分类未设置'}
          </small>
        )}
      </div>
    );
  }
  const columns: ProColumns<OrderItem>[] = [
    {
      title: '医嘱项目',
      dataIndex: 'name',
      render: (_, row) => (
        <div className={shared.identity}>
          <button
            className={shared.itemName}
            type="button"
            onClick={() => onOpen({ kind: 'view', name: row.name })}
          >
            {row.item_name || row.name}
          </button>
          {row.item_name && (
            <small className={shared.itemCode}>{row.name}</small>
          )}
          {compact && (hasType || hasCategory) && classificationCell(row)}
          {compact && fields.has('disabled') && (
            <Badge
              status={row.disabled ? 'default' : 'success'}
              text={row.disabled ? '停用' : '启用'}
            />
          )}
        </div>
      ),
    },
    ...(!compact && (hasType || hasCategory)
      ? [
          {
            title: '类型 / 分类',
            key: 'classification',
            width: 165,
            render: (_: unknown, row: OrderItem) => classificationCell(row),
          },
        ]
      : []),
    ...(!compact && (fields.has('order_term') || fields.has('default_sessions'))
      ? [
          {
            title: '开立默认值',
            key: 'defaults',
            width: 130,
            render: (_: unknown, row: OrderItem) => (
              <div className={styles.defaults}>
                {fields.has('order_term') && (
                  <span>
                    {row.order_term === 'Long Term'
                      ? '长期'
                      : row.order_term === 'Temporary'
                        ? '临时'
                        : '未指定期限'}
                  </span>
                )}
                {fields.has('default_sessions') && (
                  <small>
                    {row.default_sessions == null
                      ? '—'
                      : `${row.default_sessions} 次`}
                  </small>
                )}
              </div>
            ),
          },
        ]
      : []),
    ...(hasCharges
      ? [
          {
            title: '收费关联',
            key: 'charges',
            width: compact ? 96 : 145,
            render: (_: unknown, row: OrderItem) => {
              const count = showCount ? row.charge_count : undefined;
              const label =
                count === null
                  ? '历史方案'
                  : count === undefined
                    ? '查看关联'
                    : count === 0
                      ? '无启用项'
                      : `${count} 项启用`;
              return (
                <button
                  className={styles.chargeLink}
                  data-active={typeof count === 'number' && count > 0}
                  type="button"
                  onClick={() =>
                    onOpen({
                      kind: count === null ? 'legacy' : 'schemes',
                      name: row.name,
                    })
                  }
                >
                  <LinkOutlined aria-hidden />
                  {label}
                </button>
              );
            },
          },
        ]
      : []),
    ...(!compact && fields.has('disabled')
      ? [
          {
            title: '状态',
            key: 'status',
            width: 88,
            render: (_: unknown, row: OrderItem) => (
              <Badge
                status={row.disabled ? 'default' : 'success'}
                text={row.disabled ? '停用' : '启用'}
              />
            ),
          },
        ]
      : []),
    ...(!compact
      ? [
          {
            title: '更新时间',
            dataIndex: 'modified',
            valueType: 'dateTime' as const,
            width: 162,
          },
        ]
      : []),
    {
      title: '操作',
      valueType: 'option',
      width: compact ? 56 : 80,
      render: (_, row) => (
        <Button
          size="small"
          type="link"
          onClick={() =>
            onOpen({ kind: row.can_edit ? 'edit' : 'view', name: row.name })
          }
        >
          {row.can_edit ? '编辑' : '查看'}
        </Button>
      ),
    },
  ];
  const filtered = Boolean(keyword || type || category || status !== 'all');
  return (
    <ProCard className={shared.catalog}>
      <header className={shared.header}>
        <div className={shared.heading}>
          <span className={shared.brand}>
            <FileTextOutlined />
          </span>
          <h2>医嘱项目目录</h2>
        </div>
        {options.can_create && (
          <Button
            type="primary"
            icon={<PlusOutlined />}
            aria-label="新增医嘱项目"
            onClick={() => onOpen({ kind: 'create' })}
          >
            新增医嘱项目
          </Button>
        )}
      </header>
      <div className={shared.main}>
        <div className={styles.orderFilters}>
          <Input
            className={shared.search}
            aria-label="搜索医嘱项目"
            placeholder="搜索医嘱项目名称或编码"
            maxLength={120}
            allowClear
            prefix={<SearchOutlined />}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onPressEnter={() => setKeyword(text.trim())}
          />
          {hasType && classification?.type.can_read && (
            <ClassificationFilter
              kind="type"
              value={type}
              revision={revision}
              onChange={(v) => {
                setType(v);
                setCategory(undefined);
              }}
            />
          )}
          {hasCategory && classification?.category.can_read && (
            <ClassificationFilter
              key={type || ''}
              kind="category"
              orderType={type}
              value={category}
              revision={revision}
              onChange={setCategory}
            />
          )}
          {fields.has('disabled') && (
            <Segmented
              className={styles.status}
              aria-label="医嘱项目状态"
              value={status}
              onChange={setStatus}
              options={[
                { value: 'all', label: '全部' },
                { value: 'enabled', label: '启用' },
                { value: 'disabled', label: '停用' },
              ]}
            />
          )}
        </div>
        {error && (
          <Alert
            type="error"
            title={error}
            showIcon
            action={
              <Button
                size="small"
                onClick={() => void actionRef.current?.reload()}
              >
                重新查询
              </Button>
            }
          />
        )}
        <ProTable<OrderItem>
          className={shared.table}
          actionRef={actionRef}
          rowKey="name"
          search={false}
          size="middle"
          columns={columns}
          params={{
            keyword,
            order_type: type,
            order_category: category,
            disabled:
              status === 'all' ? undefined : Number(status === 'disabled'),
            revision,
          }}
          request={({ revision: _revision, ...params }) =>
            getOrderItems(params)
          }
          onLoad={() => setError(undefined)}
          onRequestError={(reason) => setError(errorMessage(reason))}
          headerTitle={filtered ? '筛选结果' : '全部医嘱项目'}
          options={
            compact
              ? { density: false, setting: false, reload: true }
              : { density: true, setting: true, reload: true }
          }
          pagination={{
            defaultPageSize: 20,
            showSizeChanger: !compact,
            showTotal: (n) => `共 ${n} 项`,
          }}
          scroll={compact ? undefined : { x: 840 }}
          locale={{
            emptyText: (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description={
                  error
                    ? '查询失败'
                    : filtered
                      ? '未找到符合条件的医嘱项目'
                      : '暂无可见医嘱项目'
                }
              >
                {filtered && <Button onClick={reset}>清除筛选</Button>}
              </Empty>
            ),
          }}
        />
      </div>
    </ProCard>
  );
}
