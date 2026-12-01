import {
  AppstoreOutlined,
  ClockCircleOutlined,
  FolderOpenOutlined,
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
import catalog from '../ChargeCatalog/ChargeCatalog.module.css';
import {
  api,
  careSettings,
  errorMessage,
  type Link,
  links,
  type Rights,
  type Treatment,
} from './service';
import styles from './TherapyDirectory.module.css';

const kinds = [
  { value: 'Treatment', label: '治疗' },
  { value: 'Assessment', label: '评估' },
];
const states = [
  { value: 'all', label: '全部' },
  { value: 'enabled', label: '启用' },
  { value: 'disabled', label: '停用' },
];
type Filters = {
  category?: string;
  department?: string;
  project_kind?: string;
  care_setting?: string;
};
type Props = {
  rights: Rights;
  actionRef: RefObject<ActionType | undefined>;
  onOpen: (name: string, readOnly: boolean) => void;
  onCreate: () => void;
  onCategories: () => void;
  categoryVersion: number;
};

function LinkFilter({
  field,
  title,
  value,
  onChange,
}: {
  field: 'department' | 'rehab_category_ref';
  title: string;
  value?: string;
  onChange: (value?: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [term, setTerm] = useState('');
  const [found, setFound] = useState<{
    options: Link[];
    term: string;
    error?: string;
  }>();
  useEffect(() => {
    if (!open) return;
    let active = true;
    const id = window.setTimeout(
      () => {
        links(field, term)
          .then((options) => {
            if (active) setFound({ term, options });
          })
          .catch((reason) => {
            if (active)
              setFound({ term, options: [], error: errorMessage(reason) });
          });
      },
      term ? 200 : 0,
    );
    return () => {
      active = false;
      window.clearTimeout(id);
    };
  }, [open, field, term]);
  const result = found?.term === term ? found : undefined;
  return (
    <Select
      aria-label={title}
      placeholder={title}
      allowClear
      value={value}
      options={result?.options || []}
      onChange={onChange}
      loading={open && !result}
      notFoundContent={result?.error || (result ? '没有匹配项' : '正在查询…')}
      showSearch={{ filterOption: false, onSearch: setTerm }}
      onOpenChange={(next) => {
        setOpen(next);
        setTerm('');
        if (next) setFound(undefined);
      }}
    />
  );
}

export default function TherapyDirectory({
  rights,
  actionRef,
  onOpen,
  onCreate,
  onCategories,
  categoryVersion,
}: Props) {
  const [text, setText] = useState('');
  const [keyword, setKeyword] = useState('');
  const [filters, setFilters] = useState<Filters>({});
  const [state, setState] = useState('all');
  const [error, setError] = useState<string>();
  const compact = !Grid.useBreakpoint().md;
  const has = (field: string) => rights.read_fields.includes(field);
  const hasChild = (field: string, key: string) =>
    has(field) && rights.child_read_fields[field]?.includes(key);
  const scopes = careSettings.filter((s) => has(s.field));
  const canFilterCategory =
    has('rehab_category_ref') && rights.can_select_categories;
  const canFilterDepartment = rights.can_select_departments;
  const hasKind = has('rehab_project_kind');
  const hasCategory = has('rehab_category_ref') || has('rehab_category');
  const hasDuration = has('default_duration');
  const hasOrders = has('rehab_order_items');
  const hasDepartment = hasChild('rehab_departments', 'department');
  const hasEquipment = hasChild('rehab_equipment_types', 'equipment_type');
  const hasPeople = has('rehab_requires_therapist');
  const hasEquipmentRule = has('rehab_requires_equipment');
  const hasBooking = has('rehab_booking_required');
  const hasResources =
    hasDepartment || hasEquipment || hasEquipmentRule || hasPeople;
  const scopeLabel = (row: Treatment) =>
    scopes
      .filter((s) => row[s.field])
      .map((s) => s.label)
      .join('、');
  const filtered = Boolean(
    text || keyword || Object.values(filters).some(Boolean) || state !== 'all',
  );
  useEffect(() => {
    const id = window.setTimeout(() => setKeyword(text.trim()), 250);
    return () => window.clearTimeout(id);
  }, [text]);
  function filter(field: keyof Filters, value?: string) {
    setFilters((current) => ({ ...current, [field]: value }));
  }
  function reset() {
    setFilters({});
    setText('');
    setKeyword('');
    setState('all');
  }
  function identity(row: Treatment) {
    const code = has('rehab_treatment_code') && row.rehab_treatment_code;
    const title =
      (has('rehab_display_label') && row.rehab_display_label) ||
      code ||
      row.name;
    const alias = has('rehab_short_name') && row.rehab_short_name;
    const pinyin = has('rehab_search_code') && row.rehab_search_code;
    return (
      <div className={catalog.identity}>
        <button
          className={catalog.itemName}
          type="button"
          onClick={() => onOpen(row.name, true)}
        >
          {title}
        </button>
        {code && code !== title && (
          <small className={catalog.itemCode}>{code}</small>
        )}
        {(alias || pinyin) && (
          <small>
            {[alias && `简称 ${alias}`, pinyin && `拼音 ${pinyin}`]
              .filter(Boolean)
              .join(' · ')}
          </small>
        )}
      </div>
    );
  }
  function classification(row: Treatment) {
    const category =
      (has('rehab_category_ref') &&
        (row.category_label || row.rehab_category_ref)) ||
      (has('rehab_category') && row.rehab_category);
    const kind =
      hasKind && kinds.find((k) => k.value === row.rehab_project_kind);
    return (
      <div className={styles.cellText}>
        {kind && (
          <span className={styles.kind} data-kind={kind.value}>
            {kind.label}
          </span>
        )}
        {hasCategory && <span>{category || '未设置分类'}</span>}
      </div>
    );
  }
  function resources(row: Treatment) {
    const department =
      hasDepartment &&
      row.rehab_departments
        ?.map((e) => e.department)
        .filter(Boolean)
        .join('、');
    const equipment =
      hasEquipment &&
      row.rehab_equipment_types
        ?.map((e) => e.equipment_type)
        .filter(Boolean)
        .join('、');
    const people =
      hasPeople &&
      (row.rehab_requires_therapist
        ? has('rehab_therapist_count') && row.rehab_therapist_count
          ? `${row.rehab_therapist_count} 名治疗师`
          : '需治疗师'
        : '无需全程治疗师');
    const rule = [
      people,
      equipment ||
        (hasEquipmentRule && row.rehab_requires_equipment && '需设备'),
    ]
      .filter(Boolean)
      .join(' · ');
    return (
      <div className={styles.cellText}>
        {hasDepartment && <span>{department || '—'}</span>}
        {rule && <small>{rule}</small>}
        {!hasDepartment && !rule && '—'}
      </div>
    );
  }
  function scheduling(row: Treatment) {
    return (
      <div className={styles.cellText}>
        {hasDuration && (
          <span className={styles.duration}>
            <ClockCircleOutlined aria-hidden />
            {row.default_duration != null
              ? `${row.default_duration} 分钟`
              : '—'}
          </span>
        )}
        {(scopes.length > 0 || hasBooking) && (
          <small>
            {[
              scopeLabel(row),
              hasBooking &&
                (row.rehab_booking_required ? '须提前预约' : '可现场安排'),
            ]
              .filter(Boolean)
              .join(' · ') || '—'}
          </small>
        )}
      </div>
    );
  }
  const orderCount = (row: Treatment) =>
    row.rehab_order_items ? `${row.rehab_order_items.length} 项` : '—';
  const status = (row: Treatment) => (
    <Badge
      status={row.enabled ? 'success' : 'default'}
      text={row.enabled ? '启用' : '停用'}
    />
  );
  const columns: ProColumns<Treatment>[] = [
    {
      title: '治疗项目',
      dataIndex: 'name',
      width: compact ? undefined : '27%',
      render: (_, row) => (
        <div className={styles.identityStack}>
          {identity(row)}
          {compact && (
            <>
              {(hasKind || hasCategory) && classification(row)}
              {(hasDuration || scopes.length > 0 || hasBooking) &&
                scheduling(row)}
              {(hasResources || hasOrders) && (
                <details className={styles.details}>
                  <summary>执行与关联</summary>
                  {hasResources && resources(row)}
                  {hasOrders && <small>关联医嘱 {orderCount(row)}</small>}
                </details>
              )}
            </>
          )}
        </div>
      ),
    },
    {
      title: '性质与分类',
      key: 'classification',
      hideInTable: compact || !(hasKind || hasCategory),
      width: '14%',
      render: (_, row) => classification(row),
    },
    {
      title: '执行资源',
      key: 'resources',
      hideInTable: compact || !hasResources,
      render: (_, row) => resources(row),
    },
    {
      title: '时长与适用场景',
      key: 'duration',
      width: '21%',
      hideInTable: compact || !(hasDuration || scopes.length > 0 || hasBooking),
      render: (_, row) => scheduling(row),
    },
    {
      title: '关联医嘱',
      key: 'orders',
      width: 87,
      hideInTable: compact || !hasOrders,
      render: (_, row) => orderCount(row),
    },
    {
      title: '状态',
      key: 'state',
      width: 82,
      hideInTable: compact || !rights.can_read_state,
      render: (_, row) => status(row),
    },
    {
      title: '操作',
      key: 'actions',
      width: 74,
      render: (_, row) => (
        <div className={styles.actions}>
          {compact && rights.can_read_state && status(row)}
          <Button
            type="link"
            size="small"
            aria-label={row.can_edit ? '编辑' : '查看'}
            onClick={() => onOpen(row.name, !row.can_edit)}
          >
            {row.can_edit ? '编辑' : '查看'}
          </Button>
        </div>
      ),
    },
  ];
  return (
    <ProCard className={catalog.catalog}>
      <header className={`${catalog.header} ${styles.directoryHeader}`}>
        <div className={catalog.heading}>
          <span className={catalog.brand}>
            <AppstoreOutlined aria-hidden />
          </span>
          <h2>治疗项目目录</h2>
        </div>
        <div className={styles.headerActions}>
          {rights.can_read_categories && (
            <Button
              aria-label="分类管理"
              icon={<FolderOpenOutlined aria-hidden />}
              onClick={onCategories}
            >
              分类管理
            </Button>
          )}
          {rights.can_create && (
            <Button
              type="primary"
              aria-label="新增治疗项目"
              icon={<PlusOutlined aria-hidden />}
              onClick={onCreate}
            >
              新增治疗项目
            </Button>
          )}
        </div>
      </header>
      <div className={catalog.main}>
        <div className={styles.therapyFilters}>
          <Input
            aria-label="搜索治疗项目"
            placeholder="搜索名称、编码或拼音"
            className={styles.search}
            prefix={<SearchOutlined aria-hidden />}
            value={text}
            maxLength={120}
            allowClear
            onChange={(e) => setText(e.target.value)}
            onPressEnter={() => setKeyword(text.trim())}
          />
          {canFilterCategory && (
            <LinkFilter
              key={categoryVersion}
              field="rehab_category_ref"
              title="治疗分类"
              value={filters.category}
              onChange={(v) => filter('category', v)}
            />
          )}
          {canFilterDepartment && (
            <LinkFilter
              field="department"
              title="执行科室"
              value={filters.department}
              onChange={(v) => filter('department', v)}
            />
          )}
          {hasKind && (
            <Select
              aria-label="项目性质"
              placeholder="项目性质"
              allowClear
              value={filters.project_kind}
              options={kinds}
              onChange={(v) => filter('project_kind', v)}
            />
          )}
          {scopes.length > 0 && (
            <Select
              aria-label="适用场景"
              placeholder="适用场景"
              allowClear
              value={filters.care_setting}
              options={scopes.map(({ label, value }) => ({ label, value }))}
              onChange={(v) => filter('care_setting', v)}
            />
          )}
          {filtered && (
            <Button size="small" type="link" onClick={reset}>
              清除筛选
            </Button>
          )}
        </div>
        {error && (
          <Alert
            type="error"
            showIcon
            title={error}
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
        <ProTable<Treatment>
          className={catalog.table}
          style={error ? { display: 'none' } : undefined}
          actionRef={actionRef}
          rowKey="name"
          size="middle"
          search={false}
          columns={columns}
          headerTitle={
            rights.can_read_state ? (
              <Segmented
                aria-label="治疗项目状态"
                value={state}
                options={states}
                onChange={setState}
              />
            ) : (
              '项目列表'
            )
          }
          params={{
            keyword,
            ...filters,
            disabled:
              state === 'all' ? undefined : Number(state === 'disabled'),
          }}
          request={({ current, pageSize, ...params }) =>
            api<{ data: Treatment[]; total: number; success: boolean }>(
              'get_treatments',
              { ...params, current, page_size: pageSize },
            )
          }
          onRequestError={(reason) => setError(errorMessage(reason))}
          onLoad={() => setError(undefined)}
          options={{ density: !compact, setting: !compact, reload: true }}
          scroll={compact ? undefined : { x: 920 }}
          pagination={{
            defaultPageSize: 20,
            showSizeChanger: !compact,
            showTotal: (n) => `共 ${n} 项`,
          }}
          locale={{
            emptyText: (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description={
                  error
                    ? '查询失败'
                    : filtered
                      ? '未找到符合条件的治疗项目'
                      : '暂无可见治疗项目'
                }
              />
            ),
          }}
        />
      </div>
    </ProCard>
  );
}
