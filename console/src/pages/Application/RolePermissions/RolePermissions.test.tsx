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
it('窄屏筛选及预览权限，保存受阻时保留修改并防止重复提交', async () => {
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
  let failSave!: (error: Error) => void;
  api.savePermissions.mockImplementationOnce(
    () =>
      new Promise((_, reject) => {
        failSave = reject;
      }),
  );
  const confirm = page.getByRole('button', { name: '确认保存' });
  const submitButton = confirm.element() as HTMLButtonElement;
  await confirm.click();
  await vi.waitFor(() => expect(api.savePermissions).toHaveBeenCalledTimes(1));
  expect(
    page.getByRole('dialog').element().querySelector('button.ant-modal-close'),
  ).toBeNull();
  submitButton.click();
  expect(api.savePermissions).toHaveBeenCalledTimes(1);
  failSave(new Error('connection interrupted'));
  await expect.element(page.getByText(/待保存内容已保留/)).toBeVisible();
  await expect
    .element(page.getByText('待保存（1）', { exact: true }))
    .toBeVisible();
  api.savePermissions.mockResolvedValueOnce({ saved: 1 });
  await page.getByRole('button', { name: '预览并保存（1）' }).click();
  await confirm.click();
  await expect
    .element(page.getByText('已保存 1 个业务对象的角色权限'))
    .toBeVisible();
  expect(api.savePermissions).toHaveBeenCalledTimes(2);
});

it('重新加载后权限已撤回时关闭旧的授权目录', async () => {
  const role = 'Rehab Therapist';
  api.getPermissionCatalog
    .mockResolvedValueOnce({
      role: 'Rehab Therapist',
      label: '康复治疗师',
      editable_role: true,
      objects: [],
    })
    .mockRejectedValueOnce({ response: { status: 403 } });
  await render(
    <App>
      <RolePermissions role={role} onClose={vi.fn()} />
    </App>,
  );
  await expect
    .element(page.getByRole('heading', { name: '康复治疗师 · 业务权限' }))
    .toBeVisible();
  await page.getByRole('button', { name: /重新加载/ }).click();
  await expect
    .element(page.getByText('当前账号没有执行此操作的权限，请重新核对授权。'))
    .toBeVisible();
  await expect
    .element(page.getByLabelText('搜索业务对象'))
    .not.toBeInTheDocument();
});
