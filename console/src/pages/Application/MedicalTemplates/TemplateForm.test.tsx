import { App } from 'antd';
import { expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import MedicalTemplates from './index';

vi.mock('@umijs/max', () => ({ request: vi.fn() }));
vi.mock('./service', async (original) => ({
  ...(await original<typeof import('./service')>()),
  options: async () => ({
    companies: [{ value: 'H', label: '示范医院' }],
    departments: [],
    categories: [],
    placeholders: { patient_name: '患者姓名' },
    can_manage_categories: false,
    writer_ready: false,
  }),
  directory: async () => ({ rows: [], total: 0 }),
}));
it('inserts a patient placeholder at the text selection and keeps unsaved edits when closing is cancelled on a phone', async () => {
  await page.viewport(390, 844);
  await render(
    <App>
      <MedicalTemplates />
    </App>,
  );
  await page.getByRole('button', { name: '新增模板' }).click();
  const drawer = page.getByRole('dialog').first();
  const body = drawer.getByRole('textbox', { name: '模板正文' });
  await body.fill('患者姓名记录');
  (body.element() as HTMLTextAreaElement).setSelectionRange(2, 4);
  await drawer.getByRole('button', { name: '患者姓名' }).click();
  await expect.element(body).toHaveValue('患者{{patient_name}}记录');
  await drawer.getByRole('button', { name: /取\s*消/ }).click();
  await page.getByRole('button', { name: '继续编辑' }).click();
  await expect.element(body).toHaveValue('患者{{patient_name}}记录');
  expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(391);
});
