import { App } from 'antd';
import { beforeEach, expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import ChargeCatalog from './index';
import type { ChargeItem } from './service';

const api = vi.hoisted(() => ({
  getOptions: vi.fn(),
  getGroups: vi.fn(),
  getItems: vi.fn(),
  getItem: vi.fn(),
  searchPriceOptions: vi.fn(),
  getPrices: vi.fn(),
  post: vi.fn(),
  searchItemOptions: vi.fn(),
}));
vi.mock('./service', async (original) => ({
  ...(await original<typeof import('./service')>()),
  ...api,
}));
vi.mock('@umijs/max', () => ({ request: vi.fn() }));
const itemFields = [
  'item_name',
  'stock_uom',
  'disabled',
  'item_group',
  'item_code',
  'rehab_his_code',
  'rehab_insurance_code',
];
const priceFields = [
  'price_list',
  'item_code',
  'uom',
  'currency',
  'price_list_rate',
  'valid_from',
  'valid_upto',
];
const rights = {
  can_read: true,
  can_write: true,
  can_create: true,
  can_delete: true,
  read_fields: itemFields,
  write_fields: itemFields.filter((f) => f !== 'item_code'),
};
const options = {
  item: rights,
  price: { ...rights, read_fields: priceFields },
  can_read_groups: true,
  can_read_order_items: true,
};
const rows: ChargeItem[] = [
  {
    name: 'SF-000021',
    item_name: '步态训练',
    item_group: '运动治疗',
    stock_uom: '次',
    disabled: 0,
    price: { status: 'priced', amount: 0, currency: 'CNY', uom: '次' },
    modified: 'v1',
    can_edit: true,
    can_delete: true,
  },
  {
    name: 'SF-000022',
    item_name: '平衡功能训练',
    item_group: '运动治疗',
    stock_uom: '次',
    disabled: 0,
    price: { status: 'missing' },
    modified: 'v2',
    can_edit: true,
    can_delete: false,
  },
  {
    name: 'SF-000023',
    item_name: '言语功能评估',
    item_group: '评估服务',
    stock_uom: '次',
    disabled: 1,
    price: { status: 'ambiguous' },
    modified: 'v3',
    can_edit: false,
    can_delete: false,
  },
];
beforeEach(() => {
  vi.resetAllMocks();
  api.getOptions.mockResolvedValue(options);
  api.getGroups.mockResolvedValue({
    nodes: [
      { name: '康复服务', is_group: 1 },
      { name: '运动治疗', parent_item_group: '康复服务' },
      { name: '评估服务', parent_item_group: '康复服务' },
    ],
  });
  api.searchPriceOptions.mockResolvedValue([
    { label: '门诊标准价', value: '门诊标准价' },
  ]);
  api.searchItemOptions.mockResolvedValue([]);
  api.getItems.mockImplementation(async (p) => {
    const data = rows.filter(
      (r) =>
        (!p.keyword ||
          r.item_name?.includes(p.keyword) ||
          r.name.includes(p.keyword)) &&
        (p.disabled === undefined || p.disabled === r.disabled) &&
        (!p.item_group ||
          p.item_group === r.item_group ||
          p.item_group === '康复服务'),
    );
    return { data, total: data.length, success: true };
  });
  api.getItem.mockResolvedValue({
    item: rows[0],
    can_edit: true,
    read_fields: itemFields,
    write_fields: rights.write_fields,
  });
  api.getPrices.mockResolvedValue({ data: [], total: 0, success: true });
});
async function mount() {
  await render(
    <App>
      <ChargeCatalog />
    </App>,
  );
}
it('searches and filters the directory, and adds directly to a selected leaf group', async () => {
  await page.viewport(1366, 820);
  await mount();
  await page
    .getByRole('navigation')
    .getByText('运动治疗', { exact: true })
    .click();
  await expect
    .poll(() => api.getItems.mock.lastCall?.[0].item_group)
    .toBe('运动治疗');
  await page
    .getByRole('textbox', { name: '搜索收费项目' })
    .fill('不存在的项目');
  await expect
    .element(page.getByText('未找到符合条件的收费项目'))
    .toBeVisible();
  await page.getByRole('button', { name: '清除筛选' }).click();
  await page.getByText('停用', { exact: true }).first().click();
  await expect.poll(() => api.getItems.mock.lastCall?.[0].disabled).toBe(1);
  await page
    .getByRole('navigation')
    .getByText('运动治疗', { exact: true })
    .click();
  await page.getByRole('button', { name: '新增收费项目' }).click();
  await expect
    .element(page.getByRole('dialog').getByText('运动治疗', { exact: true }))
    .toBeVisible();
});
it('quotes a selected list, distinguishes zero and conflicts, and opens item prices', async () => {
  await page.viewport(1366, 820);
  await mount();
  await expect
    .element(page.getByRole('button', { name: '步态训练' }))
    .toBeVisible();
  expect(
    page.getByRole('columnheader', { name: '有效价格' }).elements(),
  ).toHaveLength(0);
  await page.getByRole('combobox', { name: '收费价目表' }).click();
  await page.getByText('门诊标准价', { exact: true }).last().click();
  await expect.element(page.getByText('0.00', { exact: true })).toBeVisible();
  await expect.element(page.getByText('未定价', { exact: true })).toBeVisible();
  await expect.element(page.getByText('价格有效期冲突')).toBeVisible();
  await expect
    .element(page.getByRole('textbox', { name: '核价日期' }))
    .toBeVisible();
  await page.getByRole('button', { name: '价格', exact: true }).first().click();
  await expect
    .element(page.getByRole('tab', { name: '价格记录' }))
    .toHaveAttribute('aria-selected', 'true');
  await expect.poll(() => api.getPrices.mock.calls.length).toBeGreaterThan(0);
});
it('uses a group drawer on small screens and respects read-only capabilities', async () => {
  await page.viewport(390, 844);
  api.getOptions.mockResolvedValue({
    ...options,
    item: { ...rights, can_create: false },
    price: { ...options.price, can_read: false },
  });
  api.getItems.mockResolvedValue({
    data: [{ ...rows[0], can_edit: false, can_delete: false }],
    total: 1,
    success: true,
  });
  await mount();
  await expect
    .element(page.getByRole('button', { name: '步态训练' }))
    .toBeVisible();
  expect(
    page.getByRole('button', { name: '新增收费项目' }).elements(),
  ).toHaveLength(0);
  expect(
    page.getByRole('combobox', { name: '收费价目表' }).elements(),
  ).toHaveLength(0);
  expect(api.searchPriceOptions).not.toHaveBeenCalled();
  await page.getByRole('button', { name: '项目分组' }).click();
  const drawer = page.getByRole('dialog');
  await drawer.getByRole('textbox', { name: '搜索分组' }).fill('运动');
  await drawer.getByText('运动治疗', { exact: true }).click();
  await expect
    .poll(() => api.getItems.mock.lastCall?.[0].item_group)
    .toBe('运动治疗');
  expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(
    window.innerWidth + 1,
  );
});
