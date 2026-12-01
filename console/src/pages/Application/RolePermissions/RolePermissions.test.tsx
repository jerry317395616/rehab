import { App } from 'antd';
import { expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import RolePermissions from './index';

const api = vi.hoisted(() => ({
  getPermissionCatalog: vi.fn(),
  getPermissionContext: vi.fn(),
  previewPermissions: vi.fn(),
  savePermissions: vi.fn(),
}));
vi.mock('./service', async (original) => ({
  ...(await original<typeof import('./service')>()),
  ...api,
}));
vi.mock('@umijs/max', () => ({
  history: { block: () => () => {} },
  request: vi.fn(),
}));
it('只显示范围内的对象，窄屏可筛选并预览逐项修改的权限', async () => {
  const role = 'Rehab Therapist';
  await page.viewport(390, 844);
  const standard = {
    module: 'Rehab',
    module_label: '康复管理',
    app: 'rehab',
    can_edit: true,
    source: 'standard',
    basic_rights: ['read', 'write'],
    rules: [],
  };
  api.getPermissionCatalog.mockResolvedValue({
    role: 'Rehab Therapist',
    label: '康复治疗师',
    editable_role: true,
    objects: [
      { ...standard, doctype: 'Rehab Therapy Team', label: '治疗组' },
      {
        ...standard,
        app: 'healthcare',
        module: 'Healthcare',
        module_label: '医疗管理',
        doctype: 'Medical Department',
        label: '医疗科室',
      },
    ],
  });
  api.getPermissionContext.mockResolvedValue({
    ...standard,
    can_edit: true,
    version: 'v1',
    rights: ['read', 'write'],
    rules: [],
    levels: [{ level: 0, rights: ['read', 'write'], owner_rights: [] }],
    fields: [],
    doctype: 'Rehab Therapy Team',
    label: '治疗组',
  });
  api.previewPermissions.mockResolvedValue({
    token: 'preview',
    changes: [
      {
        doctype: 'Rehab Therapy Team',
        before: [],
        after: [{ permlevel: 0, if_owner: 0, rights: { read: 1, write: 0 } }],
      },
    ],
    visible_users: 1,
    visible_profiles: 0,
  });
  await render(
    <App>
      <RolePermissions role={role} onClose={vi.fn()} />
    </App>,
  );
  const keyword = page.getByRole('textbox', { name: '搜索业务对象' });
  await keyword.fill('治疗组');
  await expect
    .element(page.getByText('Medical Department', { exact: true }))
    .not.toBeInTheDocument();
  await page.getByRole('checkbox', { name: 'Rehab Therapy Team 查看' }).click();
  await page.getByText('待保存（1）', { exact: true }).click();
  await keyword.fill('');
  await expect
    .element(page.getByText('Rehab Therapy Team', { exact: true }))
    .toBeVisible();
  await expect
    .element(page.getByText('Medical Department', { exact: true }))
    .not.toBeInTheDocument();
  expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(391);
  await page.getByRole('button', { name: '预览并保存（1）' }).click();
  await expect
    .element(page.getByText('确认角色业务权限变更', { exact: true }))
    .toBeVisible();
  expect(api.previewPermissions).toHaveBeenCalledWith('Rehab Therapist', [
    {
      doctype: 'Rehab Therapy Team',
      version: 'v1',
      rules: [{ permlevel: 0, if_owner: 0, rights: { read: 1, write: 0 } }],
    },
  ]);
  expect(api.savePermissions).not.toHaveBeenCalled();
});
