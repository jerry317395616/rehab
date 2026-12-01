import { App } from 'antd';
import { beforeEach, expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import OrderCatalog from './OrderCatalog';

const api = vi.hoisted(() => ({
  get: vi.fn(),
  getOrderItems: vi.fn(),
  getOrderItem: vi.fn(),
  post: vi.fn(),
  searchPriceOptions: vi.fn(),
}));
vi.mock('./service', async (original) => ({
  ...(await original<typeof import('./service')>()),
  ...api,
}));
vi.mock('@umijs/max', () => ({ request: vi.fn() }));
const fields = [
  'code',
  'item_name',
  'order_type',
  'order_category',
  'order_term',
  'default_sessions',
  'charge_items',
  'description',
  'disabled',
];
const chargeFields = [
  'item_code',
  'uom',
  'enabled',
  'default_qty',
  'quantity_mode',
  'requirement',
];
const opts = {
  can_create: true,
  read_fields: fields,
  write_fields: fields,
  charge_read_fields: chargeFields,
  charge_write_fields: chargeFields,
  can_select_items: true,
  can_read_prices: false,
};
const dictionary = {
  can_read: true,
  can_create: true,
  read_fields: [
    'code',
    'type_name',
    'category_name',
    'sort_order',
    'disabled',
    'business_kind',
    'order_type',
  ],
  write_fields: [
    'code',
    'type_name',
    'category_name',
    'sort_order',
    'disabled',
    'business_kind',
    'order_type',
  ],
};
const item = {
  name: 'RX-21',
  code: 'RX-21',
  item_name: '平衡训练医嘱',
  order_type: 'T1',
  order_type_label: '治疗',
  order_category: 'C1',
  order_category_label: '运动治疗',
  charge_count: 1,
  default_sessions: 3,
  order_term: 'Long Term',
  disabled: 0,
  modified: '2026-12-01 08:00:00',
  can_edit: true,
};
const other = {
  ...item,
  name: 'RX-22',
  code: 'RX-22',
  item_name: '言语评估医嘱',
  order_type: 'T2',
  order_type_label: '评估',
  charge_count: null,
  disabled: 1,
};
const charge = {
  name: 'detail-a',
  item_code: 'SF-000021',
  item_name: '训练服务',
  uom: '次',
  enabled: 1,
  default_qty: 1,
  quantity_mode: 'Fixed',
  requirement: 'Required',
};
const detail = {
  ...opts,
  item,
  can_edit: true,
  use_direct_charges: true,
  can_read_treatments: false,
  charge_items: [charge],
};
let canMaintain = true;
beforeEach(() => {
  vi.resetAllMocks();
  canMaintain = true;
  api.get.mockImplementation(async (module, method, params) => {
    if (method === 'get_options')
      return module === 'charge_order_item'
        ? { ...opts, can_create: canMaintain }
        : {
            type: { ...dictionary, can_read: canMaintain },
            category: { ...dictionary, can_read: canMaintain },
          };
    if (method === 'link_options')
      return params.kind === 'type'
        ? [
            { value: 'T1', label: '治疗 · T1' },
            { value: 'T2', label: '评估 · T2' },
          ]
        : [{ value: 'C1', label: '运动治疗 · C1' }];
    if (method === 'search_items')
      return [{ label: '训练服务', value: 'SF-000021', uom: '次' }];
    return { data: [], total: 0, success: true };
  });
  api.getOrderItems.mockImplementation(async (p) => {
    const data = [item, other]
      .filter(
        (row) =>
          (!p.keyword ||
            row.name.includes(p.keyword) ||
            row.item_name.includes(p.keyword)) &&
          (!p.order_type || p.order_type === row.order_type) &&
          (!p.order_category || p.order_category === row.order_category) &&
          (p.disabled === undefined || p.disabled === row.disabled),
      )
      .map((row) => ({ ...row, can_edit: canMaintain }));
    return { data, total: data.length, success: true };
  });
  api.getOrderItem.mockImplementation(async (name: string) => ({
    ...detail,
    item: name === item.name ? item : other,
    use_direct_charges: name === item.name,
    can_edit: canMaintain,
  }));
  api.post.mockResolvedValue({ name: item.name });
  api.searchPriceOptions.mockResolvedValue([]);
});
async function mount(width = 1366) {
  await page.viewport(width, 840);
  await render(
    <App>
      <OrderCatalog />
    </App>,
  );
  await expect
    .element(page.getByRole('button', { name: item.item_name }))
    .toBeVisible();
}
const drawer = page.getByRole('dialog');
it('queries across types, clears a stale category and resets an empty search', async () => {
  await mount();
  await page.getByRole('combobox', { name: '医嘱类型' }).click();
  await page.getByText('治疗 · T1', { exact: true }).last().click();
  await page.getByRole('combobox', { name: '医嘱分类' }).click();
  await page.getByText('运动治疗 · C1', { exact: true }).last().click();
  await expect
    .poll(() => api.getOrderItems.mock.lastCall?.[0].order_category)
    .toBe('C1');
  await page.getByRole('combobox', { name: '医嘱类型' }).click();
  await page.getByText('评估 · T2', { exact: true }).last().click();
  await expect
    .poll(() => api.getOrderItems.mock.lastCall?.[0])
    .toMatchObject({ order_type: 'T2', order_category: undefined });
  await page
    .getByRole('textbox', { name: '搜索医嘱项目' })
    .fill('不存在的医嘱项目');
  await expect
    .element(page.getByText('未找到符合条件的医嘱项目'))
    .toBeVisible();
  await page.getByRole('button', { name: '清除筛选' }).click();
  await expect
    .element(page.getByRole('button', { name: item.item_name }))
    .toBeVisible();
  await page.getByText('停用', { exact: true }).first().click();
  await expect
    .poll(() => api.getOrderItems.mock.lastCall?.[0].disabled)
    .toBe(1);
  await page.getByRole('button', { name: '历史方案' }).click();
  await expect
    .element(drawer.getByRole('tab', { name: '历史收费方案' }))
    .toHaveAttribute('aria-selected', 'true');
});
it('saves a project edit without replacing its existing fee links', async () => {
  await mount();
  await page
    .getByRole('button', { name: /编\s*辑/ })
    .first()
    .click();
  await drawer
    .getByRole('textbox', { name: '医嘱项目名称' })
    .fill('平衡训练复评');
  await drawer.getByRole('button', { name: '保存医嘱项目' }).click();
  await expect.poll(() => api.post.mock.calls.length).toBe(1);
  const [, method, payload] = api.post.mock.calls[0];
  expect(method).toBe('save_order_item');
  expect(payload).toMatchObject({
    name: item.name,
    modified: item.modified,
    values: { item_name: '平衡训练复评' },
  });
  expect(payload.values).not.toHaveProperty('charge_items');
});
it('opens the fee editor directly and only saves a removal on confirmation', async () => {
  await mount();
  await page.getByRole('button', { name: '1 项启用' }).click();
  await expect
    .element(drawer.getByRole('tab', { name: '关联收费项目' }))
    .toHaveAttribute('aria-selected', 'true');
  await drawer.getByRole('button', { name: /移\s*除/ }).click();
  expect(api.post).not.toHaveBeenCalled();
  await drawer.getByRole('button', { name: '保存医嘱项目' }).click();
  await expect
    .poll(() => api.post.mock.lastCall?.[2])
    .toMatchObject({
      name: item.name,
      modified: item.modified,
      values: { charge_items: [] },
    });
});
it('shows only permitted actions on a narrow screen', async () => {
  canMaintain = false;
  await mount(390);
  expect(
    page.getByRole('button', { name: '新增医嘱项目' }).elements(),
  ).toHaveLength(0);
  expect(page.getByRole('tab', { name: '医嘱分类' }).elements()).toHaveLength(
    0,
  );
  expect(page.getByRole('button', { name: /编\s*辑/ }).elements()).toHaveLength(
    0,
  );
  expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(
    window.innerWidth + 1,
  );
  await page.getByRole('button', { name: item.item_name }).click();
  await expect
    .element(drawer.getByRole('textbox', { name: '医嘱项目名称' }))
    .toBeDisabled();
  expect(
    drawer.getByRole('button', { name: '保存医嘱项目' }).elements(),
  ).toHaveLength(0);
});
it('creates a classified order item and opens dictionary maintenance', async () => {
  await mount();
  await page.getByRole('button', { name: '新增医嘱项目' }).click();
  await expect
    .element(drawer.getByRole('textbox', { name: '医嘱项目编码' }))
    .toBeEnabled();
  await expect
    .element(drawer.getByText('开立默认值', { exact: true }))
    .toBeVisible();
  await drawer.getByRole('textbox', { name: '医嘱项目编码' }).fill('RX-31');
  await drawer
    .getByRole('textbox', { name: '医嘱项目名称' })
    .fill('步行耐力训练');
  await drawer.getByRole('combobox', { name: '医嘱类型' }).click();
  await page.getByText('治疗 · T1', { exact: true }).last().click();
  await drawer.getByRole('combobox', { name: '医嘱分类' }).click();
  await page.getByText('运动治疗 · C1', { exact: true }).last().click();
  await drawer.getByRole('button', { name: '保存医嘱项目' }).click();
  await expect
    .poll(() => api.post.mock.lastCall?.[2])
    .toMatchObject({
      values: {
        code: 'RX-31',
        item_name: '步行耐力训练',
        order_type: 'T1',
        order_category: 'C1',
        default_sessions: 1,
      },
    });

  await page.getByRole('tab', { name: '医嘱分类' }).click();
  await page.getByRole('button', { name: '新增医嘱分类' }).click();
  await expect
    .element(drawer.getByText('所属医嘱类型', { exact: true }))
    .toBeVisible();
});
