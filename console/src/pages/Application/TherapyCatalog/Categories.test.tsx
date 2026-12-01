import { App } from 'antd';
import { expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import Categories from './Categories';

const api = vi.hoisted(() => ({
  propertiesApi: vi.fn(),
  propertiesMutation: vi.fn(),
}));
vi.mock('./service', async (original) => ({
  ...(await original<typeof import('./service')>()),
  ...api,
}));
vi.mock('@umijs/max', () => ({ request: vi.fn() }));

it('filters categories and saves a renamed classification with its original version on a narrow screen', async () => {
  const records = [
    {
      name: 'CT-01',
      category_name: '运动疗法',
      modified: '2026-12-01 08:00:00',
      disabled: 0,
      sort_order: 5,
      can_edit: true,
    },
    {
      name: 'CT-02',
      category_name: '旧分类',
      modified: '2026-12-01 08:00:00',
      disabled: 1,
      sort_order: 10,
      can_edit: false,
    },
  ];
  api.propertiesApi.mockImplementation(async (_, params) => {
    const rows = records.filter(
      (row) =>
        row.category_name.includes(params.keyword || '') &&
        (params.disabled == null || params.disabled === row.disabled),
    );
    const fields = ['category_name', 'disabled', 'sort_order'];
    return {
      data: rows,
      total: rows.length,
      success: true,
      read_fields: fields,
      write_fields: fields,
      can_create: true,
    };
  });
  api.propertiesMutation.mockResolvedValue({});
  const changed = vi.fn();
  await page.viewport(390, 844);
  await render(
    <App>
      <Categories onChanged={changed} />
    </App>,
  );
  const search = page.getByRole('textbox', { name: '搜索治疗分类' });
  await search.fill('运动');
  await expect
    .poll(() => api.propertiesApi.mock.lastCall?.[1].keyword)
    .toBe('运动');
  await page.getByText('停用', { exact: true }).first().click();
  await expect
    .element(page.getByText('没有匹配的分类', { exact: true }))
    .toBeVisible();
  await page.getByText('全部', { exact: true }).first().click();
  await expect
    .element(page.getByText('运动疗法', { exact: true }))
    .toBeVisible();
  expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(
    window.innerWidth + 1,
  );
  await page.getByRole('button', { name: /编\s*辑/ }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('textbox', { name: '分类名称' }).fill('运动治疗');
  await dialog.getByRole('button', { name: '保存分类' }).click();
  await expect.poll(() => changed.mock.calls.length).toBe(1);
  expect(api.propertiesMutation.mock.lastCall).toEqual([
    'save_category',
    {
      name: 'CT-01',
      modified: '2026-12-01 08:00:00',
      values: { category_name: '运动治疗', disabled: 0, sort_order: 5 },
    },
  ]);
});
