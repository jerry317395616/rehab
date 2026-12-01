import { App } from 'antd';
import { beforeEach, expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import CompanyList from './index';
import type { CompanySearch } from './service';

const api = vi.hoisted(() => ({
  getCompanyOptions: vi.fn(),
  getCompanies: vi.fn(),
  getCompany: vi.fn(),
  searchCompanyOptions: vi.fn(),
  createCompany: vi.fn(),
  saveCompany: vi.fn(),
}));
vi.mock('./service', async (original) => ({
  ...(await original<typeof import('./service')>()),
  ...api,
}));
vi.mock('@umijs/max', () => ({ request: vi.fn() }));
const fields = [
  'company_name',
  'abbr',
  'default_currency',
  'country',
  'is_group',
  'parent_company',
  'phone_no',
  'valuation_method',
];
const defaults = {
  country: 'China',
  default_currency: 'CNY',
  valuation_method: 'FIFO',
};
const row = {
  ...defaults,
  name: '康复医院',
  company_name: '康复医院',
  abbr: 'KF',
  is_group: 0,
  phone_no: '020-12345678',
  modified: '2026-12-01 08:00:00',
  can_edit: true,
};
beforeEach(() => {
  vi.resetAllMocks();
  api.getCompanyOptions.mockResolvedValue({
    can_read: true,
    can_create: true,
    read_fields: fields,
    create_fields: fields,
    defaults,
    valuation_methods: ['FIFO'],
  });
  api.getCompanies.mockImplementation(async (p: CompanySearch) => {
    const data =
      (p.keyword && !row.name.includes(p.keyword)) || p.is_group === '1'
        ? []
        : [row];
    return { data, total: data.length, success: true };
  });
  api.getCompany.mockResolvedValue({
    company: row,
    can_edit: true,
    write_fields: ['phone_no'],
    read_fields: fields,
    valuation_methods: ['FIFO'],
  });
  api.searchCompanyOptions.mockImplementation(async (field: string) => {
    const value = defaults[field as keyof typeof defaults];
    return value ? [{ value, label: value }] : [];
  });
  api.createCompany.mockResolvedValue({ name: '青禾医院' });
  api.saveCompany.mockResolvedValue({ name: row.name });
});
async function mount() {
  await render(
    <App>
      <CompanyList />
    </App>,
  );
}
const dialog = page.getByRole('dialog');
it('filters by institution type and keyword, then edits with the original ID and version', async () => {
  await page.viewport(1280, 800);
  await mount();
  await page.getByRole('textbox', { name: '搜索机构' }).fill('康复');
  await expect
    .poll(() => api.getCompanies.mock.lastCall?.[0].keyword)
    .toBe('康复');
  await page.getByText('集团机构', { exact: true }).click();
  await expect.element(page.getByText('未找到符合条件的机构')).toBeVisible();
  await page.getByRole('button', { name: '清除筛选' }).click();
  await page.getByRole('button', { name: /编\s*辑/ }).click();
  await expect
    .element(dialog.getByRole('textbox', { name: '机构名称' }))
    .toBeDisabled();
  await dialog.getByRole('textbox', { name: '联系电话' }).fill('010-12345678');
  await dialog.getByRole('button', { name: /保\s*存/ }).click();
  await expect
    .poll(() => api.saveCompany.mock.calls)
    .toEqual([['康复医院', row.modified, { phone_no: '010-12345678' }]]);
});
it('creates from scoped fields and native defaults', async () => {
  await mount();
  await page.getByRole('button', { name: '新增机构' }).click();
  await dialog.getByRole('button', { name: '创建机构' }).click();
  await expect
    .element(dialog.getByText('请输入机构名称', { exact: true }))
    .toBeVisible();
  expect(api.createCompany).not.toHaveBeenCalled();
  await dialog.getByRole('textbox', { name: '机构名称' }).fill(' 青禾医院 ');
  await dialog.getByRole('textbox', { name: '机构简称' }).fill('QH');
  await dialog.getByText('集团机构', { exact: true }).click();
  await dialog.getByRole('button', { name: '创建机构' }).click();
  await expect
    .poll(() => api.createCompany.mock.calls[0]?.[0])
    .toMatchObject({
      ...defaults,
      company_name: '青禾医院',
      abbr: 'QH',
      is_group: 1,
    });
});
it('shows permitted details and keeps the directory inside a phone viewport', async () => {
  await page.viewport(390, 844);
  api.getCompanyOptions.mockResolvedValue({
    can_read: true,
    can_create: false,
    read_fields: ['company_name'],
    defaults: {},
  });
  api.getCompanies.mockResolvedValue({
    data: [{ name: row.name, modified: row.modified, can_edit: false }],
    total: 1,
    success: true,
  });
  api.getCompany.mockResolvedValue({
    company: { name: row.name, company_name: row.name },
    read_fields: ['company_name'],
    write_fields: [],
    can_edit: false,
    valuation_methods: [],
  });
  await mount();
  await page.getByRole('button', { name: '康复医院' }).click();
  await expect
    .element(page.getByRole('dialog', { name: /机构详情/ }))
    .toBeVisible();
  await expect
    .element(dialog.getByText('机构名称', { exact: true }))
    .toBeVisible();
  await expect.element(dialog.getByText('联系方式')).not.toBeInTheDocument();
  await expect
    .element(page.getByRole('button', { name: '新增机构' }))
    .not.toBeInTheDocument();
  expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(390);
});
