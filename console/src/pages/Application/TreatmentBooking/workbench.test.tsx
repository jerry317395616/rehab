import { App } from 'antd';
import { expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import TreatmentBooking from './index';

const request = vi.hoisted(() => vi.fn());
vi.mock('@umijs/max', () => ({ request, history: { push: vi.fn() } }));

const order = {
  name: 'ORD-41',
  patient_name: '示例甲',
  therapy_type: '步态训练',
  company: '示例医院',
  department: '康复科',
  therapist_label: '治疗师甲',
  assigned_to: 'T1',
  first_date: '2026-12-02',
  start_date: '2026-12-02',
  end_date: '2026-12-06',
  starts_in_future: true,
  counts: { remaining: 2, reserved: 0, completed: 0, planned: 2 },
};

function backend(canBook: boolean) {
  request.mockReset().mockImplementation(async (url, config) => {
    switch (String(url).split('.').pop()) {
      case 'options':
        return {
          message: {
            date: '2026-11-30',
            can_book: canBook,
            companies: [],
            departments: [],
          },
        };
      case 'pending_orders':
        return {
          message: { data: [order], total: 1, therapists: [], success: true },
        };
      case 'day':
        return {
          message: {
            date: config.params.date,
            today: '2026-11-30',
            now: '2026-11-30 08:00:00',
            timezone: 'Asia/Shanghai',
            rows: [],
            therapists: [],
            records: [],
            shifts_available: true,
            start_minute: 480,
            end_minute: 720,
          },
        };
      case 'planning':
        return {
          message: {
            order: { ...order, clinical_department: order.department },
            duration: 30,
            counts: order.counts,
            rules: { therapist_count: 1 },
            resources: [],
            therapists: [],
            date: config.params.date,
          },
        };
      default:
        throw new Error(`未预期的请求 ${url}`);
    }
  });
}

function calls(method: string) {
  return request.mock.calls.filter(([url]) =>
    String(url).endsWith(`.${method}`),
  );
}

it('keeps the pending queue independent of the schedule date and opens a future order on its first valid day', async () => {
  backend(true);
  await render(
    <App>
      <TreatmentBooking />
    </App>,
  );
  const card = page.getByRole('button', { name: '示例甲，步态训练，ORD-41' });
  await expect.element(card).toBeVisible();
  const count = calls('pending_orders').length;
  expect(calls('pending_orders')[0][1].params).not.toHaveProperty('date');
  await page.getByRole('button', { name: '后一天', exact: true }).click();
  await expect
    .poll(() => calls('day').at(-1)?.[1].params.date)
    .toBe('2026-12-01');
  await card.click();
  await expect
    .poll(() => calls('planning').at(-1)?.[1].params)
    .toMatchObject({
      name: order.name,
      date: order.first_date,
    });
  await expect.element(card).toHaveAttribute('aria-pressed', 'true');
  await expect
    .element(page.getByRole('button', { name: '确认预约' }))
    .toBeDisabled();
  expect(calls('pending_orders')).toHaveLength(count);
  await page.getByRole('tab', { name: '预约记录' }).click();
  await expect.element(page.getByLabelText('搜索预约记录')).toBeVisible();
  await page.getByRole('tab', { name: '预约工作台' }).click();
  await expect.element(card).toHaveAttribute('aria-pressed', 'true');
});

it('lets a read-only user browse schedules and records without requesting booking data even with an order link', async () => {
  backend(false);
  await render(
    <App>
      <TreatmentBooking
        initialOrder={order.name}
        initialDate={order.first_date}
      />
    </App>,
  );
  await expect
    .element(page.getByRole('button', { name: '查看下一天' }))
    .toBeVisible();
  expect(page.getByRole('button', { name: '确认预约' }).query()).toBeNull();
  await page.getByRole('tab', { name: '预约记录' }).click();
  await expect
    .element(page.getByText('当前日期和筛选范围内没有预约记录'))
    .toBeVisible();
  expect(calls('pending_orders')).toEqual([]);
  expect(calls('planning')).toEqual([]);
});
