import { App } from 'antd';
import { expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import DoctorWorkstation from './index';

const api = vi.hoisted(() => vi.fn());
const outpatientSources = [{ kind: 'outpatient', today: true }];
vi.mock('@umijs/max', () => ({
  request: api,
  history: { block: () => () => {} },
}));

it('identifies the missing visit access and can reopen the workstation after authorization', async () => {
  api.mockReset();
  api
    .mockRejectedValueOnce({
      response: {
        status: 403,
        data: {
          _server_messages: JSON.stringify([
            JSON.stringify({ message: '缺少门诊接诊或住院记录读取权限。' }),
          ]),
        },
      },
    })
    .mockResolvedValue({
      message: { doctor: [], patient_sources: outpatientSources },
    });
  await render(
    <App>
      <DoctorWorkstation />
    </App>,
  );
  await expect
    .element(page.getByText(/当前账号无法读取就诊来源/))
    .toBeVisible();
  expect(api).toHaveBeenCalledTimes(1);
  await page.getByRole('button', { name: /重\s*试/ }).click();
  await expect
    .element(page.getByRole('button', { name: '选择患者' }))
    .toBeVisible();
});

it('explains missing searchable sources before issuing any patient query', async () => {
  api
    .mockReset()
    .mockResolvedValue({ message: { doctor: [], patient_sources: [] } });
  await render(
    <App>
      <DoctorWorkstation />
    </App>,
  );
  await expect
    .element(page.getByText('当前账号没有可查询的就诊来源'))
    .toBeVisible();
  await expect
    .element(page.getByRole('button', { name: '选择患者' }))
    .toBeDisabled();
  expect(api).toHaveBeenCalledTimes(1);
});

it('opens the exact encounter handed over by registration without selecting the patient a second time', async () => {
  api.mockImplementation(async (url, config) => {
    if (url.endsWith('.get_options'))
      return { message: { doctor: [], patient_sources: outpatientSources } };
    expect(url).toMatch(/\.get_context$/);
    expect(config.params.key).toBe('pe:V7');
    const row = {
      key: 'pe:V7',
      name: 'V7',
      kind: 'outpatient',
      patient_name: '甲',
      patient: 'P1',
    };
    return {
      message: { context: row, visit: { row, values: {} }, records: [] },
    };
  });
  await render(
    <App>
      <DoctorWorkstation initialEncounter="pe:V7" />
    </App>,
  );
  await expect.element(page.getByText('本次就诊 V7')).toBeVisible();
});

it('leaves the workstation without a selected patient if the encounter lookup is denied', async () => {
  api.mockImplementation(async (url) => {
    if (url.endsWith('.get_options'))
      return { message: { doctor: [], patient_sources: outpatientSources } };
    throw new Error('无权访问就诊');
  });
  await render(
    <App>
      <DoctorWorkstation initialEncounter="pe:restricted" />
    </App>,
  );
  await expect
    .element(page.getByText('无法打开登记时选择的就诊'))
    .toBeVisible();
  await expect
    .element(page.getByRole('button', { name: '选择患者' }))
    .toBeVisible();
});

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
        return {
          message: {
            doctor: [{ value: 'D1' }],
            patient_sources: outpatientSources,
          },
        };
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
