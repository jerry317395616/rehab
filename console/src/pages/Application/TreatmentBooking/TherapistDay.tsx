import {
  AimOutlined,
  CheckOutlined,
  ClockCircleOutlined,
  UserOutlined,
} from '@ant-design/icons';
import { Alert, Button, Empty, Flex, theme } from 'antd';
import { type CSSProperties, useRef } from 'react';
import type { Booking, Day, Slot } from './service';
import { clock, slotKey, statuses } from './service';
import styles from './TherapistDay.module.css';

const step = 15;
const rowHeight = 38;

function minute(time: string) {
  return Number(time.slice(11, 13)) * 60 + Number(time.slice(14, 16));
}

function endMinute(slot: Slot) {
  return slot.ends_at.slice(0, 10) > slot.starts_at.slice(0, 10)
    ? 1440
    : minute(slot.ends_at);
}

export default function TherapistDay({
  day,
  verified,
  selected,
  choosing,
  canBook,
  therapist,
  onSelect,
  onDetail,
  onNextDate,
}: {
  day: Day;
  verified: Slot[];
  selected?: Slot;
  choosing: boolean;
  canBook: boolean;
  therapist?: string;
  onSelect: (slot: Slot) => void;
  onDetail: (record: Booking) => void;
  onNextDate?: () => void;
}) {
  const { token } = theme.useToken();
  const viewport = useRef<HTMLElement>(null);
  const firstChoice = useRef<HTMLButtonElement>(null);
  const rows = new Map(day.rows.map((row) => [row.key, row]));
  const scheduledTherapists = new Set(rows.keys());
  const choices =
    choosing && canBook && day.date >= day.today
      ? verified.filter(
          (slot) =>
            slot.starts_at.slice(0, 10) === day.date &&
            (!therapist || therapist === slot.assigned_to) &&
            slot.starts_at.slice(0, 16) >= day.now.slice(0, 16),
        )
      : [];
  const active =
    selected && choices.find((slot) => slotKey(slot) === slotKey(selected));
  const first = choices.reduce<Slot | undefined>(
    (earliest, slot) =>
      !earliest || slot.starts_at < earliest.starts_at ? slot : earliest,
    undefined,
  );
  const byStart = new Map<string, Slot[]>();
  for (const slot of choices) {
    if (!rows.has(slot.assigned_to)) {
      rows.set(slot.assigned_to, {
        key: slot.assigned_to,
        label: slot.therapist_label,
        shifts: [],
        events: [],
        lanes: 1,
      });
    }
    const key = `${slot.assigned_to}:${Math.floor(minute(slot.starts_at) / step) * step}`;
    const group = byStart.get(key);
    if (group) group.push(slot);
    else byStart.set(key, [slot]);
  }
  const columns = [...rows.values()];
  const start =
    Math.floor(
      Math.min(
        day.start_minute,
        ...choices.map((slot) => minute(slot.starts_at)),
      ) / step,
    ) * step;
  const end =
    Math.ceil(Math.max(day.end_minute, ...choices.map(endMinute)) / step) *
    step;
  const intervals = Array.from(
    { length: (end - start) / step },
    (_, index) => start + index * step,
  );
  const top = (value: number) => ((value - start) / step) * rowHeight;
  const palette = {
    '--day-bg': token.colorBgContainer,
    '--day-heading': token.colorFillAlter,
    '--day-line': token.colorBorderSecondary,
    '--day-muted': token.colorTextSecondary,
    '--day-faint': token.colorTextTertiary,
    '--day-closed': token.colorFillQuaternary,
    '--day-hatch': token.colorFillTertiary,
    '--day-booked': token.colorPrimaryBg,
    '--day-booked-border': token.colorPrimaryBorder,
    '--day-blue': token.colorPrimaryText,
    '--day-selected': token.colorPrimary,
    '--day-open': token.colorSuccessBg,
    '--day-open-border': token.colorSuccessBorder,
    '--day-green': token.colorSuccessText,
    '--day-row': `${rowHeight}px`,
  } as CSSProperties;

  function locateChoice() {
    const slot = firstChoice.current;
    const pane = viewport.current;
    if (!slot || !pane) return;
    const cell = slot.getBoundingClientRect();
    const frame = pane.getBoundingClientRect();
    pane.scrollTop += cell.top - frame.top - 62;
    if (cell.left < frame.left + 70 || cell.right > frame.right) {
      pane.scrollLeft += cell.left - frame.left - 70;
    }
    slot.focus({ preventScroll: true });
  }

  return (
    <Flex vertical gap={12} style={palette}>
      {!day.shifts_available && (
        <Alert
          type="info"
          showIcon
          title="班次未获查看授权，日程只显示可查看的预约和已核验时段。"
        />
      )}
      {!columns.length ? (
        <div className={styles.empty}>
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description={
              day.shifts_available
                ? '当天没有符合条件的排班或预约'
                : '当天没有可查看的预约'
            }
          >
            {onNextDate && <Button onClick={onNextDate}>查看下一天</Button>}
          </Empty>
        </div>
      ) : (
        <>
          <section
            ref={viewport}
            aria-label={`${day.date} 治疗师日程，时区 ${day.timezone}`}
            // biome-ignore lint/a11y/noNoninteractiveTabindex: Keyboard users need to scroll the two-dimensional schedule even when it has no bookable slots.
            tabIndex={0}
            className={styles.viewport}
          >
            <div
              className={styles.grid}
              style={{
                gridTemplateColumns: `68px repeat(${columns.length}, minmax(168px, 1fr))`,
                minWidth: 68 + columns.length * 168,
              }}
            >
              <div className={styles.corner}>
                <ClockCircleOutlined /> 时间
              </div>
              {columns.map((row) => (
                <div key={row.key} className={styles.columnHeading}>
                  <span className={styles.person}>
                    <UserOutlined />
                  </span>
                  <strong title={row.label}>{row.label}</strong>
                </div>
              ))}
              <div className={styles.ruler} aria-hidden="true">
                {intervals.map((value) => (
                  <div key={value} data-hour={value % 60 === 0}>
                    {clock(value)}
                  </div>
                ))}
              </div>
              {columns.map((row) => (
                <section
                  key={row.key}
                  aria-label={row.label}
                  className={styles.column}
                >
                  {intervals.map((value) => {
                    const slots = byStart.get(`${row.key}:${value}`) || [];
                    const onDuty = row.shifts.some(
                      (shift) =>
                        shift.start_minute < value + step &&
                        shift.end_minute > value,
                    );
                    const closed =
                      day.shifts_available &&
                      scheduledTherapists.has(row.key) &&
                      !onDuty &&
                      !slots.length;
                    return (
                      <div
                        key={value}
                        className={styles.cell}
                        data-closed={closed}
                        data-hour={value % 60 === 0}
                      >
                        {closed && (value === start || value % 60 === 0) && (
                          <span className={styles.closedLabel}>未排班</span>
                        )}
                        {slots.map((slot) => {
                          const range = `${clock(minute(slot.starts_at))}–${clock(endMinute(slot))}`;
                          const picked = active === slot;
                          return (
                            <Button
                              key={slotKey(slot)}
                              size="small"
                              type="text"
                              ref={slot === first ? firstChoice : undefined}
                              className={styles.choice}
                              aria-pressed={picked}
                              aria-label={`${row.label} ${range} ${picked ? '已选' : '可约'}`}
                              title={`${range} · ${endMinute(slot) - minute(slot.starts_at)} 分钟`}
                              onClick={() => onSelect(slot)}
                            >
                              <span>{range}</span>
                              <span>
                                {picked ? (
                                  <>
                                    <CheckOutlined /> 已选
                                  </>
                                ) : (
                                  '可约'
                                )}
                              </span>
                            </Button>
                          );
                        })}
                      </div>
                    );
                  })}
                  {active?.assigned_to === row.key && (
                    <div
                      aria-hidden="true"
                      className={styles.duration}
                      style={{
                        top: top(minute(active.starts_at)),
                        height:
                          top(endMinute(active)) -
                          top(minute(active.starts_at)),
                      }}
                    />
                  )}
                  {row.events.map((event) => {
                    const range = `${clock(event.start_minute)}–${clock(event.end_minute)}`;
                    const style: CSSProperties = {
                      top: top(event.start_minute),
                      height: Math.max(
                        3,
                        top(event.end_minute) - top(event.start_minute),
                      ),
                      left: `${(100 * event.lane) / row.lanes}%`,
                      width: `${100 / row.lanes}%`,
                    };
                    if (event.busy)
                      return (
                        <div
                          key={`busy-${event.start_minute}-${event.end_minute}-${event.lane}`}
                          className={styles.event}
                          style={style}
                        >
                          <span
                            className={styles.busy}
                            title={`${range} 已占用`}
                          >
                            已占用
                          </span>
                        </div>
                      );
                    const label = `${event.patient_name} · ${event.therapy_type}`;
                    const status =
                      statuses[event.status as keyof typeof statuses]?.text ??
                      event.status;
                    return (
                      <div
                        key={event.name}
                        className={styles.event}
                        style={style}
                      >
                        <Button
                          type="text"
                          block
                          className={styles.booking}
                          onClick={() => onDetail(event)}
                          aria-label={`${row.label} ${range} ${label} ${status}`}
                          title={`${range} ${label} · ${event.room_label || status}`}
                        >
                          <span>{label}</span>
                          {event.end_minute - event.start_minute >= 20 && (
                            <small>
                              {range}
                              {event.room_label ? ` · ${event.room_label}` : ''}
                            </small>
                          )}
                        </Button>
                      </div>
                    );
                  })}
                </section>
              ))}
            </div>
          </section>
          <Flex justify="space-between" align="center" gap={8} wrap>
            <div className={styles.legend}>
              {choosing && (
                <>
                  <span>
                    <i className={styles.selectedSwatch} />
                    已选待确认
                  </span>
                  <span>
                    <i className={styles.openSwatch} />
                    已核验可约
                  </span>
                </>
              )}
              <span>
                <i className={styles.bookedSwatch} />
                已预约
              </span>
              <span>
                <i className={styles.busySwatch} />
                已占用
              </span>
              {day.shifts_available && (
                <span>
                  <i className={styles.closedSwatch} />
                  未排班
                </span>
              )}
            </div>
            {first && (
              <Button
                type="link"
                size="small"
                icon={<AimOutlined aria-hidden="true" />}
                aria-label="定位可约时段"
                onClick={locateChoice}
              >
                定位可约时段
              </Button>
            )}
          </Flex>
        </>
      )}
    </Flex>
  );
}
