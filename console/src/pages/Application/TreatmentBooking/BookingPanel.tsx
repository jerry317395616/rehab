import {
  CalendarOutlined,
  CheckCircleFilled,
  ClockCircleOutlined,
  ReloadOutlined,
} from '@ant-design/icons';
import { ProForm, ProFormSelect } from '@ant-design/pro-components';
import { Alert, Button, Checkbox, Flex, Spin, Tag, Typography } from 'antd';
import dayjs from 'dayjs';
import { type ReactNode, useEffect, useRef, useState } from 'react';
import styles from './BookingPanel.module.css';
import type {
  Draft,
  Filters,
  NewSlot,
  OrderPlanning,
  Slot,
  SlotResult,
} from './service';
import { create, errorMessage, read, slotKey, slots } from './service';

type Resources = {
  room?: string;
  equipment?: string[];
  collaborators?: string[];
};
type SlotQuery = {
  name: string;
  date: string;
  room: string;
  equipment: string[];
  collaborators: string[];
  at?: string;
  therapist?: string;
  task?: string;
};
type Props = {
  draft?: Draft;
  filters: Filters;
  pickedSlot?: Slot;
  children: ReactNode;
  onClose: () => void;
  onSlots: (verified: Slot[]) => void;
  onBooked: (name: string, date: string) => void;
  onReschedule: (slot: NewSlot) => void;
  onSavingChange?: (saving: boolean) => void;
  onDateChange?: (date: string) => void;
  onDurationChange?: (duration: number | undefined) => void;
};

function availableResources(planning: OrderPlanning, resources: Resources) {
  const rooms = new Set(
    planning.resources
      .filter((item) => item.resource_type === 'Room')
      .map((item) => item.name),
  );
  const devices = new Set(
    planning.resources
      .filter((item) => item.resource_type === 'Equipment')
      .map((item) => item.name),
  );
  const therapists = new Set(planning.therapists.map((item) => item.name));
  return Boolean(
    resources.room &&
      rooms.has(resources.room) &&
      (!planning.rules.requires_equipment || resources.equipment?.length) &&
      (resources.equipment || []).every((value) => devices.has(value)) &&
      (resources.collaborators || []).every((value) => therapists.has(value)) &&
      (resources.collaborators?.length || 0) >=
        planning.rules.therapist_count - 1,
  );
}

export default function BookingPanel(props: Props) {
  const order = props.draft?.task?.rehab_order || props.draft?.order;
  if (!order) return <>{props.children}</>;
  return (
    <OrderBooking
      key={props.draft?.task?.name || order}
      {...props}
      order={order}
    />
  );
}

function OrderBooking({
  order,
  draft,
  filters,
  pickedSlot,
  children,
  onClose,
  onSlots,
  onBooked,
  onReschedule,
  onDateChange,
  onSavingChange,
  onDurationChange,
}: Props & { order: string }) {
  const { date } = filters;
  const task = draft?.task;
  const [form] = ProForm.useForm<Resources>();
  const room = ProForm.useWatch('room', form);
  const equipment = ProForm.useWatch('equipment', form);
  const collaborators = ProForm.useWatch('collaborators', form);
  const [plan, setPlan] = useState<{
    date: string;
    value?: OrderPlanning;
    error?: string;
  }>();
  const planning = plan?.date === date ? plan.value : undefined;
  const [revision, setRevision] = useState(0);
  const [planRevision, setPlanRevision] = useState(0);
  const [result, setResult] = useState<
    SlotResult & {
      key: string;
      error?: string;
    }
  >();
  const [wholeDay, setWholeDay] = useState(false);
  const [acknowledged, setAcknowledged] = useState<string>();
  const [saving, setSaving] = useState(false);
  const confirmation = useRef<HTMLElement>(null);
  const submitting = useRef(false);
  const receipt = useRef<{ body: string; id: string }>(undefined);
  const lookupId = useRef(0);
  const [searching, setSearching] = useState(false);
  const [searchNote, setSearchNote] = useState<string>();
  const at =
    !wholeDay && draft?.at?.slice(0, 10) === date ? draft.at : undefined;
  const therapist = task?.assigned_to || draft?.therapist || filters.therapist;
  const query: SlotQuery | undefined =
    planning &&
    !planning.booking_error &&
    (task || planning.counts.remaining > 0) &&
    room &&
    availableResources(planning, { room, equipment, collaborators })
      ? {
          name: order,
          date,
          room,
          equipment: equipment || [],
          collaborators: collaborators || [],
          at,
          therapist,
          task: task?.name,
        }
      : undefined;
  const queryKey = query && JSON.stringify(query);
  const checked = queryKey && result?.key === queryKey ? result : undefined;
  const selection = checked?.slots.find((slot) =>
    pickedSlot
      ? slotKey(slot) === slotKey(pickedSlot)
      : Boolean(at && at === slot.starts_at),
  );
  const selectionKey = selection && JSON.stringify([queryKey, selection]);
  const riskChecked = Boolean(selectionKey && acknowledged === selectionKey);
  useEffect(() => {
    setAcknowledged(undefined);
  }, [selectionKey]);
  useEffect(() => {
    if (!selectionKey || !window.matchMedia('(max-width: 680px)').matches)
      return;
    const frame = requestAnimationFrame(() =>
      confirmation.current?.scrollIntoView({ block: 'nearest' }),
    );
    return () => cancelAnimationFrame(frame);
  }, [selectionKey]);
  const roomChoices =
    planning?.resources.filter((r) => r.resource_type === 'Room') || [];
  const equipmentChoices =
    planning?.resources.filter((r) => r.resource_type === 'Equipment') || [];
  const planError = plan?.date === date ? plan.error : undefined;
  const duration =
    planning &&
    (task
      ? dayjs(task.ends_at).diff(dayjs(task.starts_at), 'minute')
      : planning.duration);
  useEffect(() => {
    onDurationChange?.(duration);
    return () => onDurationChange?.(undefined);
  }, [duration, onDurationChange]);

  useEffect(() => {
    let active = true;
    read<OrderPlanning>('planning', { name: order, date })
      .then((value) => {
        if (!active) return;
        const choices = value.resources.filter(
          (r) => r.resource_type === 'Room',
        );
        const devices = value.resources.filter(
          (r) => r.resource_type === 'Equipment',
        );
        const previous = form.getFieldsValue(true);
        const validDevices = (previous.equipment || []).filter((id: string) =>
          devices.some((r) => r.name === id),
        );
        form.setFieldsValue({
          room:
            choices.find((r) => r.name === previous.room)?.name ||
            (choices.length === 1 ? choices[0].name : undefined),
          equipment:
            !validDevices.length &&
            value.rules.requires_equipment &&
            devices.length === 1
              ? [devices[0].name]
              : validDevices,
          collaborators: (previous.collaborators || []).filter((id: string) =>
            value.therapists.some((r) => r.name === id),
          ),
        });
        setPlan({ date, value });
      })
      .catch((err) => {
        if (active) setPlan({ date, error: errorMessage(err) });
      });
    return () => {
      active = false;
    };
  }, [date, order, form, planRevision]);

  useEffect(() => {
    onSlots([]);
    setAcknowledged(undefined);
    setResult(undefined);
    setSearching(false);
    setSearchNote(undefined);
    let active = true;
    const timer =
      queryKey &&
      window.setTimeout(() => {
        slots(JSON.parse(queryKey))
          .then((value) => {
            if (!active) return;
            setResult({ ...value, key: queryKey });
            onSlots(value.slots);
          })
          .catch((err) => {
            if (active)
              setResult({
                key: queryKey,
                slots: [],
                reasons: [],
                error: errorMessage(err),
              });
          });
      }, 250);
    return () => {
      active = false;
      lookupId.current++;
      if (timer) window.clearTimeout(timer);
    };
  }, [queryKey, revision, onSlots]);

  const nextDate = dayjs(date).add(1, 'day').format('YYYY-MM-DD');
  const lastLookupDate = dayjs(date).add(7, 'day').format('YYYY-MM-DD');
  const lastValidDate = planning?.order.end_date;
  const searchUntil =
    lastValidDate && lastValidDate < lastLookupDate
      ? lastValidDate
      : lastLookupDate;

  async function findAvailableDate() {
    if (!query || !planning || !onDateChange || searching) return;
    const generation = ++lookupId.current;
    const active = () => lookupId.current === generation;
    setSearching(true);
    setSearchNote(undefined);
    try {
      for (
        let day = nextDate;
        day <= searchUntil;
        day = dayjs(day).add(1, 'day').format('YYYY-MM-DD')
      ) {
        if (day < planning.order.start_date) continue;
        const value = await read<OrderPlanning>('planning', {
          name: order,
          date: day,
        });
        if (!active()) return;
        if (
          value.booking_error ||
          (!task && !value.counts.remaining) ||
          !availableResources(value, query)
        )
          continue;
        const matches = await slots({ ...query, date: day, at: undefined });
        if (!active()) return;
        if (matches.slots.length > 0) {
          setWholeDay(true);
          onDateChange(day);
          return;
        }
      }
      if (active())
        setSearchNote(`${nextDate} 至 ${searchUntil}，所选资源没有可约时段。`);
    } catch (err) {
      if (active()) setSearchNote(errorMessage(err));
    } finally {
      if (active()) setSearching(false);
    }
  }

  async function confirm() {
    if (
      !selection ||
      !query ||
      !queryKey ||
      submitting.current ||
      (!task && !riskChecked)
    )
      return;
    const proposed: NewSlot = {
      ...selection,
      room: query.room,
      equipment_list: query.equipment,
      collaborators: query.collaborators,
    };
    if (task) {
      onReschedule(proposed);
      return;
    }
    const { therapist_label, ...booking } = proposed;
    const payload = { ...booking, rehab_order: order, risk_acknowledged: true };
    const body = JSON.stringify(payload);
    if (receipt.current?.body !== body)
      receipt.current = { body, id: crypto.randomUUID() };
    submitting.current = true;
    setSaving(true);
    onSavingChange?.(true);
    try {
      const saved = await create({
        ...payload,
        request_id: receipt.current.id,
      });
      onBooked(saved.task.name, selection.starts_at.slice(0, 10));
    } catch (err) {
      setResult({
        key: queryKey,
        slots: [],
        reasons: [],
        error: errorMessage(err),
      });
      setAcknowledged(undefined);
      onSlots([]);
    } finally {
      submitting.current = false;
      setSaving(false);
      onSavingChange?.(false);
    }
  }

  const warnings = planning
    ? [
        planning.booking_error,
        !task && planning.counts.remaining <= 0 && '医嘱没有剩余可预约次数',
        roomChoices.length === 0 &&
          '当前科室没有可选场地，请到治疗资源档案核对场地和启用状态。',
        planning.rules.requires_equipment &&
          equipmentChoices.length === 0 &&
          '当前科室没有符合项目要求的治疗设备。',
      ]
        .filter(Boolean)
        .join(' ')
    : '';
  const noSlots = checked && !checked.error && checked.slots.length === 0;
  return (
    <div className={styles.panel}>
      {planError && (
        <Alert
          showIcon
          type="error"
          title={planError}
          action={
            <Flex gap={6} wrap>
              <Button size="small" onClick={onClose}>
                {task ? '退出改约' : '取消选择'}
              </Button>
              <Button
                size="small"
                onClick={() => setPlanRevision((value) => value + 1)}
              >
                重试
              </Button>
            </Flex>
          }
        />
      )}
      {!planning && !planError && (
        <Flex align="center" gap={8} className={styles.loading}>
          <Spin size="small" />
          加载医嘱与可用资源…
        </Flex>
      )}
      <ProForm<Resources>
        form={form}
        layout="vertical"
        submitter={false}
        disabled={saving}
        style={{ display: planning ? undefined : 'none' }}
        initialValues={{
          room: task?.room,
          equipment:
            task?.rehab_equipments?.map((item) => item.equipment) ||
            (task?.equipment ? [task.equipment] : []),
          collaborators:
            task?.rehab_collaborators?.map((item) => item.therapist) || [],
        }}
      >
        <div className={styles.resourceRow}>
          <ProFormSelect
            name="room"
            label="治疗场地"
            rules={[{ required: true }]}
            placeholder="选择治疗场地"
            extra={
              planning && !roomChoices.length
                ? '当前医嘱没有可选治疗场地，请核对机构、科室和已启用的场地档案。'
                : undefined
            }
            showSearch
            options={roomChoices.map((r) => ({
              value: r.name,
              label: r.resource_name,
            }))}
          />
          <ProFormSelect
            name="equipment"
            showSearch
            extra={
              planning?.rules.requires_equipment && !equipmentChoices.length
                ? '该项目需要设备，当前没有匹配的可选设备。'
                : undefined
            }
            label="治疗设备"
            mode="multiple"
            placeholder={
              planning?.rules.requires_equipment ? '选择所需设备' : '选填'
            }
            rules={[{ required: Boolean(planning?.rules.requires_equipment) }]}
            fieldProps={{ maxTagCount: 'responsive' }}
            options={equipmentChoices.map((r) => ({
              value: r.name,
              label: r.resource_name,
            }))}
          />
          {planning &&
            (planning.rules.therapist_count > 1 ||
              Boolean(task?.rehab_collaborators?.length)) && (
              <ProFormSelect
                name="collaborators"
                label="协作治疗师"
                mode="multiple"
                placeholder={`至少选择 ${Math.max(0, planning.rules.therapist_count - 1)} 人`}
                rules={[
                  {
                    type: 'array',
                    required: planning.rules.therapist_count > 1,
                    min: Math.max(0, planning.rules.therapist_count - 1),
                  },
                ]}
                fieldProps={{ maxTagCount: 'responsive' }}
                options={planning.therapists.map((r) => ({
                  value: r.name,
                  label: r.full_name || r.name,
                }))}
              />
            )}
        </div>
      </ProForm>
      {warnings && (
        <Alert
          showIcon
          type="warning"
          title={warnings}
          action={
            planning?.booking_error &&
            onDateChange &&
            date < planning.order.start_date ? (
              <Button
                size="small"
                onClick={() => onDateChange(planning.order.start_date)}
              >
                转到医嘱开始日
              </Button>
            ) : undefined
          }
        />
      )}
      {checked?.error && (
        <Alert
          showIcon
          type="error"
          title={checked.error}
          action={
            <Button size="small" onClick={() => setRevision((v) => v + 1)}>
              重新核验时段
            </Button>
          }
        />
      )}
      {noSlots && (
        <Alert
          showIcon
          type="warning"
          title="当前条件下没有可约时段"
          description={
            <Flex vertical gap={8} className={styles.blockingReasons}>
              <Typography.Text type="secondary">
                {at
                  ? `所选开始时间 ${dayjs(at).format('YYYY-MM-DD HH:mm')}`
                  : `治疗日期 ${date}`}
                {duration ? ` · 单次 ${duration} 分钟` : ''}
              </Typography.Text>
              {checked.reasons.length ? (
                <ul className={styles.reasonList}>
                  {checked.reasons.map((reason) => {
                    const detail = checked.reason_details?.[reason];
                    return (
                      <li key={reason}>
                        <Typography.Text strong>
                          {detail?.summary || reason}
                        </Typography.Text>
                        {detail && (
                          <Flex
                            vertical
                            gap={2}
                            className={styles.reasonDetail}
                          >
                            {detail.lines.map((line) => (
                              <Typography.Text key={line}>
                                {line}
                              </Typography.Text>
                            ))}
                            <Typography.Text type="secondary">
                              {detail.next_step}
                            </Typography.Text>
                          </Flex>
                        )}
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <Typography.Text>
                  请核对治疗日期、责任分派与场地安排。
                </Typography.Text>
              )}
              {lastValidDate === date && (
                <Typography.Text type="secondary">
                  此医嘱有效期截至当天，无法预约到之后的日期。
                </Typography.Text>
              )}
              <Flex gap={6} wrap>
                {at && (
                  <Button size="small" onClick={() => setWholeDay(true)}>
                    查看当天其他时段
                  </Button>
                )}
                {onDateChange && nextDate <= searchUntil && (
                  <Button
                    size="small"
                    loading={searching}
                    onClick={findAvailableDate}
                  >
                    查找未来 7 天可约日
                  </Button>
                )}
                <Button
                  size="small"
                  aria-label="刷新可约时段"
                  icon={<ReloadOutlined />}
                  onClick={() => setRevision((v) => v + 1)}
                >
                  刷新可约时段
                </Button>
              </Flex>
            </Flex>
          }
        />
      )}
      {searchNote && (
        <Typography.Text role="status" type="secondary">
          {searchNote}
        </Typography.Text>
      )}
      {query && !checked && (
        <Flex role="status" align="center" gap={8} className={styles.loading}>
          <Spin size="small" />
          核验可约时段…
        </Flex>
      )}
      {children}
      {planning && (
        <section
          ref={confirmation}
          className={styles.confirmation}
          aria-label="预约核对"
        >
          <Flex align="center" justify="space-between" gap={8} wrap>
            <Flex align="center" gap={8} wrap>
              {selection ? (
                <CheckCircleFilled className={styles.checkedIcon} />
              ) : (
                <CalendarOutlined className={styles.icon} />
              )}
              <Typography.Text strong>
                {task ? '改约核对' : '预约核对'}
              </Typography.Text>
              <Typography.Text>
                {planning.order.patient_name} · {planning.order.therapy_type}
              </Typography.Text>
              <Tag icon={<ClockCircleOutlined />}>{duration || '—'} 分钟</Tag>
              <Typography.Text type="secondary">
                剩余 {planning.counts.remaining} 次
              </Typography.Text>
            </Flex>
            <Typography.Text type="secondary">
              医嘱有效期 {planning.order.start_date}
              {planning.order.end_date
                ? ` 至 ${planning.order.end_date}`
                : ' 起'}
            </Typography.Text>
          </Flex>
          {selection ? (
            <Typography.Text strong>
              {filters.date}　{selection.starts_at.slice(11, 16)}–
              {selection.ends_at.slice(11, 16)} · {selection.therapist_label} ·{' '}
              {roomChoices.find((r) => r.name === room)?.resource_name}
              {equipmentChoices
                .filter((r) => equipment?.includes(r.name))
                .map((r) => ` · ${r.resource_name}`)}
              {planning.therapists
                .filter((r) => collaborators?.includes(r.name))
                .map((r) => ` · ${r.full_name || r.name}`)}
            </Typography.Text>
          ) : (
            <Typography.Text type="secondary">
              {checked?.slots.length
                ? '点击日程中的可约时段，核对后确认。'
                : '选择可用资源和时段后，在此核对预约。'}
            </Typography.Text>
          )}
          {planning.order.clinical_notes && (
            <div className={styles.notes}>
              <strong>医嘱注意事项</strong>　{planning.order.clinical_notes}
            </div>
          )}
          <Flex align="center" justify="space-between" gap={8} wrap>
            {!task && (
              <Checkbox
                checked={riskChecked}
                disabled={!selection || saving}
                onChange={(e) =>
                  setAcknowledged(e.target.checked ? selectionKey : undefined)
                }
              >
                已核对本次预约及医嘱注意事项
              </Checkbox>
            )}
            <Flex gap={8} className={styles.actions}>
              <Button disabled={saving} onClick={onClose}>
                {task ? '取消改约' : '取消选择'}
              </Button>
              <Button
                type="primary"
                loading={saving}
                disabled={!selection || (!task && !riskChecked)}
                onClick={confirm}
              >
                {task ? '预览改约影响' : '确认预约'}
              </Button>
            </Flex>
          </Flex>
        </section>
      )}
    </div>
  );
}
