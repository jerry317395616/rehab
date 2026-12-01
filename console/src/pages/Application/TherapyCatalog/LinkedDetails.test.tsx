import { ConfigProvider } from 'antd';
import { createRef } from 'react';
import { expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import ReferencePrices from './ReferencePrices';
import Relations, { type RelationsHandle } from './Relations';
import TreatmentLookup from './TreatmentLookup';

const api = vi.hoisted(() => vi.fn());
vi.mock('@umijs/max', () => ({ request: api }));

it('loads reference charges only after a price list is selected and distinguishes zero from missing', async () => {
  const prices = vi.fn(() => ({
    message: {
      restricted: true,
      data: [
        {
          key: '1',
          item_label: '免收项目',
          order_label: '关联医嘱',
          default_qty: 1,
          uom: '次',
          quantity_mode: 'Fixed',
          requirement: 'Required',
          reference_amount: '0.00',
          price: { status: 'priced', amount: 0, currency: 'CNY' },
        },
        {
          key: '2',
          item_label: '无定价项目',
          order_label: '其他医嘱',
          price: { status: 'missing' },
        },
      ],
    },
  }));
  api.mockImplementation(async (url, config) => {
    expect(config.method).toBe('GET');
    if (url.endsWith('.search_price_options'))
      return { message: [{ value: 'PL1', label: '门诊价目表' }] };
    expect(config.params).toEqual({ therapy_type: 'PT1', price_list: 'PL1' });
    return prices();
  });
  await page.viewport(390, 844);
  await render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <ReferencePrices name="PT1" />
    </ConfigProvider>,
  );
  await expect
    .element(page.getByText('选择价目表后可查看收费项目及参考金额'))
    .toBeVisible();
  expect(prices).not.toHaveBeenCalled();
  await page.getByRole('combobox', { name: '参考价目表' }).click();
  await page.getByText('门诊价目表', { exact: true }).last().click();
  await expect.element(page.getByText('0.00 CNY')).toBeInTheDocument();
  await expect.element(page.getByText('无当前有效价格')).toBeInTheDocument();
  await expect
    .element(page.getByText('部分关联资料超出当前账号读取范围。'))
    .toBeVisible();
  expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(
    window.innerWidth + 1,
  );
  await page.getByRole('button', { name: '刷新参考价格' }).click();
  await expect.poll(() => prices.mock.calls.length).toBe(2);
});

it('rebuilds the treatment backlink list for the selected order and honors field permissions', async () => {
  api.mockImplementation(async (url, config) => {
    expect(url).toMatch(/get_order_treatments$/);
    const full = config.params.order_item === 'ORDER-A';
    return {
      message: {
        data: [
          {
            name: 'PT1',
            rehab_display_label: '测试治疗项目',
            rehab_treatment_code: 'CONFIDENTIAL-CODE',
            enabled: true,
            default_duration: 30,
            rehab_allow_outpatient: 1,
          },
        ],
        total: 1,
        success: true,
        read_fields: full
          ? [
              'rehab_display_label',
              'rehab_treatment_code',
              'rehab_allow_outpatient',
            ]
          : ['rehab_display_label'],
        can_read_state: full,
      },
    };
  });
  const screen = await render(<TreatmentLookup orderItem="ORDER-A" />);
  await expect.element(page.getByText('CONFIDENTIAL-CODE')).toBeVisible();
  await expect.element(page.getByText('启用', { exact: true })).toBeVisible();
  await screen.rerender(<TreatmentLookup orderItem="ORDER-B" />);
  await expect
    .element(page.getByText('测试治疗项目', { exact: true }))
    .toBeVisible();
  await expect
    .element(page.getByText('CONFIDENTIAL-CODE'))
    .not.toBeInTheDocument();
  await expect
    .element(page.getByText('适用场景', { exact: true }))
    .not.toBeInTheDocument();
  await expect
    .element(page.getByText('启用', { exact: true }))
    .not.toBeInTheDocument();
});

it('adds and removes an equipment relation through the editor and reports the configured quantity', async () => {
  const ref = createRef<RelationsHandle>();
  const dirty = vi.fn();
  api.mockImplementation(async (url, config) => {
    expect(url).toMatch(/search_options$/);
    expect(config.params.field).toBe('equipment_type');
    return { message: [{ value: 'E-01', label: '上肢训练器' }] };
  });
  await page.viewport(1024, 800);
  await render(
    <Relations
      ref={ref}
      field="rehab_equipment_types"
      initial={[]}
      editable
      readFields={['equipment_type', 'quantity']}
      onDirty={dirty}
    />,
  );
  await page.getByRole('button', { name: '添加设备类型' }).click();
  await page.getByRole('combobox', { name: '设备类型' }).click();
  await page.getByText('上肢训练器', { exact: true }).last().click();
  await page.getByRole('spinbutton').fill('2');
  expect(await ref.current?.values()).toMatchObject([
    { equipment_type: 'E-01', quantity: 2 },
  ]);
  await page.getByRole('button', { name: '移除' }).click();
  await expect.element(page.getByText('暂未指定设备类型')).toBeVisible();
  expect(await ref.current?.values()).toEqual([]);
  expect(dirty).toHaveBeenCalled();
});
