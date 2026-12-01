import { App, ConfigProvider } from 'antd';
import { expect, it, vi } from 'vitest';
import { page, userEvent } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import TherapistWorkstation from './index';

const api = vi.hoisted(() => vi.fn());
vi.mock('@umijs/max', () => ({ request: api }));

it('keeps the day, keyword and task phase together, and opens the selected task on a phone', async () => {
  await page.viewport(390, 844);
  const row = {
    name: 'TASK-1',
    patient_name: '用例患者',
    therapy_type: '训练项目',
    rehab_order: 'ORDER-1',
    starts_at: '2026-12-01 09:00',
    ends_at: '2026-12-01 09:30',
    assigned_to_name: '用例治疗师',
    phase: 'Arrival',
  };
  const requests: Record<string, unknown>[] = [];
  api.mockImplementation(async (url, config) => {
    if (url.endsWith('.options'))
      return {
        message: {
          date: '2026-12-01',
          timezone: 'Asia/Shanghai',
          scope: 'mine',
        },
      };
    if (url.endsWith('.queue')) {
      requests.push(config.params);
      return { message: { success: true, total: 1, data: [row] } };
    }
    expect(url).toMatch(/\.detail$/);
    expect(config.params.name).toBe('TASK-1');
    return {
      message: {
        task: {
          ...row,
          status: 'Scheduled',
          patient: 'P-1',
          modified: 'v1',
          execution: {},
        },
        identity: { patient_name: row.patient_name },
        visit: { name: 'VISIT-1' },
        own: true,
        responsible_name: '用例治疗师',
        timezone: 'Asia/Shanghai',
        now: '2026-12-01 09:00',
        arrival: { label: '未到达', status: 'Scheduled' },
        can_arrive: true,
        episodes: [],
        qualification: { passed: true },
        capabilities: {},
        plans: [],
        run: { units: [], observations: [] },
      },
    };
  });
  await render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <App>
        <TherapistWorkstation />
      </App>
    </ConfigProvider>,
  );
  await expect.element(page.getByText(row.patient_name)).toBeVisible();
  await page.getByRole('button', { name: '后一天' }).click();
  await expect.poll(() => requests.at(-1)?.date).toBe('2026-12-02');
  await page.getByRole('button', { name: '今天' }).click();
  await page.getByLabelText('搜索治疗任务').fill('训练');
  await userEvent.keyboard('{Enter}');
  await page.getByRole('tab', { name: '待到诊' }).click();
  await expect
    .poll(() => requests.at(-1))
    .toMatchObject({
      date: '2026-12-01',
      keyword: '训练',
      tab: 'Arrival',
      scope: 'mine',
    });
  expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(
    window.innerWidth + 1,
  );
  await page.getByRole('button', { name: '打开任务' }).click();
  const drawer = page.getByRole('dialog');
  await expect.element(drawer.getByText('VISIT-1')).toBeVisible();
  await drawer.getByRole('button', { name: '登记到诊' }).click();
  await expect
    .element(drawer.getByLabelText('现场核对的患者编号'))
    .toBeVisible();
  await expect
    .element(drawer.getByLabelText('现场核对的患者姓名'))
    .toBeVisible();
  expect(drawer.element().scrollWidth).toBeLessThanOrEqual(
    window.innerWidth + 1,
  );
});
