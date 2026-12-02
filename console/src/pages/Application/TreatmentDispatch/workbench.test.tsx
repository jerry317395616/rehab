import { App } from 'antd';
import { beforeEach, expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import TreatmentDispatch from './index';
import type { Row } from './service';

const server = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('@umijs/max', () => ({ request: vi.fn(), history: { push: vi.fn() } }));
vi.mock('../ChargeCatalog/service', async (original) => ({
  ...(await original<typeof import('../ChargeCatalog/service')>()),
  ...server,
}));

const sample: Row = {
  name: 'RHB-ORD-TEST-001',
  modified: 'v1',
  patient: 'P-01',
  patient_name: '测试患者',
  company: '示例康复医院',
  clinical_department: '神经康复治疗科',
  care_setting: 'Outpatient',
  therapy_type: '上肢运动功能训练',
  status: 'Authorized',
  frequency: '每日 1 次',
  starts_on: '2026-12-02',
  ends_on: '2026-12-09',
  dispatch_status: 'Unassigned',
  responsibility: '未分派',
  team_label: '未指定',
  assignment_token: 'revision-1',
  counts: { planned: 3, used: 0, completed: 0, reserved: 0, remaining: 3 },
  can_assign: true,
  can_clear: false,
  can_enqueue: true,
  can_withdraw: false,
  can_book: false,
};

beforeEach(() => {
  server.get.mockReset();
  server.post.mockReset();
  server.get.mockImplementation(async (_app, method, params) => {
    switch (method) {
      case 'get_options':
        return {
          companies: [],
          departments: [],
          timezone: 'Asia/Shanghai',
          site_now: '2026-12-02 10:00:00',
          can_write: true,
        };
      case 'get_orders':
        return {
          data: params.view === 'pending' ? [sample] : [],
          total: params.view === 'pending' ? 1 : 0,
        };
      case 'get_detail':
        return {
          row: sample,
          clinical_notes: '测试就诊注意事项',
          history: [],
          tasks: [],
          queue: [],
        };
      default:
        return [];
    }
  });
});

it.each([1440, 390])(
  'fits the queue and opens the correct row and primary action at %i px',
  async (width) => {
    await page.viewport(width, 880);
    await render(
      <App>
        <TreatmentDispatch />
      </App>,
    );
    const identity = page.getByRole('button', { name: sample.patient_name });
    await expect.element(identity).toBeVisible();
    const row = identity.element().closest('tr');
    if (!row) throw new Error('Expected a dispatch record');
    expect(getComputedStyle(row).display).toBe(
      width < 500 ? 'grid' : 'table-row',
    );
    expect(row.getBoundingClientRect().right).toBeLessThanOrEqual(width + 1);
    expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(width + 1);
    for (const cell of row.cells) {
      expect(cell.scrollWidth).toBeLessThanOrEqual(cell.clientWidth + 1);
    }
    await identity.click();
    const detail = page.getByRole('dialog', { name: '治疗分派详情' });
    await expect.element(detail.getByText('测试就诊注意事项')).toBeVisible();
    await detail.getByRole('tab', { name: '分派历史' }).click();
    await expect
      .element(detail.getByRole('tab', { name: '分派历史' }))
      .toHaveAttribute('aria-selected', 'true');
    await detail
      .getByRole('button', { name: /^关\s*闭$/ })
      .last()
      .click();
    const assign = page.getByRole('button', { name: /^分\s*派$/ });
    await assign.click();
    const form = page.getByRole('dialog', { name: '分派', exact: true });
    await expect.element(form.getByText('测试患者')).toBeVisible();
    await expect
      .element(form.getByRole('button', { name: '确认变更' }))
      .toBeDisabled();
    expect(server.post).not.toHaveBeenCalled();
  },
);

it('retains the applied search when switching queues and resets the server filters', async () => {
  await page.viewport(1300, 850);
  await render(
    <App>
      <TreatmentDispatch />
    </App>,
  );
  await expect
    .element(page.getByRole('button', { name: sample.patient_name }))
    .toBeVisible();
  const keyword = page.getByRole('textbox', { name: '患者或医嘱' });
  await keyword.fill('  RHB-ORD-TEST  ');
  await page.getByRole('button', { name: /^查\s*询$/ }).click();
  const lastOrderQuery = () =>
    server.get.mock.calls
      .filter(([, method]) => method === 'get_orders')
      .at(-1)?.[2];
  await expect.poll(lastOrderQuery).toMatchObject({
    keyword: 'RHB-ORD-TEST',
    view: 'pending',
    current: 1,
    page_size: 20,
  });
  await page.getByRole('tab', { name: '已分派' }).click();
  await expect.element(page.getByText('没有符合筛选条件的医嘱')).toBeVisible();
  expect(lastOrderQuery()).toMatchObject({
    keyword: 'RHB-ORD-TEST',
    view: 'assigned',
    current: 1,
  });
  await page.getByRole('button', { name: /^重\s*置$/ }).click();
  await expect.element(page.getByText('暂无已分派的医嘱')).toBeVisible();
  await page.getByRole('button', { name: '查看全部医嘱' }).click();
  await expect
    .poll(lastOrderQuery)
    .toEqual({ view: 'all', current: 1, page_size: 20 });
});
