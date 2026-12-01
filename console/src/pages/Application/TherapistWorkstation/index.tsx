import {
  CalendarOutlined,
  ClockCircleOutlined,
  LeftOutlined,
  ReloadOutlined,
  RightOutlined,
} from '@ant-design/icons';
import {
  type ActionType,
  type ProColumns,
  ProTable,
} from '@ant-design/pro-components';
import {
  Alert,
  Button,
  DatePicker,
  Empty,
  Grid,
  Input,
  Select,
  Space,
  Spin,
  Tabs,
  Tag,
  Typography,
} from 'antd';
import dayjs from 'dayjs';
import { useEffect, useRef, useState } from 'react';
import { errorMessage } from '../ChargeCatalog/feedback';
import { ClinicalSection } from '../PatientIntake/ClinicalSection';
import styles from '../PatientIntake/clinical.module.css';
import { load, type Options, phases, type TaskRow } from './service';
import TaskDrawer from './TaskDrawer';

const columns: ProColumns<TaskRow>[] = [
  {
    title: '患者',
    dataIndex: 'patient_name',
    search: false,
    render: (_, task) => (
      <span className={styles.rowIdentity}>
        <strong>{task.patient_name}</strong>
        <small>{task.rehab_order}</small>
      </span>
    ),
  },
  { title: '治疗项目', dataIndex: 'therapy_type', search: false },
  {
    title: '预约时段',
    search: false,
    render: (_, row) =>
      `${row.starts_at.slice(11, 16)}–${row.ends_at.slice(11, 16)}`,
  },
  { title: '责任治疗师', dataIndex: 'assigned_to_name', search: false },
  { title: '状态', dataIndex: 'phase', valueEnum: phases, search: false },
  {
    title: '待核对事项',
    search: false,
    ellipsis: true,
    render: (_, row) =>
      row.arrival?.reason ||
      (row.execution?.order_ready === false
        ? row.execution.reason
        : undefined) ||
      '—',
  },
];

export default function TherapistWorkstation({
  initialTask,
  initialDate,
}: {
  initialTask?: string;
  initialDate?: string;
}) {
  const screens = Grid.useBreakpoint();
  const table = useRef<ActionType>(undefined);
  const [options, setOptions] = useState<Options>();
  const [date, setDate] = useState('');
  const [tab, setTab] = useState('');
  const [keyword, setKeyword] = useState('');
  const [scope, setScope] = useState<Options['scope']>('mine');
  const [selected, setSelected] = useState(initialTask);
  const [error, setError] = useState<string>();
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    load<Options>('options')
      .then((value) => {
        if (!active) return;
        setOptions(value);
        setScope(value.scope);
        setDate(
          initialDate && dayjs(initialDate).format('YYYY-MM-DD') === initialDate
            ? initialDate
            : value.date,
        );
      })
      .catch((reason) => {
        if (active) setError(errorMessage(reason));
      });
    return () => {
      active = false;
    };
  }, [attempt, initialDate]);

  return (
    <div className={styles.workspace}>
      {error && (
        <Alert
          type="error"
          showIcon
          title={error}
          action={
            <Button
              size="small"
              onClick={() => {
                setError(undefined);
                if (options) table.current?.reload();
                else setAttempt((previous) => previous + 1);
              }}
            >
              重试
            </Button>
          }
        />
      )}
      {options ? (
        <>
          <ClinicalSection title="治疗任务日程" icon={<CalendarOutlined />}>
            <div className={styles.tools}>
              <Space.Compact>
                <Button
                  aria-label="前一天"
                  icon={<LeftOutlined />}
                  onClick={() =>
                    setDate(dayjs(date).subtract(1, 'day').format('YYYY-MM-DD'))
                  }
                />
                <DatePicker
                  aria-label="任务日期"
                  allowClear={false}
                  value={dayjs(date)}
                  onChange={(value) => {
                    if (value) setDate(value.format('YYYY-MM-DD'));
                  }}
                />
                <Button
                  aria-label="后一天"
                  icon={<RightOutlined />}
                  onClick={() =>
                    setDate(dayjs(date).add(1, 'day').format('YYYY-MM-DD'))
                  }
                />
              </Space.Compact>
              <Button aria-label="今天" onClick={() => setDate(options.date)}>
                今天
              </Button>
              <Select
                aria-label="责任范围"
                value={scope}
                onChange={setScope}
                options={[
                  { value: 'mine', label: '本人任务' },
                  { value: 'visible', label: '权限内任务' },
                ]}
              />
              <Input.Search
                aria-label="搜索治疗任务"
                placeholder="患者、项目或医嘱"
                maxLength={140}
                allowClear
                onSearch={(value) => setKeyword(value.trim())}
              />
              <Typography.Text className={styles.end} type="secondary">
                {options.timezone}
              </Typography.Text>
            </div>
          </ClinicalSection>
          <ClinicalSection
            title="治疗任务队列"
            icon={<ClockCircleOutlined />}
            extra={
              screens.md ? undefined : (
                <Button
                  type="text"
                  aria-label="刷新任务队列"
                  icon={<ReloadOutlined />}
                  onClick={() => table.current?.reload()}
                />
              )
            }
          >
            <Tabs
              activeKey={tab}
              onChange={setTab}
              items={[
                { key: '', label: '全部' },
                ...Object.entries(phases).map(([key, value]) => ({
                  key,
                  label: value.text,
                })),
              ]}
            />
            <ProTable<TaskRow>
              actionRef={table}
              search={false}
              cardProps={false}
              locale={{
                emptyText: (
                  <Empty
                    image={Empty.PRESENTED_IMAGE_SIMPLE}
                    description={
                      error
                        ? '任务暂时无法加载'
                        : '当前日期和筛选范围内暂无治疗任务'
                    }
                  />
                ),
              }}
              rowKey="name"
              pagination={{
                defaultPageSize: 20,
                pageSizeOptions: [10, 20, 50],
              }}
              scroll={screens.md ? { x: 980 } : undefined}
              options={screens.md ? undefined : false}
              showHeader={!!screens.md}
              params={{ date, tab, scope, keyword }}
              request={async ({ current, pageSize, keyword }) => {
                setError(undefined);
                try {
                  return await load('queue', {
                    date,
                    tab,
                    scope,
                    keyword,
                    current,
                    page_size: pageSize,
                  });
                } catch (reason) {
                  setError(errorMessage(reason));
                  return { data: [], total: 0, success: false };
                }
              }}
              columns={
                !screens.md
                  ? [
                      {
                        title: '治疗任务',
                        key: 'mobile-task',
                        render: (_, row) => (
                          <div className={styles.mobileTask}>
                            <div className={styles.taskLine}>
                              <strong>{row.patient_name}</strong>
                              <Tag>{phases[row.phase]?.text || row.phase}</Tag>
                            </div>
                            <span>{row.therapy_type}</span>
                            <span className={styles.taskTime}>
                              {row.starts_at.slice(11, 16)}–
                              {row.ends_at.slice(11, 16)} ·{' '}
                              {row.assigned_to_name}
                            </span>
                            <small>{row.rehab_order}</small>
                            {(row.arrival?.reason ||
                              row.execution?.order_ready === false) && (
                              <span>
                                {row.arrival?.reason || row.execution?.reason}
                              </span>
                            )}
                            <Button
                              className={styles.taskAction}
                              size="small"
                              onClick={() => setSelected(row.name)}
                            >
                              打开任务
                            </Button>
                          </div>
                        ),
                      },
                    ]
                  : [
                      ...columns,
                      {
                        title: '操作',
                        valueType: 'option',
                        width: 100,
                        fixed: 'right',
                        render: (_, row) => (
                          <Button
                            type="link"
                            onClick={() => setSelected(row.name)}
                          >
                            打开任务
                          </Button>
                        ),
                      },
                    ]
              }
            />
          </ClinicalSection>
        </>
      ) : (
        !error && <Spin />
      )}
      {selected && (
        <TaskDrawer
          key={selected}
          name={selected}
          onClose={() => setSelected(undefined)}
          onChanged={() => table.current?.reload()}
        />
      )}
    </div>
  );
}
