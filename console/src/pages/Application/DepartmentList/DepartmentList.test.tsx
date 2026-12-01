import { App } from 'antd';
import { beforeEach, expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import DepartmentList from './index';
import type { DepartmentSearch } from './service';

const api = vi.hoisted(() => ({
  getDepartments: vi.fn(),
  getDepartmentOptions: vi.fn(),
  getDepartmentTree: vi.fn(),
  searchDepartmentCompanies: vi.fn(),
  searchDepartmentParents: vi.fn(),
  getDepartment: vi.fn(),
}));
vi.mock('./service', async (original) => ({
  ...(await original<typeof import('./service')>()),
  ...api,
}));
vi.mock('@umijs/max', () => ({ request: vi.fn() }));
const fields = [
  'department_name',
  'company',
  'parent_department',
  'is_group',
  'disabled',
];
const rows = [
  {
    name: 'RM - H',
    department_name: '康复医学部',
    is_group: 1,
    disabled: 0,
    parent_department: '',
  },
  {
    name: 'PT - H',
    department_name: '运动治疗组',
    is_group: 0,
    disabled: 0,
    parent_department: 'RM - H',
  },
  {
    name: 'OT - H',
    department_name: '作业治疗组',
    is_group: 0,
    disabled: 1,
    parent_department: 'RM - H',
  },
].map((row) => ({
  ...row,
  company: '康复医院',
  modified: '2026-12-01 09:00:00',
  can_edit: true,
  can_delete: false,
  can_rename: false,
  is_root: false,
}));
beforeEach(() => {
  vi.resetAllMocks();
  api.getDepartmentOptions.mockResolvedValue({
    can_read: true,
    can_create: true,
    read_fields: fields,
    create_fields: fields,
    write_fields: fields,
  });
  api.getDepartmentTree.mockResolvedValue({ nodes: rows });
  api.searchDepartmentCompanies.mockResolvedValue([
    { value: '康复医院', label: '康复医院' },
  ]);
  api.searchDepartmentParents.mockResolvedValue([
    { value: 'RM - H', label: '康复医学部' },
  ]);
  api.getDepartments.mockImplementation(async (params: DepartmentSearch) => {
    const data = rows.filter(
      (row) =>
        (!params.keyword || row.department_name.includes(params.keyword)) &&
        (!params.disabled || String(row.disabled) === params.disabled),
    );
    return { data, total: data.length, success: true };
  });
});
it('selects a branch, preselects the parent for a child, and clears empty-result filters', async () => {
  await page.viewport(1280, 800);
  await render(
    <App>
      <DepartmentList />
    </App>,
  );
  await expect
    .element(page.getByRole('button', { name: '运动治疗组', exact: true }))
    .toBeVisible();
  await page
    .getByRole('navigation', { name: '部门组织导航' })
    .getByText('康复医学部', { exact: true })
    .click();
  await expect
    .poll(() => api.getDepartments.mock.lastCall?.[0].department)
    .toBe('RM - H');
  await expect
    .poll(() => api.getDepartments.mock.lastCall?.[0].company)
    .toBe('康复医院');
  await page.getByRole('button', { name: '新增下级部门' }).click();
  await expect
    .element(page.getByRole('dialog').getByText('康复医院', { exact: true }))
    .toBeVisible();
  await expect
    .element(page.getByRole('dialog').getByText('康复医学部', { exact: true }))
    .toBeVisible();
  await page.getByRole('button', { name: /取\s*消/ }).click();
  await page.getByRole('textbox', { name: '搜索部门' }).fill('不存在');
  await expect.element(page.getByText('没有符合筛选条件的部门')).toBeVisible();
  await page.getByRole('button', { name: '清除筛选' }).click();
  await expect
    .element(page.getByRole('button', { name: '运动治疗组', exact: true }))
    .toBeVisible();
  await expect
    .poll(() => api.getDepartments.mock.lastCall?.[0].department)
    .toBe('RM - H');
});
it('keeps a read-only directory usable on a narrow screen', async () => {
  await page.viewport(390, 844);
  api.getDepartmentOptions.mockResolvedValue({
    can_read: true,
    can_create: false,
    read_fields: ['department_name'],
    create_fields: [],
    write_fields: [],
  });
  const limited = {
    name: 'RM - H',
    department_name: '康复医学部',
    modified: '2026-12-01 09:00:00',
    can_edit: false,
    can_delete: false,
    can_rename: false,
    is_root: false,
  };
  api.getDepartmentTree.mockResolvedValue({
    nodes: [{ name: limited.name, department_name: limited.department_name }],
  });
  api.getDepartments.mockResolvedValue({
    data: [limited],
    total: 1,
    success: true,
  });
  api.getDepartment.mockResolvedValue({
    department: limited,
    read_fields: ['department_name'],
    write_fields: [],
    can_edit: false,
    is_root: false,
  });
  await render(
    <App>
      <DepartmentList />
    </App>,
  );
  await expect
    .element(page.getByRole('button', { name: '康复医学部', exact: true }))
    .toBeVisible();
  expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(390);
  await expect
    .element(page.getByRole('button', { name: '新增部门' }))
    .not.toBeInTheDocument();
  await expect
    .element(page.getByRole('combobox', { name: '筛选部门类型' }))
    .not.toBeInTheDocument();
  await page.getByRole('button', { name: '组织结构' }).click();
  await page
    .getByRole('dialog')
    .getByText('康复医学部', { exact: true })
    .click();
  await expect
    .poll(() => api.getDepartments.mock.lastCall?.[0].department)
    .toBe('RM - H');
  await page.getByRole('button', { name: '康复医学部', exact: true }).click();
  await expect
    .element(page.getByText('部门详情', { exact: true }))
    .toBeVisible();
  expect(api.getDepartment).toHaveBeenCalledWith('RM - H');
});
