import { App } from 'antd';
import { beforeEach, expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import TaskChange from './TaskChange';
import TreatmentTasks from './TreatmentTasks';
import type { Task } from './taskService';

const remote = vi.hoisted(() => ({ taskGet: vi.fn(), taskPost: vi.fn() }));
vi.mock('@umijs/max', () => ({ request: vi.fn() }));
vi.mock('./taskService', async (original) => ({
  ...(await original<typeof import('./taskService')>()),
  ...remote,
}));
const task: Task = {
  name: 'T-07',
  modified: 'v1',
  patient_name: '示例患者',
  rehab_order: 'O-07',
  assigned_to: '张老师',
  starts_at: '2026-12-03 09:00:00',
  ends_at: '2026-12-03 09:30:00',
  status: 'Scheduled',
  room: '运动训练室',
  rehab_collaborators: [{ therapist: '王老师' }],
  rehab_equipments: [{ equipment: '训练床' }],
};
const therapy = { name: '运动训练', modified: 'v2' };
const options = {
  episodes: [{ name: 'C-01', title: '示例疗程' }],
  timezone: 'Asia/Shanghai',
  planning: {
    teams: [],
    resources: [
      {
        resource_type: 'Room',
        name: '运动训练室',
        resource_name: '运动训练室',
      },
    ],
    therapists: [],
  },
};
const details = {
  task,
  capabilities: { can_join: true },
  sessions: [],
  user: '王老师',
  events: [
    {
      action: '登记',
      actor: '王老师',
      event_time: task.starts_at,
      reason: '已核对信息',
    },
  ],
};
const preview = {
  preview_token: 'preview-v1',
  impacts: [{ object: '原预约', current: '待执行', handling: '保留历史' }],
  targets: [{ name: '王老师', role: '治疗师' }],
};
beforeEach(async () => {
  await page.viewport(1280, 860);
  remote.taskPost.mockReset();
  remote.taskGet.mockReset();
  remote.taskGet.mockImplementation(async (method) =>
    method === 'get_context'
      ? { can_read: true, can_plan: false }
      : method === 'get_task'
        ? details
        : { data: [task], total: 1, success: true },
  );
  remote.taskPost.mockImplementation(async (_module, method) =>
    method === 'get_options' ? options : method === 'preview' ? preview : {},
  );
});
it('shows the task, collaborators, equipment and history, with only the allowed participation action', async () => {
  await render(
    <App>
      <TreatmentTasks therapy={therapy} />
    </App>,
  );
  await page.getByRole('button', { name: task.patient_name }).click();
  const drawer = page.getByRole('dialog');
  await expect.element(drawer.getByText('待到场')).toBeVisible();
  await drawer.getByRole('tab', { name: '全部设备' }).click();
  await expect.element(drawer.getByText('训练床')).toBeVisible();
  await drawer.getByRole('tab', { name: '操作记录' }).click();
  await expect.element(drawer.getByText('已核对信息')).toBeVisible();
  expect(
    drawer.getByRole('button', { name: '取消预约' }).elements(),
  ).toHaveLength(0);
  await drawer.getByRole('button', { name: '本人确认到场' }).click();
  const modal = page.getByRole('dialog').filter({ hasText: '核对本次任务' });
  await expect.element(modal.getByText(task.patient_name)).toBeVisible();
  await modal.getByRole('button', { name: /确\s*[认定]|提\s*交/ }).click();
  expect(remote.taskPost).toHaveBeenCalledWith(
    'therapy_scheduling',
    'participation',
    expect.objectContaining({
      name: task.name,
      expected_modified: task.modified,
      action: 'join',
    }),
  );
});
it('withholds the task queue when reading is denied', async () => {
  remote.taskGet.mockResolvedValue({ can_read: false, can_plan: false });
  await render(
    <App>
      <TreatmentTasks therapy={therapy} />
    </App>,
  );
  await expect
    .element(page.getByText('当前账号没有治疗任务读取权限'))
    .toBeVisible();
  expect(remote.taskGet.mock.calls.map(([method]) => method)).toEqual([
    'get_context',
  ]);
});
it.each(['Cancel', 'Reschedule'] as const)(
  'previews %s and collects two fresh confirmations after an edit',
  async (action) => {
    await page.viewport(390, 844);
    const slot = {
      starts_at: '2026-12-04 10:00:00',
      ends_at: '2026-12-04 10:30:00',
      room: task.room,
      equipment_list: [],
      collaborators: [],
    };
    const saved = vi.fn();
    await render(
      <App>
        <TaskChange
          task={task}
          action={action}
          initialSlot={action === 'Reschedule' ? slot : undefined}
          onSaved={saved}
          onClose={() => {}}
        />
      </App>,
    );
    const modal = page.getByRole('dialog');
    await expect
      .element(modal.getByText('原预约', { exact: true }))
      .toBeVisible();
    await modal.getByRole('combobox').first().click();
    await page.getByText('示例疗程', { exact: true }).click();
    if (action === 'Cancel') {
      await modal.getByRole('combobox').nth(1).click();
      await page.getByText('待重新安排', { exact: true }).click();
    } else {
      await expect
        .element(modal.getByText('所选新时段', { exact: true }))
        .toBeVisible();
    }
    const reason = modal.getByRole('textbox', { name: /变更原因/ });
    await reason.fill('核对预约安排');
    await modal.getByRole('button', { name: '预览实际影响' }).click();
    await expect.element(modal.getByText('保留历史')).toBeVisible();
    const acknowledge = modal.getByRole('checkbox', { name: '已核对影响范围' });
    const targets = modal.getByRole('checkbox', { name: '已核对通知对象' });
    await acknowledge.click();
    await targets.click();
    await reason.fill('调整预约安排');
    await modal.getByRole('button', { name: '预览实际影响' }).click();
    await expect.element(acknowledge).not.toBeChecked();
    await expect.element(targets).not.toBeChecked();
    await acknowledge.click();
    await targets.click();
    await modal.getByRole('button', { name: '确认影响并保存' }).click();
    expect(remote.taskPost).toHaveBeenCalledWith(
      'schedule_change_api',
      'confirm',
      expect.objectContaining({
        action,
        name: task.name,
        episode: 'C-01',
        reason: '调整预约安排',
        acknowledged: true,
        targets_confirmed: true,
        preview_token: 'preview-v1',
        ...(action === 'Cancel'
          ? { next_step: 'Replan' }
          : { starts_at: slot.starts_at }),
      }),
    );
    expect(saved).toHaveBeenCalledOnce();
  },
);
