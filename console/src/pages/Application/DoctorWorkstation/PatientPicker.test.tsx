import { expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import PatientPicker from './PatientPicker';

vi.mock('@umijs/max', () => ({ request: vi.fn() }));
const patient = `P-${'A'.repeat(120)}`;
const encounter = `ENC-${'7'.repeat(110)}`;
const calls = vi.hoisted(() => ({ patients: vi.fn(), encounters: vi.fn() }));
vi.mock('./service', () => ({
  patientChoices: calls.patients,
  patientEncounters: calls.encounters,
}));

it.each([1440, 390])(
  'keeps the picker body within its viewport at %i px through selection',
  async (width) => {
    await page.viewport(width, 860);
    calls.patients.mockResolvedValue({
      data: [{ patient, patient_name: '测试患者' }],
      total: 1,
    });
    calls.encounters.mockResolvedValue({
      data: [
        {
          key: `pe:${encounter}`,
          name: encounter,
          kind: 'outpatient',
          patient_name: '测试患者',
          status: 'Open',
          department: '康复门诊',
          company: '示范医院',
          date: '2026-12-01',
          time: '08:30:00',
        },
      ],
      total: 1,
    });
    const enter = vi.fn().mockResolvedValue(undefined);
    await render(
      <PatientPicker
        sources={[
          { kind: 'outpatient', today: true },
          { kind: 'inpatient', today: false },
        ]}
        hasDoctor={false}
        locked={false}
        onCancel={vi.fn()}
        onConfirm={enter}
      />,
    );
    const dialog = page.getByRole('dialog', { name: '选择患者及就诊' });
    const checkBody = () => {
      const body = dialog
        .element()
        .querySelector<HTMLElement>('.ant-modal-body');
      expect(body).toBeTruthy();
      if (!body) return;
      expect(body.scrollWidth).toBeLessThanOrEqual(body.clientWidth + 1);
      body.scrollLeft = 40;
      expect(body.scrollLeft).toBeLessThanOrEqual(1);
    };
    await expect
      .element(dialog.getByRole('radio', { name: /测试患者/ }))
      .toBeVisible();
    checkBody();
    await dialog.getByRole('radio', { name: /测试患者/ }).click();
    await dialog.getByRole('radio', { name: /2026-12-01/ }).click();
    checkBody();
    const left = dialog
      .getByRole('region', { name: '患者清单' })
      .element()
      .getBoundingClientRect();
    const right = dialog
      .getByRole('region', { name: '就诊清单' })
      .element()
      .getBoundingClientRect();
    if (width === 390) expect(right.top).toBeGreaterThanOrEqual(left.bottom);
    else expect(right.left).toBeGreaterThanOrEqual(left.right);
    await dialog.getByRole('button', { name: '进入本次就诊' }).click();
    expect(enter).toHaveBeenCalledWith(`pe:${encounter}`);
    expect(calls.encounters).toHaveBeenCalledWith(
      expect.objectContaining({ patient, scope: 'authorized' }),
    );
    await dialog.getByText('住院', { exact: true }).click();
    await expect
      .poll(() => calls.patients.mock.lastCall?.[0])
      .toMatchObject({
        kind: 'inpatient',
        view: 'current',
        current: 1,
      });
    await expect
      .element(dialog.getByRole('button', { name: '进入本次就诊' }))
      .toBeDisabled();
  },
);

it.each([
  {
    kind: 'inpatient' as const,
    today: false,
    description: '当前可查询住院患者',
    view: 'current',
  },
  {
    kind: 'outpatient' as const,
    today: false,
    description: '当前可查询门诊患者',
    view: 'current',
  },
  {
    kind: 'outpatient' as const,
    today: true,
    description: '当前可查询门诊患者',
    view: 'today',
  },
])(
  'starts the single available $kind source in its permitted $view filter',
  async ({ kind, today, description, view }) => {
    calls.patients.mockClear().mockResolvedValue({ data: [], total: 0 });
    await render(
      <PatientPicker
        sources={[{ kind, today }]}
        hasDoctor
        locked={false}
        onCancel={vi.fn()}
        onConfirm={vi.fn()}
      />,
    );
    await expect.element(page.getByText(description)).toBeVisible();
    await expect
      .element(page.getByText('当前条件下没有可选患者'))
      .toBeVisible();
    expect(
      calls.patients.mock.calls.map(([query]) => [
        query.kind,
        query.view,
        query.scope,
      ]),
    ).toEqual([[kind, view, 'mine']]);
    expect(
      page.getByRole('radiogroup', { name: '就诊类型' }).all(),
    ).toHaveLength(0);
  },
);
