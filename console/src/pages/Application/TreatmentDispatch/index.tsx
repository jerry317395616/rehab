import {
  ArrowRightOutlined,
  BranchesOutlined,
  FilterOutlined,
  InfoCircleOutlined,
  MoreOutlined,
  ReloadOutlined,
  SearchOutlined,
} from '@ant-design/icons';
import {
  ProCard,
  type ProColumns,
  ProForm,
  ProFormSelect,
  ProFormText,
  ProTable,
} from '@ant-design/pro-components';
import {
  Alert,
  Button,
  Dropdown,
  Empty,
  Flex,
  Form,
  Popover,
  Result,
  Spin,
  Tabs,
  Tag,
  Typography,
} from 'antd';
import { useEffect, useState } from 'react';
import { OpsIdentity } from '../OpsWorkspace';
import ChangeModal from './ChangeModal';
import DetailDrawer from './DetailDrawer';
import styles from './dispatch.module.css';
import {
  type Action,
  actions,
  api,
  type Choice,
  errorMessage,
  type Options,
  orderStates,
  type Row,
  settings,
  states,
} from './service';

const views = {
  pending: '待分派',
  assigned: '已分派',
  returned: '退回待处理',
  all: '全部',
};
type View = keyof typeof views;
type Filters = Partial<
  Record<
    | 'keyword'
    | 'company'
    | 'department'
    | 'care_setting'
    | 'therapy_type'
    | 'team'
    | 'therapist',
    string
  >
>;
type Query = {
  view: View;
  filters: Filters;
  current: number;
  pageSize: number;
};
type Orders = { data: Row[]; total: number };
const stateColors: Record<string, string> = {
  Unassigned: 'blue',
  Pending: 'gold',
  Assigned: 'green',
  Returned: 'volcano',
};

function filterLookup(kind: string) {
  return {
    request: ({ keyWords }: { keyWords?: string }) =>
      api<Choice[]>('references', { kind, keyword: keyWords || '' }),
    fieldProps: { showSearch: true, filterOption: false },
  };
}

function DispatchFilters({
  options,
  filters,
  onSearch,
}: {
  options: Options;
  filters: Filters;
  onSearch: (filters: Filters) => void;
}) {
  const [form] = Form.useForm<Filters>();
  const [expanded, setExpanded] = useState(false);
  const moreCount = [
    filters.company,
    filters.department,
    filters.care_setting,
    filters.team,
    filters.therapist,
  ].filter(Boolean).length;
  return (
    <ProForm<Filters>
      form={form}
      layout="vertical"
      className={styles.filters}
      submitter={false}
      onFinish={async (values) => {
        onSearch({ ...values, keyword: values.keyword?.trim() });
        return true;
      }}
    >
      <div className={styles.formRow}>
        <ProFormText
          name="keyword"
          label="患者或医嘱"
          placeholder="输入患者姓名、患者号或医嘱号"
          fieldProps={{ maxLength: 120, prefix: <SearchOutlined /> }}
        />
        <ProFormSelect
          name="therapy_type"
          label="治疗项目"
          placeholder="全部治疗项目"
          {...filterLookup('therapy')}
        />
        <Flex wrap align="center" gap={8} className={styles.filterActions}>
          <Button type="primary" htmlType="submit">
            查询
          </Button>
          <Button
            onClick={() => {
              form.resetFields();
              onSearch({});
            }}
          >
            重置
          </Button>
          <Button
            icon={<FilterOutlined />}
            aria-label="更多筛选"
            aria-expanded={expanded}
            aria-controls="dispatch-extra-filters"
            onClick={() => setExpanded(!expanded)}
          >
            更多筛选{moreCount ? `（${moreCount}）` : ''}
          </Button>
        </Flex>
      </div>
      <div id="dispatch-extra-filters" hidden={!expanded}>
        <div className={styles.extraFilters}>
          <ProFormSelect
            name="company"
            label="机构"
            placeholder="全部机构"
            options={options.companies}
            fieldProps={{ showSearch: true, optionFilterProp: 'label' }}
          />
          <ProFormSelect
            name="department"
            label="科室"
            placeholder="全部科室"
            options={options.departments}
            fieldProps={{ showSearch: true, optionFilterProp: 'label' }}
          />
          <ProFormSelect
            name="care_setting"
            label="就诊场景"
            placeholder="全部场景"
            valueEnum={settings}
          />
          <ProFormSelect
            name="team"
            label="治疗组"
            placeholder="全部治疗组"
            {...filterLookup('team')}
          />
          {options.can_filter_therapist && (
            <ProFormSelect
              name="therapist"
              label="责任治疗师"
              placeholder="全部治疗师"
              {...filterLookup('person')}
            />
          )}
        </div>
      </div>
    </ProForm>
  );
}

function rowActions(row: Row): Action[] {
  const permitted: Action[] = [];
  if (row.can_assign) {
    const hasAssignment =
      row.dispatch_status === 'Assigned' ||
      (row.dispatch_status === 'Returned' && row.effective_from);
    permitted.push(hasAssignment ? 'adjust' : 'assign');
  }
  if (row.can_enqueue) permitted.push('enqueue');
  if (row.can_withdraw) permitted.push('withdraw');
  if (row.can_clear) permitted.push('clear');
  return permitted;
}

export default function TreatmentDispatch({
  bookingRoute,
}: {
  bookingRoute?: string;
}) {
  const [options, setOptions] = useState<Options>();
  const [error, setError] = useState<string>();
  const [attempt, setAttempt] = useState(0);
  const [query, setQuery] = useState<Query>({
    view: 'pending',
    filters: {},
    current: 1,
    pageSize: 20,
  });
  const [result, setResult] = useState<Orders>();
  const [queryError, setQueryError] = useState<string>();
  const [refresh, setRefresh] = useState(0);
  const [detail, setDetail] = useState<string>();
  const [change, setChange] = useState<{ row: Row; action: Action }>();

  useEffect(() => {
    let active = true;
    setError(undefined);
    api<Options>('get_options')
      .then((value) => {
        if (active) setOptions(value);
      })
      .catch((reason) => {
        if (active) setError(errorMessage(reason));
      });
    return () => {
      active = false;
    };
  }, [attempt]);

  useEffect(() => {
    if (!options) return;
    let active = true;
    setResult(undefined);
    setQueryError(undefined);
    api<Orders>('get_orders', {
      ...query.filters,
      view: query.view,
      current: query.current,
      page_size: query.pageSize,
    })
      .then((value) => {
        if (!active) return;
        const lastPage = Math.max(1, Math.ceil(value.total / query.pageSize));
        if (query.current > lastPage) {
          setQuery({ ...query, current: lastPage });
          return;
        }
        setResult(value);
      })
      .catch((reason) => {
        if (active) setQueryError(errorMessage(reason));
      });
    return () => {
      active = false;
    };
  }, [options, query, refresh]);

  const reload = () => setRefresh((value) => value + 1);
  const open = (row: Row) => setDetail(row.name);
  const columns: ProColumns<Row>[] = [
    {
      title: '患者与医嘱',
      key: 'patient',
      width: '23%',
      onCell: () => ({ className: styles.patientCell }),
      render: (_, row) => (
        <div className={styles.cellStack}>
          <OpsIdentity
            name={row.patient_name || row.patient}
            detail={row.name}
            onOpen={() => open(row)}
          />
          <span className={styles.meta}>
            {[row.company, row.clinical_department].filter(Boolean).join(' · ')}
          </span>
        </div>
      ),
    },
    {
      title: '治疗项目',
      key: 'therapy',
      width: '20%',
      onCell: () => ({ className: styles.therapyCell }),
      render: (_, row) => (
        <div className={styles.cellStack}>
          <Typography.Text strong>{row.therapy_type}</Typography.Text>
          <span className={styles.meta}>
            {[
              settings[row.care_setting as keyof typeof settings] ||
                row.care_setting,
              orderStates[row.status as keyof typeof orderStates] || row.status,
            ]
              .filter(Boolean)
              .join(' · ')}
          </span>
          <span className={styles.meta}>
            {row.starts_on === row.ends_on
              ? row.starts_on
              : `${row.starts_on} 至 ${row.ends_on || '未设结束日'}`}
          </span>
        </div>
      ),
    },
    {
      title: '分派状态',
      key: 'status',
      width: '17%',
      onCell: () => ({ className: styles.statusCell }),
      render: (_, row) => (
        <div className={styles.cellStack}>
          <Tag
            color={stateColors[row.dispatch_status] || 'default'}
            className={styles.statusTag}
          >
            {states[row.dispatch_status as keyof typeof states] ||
              row.dispatch_status}
          </Tag>
          {(row.notice || row.status !== 'Authorized') && (
            <Typography.Paragraph
              type="warning"
              ellipsis={{
                rows: 2,
                tooltip: row.notice || '可先分派，待医嘱授权后预约',
              }}
              className={styles.notice}
            >
              {row.notice || '可先分派，待医嘱授权后预约'}
            </Typography.Paragraph>
          )}
        </div>
      ),
    },
    {
      title: '责任治疗师 / 治疗组',
      key: 'responsibility',
      width: '17%',
      onCell: () => ({ className: styles.responsibilityCell }),
      render: (_, row) => (
        <div className={styles.cellStack}>
          <Typography.Text strong>{row.responsibility}</Typography.Text>
          <span className={styles.meta}>
            {row.team_label}
          </span>
          {row.pending_effect && (
            <Tag color="processing" className={styles.statusTag}>
              待生效
            </Tag>
          )}
        </div>
      ),
    },
    {
      title: '剩余次数',
      key: 'remaining',
      width: '8%',
      onCell: () => ({ className: styles.remainingCell }),
      render: (_, row) => (
        <Typography.Text strong>
          {row.counts.remaining == null
            ? '待核对'
            : `${row.counts.remaining} 次`}
        </Typography.Text>
      ),
    },
    {
      title: '操作',
      key: 'actions',
      width: '15%',
      onHeaderCell: () => ({ className: styles.actionHead }),
      onCell: () => ({ className: styles.actionCell }),
      render: (_, row) => {
        const [primary, ...secondary] = rowActions(row);
        return (
          <div className={styles.rowActions}>
            <Button type="text" size="small" onClick={() => open(row)}>
              详情
            </Button>
            {primary && (
              <Button
                size="small"
                type={primary === 'assign' ? 'primary' : 'default'}
                onClick={() => setChange({ row, action: primary })}
              >
                {actions[primary]}
              </Button>
            )}
            {secondary.length > 0 && (
              <Dropdown
                trigger={['click']}
                menu={{
                  items: secondary.map((key) => ({
                    key,
                    label: actions[key],
                    danger: key === 'clear' || key === 'withdraw',
                  })),
                  onClick: ({ key }) =>
                    setChange({ row, action: key as Action }),
                }}
              >
                <Button
                  type="text"
                  size="small"
                  icon={<MoreOutlined />}
                  aria-label="更多分派操作"
                />
              </Dropdown>
            )}
          </div>
        );
      },
    },
  ];

  if (error)
    return (
      <Result
        status="warning"
        title="无法读取治疗分派"
        subTitle={error}
        extra={
          <Button onClick={() => setAttempt((value) => value + 1)}>重试</Button>
        }
      />
    );
  if (!options) return <Spin aria-label="正在打开治疗分派" />;

  const loading = !result && !queryError;
  const filtered = Object.values(query.filters).some(Boolean);
  return (
    <>
      <ProCard
        variant="outlined"
        className={styles.workspace}
        styles={{ body: { padding: 0 } }}
      >
        <header className={styles.header}>
          <Flex align="center" gap={12}>
            <span className={styles.headerIcon}>
              <BranchesOutlined />
            </span>
            <div>
              <h2>分派队列</h2>
              <Typography.Text type="secondary">
                按医嘱指定责任治疗师与治疗组
              </Typography.Text>
            </div>
          </Flex>
          <Flex align="center" gap={4}>
            <Popover
              trigger="click"
              title="分派与预约"
              content={
                <div className={styles.help}>
                  分派只更新责任归属。已有预约继续按原安排执行。要更换已预约任务的责任人，请在治疗预约中单独办理改派。
                </div>
              }
            >
              <Button
                type="text"
                aria-label="查看分派说明"
                icon={<InfoCircleOutlined />}
              >
                办理说明
              </Button>
            </Popover>
          </Flex>
        </header>
        <Tabs
          className={styles.tabs}
          activeKey={query.view}
          items={Object.entries(views).map(([key, label]) => ({ key, label }))}
          onChange={(view) =>
            setQuery({ ...query, view: view as View, current: 1 })
          }
        />
        <DispatchFilters
          options={options}
          filters={query.filters}
          onSearch={(filters) => setQuery({ ...query, filters, current: 1 })}
        />
        <div className={styles.results}>
          <div className={styles.resultBar}>
            <Typography.Text type="secondary" role="status">
              {result
                ? `${views[query.view]} · ${result.total} 条医嘱`
                : queryError
                  ? '查询未完成'
                  : '正在查询医嘱'}
            </Typography.Text>
            <Button
              type="text"
              icon={<ReloadOutlined />}
              onClick={reload}
              disabled={loading}
            >
              刷新
            </Button>
          </div>
          {queryError ? (
            <Alert
              type="error"
              showIcon
              title="无法查询医嘱"
              description={queryError}
              action={
                <Button size="small" onClick={reload}>
                  重试
                </Button>
              }
            />
          ) : (
            <ProTable<Row>
              rowKey="name"
              columns={columns}
              cardProps={false}
              search={false}
              options={false}
              toolBarRender={false}
              loading={loading}
              dataSource={result?.data || []}
              tableLayout="fixed"
              size="middle"
              pagination={{
                current: query.current,
                pageSize: query.pageSize,
                total: result?.total || 0,
                hideOnSinglePage:
                  (result?.total || 0) <= Math.min(query.pageSize, 20),
                showSizeChanger: true,
                pageSizeOptions: [10, 20, 50, 100],
                responsive: true,
                onChange: (current, pageSize) =>
                  setQuery({
                    ...query,
                    current: pageSize === query.pageSize ? current : 1,
                    pageSize,
                  }),
              }}
              locale={{
                emptyText: loading ? (
                  <div className={styles.loadingSpace} />
                ) : (
                  <Empty
                    image={Empty.PRESENTED_IMAGE_SIMPLE}
                    description={
                      filtered
                        ? '没有符合筛选条件的医嘱'
                        : query.view === 'all'
                          ? '暂无可查看的医嘱'
                          : `暂无${views[query.view]}的医嘱`
                    }
                  >
                    {!filtered && query.view !== 'all' && (
                      <Button
                        type="link"
                        icon={<ArrowRightOutlined />}
                        aria-label="查看全部医嘱"
                        onClick={() =>
                          setQuery({ ...query, view: 'all', current: 1 })
                        }
                      >
                        查看全部医嘱
                      </Button>
                    )}
                  </Empty>
                ),
              }}
            />
          )}
        </div>
      </ProCard>
      {detail && (
        <DetailDrawer
          key={`${detail}:${refresh}`}
          name={detail}
          bookingRoute={bookingRoute}
          onClose={() => setDetail(undefined)}
        />
      )}
      {change && (
        <ChangeModal
          row={change.row}
          action={change.action}
          options={options}
          onClose={() => setChange(undefined)}
          onSaved={reload}
        />
      )}
    </>
  );
}
