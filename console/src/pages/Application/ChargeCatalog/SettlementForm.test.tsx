import { App, Form } from 'antd';
import dayjs from 'dayjs';
import { act } from 'react';
import { beforeEach, expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import EffectiveEndDate from './EffectiveEndDate';
import SettlementPanel from './SettlementPanel';

vi.mock('@umijs/max', () => ({ request: vi.fn() }));
const submit = vi.hoisted(() =>
  vi.fn().mockResolvedValue({ document: 'REFUND-1' }),
);
vi.mock('./service', () => ({
  post: submit,
  get: async () => ({
    invoice: {
      name: 'INV-2',
      customer: '示例客户',
      currency: 'CNY',
      balance_currency: 'CNY',
      selling_price_list: '标准',
      posting_date: '2026-12-01',
      total: '80',
      outstanding: '0',
      received: '80',
      refunded: '0',
      refundable: '80',
      credited: '80',
      docstatus: 1,
      version: 'v1',
    },
    modes: [{ value: 'BANK', label: '银行转账', needs_reference: true }],
    refund_sources: [
      { value: 'CR-1', label: '退费凭证一', maximum: '60' },
      { value: 'CR-2', label: '退费凭证二', maximum: '20' },
    ],
    actions: ['refund', 'credit'],
    today: '2026-12-01',
    items: [
      {
        name: 'LINE-1',
        item_code: 'T1',
        item_name: '治疗项目',
        qty: '2',
        uom: '次',
        rate: '40',
        amount: '80',
        available_return_qty: '2',
      },
    ],
    history: [],
    payments: [],
    credits: [],
    offset_sources: [],
  }),
}));
beforeEach(() => {
  submit.mockClear();
});
it('checks the date interval while allowing an open end', async () => {
  const finish = vi.fn();
  await render(
    <Form
      initialValues={{
        valid_from: dayjs('2026-03-08'),
        valid_upto: dayjs('2026-03-07'),
      }}
      onFinish={finish}
    >
      <EffectiveEndDate />
      <button type="submit">保存价格</button>
    </Form>,
  );
  await page.getByRole('button', { name: '保存价格' }).click();
  await expect
    .element(page.getByText('截止日期须与生效日期相同或更晚'))
    .toBeVisible();
  expect(finish).not.toHaveBeenCalled();
});
it('validates the selected refund voucher and bank reference before submitting on a phone', async () => {
  await page.viewport(390, 844);
  const done = vi.fn();
  await render(
    <App>
      <SettlementPanel name="INV-2" session="TR-1" onComplete={done} />
    </App>,
  );
  await page.getByRole('button', { name: '登记退款' }).click();
  const dialog = page.getByRole('dialog');
  await expect
    .element(dialog.getByText('办理单据', { exact: true }))
    .toBeVisible();
  await dialog.getByRole('combobox', { name: '退款或核销凭证' }).click();
  await page
    .getByText('退费凭证二 · 可退 20 CNY', { exact: true })
    .last()
    .click();
  await expect.element(dialog.getByText('本次最多 20 CNY')).toBeVisible();
  await dialog.getByRole('combobox', { name: '收付款方式' }).click();
  await page.getByText('银行转账', { exact: true }).last().click();
  await dialog
    .getByRole('textbox', { name: '办理原因' })
    .fill('按已退款凭证登记');
  await dialog.getByRole('button', { name: '登记退款' }).click();
  await expect
    .element(dialog.getByText('请填写该收付款方式的流水号'))
    .toBeVisible();
  expect(submit).not.toHaveBeenCalled();
  await dialog.getByRole('spinbutton', { name: '金额（CNY）' }).fill('12');
  await dialog
    .getByRole('textbox', { name: '流水号（银行必填）' })
    .fill('REF-082');
  await dialog.getByRole('button', { name: '登记退款' }).click();
  await expect.poll(() => submit.mock.calls.length).toBe(1);
  expect(submit.mock.lastCall?.[2]).toMatchObject({
    credit_note: 'CR-2',
    amount: 12,
    mode: 'BANK',
    reference: 'REF-082',
    action: 'refund',
  });
  expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(391);
});

async function startDelayedCreditPreview() {
  const pending = Promise.withResolvers<{
    amount: string;
    currency: string;
    confirmation: string;
  }>();
  submit.mockReturnValueOnce(pending.promise);
  await render(
    <App>
      <SettlementPanel name="INV-2" session="TR-1" onComplete={vi.fn()} />
    </App>,
  );
  await page.getByRole('button', { name: '确认退费' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('spinbutton').fill('1');
  await dialog.getByRole('textbox', { name: '办理原因' }).fill('减少治疗次数');
  await dialog.getByRole('button', { name: '预览退费' }).click();
  await expect.poll(() => submit.mock.calls.length).toBe(1);
  return { dialog, pending };
}

it('requires a new credit preview after the quantity changes during the request', async () => {
  const { dialog, pending } = await startDelayedCreditPreview();
  await dialog.getByRole('spinbutton').fill('2');
  await act(async () => {
    pending.resolve({ amount: '40', currency: 'CNY', confirmation: 'old' });
  });
  await expect
    .element(dialog.getByRole('button', { name: '预览退费' }))
    .toBeVisible();
  expect(dialog.getByText('预计冲减 40 CNY').elements()).toHaveLength(0);

  submit.mockResolvedValueOnce({
    amount: '80',
    currency: 'CNY',
    confirmation: 'new',
  });
  await dialog.getByRole('button', { name: '预览退费' }).click();
  await expect.element(dialog.getByText('预计冲减 80 CNY')).toBeVisible();
  await dialog.getByRole('button', { name: '确认退费' }).click();
  await expect.poll(() => submit.mock.calls.length).toBe(3);
  expect(submit.mock.calls[2]).toEqual([
    'execution_settlement',
    'command',
    expect.objectContaining({
      quantities: { 'LINE-1': 2 },
      confirmation: 'new',
    }),
  ]);
});

it('ignores errors from a closed credit preview after reopening the form', async () => {
  const { dialog, pending } = await startDelayedCreditPreview();
  await dialog.getByRole('button', { name: 'Close' }).click();
  await expect.element(dialog).not.toBeInTheDocument();
  await page.getByRole('button', { name: '确认退费' }).click();
  await expect.element(dialog.getByRole('spinbutton')).toBeVisible();
  await act(async () => {
    pending.reject(new Error('旧请求失败'));
  });
  expect(dialog.getByRole('alert').elements()).toHaveLength(0);
  await expect
    .element(dialog.getByRole('button', { name: '预览退费' }))
    .toBeVisible();
  expect(submit.mock.calls).toHaveLength(1);
});
