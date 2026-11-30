import { FilterOutlined } from '@ant-design/icons';
import {
  ProCard,
  type ProColumns,
  ProDescriptions,
  ProTable,
} from '@ant-design/pro-components';
import { history } from '@umijs/max';
import {
  Alert,
  Button,
  Drawer,
  Empty,
  Flex,
  Input,
  Popover,
  Select,
  Spin,
  Tabs,
  Typography,
} from 'antd';
import dayjs from 'dayjs';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { chargeProgressText } from '../ChargeCatalog/executionChargeService';
import TaskChange from '../TherapyCatalog/TaskChange';
import {
  type Task,
  type TaskDetail,
  taskGet,
} from '../TherapyCatalog/taskService';
import BookingPanel from './BookingPanel';
import CalendarToolbar from './CalendarToolbar';
import OrderQueue from './OrderQueue';
import type {
  Booking,
  Choice,
  Day,
  Draft,
  Filters,
  NewSlot,
  Options,
  Order,
  Slot,
} from './service';
import { errorMessage, read, statuses } from './service';
import TherapistDay from './TherapistDay';
import './workbench.css';

type Scope = Pick<Filters, 'company' | 'department' | 'therapist'>;
type DayResult = {
  query: Filters;
  revision: number;
  value?: Day;
  error?: string;
};

export default function TreatmentBooking({
  initialOrder,
  initialDate,
  workstationRoute,
}: {
  initialOrder?: string;
  initialDate?: string;
  workstationRoute?: string;
}) {
  const [options, setOptions] = useState<Options>();
  const [optionsError, setOptionsError] = useState<string>();
  const [revision, setRevision] = useState(0);
  const [tab, setTab] = useState('workbench');
  const [scope, setScope] = useState<Scope>({});
  const [queueTherapists, setQueueTherapists] = useState<Choice[]>([]);
  const [date, setDate] = useState('');
  const [recordsDate, setRecordsDate] = useState('');
  const [status, setStatus] = useState<string>();
  const [keyword, setKeyword] = useState('');
  const [searchText, setSearchText] = useState('');
  const [draft, setDraft] = useState<Draft>();
  const [duration, setDuration] = useState<number>();
  const [orderScope, setOrderScope] = useState<Scope>();
  const [verified, setVerified] = useState<Slot[]>([]);
  const [pickedSlot, setPickedSlot] = useState<Slot>();
  const [saving, setSaving] = useState(false);
  const [booked, setBooked] = useState<string>();
  const [dayResult, setDayResult] = useState<DayResult>();
  const [detailName, setDetailName] = useState<string>();
  const [detail, setDetail] = useState<TaskDetail>();
  const [detailError, setDetailError] = useState<string>();
  const [change, setChange] = useState<{
    task: Task;
    action: 'Cancel' | 'Reschedule';
    slot?: NewSlot;
  }>();
  const schedule = useRef<HTMLDivElement>(null);
  const records = tab === 'records';
  const calendarFilters = useMemo<Filters>(
    () => ({
      ...scope,
      ...orderScope,
      date,
    }),
    [scope, orderScope, date],
  );
  const recordFilters = useMemo<Filters>(
    () => ({
      ...scope,
      date: recordsDate,
      keyword: keyword || undefined,
      status,
    }),
    [scope, recordsDate, keyword, status],
  );
  const filters = records ? recordFilters : calendarFilters;
  const current =
    dayResult?.query === filters && dayResult.revision === revision
      ? dayResult
      : undefined;
  const day = current?.value;
  const today = day?.today || options?.date || '';

  useEffect(() => {
    if (options) return;
    let active = true;
    setOptionsError(undefined);
    read<Options>('options')
      .then((value) => {
        if (!active) return;
        setOptions(value);
        const routedDate =
          initialOrder &&
          initialDate &&
          initialDate >= value.date &&
          dayjs(initialDate).format('YYYY-MM-DD') === initialDate
            ? initialDate
            : value.date;
        setDate(routedDate);
        setRecordsDate(routedDate);
        if (value.can_book && initialOrder) setDraft({ order: initialOrder });
      })
      .catch((reason) => active && setOptionsError(errorMessage(reason)));
    return () => {
      active = false;
    };
  }, [initialOrder, initialDate, revision, options]);

  useEffect(() => {
    if (!filters.date) return;
    let active = true;
    read<Day>('day', filters)
      .then((value) => {
        if (active) setDayResult({ query: filters, revision, value });
      })
      .catch((reason) => {
        if (active)
          setDayResult({
            query: filters,
            revision,
            error: errorMessage(reason),
          });
      });
    return () => {
      active = false;
    };
  }, [filters, revision]);

  useEffect(() => {
    if (!detailName) return;
    let active = true;
    taskGet<TaskDetail>('get_task', { name: detailName })
      .then((value) => {
        if (active) setDetail(value);
      })
      .catch((reason) => {
        if (active) setDetailError(errorMessage(reason));
      });
    return () => {
      active = false;
    };
  }, [detailName, revision]);

  const updateSlots = useCallback((slots: Slot[]) => {
    setVerified(slots);
    setPickedSlot(undefined);
  }, []);
  const changeDate = useCallback(
    (value: string) => {
      if (value === date) return;
      updateSlots([]);
      setDate(value);
    },
    [date, updateSlots],
  );

  function closeBooking() {
    setDraft(undefined);
    setDuration(undefined);
    setOrderScope(undefined);
    updateSlots([]);
  }

  function selectOrder(order: Order) {
    if (saving || order.reason || (order.name === draft?.order && !draft.task))
      return;
    updateSlots([]);
    setBooked(undefined);
    setDuration(undefined);
    setDraft({ order: order.name });
    setOrderScope({ company: order.company, department: order.department });
    if (date < order.first_date || (order.end_date && date > order.end_date))
      setDate(order.first_date);
    if (window.matchMedia('(max-width: 1000px)').matches) {
      schedule.current?.scrollIntoView({ block: 'start' });
    }
  }

  function showDetail(name: string) {
    setDetail(undefined);
    setDetailError(undefined);
    setDetailName(name);
  }

  function startReschedule(task: Task) {
    closeBooking();
    setBooked(undefined);
    setDetailName(undefined);
    setScope({});
    setTab('workbench');
    setDate(
      dayjs(task.starts_at).isBefore(today, 'day')
        ? today
        : task.starts_at.slice(0, 10),
    );
    setDraft({ task, therapist: task.assigned_to });
  }

  function refresh() {
    setRevision((value) => value + 1);
  }

  function applyScope(next: Scope) {
    closeBooking();
    setScope(next);
  }

  const bookingColumns: ProColumns<Booking>[] = [
    {
      title: '预约时段',
      render: (_, row) =>
        `${row.starts_at.slice(11, 16)}–${row.ends_at.slice(11, 16)}`,
    },
    { title: '患者', dataIndex: 'patient_name' },
    { title: '治疗项目', dataIndex: 'therapy_type' },
    { title: '责任治疗师', dataIndex: 'therapist_label' },
    { title: '治疗场地', dataIndex: 'room_label' },
    { title: '状态', dataIndex: 'status', valueEnum: statuses },
    {
      title: '操作',
      valueType: 'option',
      render: (_, row) => (
        <Button type="link" size="small" onClick={() => showDetail(row.name)}>
          详情
        </Button>
      ),
    },
  ];
  const dayError = current?.error || optionsError;
  const retryAlert = dayError && (
    <Alert
      type="error"
      showIcon
      title={dayError}
      action={
        <Button size="small" onClick={refresh}>
          重试
        </Button>
      }
    />
  );
  const scopeCount = Object.values(scope).filter(Boolean).length;
  const scopeControls = options && (
    <Popover
      trigger="click"
      placement="bottomRight"
      title="筛选范围"
      content={
        <Flex vertical gap={10} style={{ width: 230 }}>
          <Select
            aria-label="机构"
            placeholder="全部机构"
            allowClear
            options={options.companies}
            value={scope.company}
            onChange={(company) => applyScope({ company })}
          />
          <Select
            aria-label="科室"
            placeholder="全部科室"
            allowClear
            options={options.departments}
            value={scope.department}
            onChange={(department) =>
              applyScope({ company: scope.company, department })
            }
          />
          <Select
            aria-label="治疗师"
            placeholder="全部治疗师"
            allowClear
            showSearch={{ optionFilterProp: 'label' }}
            options={
              records || !options.can_book
                ? day?.therapists
                : Array.from(
                    new Map(
                      [...queueTherapists, ...(day?.therapists || [])].map(
                        (item) => [item.value, item],
                      ),
                    ).values(),
                  )
            }
            value={scope.therapist}
            onChange={(therapist) => applyScope({ ...scope, therapist })}
          />
          <Button
            size="small"
            disabled={!scopeCount}
            onClick={() => applyScope({})}
          >
            清除范围筛选
          </Button>
        </Flex>
      }
    >
      <Button
        icon={<FilterOutlined />}
        disabled={saving}
        type={scopeCount ? 'primary' : 'default'}
      >
        {scopeCount ? `筛选（${scopeCount}）` : '筛选'}
      </Button>
    </Popover>
  );
  const calendar = day ? (
    <TherapistDay
      day={day}
      therapist={calendarFilters.therapist}
      verified={verified}
      selected={pickedSlot}
      choosing={Boolean(draft)}
      canBook={Boolean(options?.can_book && !saving && !change)}
      onSelect={setPickedSlot}
      onDetail={(row) => {
        if (!saving) showDetail(row.name);
      }}
      onNextDate={
        saving
          ? undefined
          : () => changeDate(dayjs(date).add(1, 'day').format('YYYY-MM-DD'))
      }
    />
  ) : (
    retryAlert || (
      <div className="rehab-booking-day-loading">
        <Spin />
      </div>
    )
  );

  return (
    <Flex vertical gap={12}>
      {booked && (
        <Alert
          type="success"
          showIcon
          title="治疗预约已确认"
          action={
            <Button size="small" onClick={() => showDetail(booked)}>
              查看预约
            </Button>
          }
          closable={{ onClose: () => setBooked(undefined) }}
        />
      )}
      {!options ? (
        retryAlert || <Spin />
      ) : (
        <Tabs
          activeKey={tab}
          className="rehab-booking-workspace"
          tabBarExtraContent={scopeControls}
          onChange={(value) => {
            if (!saving) setTab(value);
          }}
          items={[
            {
              key: 'workbench',
              label: '预约工作台',
              disabled: saving && records,
              children: (
                <div
                  className={
                    options.can_book ? 'rehab-booking-layout' : undefined
                  }
                >
                  {options.can_book && (
                    <OrderQueue
                      selectedOrder={draft?.task?.rehab_order || draft?.order}
                      revision={revision}
                      selectedDuration={duration}
                      initialOrder={initialOrder}
                      onSelect={selectOrder}
                      disabled={saving || Boolean(draft?.task)}
                      company={scope.company}
                      department={scope.department}
                      therapist={scope.therapist}
                      onTherapists={setQueueTherapists}
                    />
                  )}
                  <div
                    className="rehab-booking-schedule"
                    data-booking-active={Boolean(draft)}
                    ref={schedule}
                  >
                    <ProCard
                      variant="outlined"
                      size="small"
                      styles={{ body: { padding: 16 } }}
                    >
                      <CalendarToolbar
                        date={date}
                        today={today}
                        disabled={saving}
                        onChange={changeDate}
                        minimum={draft ? today : undefined}
                      />
                      {options.can_book && !draft && (
                        <Typography.Paragraph
                          type="secondary"
                          className="rehab-booking-hint"
                        >
                          选择一条待预约医嘱，查看该患者可预约的治疗时段。
                        </Typography.Paragraph>
                      )}
                      {options.can_book ? (
                        <BookingPanel
                          key={draft?.task?.name || draft?.order || 'idle'}
                          draft={draft}
                          filters={calendarFilters}
                          pickedSlot={pickedSlot}
                          onSlots={updateSlots}
                          onDateChange={changeDate}
                          onDurationChange={setDuration}
                          onSavingChange={setSaving}
                          onClose={closeBooking}
                          onBooked={(name, bookedDate) => {
                            closeBooking();
                            setDate(bookedDate);
                            setRecordsDate(bookedDate);
                            setBooked(name);
                            refresh();
                          }}
                          onReschedule={(slot) => {
                            if (draft?.task)
                              setChange({
                                task: draft.task,
                                action: 'Reschedule',
                                slot,
                              });
                          }}
                        >
                          {calendar}
                        </BookingPanel>
                      ) : (
                        calendar
                      )}
                    </ProCard>
                  </div>
                </div>
              ),
            },
            {
              key: 'records',
              label: '预约记录',
              disabled: saving,
              children: (
                <ProCard variant="outlined" styles={{ body: { padding: 16 } }}>
                  <CalendarToolbar
                    date={recordsDate}
                    today={today}
                    disabled={saving}
                    onChange={setRecordsDate}
                    records
                  />
                  <Flex
                    align="center"
                    gap={8}
                    wrap
                    className="rehab-booking-record-controls"
                  >
                    <Input.Search
                      aria-label="搜索预约记录"
                      placeholder="患者、医嘱或项目"
                      style={{ maxWidth: 270 }}
                      allowClear
                      value={searchText}
                      onChange={(event) => {
                        setSearchText(event.target.value);
                        if (!event.target.value) setKeyword('');
                      }}
                      onSearch={(value) => setKeyword(value.trim())}
                    />
                    <Select
                      aria-label="预约状态"
                      placeholder="全部状态"
                      allowClear
                      style={{ width: 132 }}
                      options={Object.entries(statuses).map(
                        ([value, item]) => ({ value, label: item.text }),
                      )}
                      value={status}
                      onChange={setStatus}
                    />
                    <Button
                      onClick={() => {
                        setSearchText('');
                        setKeyword('');
                        setStatus(undefined);
                        applyScope({});
                        setRecordsDate(today);
                      }}
                    >
                      重置
                    </Button>
                  </Flex>
                  {retryAlert}
                  <ProTable<Booking>
                    ghost
                    rowKey="name"
                    columns={bookingColumns}
                    dataSource={day?.records || []}
                    search={false}
                    options={false}
                    loading={!current}
                    scroll={{ x: 800 }}
                    pagination={{ pageSize: 15, hideOnSinglePage: true }}
                    locale={{
                      emptyText: (
                        <Empty
                          image={Empty.PRESENTED_IMAGE_SIMPLE}
                          description="当前日期和筛选范围内没有预约记录"
                        />
                      ),
                    }}
                  />
                </ProCard>
              ),
            },
          ]}
        />
      )}

      {detailName && (
        <Drawer
          title="治疗预约详情"
          open
          size="large"
          onClose={() => setDetailName(undefined)}
          destroyOnHidden
        >
          {detailError && <Alert showIcon type="error" title={detailError} />}
          {!detail && !detailError && <Spin />}
          {detail && (
            <Flex vertical gap={16}>
              <ProDescriptions
                column={2}
                dataSource={detail.task}
                columns={[
                  { title: '患者', dataIndex: 'patient_name' },
                  { title: '医嘱', dataIndex: 'rehab_order' },
                  {
                    title: '预约状态',
                    dataIndex: 'status',
                    valueEnum: statuses,
                  },
                  { title: '治疗师', dataIndex: 'assigned_to' },
                  ...(detail.billing
                    ? [
                        {
                          title: '收费进度',
                          render: () =>
                            detail.billing &&
                            chargeProgressText(detail.billing),
                        },
                      ]
                    : []),
                  { title: '开始时间', dataIndex: 'starts_at' },
                  { title: '结束时间', dataIndex: 'ends_at' },
                  { title: '治疗场地', dataIndex: 'room' },
                  {
                    title: '设备',
                    render: () =>
                      detail.task.rehab_equipments
                        ?.map((item) => item.equipment)
                        .join('、') ||
                      detail.task.equipment ||
                      '—',
                  },
                ]}
              />
              <Flex gap={8}>
                {workstationRoute && (
                  <Button
                    onClick={() => {
                      const [pathname, query] = workstationRoute.split('?');
                      const params = new URLSearchParams(query);
                      params.set('task', detail.task.name);
                      params.set('date', detail.task.starts_at.slice(0, 10));
                      history.push(`${pathname}?${params}`);
                    }}
                  >
                    打开治疗师工作站
                  </Button>
                )}
                {options?.can_book && detail.capabilities.can_reschedule && (
                  <Button onClick={() => startReschedule(detail.task)}>
                    改约
                  </Button>
                )}
                {options?.can_book && detail.capabilities.can_cancel && (
                  <Button
                    danger
                    onClick={() =>
                      setChange({ task: detail.task, action: 'Cancel' })
                    }
                  >
                    取消预约
                  </Button>
                )}
              </Flex>
              <ProTable
                rowKey={(row) => `${row.event_time}:${row.action}`}
                headerTitle="操作记录"
                dataSource={detail.events}
                search={false}
                options={false}
                pagination={false}
                columns={[
                  { title: '时间', dataIndex: 'event_time' },
                  {
                    title: '操作',
                    dataIndex: 'action',
                    valueEnum: {
                      schedule: '预约',
                      reschedule: '改约',
                      cancel: '取消',
                    },
                  },
                  { title: '操作人', dataIndex: 'actor' },
                  { title: '说明', dataIndex: 'reason' },
                ]}
              />
            </Flex>
          )}
        </Drawer>
      )}
      {change && (
        <TaskChange
          task={change.task}
          action={change.action}
          initialSlot={change.slot}
          onClose={() => setChange(undefined)}
          onSaved={() => {
            if (change.slot) {
              setDate(change.slot.starts_at.slice(0, 10));
              setRecordsDate(change.slot.starts_at.slice(0, 10));
            }
            setChange(undefined);
            closeBooking();
            refresh();
            showDetail(change.task.name);
          }}
        />
      )}
    </Flex>
  );
}
