import { createRef } from 'react';
import { beforeEach, expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import type { RelationsHandle } from './Relations';
import type { Link } from './service';
import TherapyOrderLinks from './TherapyOrderLinks';

const lookup = vi.hoisted(() => vi.fn());
vi.mock('./service', async (original) => ({
  ...(await original<typeof import('./service')>()),
  links: lookup,
}));
vi.mock('@umijs/max', () => ({ request: vi.fn() }));

beforeEach(async () => {
  lookup.mockReset();
  await page.viewport(1280, 900);
});

it('ignores an earlier search response after a different keyword has returned', async () => {
  let finishEarlier!: (options: Link[]) => void;
  lookup.mockImplementation(async (_field, keyword) => {
    if (keyword === 'RX-A')
      return new Promise<Link[]>((resolve) => {
        finishEarlier = resolve;
      });
    return keyword === 'RX-B' ? [{ value: 'RX-B', label: '步态训练' }] : [];
  });
  await render(<TherapyOrderLinks initial={[]} editable onDirty={vi.fn()} />);
  const search = page.getByRole('textbox', { name: '搜索医嘱项目' });
  await search.fill('RX-A');
  await expect.poll(() => typeof finishEarlier).toBe('function');
  await search.fill('RX-B');
  const add = page.getByRole('button', { name: '添加 步态训练' });
  await expect.element(add).toBeVisible();
  finishEarlier([{ value: 'RX-A', label: '已过期的搜索结果' }]);
  await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
  expect(page.getByText('已过期的搜索结果').elements()).toHaveLength(0);
  await expect.element(add).toBeVisible();
});

it('allows an in-place replacement at the limit of 100 without adding another row', async () => {
  const initial = Array.from({ length: 100 }, (_, i) => ({
    _key: `k${i}`,
    name: `child-${i}`,
    order_item: `RX-${i}`,
    item_name: `已选医嘱${i}`,
  }));
  lookup.mockResolvedValue([{ value: 'RX-NEW', label: '新项目' }]);
  const ref = createRef<RelationsHandle>();
  const dirty = vi.fn();
  await render(
    <TherapyOrderLinks ref={ref} initial={initial} editable onDirty={dirty} />,
  );
  await expect
    .element(page.getByRole('button', { name: '添加 新项目' }))
    .toBeDisabled();
  await page
    .getByRole('button', { name: '更换 已选医嘱0', exact: true })
    .click();
  await page.getByRole('button', { name: '替换为 新项目' }).click();
  const rows = await ref.current?.values();
  expect(dirty).toHaveBeenCalledTimes(1);
  expect(rows).toHaveLength(100);
  expect(rows?.[0]).toMatchObject({ name: 'child-0', order_item: 'RX-NEW' });
  expect(rows?.[99]).toMatchObject({ name: 'child-99', order_item: 'RX-99' });
});

it('rejects an oversized batch without filling the last place with an arbitrary order', async () => {
  const initial = Array.from({ length: 99 }, (_, i) => ({
    _key: `row-${i}`,
    order_item: `RX-${i}`,
  }));
  lookup.mockResolvedValue([
    { value: 'RX-NEW1', label: '平衡训练' },
    { value: 'RX-NEW2', label: '步态训练' },
  ]);
  const ref = createRef<RelationsHandle>();
  const dirty = vi.fn();
  await render(
    <TherapyOrderLinks ref={ref} initial={initial} editable onDirty={dirty} />,
  );
  await expect
    .element(page.getByRole('button', { name: '批量添加 2 项' }))
    .toBeDisabled();
  expect(dirty).not.toHaveBeenCalled();
  await page.getByRole('button', { name: '添加 步态训练' }).click();
  await expect
    .element(page.getByRole('button', { name: '添加 平衡训练' }))
    .toBeDisabled();
  const rows = await ref.current?.values();
  expect(rows).toHaveLength(100);
  expect(rows?.at(-1)?.order_item).toBe('RX-NEW2');
});
