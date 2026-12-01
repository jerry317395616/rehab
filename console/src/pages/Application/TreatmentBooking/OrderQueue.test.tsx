import { expect, it, vi } from 'vitest';
import { page, userEvent } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import OrderQueue from './OrderQueue';
import type { Order } from './service';

const request = vi.hoisted(() => vi.fn());
vi.mock('@umijs/max', () => ({ request }));

const order: Order = {
  name: 'ORDER-001',
  patient_name: '患者甲',
  therapy_type: '运动治疗',
  assigned_to: 'practitioner-1',
  therapist_label: '治疗师乙',
  company: '康复中心',
  department: '康复科',
  start_date: '2026-12-01',
  end_date: '2026-12-07',
  first_date: '2026-12-01',
  starts_in_future: true,
  counts: { planned: 4, completed: 1, reserved: 1, remaining: 2 },
};

it('uses the incoming order number to find future orders independently of the visible day', async () => {
  request.mockResolvedValue({
    message: { data: [order], total: 1, therapists: [] },
  });
  const select = vi.fn();
  await render(
    <OrderQueue
      initialOrder={order.name}
      selectedOrder={order.name}
      selectedDuration={30}
      onSelect={select}
      revision={0}
    />,
  );
  const row = page.getByRole('button', { name: /患者甲，运动治疗，ORDER-001/ });
  await expect.element(row).toHaveAttribute('aria-pressed', 'true');
  await expect.element(page.getByText('30 分钟')).toBeVisible();
  await expect.element(page.getByText('剩余 2 次')).toBeVisible();
  const [url, { params }] = request.mock.lastCall || [];
  expect(url).toMatch(/\.booking_console\.pending_orders$/);
  expect(params).toMatchObject({
    current: 1,
    keyword: order.name,
    include_blocked: 0,
  });
  expect(params).not.toHaveProperty('date');
  expect(select).not.toHaveBeenCalled();
  await row.click();
  expect(select).toHaveBeenCalledWith(order);
});

it('includes blocked orders on request, explains the block, and keeps selection disabled', async () => {
  request.mockImplementation(async (_url: string, { params }) => ({
    message: params.include_blocked
      ? {
          data: [{ ...order, reason: '医嘱待临床确认。' }],
          total: 1,
          therapists: [],
        }
      : { data: [], total: 0, therapists: [] },
  }));
  const select = vi.fn();
  await render(<OrderQueue onSelect={select} revision={0} />);
  await expect.element(page.getByText('暂无待预约医嘱')).toBeVisible();
  await page.getByRole('switch', { name: '显示暂不可约医嘱' }).click();
  await expect
    .element(page.getByText('暂不可约 · 医嘱待临床确认。'))
    .toBeVisible();
  await expect
    .element(page.getByRole('button', { name: /ORDER-001/ }))
    .toBeDisabled();
  expect(select).not.toHaveBeenCalled();
});

it('focuses the search and recovers an oversized queue with an order number', async () => {
  request.mockClear();
  request.mockRejectedValueOnce({
    response: { status: 417, data: { exc_type: 'BookingSearchLimitError' } },
  });
  request.mockResolvedValue({
    message: { data: [order], total: 1, therapists: [] },
  });
  await render(<OrderQueue onSelect={vi.fn()} revision={0} />);
  await expect.element(page.getByText('请缩小待预约医嘱范围')).toBeVisible();
  await page.getByRole('button', { name: '搜索医嘱' }).click();
  const input = page.getByRole('searchbox', { name: '搜索待预约医嘱' });
  await expect.element(input).toHaveFocus();
  expect(request).toHaveBeenCalledTimes(1);
  await input.fill(order.name);
  await userEvent.keyboard('{Enter}');
  await expect
    .element(page.getByRole('button', { name: /ORDER-001/ }))
    .toBeVisible();
  const [, { params }] = request.mock.lastCall || [];
  expect(params).toMatchObject({
    current: 1,
    page_size: 5,
    keyword: order.name,
  });
  expect(params).not.toHaveProperty('date');
});

it('discards the old scope response after changing departments and keeps read failures retryable', async () => {
  const select = vi.fn();
  let completePrevious!: (value: unknown) => void;
  let retries = 0;
  request.mockImplementation(async (_url: string, { params }) => {
    if (params.department === '原科室')
      return new Promise((resolve) => {
        completePrevious = resolve;
      });
    if (!retries++) throw Error('连接失败');
    return { message: { data: [order], total: 1, therapists: [] } };
  });
  const view = await render(
    <OrderQueue department="原科室" onSelect={select} revision={0} />,
  );
  await vi.waitFor(() => expect(completePrevious).toBeTypeOf('function'));
  await view.rerender(
    <OrderQueue department="新科室" onSelect={select} revision={0} />,
  );
  await expect.element(page.getByText('待预约医嘱加载失败')).toBeVisible();
  await page.getByRole('button', { name: '重新加载待预约医嘱' }).click();
  const row = page.getByRole('button', { name: /ORDER-001/ });
  await expect.element(row).toBeVisible();
  completePrevious({ message: { data: [], total: 0, therapists: [] } });
  await row.click();
  expect(select).toHaveBeenCalledWith(order);
});
