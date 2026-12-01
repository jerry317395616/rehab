import { App } from 'antd';
import { expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import ItemEditor from './ItemEditor';

const api = vi.hoisted(() => ({ post: vi.fn(), searchItemOptions: vi.fn() }));
vi.mock('./service', async (original) => ({
  ...(await original<typeof import('./service')>()),
  ...api,
}));
vi.mock('@umijs/max', () => ({ request: vi.fn() }));

it('creates without a client-supplied Item code and shows the assigned code', async () => {
  const fields = [
    'item_name',
    'item_group',
    'stock_uom',
    'rehab_his_code',
    'rehab_insurance_code',
  ];
  const capability = {
    can_read: true,
    can_write: true,
    can_create: true,
    can_delete: false,
    read_fields: ['item_code', ...fields],
    write_fields: fields,
  };
  api.post.mockResolvedValue({ name: 'SF-000042' });
  api.searchItemOptions.mockImplementation(async (field: string) => {
    const value = field === 'item_group' ? '治疗服务' : '次';
    return [{ value, label: value }];
  });
  await render(
    <App>
      <ItemEditor
        editor={{ kind: 'create' }}
        options={{
          item: capability,
          price: capability,
          can_read_groups: true,
          can_read_therapies: false,
          can_read_schemes: false,
          can_read_order_items: false,
        }}
        onClose={vi.fn()}
        onSaved={vi.fn()}
      />
    </App>,
  );
  const drawer = page.getByRole('dialog');
  await expect
    .element(drawer.getByPlaceholder('保存后自动生成'))
    .toBeDisabled();
  await drawer.getByRole('textbox', { name: '收费项目名称' }).fill('功能训练');
  await drawer.getByRole('combobox', { name: '项目分组' }).click();
  await page.getByText('治疗服务', { exact: true }).last().click();
  await drawer.getByRole('combobox', { name: '基本计价单位' }).click();
  await page.getByText('次', { exact: true }).last().click();
  await drawer.getByRole('textbox', { name: 'HIS 项目编码' }).fill('0007');
  await drawer.getByRole('button', { name: '创建收费项目' }).click();
  await expect
    .element(page.getByText('已创建收费项目：功能训练（SF-000042）'))
    .toBeVisible();
  expect(api.post.mock.calls).toEqual([
    [
      'charge_catalog_api',
      'create_item',
      {
        values: {
          item_name: '功能训练',
          item_group: '治疗服务',
          stock_uom: '次',
          rehab_his_code: '0007',
          rehab_insurance_code: undefined,
        },
      },
    ],
  ]);
});
