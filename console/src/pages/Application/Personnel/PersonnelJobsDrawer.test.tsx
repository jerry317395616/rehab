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
  await page.getByRole('combobox', { name: '康复岗位' }).click();
  await page.getByText('康复治疗师', { exact: true }).click();
  await page.getByRole('button', { name: '保存岗位' }).click();
  expect(api.savePersonnelJobs).toHaveBeenCalledWith({
    user,
    modified: 'v1',
    roles: ['Rehab Therapist'],
    confirm_loss_of_desk_access: false,
  });
  await vi.waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
});
