import { expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import type { Booking, Day, Slot } from './service';
import TherapistDay from './TherapistDay';

vi.mock('@umijs/max', () => ({ request: vi.fn() }));

const slot: Slot = {
  assigned_to: 'PT-1',
  therapist_label: '陈静',
  starts_at: '2026-11-30 09:15:00',
  ends_at: '2026-11-30 09:45:00',
};
const booking: Booking = {
  ...slot,
  name: 'BK-1',
  patient_name: '示例患者',
  therapy_type: '运动训练',
  rehab_order: 'ORD-1',
  room_label: '训练室',
  starts_at: '2026-11-30 08:00:00',
  ends_at: '2026-11-30 08:30:00',
  start_minute: 480,
  end_minute: 510,
  lane: 0,
  status: 'Scheduled',
};
const day: Day = {
  date: '2026-11-30',
  today: '2026-11-30',
  now: '2026-11-30 09:15:35',
  timezone: 'Asia/Shanghai',
  start_minute: 480,
  end_minute: 600,
  shifts_available: true,
  records: [booking],
  therapists: [],
  rows: [
    {
      key: 'PT-1',
      label: '陈静',
      shifts: [{ start_minute: 480, end_minute: 590 }],
      lanes: 1,
      events: [
        booking,
        { busy: true, start_minute: 510, end_minute: 540, lane: 0 },
      ],
    },
  ],
};
const defaults = {
  day,
  verified: [],
  choosing: true,
  canBook: true,
  onSelect: vi.fn(),
  onDetail: vi.fn(),
};

it('only offers verified starts for the visible therapist, day and minute, and identifies the selected duration', async () => {
  const onSelect = vi.fn();
  const verified = [
    slot,
    { ...slot, assigned_to: 'PT-2' },
    { ...slot, starts_at: '2026-12-01 09:15:00' },
    { ...slot, starts_at: '2026-11-30 08:00:00' },
  ];
  await render(
    <TherapistDay
      {...defaults}
      verified={verified}
      therapist="PT-1"
      selected={slot}
      onSelect={onSelect}
    />,
  );
  const choice = page.getByRole('button', { name: '陈静 09:15–09:45 已选' });
  await expect.element(choice).toHaveAttribute('aria-pressed', 'true');
  await page.getByRole('button', { name: '定位可约时段' }).click();
  await expect.element(choice).toHaveFocus();
  await choice.click();
  expect(onSelect).toHaveBeenCalledWith(slot);
  await expect
    .element(page.getByRole('button', { name: /可约$/ }))
    .not.toBeInTheDocument();
});

it('keeps restricted events noninteractive and opens authorized appointments', async () => {
  const onDetail = vi.fn();
  await render(
    <TherapistDay
      {...defaults}
      canBook={false}
      verified={[slot]}
      onDetail={onDetail}
    />,
  );
  await expect
    .element(page.getByRole('button', { name: /可约$/ }))
    .not.toBeInTheDocument();
  await expect
    .element(page.getByRole('button', { name: /已占用/ }))
    .not.toBeInTheDocument();
  await page
    .getByRole('button', {
      name: '陈静 08:00–08:30 示例患者 · 运动训练 已预约',
    })
    .click();
  expect(onDetail).toHaveBeenCalledWith(booking);
});

it('offers a date change from an empty schedule', async () => {
  const onNextDate = vi.fn();
  await render(
    <TherapistDay
      {...defaults}
      day={{ ...day, rows: [] }}
      onNextDate={onNextDate}
    />,
  );
  await page.getByRole('button', { name: '查看下一天' }).click();
  expect(onNextDate).toHaveBeenCalledOnce();
});

it('renders verified starts for a permitted therapist even without a visible shift row', async () => {
  const onSelect = vi.fn();
  await render(
    <TherapistDay
      {...defaults}
      day={{ ...day, rows: [], shifts_available: false }}
      verified={[slot]}
      onSelect={onSelect}
    />,
  );
  await page.getByRole('button', { name: '陈静 09:15–09:45 可约' }).click();
  expect(onSelect).toHaveBeenCalledWith(slot);
});
