import { App } from 'antd';
import { expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import EmployeeList from './index';

const api = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  choices: vi.fn(),
}));
vi.mock('./service', () => api);
vi.mock('@umijs/max', () => ({ Link: () => null }));
vi.mock('../ChargeCatalog/feedback', () => ({ errorMessage: String }));

it('保存员工时能定位其他页签缺失的必填项，并保留已填姓名', async () => {
  const fields = ['first_name', 'company', 'date_of_joining'];
  api.get.mockResolvedValue({
    can_create: true,
    can_edit: true,
    can_status: false,
    read_fields: fields,
    write_fields: fields,
    data: [],
    total: 0,
    success: true,
  });
  api.choices.mockResolvedValue([]);
  await page.viewport(390, 844);
  await render(
    <App>
      <EmployeeList />
    </App>,
  );
  await page.getByRole('button', { name: '新增员工' }).click();
  const drawer = page.getByRole('dialog');
  const name = drawer.getByRole('textbox', { name: /姓名/ });
  await name.fill('测试人员');
  await drawer.getByRole('button', { name: /^保\s*存$/ }).click();
  await expect
    .element(drawer.getByRole('tab', { name: '任职信息' }))
    .toHaveAttribute('aria-selected', 'true');
  await expect
    .element(drawer.getByRole('combobox', { name: /机构/ }))
    .toBeVisible();
  expect(api.post).not.toHaveBeenCalled();
  await drawer.getByRole('tab', { name: '基本资料' }).click();
  await expect.element(name).toHaveValue('测试人员');
});
