import { App } from 'antd';
import { expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import PersonnelJobsDrawer from './PersonnelJobsDrawer';

const api = vi.hoisted(() => ({
  getPersonnelJobs: vi.fn(),
  savePersonnelJobs: vi.fn(),
}));
vi.mock('./service', () => api);
vi.mock('../ChargeCatalog/feedback', () => ({ errorMessage: String }));

it('配置兼岗时仅提交可编辑岗位，并显示保留的只读岗位', async () => {
  const user = 'staff@example.invalid';
  api.getPersonnelJobs.mockResolvedValue({
    user,
    modified: 'v1',
    can_edit: true,
    profile_managed: false,
    selected: [],
    fixed_jobs: ['康复系统管理员'],
    requires_desk: false,
    options: [
      { name: 'Rehab Therapist', label: '康复治疗师', desk_access: true },
    ],
  });
  api.savePersonnelJobs.mockResolvedValue({ name: user });
  const onSaved = vi.fn();
  await render(
    <App>
      <PersonnelJobsDrawer user={user} onClose={vi.fn()} onSaved={onSaved} />
    </App>,
  );
  await expect.element(page.getByText('康复系统管理员')).toBeVisible();
  await page.getByRole('checkbox', { name: '康复治疗师' }).click();
  await page.getByRole('button', { name: '保存岗位' }).click();
  expect(api.savePersonnelJobs).toHaveBeenCalledWith({
    user,
    modified: 'v1',
    roles: ['Rehab Therapist'],
    confirm_loss_of_desk_access: false,
  });
  await vi.waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
});

it('移除最后一个工作台岗位必须单独确认，重新勾选会撤销确认', async () => {
  const user = 'roles@example.invalid';
  api.getPersonnelJobs.mockResolvedValue({
    user,
    modified: 'v2',
    can_edit: true,
    profile_managed: false,
    fixed_jobs: [],
    selected: ['Rehab Therapist'],
    requires_desk: true,
    options: [
      { name: 'Rehab Therapist', label: '康复治疗师', desk_access: true },
    ],
  });
  await render(
    <App>
      <PersonnelJobsDrawer user={user} onClose={vi.fn()} onSaved={vi.fn()} />
    </App>,
  );
  const job = page.getByRole('checkbox', { name: '康复治疗师' });
  const confirm = page.getByRole('checkbox', {
    name: /确认移除最后一个工作台岗位/,
  });
  const submit = page.getByRole('button', { name: '保存岗位' });
  await expect.element(job).toBeChecked();
  await job.click();
  await expect.element(submit).toBeDisabled();
  await confirm.click();
  await expect.element(submit).toBeEnabled();
  await job.click();
  await job.click();
  await expect.element(confirm).not.toBeChecked();
  await expect.element(submit).toBeDisabled();
});

it('岗位勾选后关闭可继续编辑或明确放弃，均不会自动保存', async () => {
  const user = 'role-review@example.invalid';
  const onClose = vi.fn();
  const saves = api.savePersonnelJobs.mock.calls.length;
  api.getPersonnelJobs.mockResolvedValue({
    user,
    modified: 'v3',
    can_edit: true,
    selected: [],
    fixed_jobs: [],
    requires_desk: false,
    options: [
      { name: 'Rehab Therapist', label: '康复治疗师', desk_access: true },
    ],
  });
  await render(
    <App>
      <PersonnelJobsDrawer user={user} onClose={onClose} onSaved={vi.fn()} />
    </App>,
  );
  const job = page.getByRole('checkbox', { name: '康复治疗师' });
  const cancel = page.getByRole('button', { name: /^关\s*闭$/ });
  await job.click();
  await cancel.click();
  await page.getByRole('button', { name: '继续编辑' }).click();
  await expect.element(job).toBeChecked();
  expect(onClose).not.toHaveBeenCalled();
  await cancel.click();
  await page.getByRole('button', { name: '放弃修改' }).click();
  await vi.waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
  expect(api.savePersonnelJobs.mock.calls.length).toBe(saves);
});
