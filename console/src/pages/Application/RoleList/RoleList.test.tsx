import { App } from 'antd';
import { beforeEach, expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import RoleList from './index';
import type { ManagedRoleRow, RoleSearch } from './service';

const api = vi.hoisted(() => ({
  getRoles: vi.fn(),
  getRoleOptions: vi.fn(),
  getRole: vi.fn(),
  getRoleContext: vi.fn(),
  push: vi.fn(),
}));
vi.mock('./service', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./service')>()),
  ...api,
}));
vi.mock('@umijs/max', () => ({
  request: vi.fn(),
  history: { push: api.push },
  useLocation: () => ({
    pathname: '/apps/rehab/Rehab/roles',
    search: '?node=roles',
  }),
}));
const rows: ManagedRoleRow[] = [
  ['康复系统管理员', '康复系统管理员'],
  ['康复科负责人', '康复科负责人'],
  ['Rehab Physician', '开单医师'],
  ['Rehab Therapist', '康复治疗师'],
  ['登记与预约员', '登记与预约员'],
  ['Rehab Billing Clerk', '康复收费员'],
].map(([name, label]) => ({
  name,
  label,
  role_name: name,
  disabled: 0,
  desk_access: 1,
  modified: '2026-12-01 09:00:00',
  is_reserved: false,
  can_edit: true,
  can_delete: false,
  can_rename: false,
  self_protected: name === '康复系统管理员',
}));

beforeEach(() => {
  vi.clearAllMocks();
  api.getRoleOptions.mockResolvedValue({
    can_configure_permissions: true,
    can_create: false,
  });
  api.getRole.mockImplementation(async (name: string) =>
    rows.find((row) => row.name === name),
  );
  api.getRoleContext.mockImplementation(async (name: string) => ({
    role: rows.find((row) => row.name === name),
    domains: [],
    can_edit: true,
    write_fields: ['disabled'],
  }));
  api.getRoles.mockImplementation(async (params: RoleSearch) => {
    const data = rows.filter(
      (row) =>
        (!params.keyword || row.label.includes(params.keyword)) &&
        String(params.disabled) !== '1',
    );
    return { data, total: data.length, success: true };
  });
});

it('显示岗位卡片，可查看详情、搜索并进入该角色业务权限', async () => {
  await page.viewport(1240, 850);
  await render(
    <App>
      <RoleList />
    </App>,
  );
  await expect.element(page.getByText('6 个角色')).toBeVisible();
  const doctor = page.getByRole('article', { name: '开单医师' });
  await doctor.getByRole('button', { name: '查看详情' }).click();
  await expect.element(page.getByText('访问设置')).toBeVisible();
  expect(api.getRole).toHaveBeenCalledWith('Rehab Physician');
  await page
    .getByRole('button', { name: /^关\s*闭$/ })
    .last()
    .click();
  await page.getByRole('textbox', { name: '搜索角色' }).fill('医师');
  await expect.element(page.getByText('1 个角色')).toBeVisible();
  await doctor.getByRole('button', { name: '业务权限' }).click();
  expect(api.push).toHaveBeenCalledWith({
    pathname: '/apps/rehab/Rehab/roles',
    search: '?node=roles&permission_role=Rehab+Physician',
  });
});

it('更多操作只展示该岗位有权执行的操作', async () => {
  await render(
    <App>
      <RoleList />
    </App>,
  );
  await page.getByRole('button', { name: '更多操作 · 康复治疗师' }).click();
  await expect
    .element(page.getByRole('menuitem', { name: '删除角色' }))
    .not.toBeInTheDocument();
  await page.getByRole('menuitem', { name: '编辑角色' }).click();
  await expect.element(page.getByText('编辑角色 · 康复治疗师')).toBeVisible();
  expect(api.getRoleContext).toHaveBeenCalledWith('Rehab Therapist');
});

it('窄屏单列展示，只读用户可从筛选空状态恢复', async () => {
  await page.viewport(390, 844);
  api.getRoleOptions.mockResolvedValue({
    can_configure_permissions: false,
    can_create: false,
  });
  const readOnly = rows.map((row) => ({ ...row, can_edit: false }));
  api.getRoles.mockImplementation(async (params: RoleSearch) => {
    const data = String(params.disabled) === '1' ? [] : readOnly;
    return { data, total: data.length, success: true };
  });
  await render(
    <App>
      <RoleList />
    </App>,
  );
  await expect.element(page.getByText('6 个角色')).toBeVisible();
  const boxes = Array.from(document.querySelectorAll('article'), (el) =>
    el.getBoundingClientRect(),
  );
  expect(boxes.length).toBe(6);
  expect(
    boxes.every(
      (box) => box.x === boxes[0].x && box.right <= window.innerWidth,
    ),
  ).toBe(true);
  await expect
    .element(page.getByRole('button', { name: '业务权限' }))
    .not.toBeInTheDocument();
  await expect
    .element(page.getByRole('button', { name: /更多操作/ }))
    .not.toBeInTheDocument();
  await page.getByText('停用', { exact: true }).click();
  await page.getByRole('button', { name: '显示全部角色' }).click();
  await expect.element(page.getByText('6 个角色')).toBeVisible();
});
