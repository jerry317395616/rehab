import { App } from 'antd';
import { beforeEach, expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import DepartmentEditorDrawer, {
  type DepartmentEditor,
} from './DepartmentEditorDrawer';

const api = vi.hoisted(() => ({
  getDepartmentOptions: vi.fn(),
  createDepartment: vi.fn(),
  searchDepartmentCompanies: vi.fn(),
  searchDepartmentParents: vi.fn(),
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
const dialog = page.getByRole('dialog');
const name = () => dialog.getByRole('textbox', { name: '部门名称' });
const submit = () => dialog.getByRole('button', { name: '创建部门' });
async function open(editor: DepartmentEditor = { kind: 'create' }) {
  const onSaved = vi.fn();
  await render(
    <App>
      <DepartmentEditorDrawer
        editor={editor}
        onClose={vi.fn()}
        onSaved={onSaved}
      />
    </App>,
  );
  return onSaved;
}
beforeEach(() => {
  vi.resetAllMocks();
  api.getDepartmentOptions.mockResolvedValue({
    can_create: true,
    create_fields: fields,
  });
  api.searchDepartmentCompanies.mockResolvedValue([
    { value: '甲医院', label: '甲医院' },
    { value: '乙医院', label: '乙医院' },
  ]);
  api.searchDepartmentParents.mockImplementation(async (company: string) =>
    company === '甲医院' ? [{ value: 'RM-A', label: '康复医学部' }] : [],
  );
  api.createDepartment.mockResolvedValue({
    name: '训练中心 - A',
    modified: 'v2',
  });
});
it('creates an enabled ordinary child with the selected organization and native identifiers', async () => {
  await page.viewport(1280, 800);
  const done = await open({
    kind: 'create',
    company: '甲医院',
    parent: 'RM-A',
  });
  await expect
    .element(dialog.getByRole('radio', { name: /普通部门/ }))
    .toBeChecked();
  await expect
    .element(dialog.getByText('康复医学部', { exact: true }))
    .toBeVisible();
  expect(Math.round(dialog.element().getBoundingClientRect().width)).toBe(660);
  await name().fill('  训练中心  ');
  await submit().click();
  await expect
    .poll(() => api.createDepartment.mock.calls)
    .toEqual([
      [
        {
          department_name: '训练中心',
          company: '甲医院',
          parent_department: 'RM-A',
          is_group: 0,
          disabled: 0,
        },
      ],
    ]);
  expect(done).toHaveBeenCalledOnce();
});
it('clears the prior parent on company change and saves the chosen type and status', async () => {
  await page.viewport(390, 844);
  await open({ kind: 'create', company: '甲医院', parent: 'RM-A' });
  await name().fill('训练中心');
  await expect
    .element(dialog.getByText('康复医学部', { exact: true }))
    .toBeVisible();
  await dialog.getByRole('combobox', { name: '所属公司' }).click();
  await page.getByRole('option', { name: '乙医院' }).click();
  await expect
    .poll(() =>
      api.searchDepartmentParents.mock.calls.some(
        ([company]) => company === '乙医院',
      ),
    )
    .toBe(true);
  await expect
    .element(dialog.getByText('康复医学部', { exact: true }))
    .not.toBeInTheDocument();
  await dialog.getByText('分组部门', { exact: true }).click();
  await dialog.getByText('停用', { exact: true }).click();
  await expect
    .element(dialog.getByText('新增部门', { exact: true }))
    .toBeVisible();
  expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(390);
  await submit().click();
  await expect
    .poll(() => api.createDepartment.mock.calls)
    .toEqual([
      [
        {
          department_name: '训练中心',
          company: '乙医院',
          parent_department: null,
          is_group: 1,
          disabled: 1,
        },
      ],
    ]);
});
it('validates required values and submits only permitted fields', async () => {
  api.getDepartmentOptions.mockResolvedValue({
    can_create: true,
    create_fields: ['department_name', 'company'],
  });
  await open();
  await submit().click();
  await expect
    .element(dialog.getByText('请输入部门名称', { exact: true }))
    .toBeVisible();
  await expect
    .element(dialog.getByText('请选择公司', { exact: true }))
    .toBeVisible();
  expect(api.createDepartment).not.toHaveBeenCalled();
  await expect
    .element(dialog.getByText('部门类型', { exact: true }))
    .not.toBeInTheDocument();
  await name().fill('训练中心');
  await dialog.getByRole('combobox', { name: '所属公司' }).click();
  await page.getByRole('option', { name: '甲医院' }).click();
  await submit().click();
  await expect
    .poll(() => api.createDepartment.mock.calls)
    .toEqual([[{ department_name: '训练中心', company: '甲医院' }]]);
});
it('shows a permission change without offering an unusable submit action', async () => {
  api.getDepartmentOptions.mockResolvedValue({
    can_create: false,
    create_fields: [],
  });
  await open();
  await expect.element(dialog.getByText('当前账号无法创建部门')).toBeVisible();
  await expect.element(submit()).not.toBeInTheDocument();
});

it('在手机上可以从表单分区导航直接定位组织归属，并保留部门名称', async () => {
  await page.viewport(390, 844);
  await open();
  await name().fill('康复治疗部');
  await dialog.getByRole('button', { name: '定位到组织归属' }).click();
  await expect
    .poll(() => document.activeElement?.getAttribute('data-form-section'))
    .toBe('组织归属');
  await dialog.getByRole('button', { name: '定位到部门资料' }).click();
  await expect.element(name()).toHaveValue('康复治疗部');
  expect(api.createDepartment).not.toHaveBeenCalled();
});
