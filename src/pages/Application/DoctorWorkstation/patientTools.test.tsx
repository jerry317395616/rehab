import { App } from 'antd';
import { expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import DoctorWorkstation from './index';

const api = vi.hoisted(() => vi.fn());
vi.mock('@umijs/max', () => ({
  request: api,
  history: { block: () => () => {} },
}));

it('keeps both clinical tools on the selected visit and protects an unsaved course', async () => {
  const row = {
    key: 'pe:V42',
    name: 'V42',
    patient: 'P17',
    patient_name: '用例患者',
    kind: 'outpatient',
    date: '2026-11-30',
    status: 'Open',
    company: '用例医院',
  };
  api.mockImplementation(async (url, config) => {
    const method = String(url).split('.').pop();
    switch (method) {
      case 'get_options':
        return { message: { doctor: [{ value: 'D1' }] } };
      case 'get_patient_choices':
      case 'get_patient_encounters':
        return { message: { data: [row], total: 1 } };
      case 'get_context':
        return {
          message: { context: row, visit: { row, values: {} }, records: [] },
        };
      case 'workspace':
        expect(config.params).toMatchObject({
          patient: 'P17',
          encounter_key: 'pe:V42',
        });
        return {
          message: {
            editable: true,
            teams: [],
            episodes: [],
            goals: [],
            orders: [],
          },
        };
      case 'episodes':
        expect(config.params).toMatchObject({
          patient: 'P17',
          encounter: 'pe:V42',
        });
        return { message: [] };
      default:
        throw Error(`未预期的接口 ${method}`);
    }
  });
  await render(
    <App>
      <DoctorWorkstation />
    </App>,
  );
  await page.getByRole('button', { name: '选择患者' }).click();
  await page.getByRole('radio', { name: /用例患者/ }).click();
  await page.getByRole('radio', { name: /V42/ }).click();
  await page.getByRole('button', { name: '进入本次就诊' }).click();
  await page.getByRole('button', { name: '疗程与治疗计划' }).click();
  await page.getByRole('button', { name: '建立疗程' }).click();
  await page.getByLabelText('疗程名称').fill('尚未保存的疗程');
  await page
    .getByRole('dialog', { name: /疗程与治疗计划/ })
    .getByRole('button', { name: 'Close' })
    .click();
  await page.getByRole('button', { name: '继续编辑' }).click();
  await expect
    .element(page.getByLabelText('疗程名称'))
    .toHaveValue('尚未保存的疗程');
  await page
    .getByRole('dialog', { name: /疗程与治疗计划/ })
    .getByRole('button', { name: 'Close' })
    .click();
  await page.getByRole('button', { name: '放弃并关闭' }).click();
  await page.getByRole('button', { name: '患者病历与结案' }).click();
  await expect
    .element(page.getByText(/本次就诊尚无可查看的康复疗程/))
    .toBeVisible();
});
