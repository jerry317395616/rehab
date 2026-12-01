import { App } from 'antd';
import { expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import OrderEditor from './OrderEditor';
import * as S from './service';

const request = vi.hoisted(() => vi.fn());
vi.mock('@umijs/max', () => ({ request }));

const context = {
  context: { key: 'pe:TEST' },
  visit: {
    row: {
      kind: 'outpatient',
      name: 'V-0106',
      patient: 'P-0106',
      patient_name: '林晓（示例）',
    },
  },
} as S.Context;
const assessment: S.OrderItem = {
  kind: 'Assessment',
  template: '量表甲',
  stage: 'Initial',
  due_date: '2026-12-01',
  assignee: 'therapist',
  role: 'Rehab Therapist',
  clinical_reviewer: 'old-reviewer',
  notes: '初评',
};
const choices = {
  template: [
    { value: '量表甲', label: '量表甲' },
    { value: '量表乙', label: '量表乙' },
  ],
  assessor: [
    { value: 'therapist', label: '评估人', roles: ['Rehab Therapist'] },
  ],
  assessment_reviewer: [{ value: 'other', label: '复核人' }],
};
const renderEditor = async (onAdd = vi.fn()) => {
  await render(
    <App>
      <OrderEditor
        context={context}
        kind="Assessment"
        initial={assessment}
        timezone="Asia/Shanghai"
        disabled={false}
        onClose={vi.fn()}
        onAdd={onAdd}
        onDirty={vi.fn()}
      />
    </App>,
  );
  return onAdd;
};

it('opens a saved assessment draft, retries a failed rule check and drops the old reviewer for direct issue', async () => {
  let checked = false;
  request.mockImplementation(async (url: string, { params }) => {
    if (url.endsWith('.get_review_requirement')) {
      expect(params).toEqual({
        key: 'pe:TEST',
        kind: 'Assessment',
        template: '量表甲',
      });
      if (!checked) {
        checked = true;
        throw Error('读取规则失败');
      }
      return { message: { required: false, reason: '' } };
    }
    return { message: choices[params.kind as keyof typeof choices] || [] };
  });
  const add = await renderEditor();
  await expect
    .element(page.getByRole('button', { name: '重新核对' }))
    .toBeVisible();
  await expect
    .element(page.getByRole('button', { name: '更新待开项目' }))
    .toBeDisabled();
  await page.getByRole('button', { name: '重新核对' }).click();
  await expect
    .element(page.getByText('由开立医生本人确认并下达'))
    .toBeVisible();
  await expect.element(page.getByText('指定复核医师')).not.toBeInTheDocument();
  await page.getByRole('button', { name: '更新待开项目' }).click();
  await vi.waitFor(() => expect(add).toHaveBeenCalledOnce());
  const item = add.mock.calls[0][0] as S.OrderItem;
  expect(item.template).toBe('量表甲');
  expect(item.clinical_reviewer).toBeUndefined();
});

it('keeps the independent review requirement after a late response for a previous template', async () => {
  let resolveFirst!: (value: unknown) => void;
  request.mockImplementation(async (url: string, { params }) => {
    if (url.endsWith('.get_review_requirement')) {
      if (params.template === '量表甲')
        return new Promise((resolve) => {
          resolveFirst = resolve;
        });
      return { message: { required: true, reason: '院内评估复核规则' } };
    }
    return { message: choices[params.kind as keyof typeof choices] || [] };
  });
  const add = await renderEditor();
  await vi.waitFor(() => expect(resolveFirst).toBeTypeOf('function'));
  await page.getByLabelText('评估量表').click();
  await page.getByTitle('量表乙', { exact: true }).click();
  await expect.element(page.getByText('院内评估复核规则')).toBeVisible();
  resolveFirst({ message: { required: false, reason: '' } });
  await page.getByRole('button', { name: '更新待开项目' }).click();
  await expect
    .element(page.getByText('请选择另一位有权限的复核医师。'))
    .toBeVisible();
  expect(add).not.toHaveBeenCalled();
  await page.getByLabelText('指定复核医师').click();
  await page.getByTitle('复核人', { exact: true }).click();
  await page.getByRole('button', { name: '更新待开项目' }).click();
  await vi.waitFor(() => expect(add).toHaveBeenCalledOnce());
  expect(add.mock.calls[0][0]).toMatchObject({
    template: '量表乙',
    clinical_reviewer: 'other',
  });
});

it('rechecks a changed linked order item within the same treatment project', async () => {
  request.mockImplementation(async (url: string, { params }) => {
    if (url.endsWith('.get_review_requirement')) {
      expect(params).toMatchObject({
        key: 'pe:TEST',
        kind: 'Treatment',
        therapy_type: '运动训练',
      });
      return {
        message: {
          required: params.order_item === '项目乙',
          reason: '项目乙须复核',
        },
      };
    }
    if (params.kind === 'linked_order_item')
      return {
        message: ['项目甲', '项目乙'].map((value) => ({ value, label: value })),
      };
    return { message: [] };
  });
  await render(
    <App>
      <OrderEditor
        context={context}
        kind="Treatment"
        initial={{
          kind: 'Treatment',
          therapy_type: '运动训练',
          order_item: '项目甲',
          notes: '',
        }}
        timezone="Asia/Shanghai"
        disabled={false}
        onClose={vi.fn()}
        onAdd={vi.fn()}
        onDirty={vi.fn()}
      />
    </App>,
  );
  await expect
    .element(page.getByText('由开立医生本人确认并下达'))
    .toBeVisible();
  await page.getByLabelText('医嘱项目', { exact: true }).click();
  await page.getByTitle('项目乙', { exact: true }).click();
  await expect.element(page.getByText('项目乙须复核')).toBeVisible();
  await expect.element(page.getByLabelText('指定复核医师')).toBeVisible();
});

it('describes the action for a mixed submit preview, excluding reused orders', () => {
  const direct = {
    index: 1,
    item: assessment,
    action: 'New Assessment Order',
    candidates: [],
    review_required: false,
  };
  const reviewed = { ...direct, action: 'New', review_required: true };
  const reuse = { ...reviewed, action: 'Reuse' };
  expect(S.submitLabel([direct, reviewed])).toBe('确认逐项办理');
  expect(S.submitLabel([direct, reuse])).toBe('确认并下达');
  expect(S.submitLabel([reviewed, reuse])).toBe('提交复核');
  expect(S.submitLabel([reuse])).toBe('确认引用');
});

it.each([1440, 390])(
  'opens the incomplete risk finding and preserves the physician’s risk record at %i pixels',
  async (width) => {
    await page.viewport(width, 900);
    const add = vi.fn();
    const order: S.OrderItem = {
      kind: 'Treatment',
      therapy_type: '步态与平衡训练',
      order_item: '运动功能训练',
      order_term: 'Temporary',
      sessions: 1,
      care_setting: 'Outpatient',
      start_date: '2026-12-01',
      end_date: '2026-12-01',
      team: '运动治疗组',
      execution_role: 'Rehab Therapist',
      notes: '观察步态稳定性，训练中根据耐受程度调整。',
      prescription: {
        schema: 'rehab-prescription-v1',
        duration_min: 30,
        duration_max: 30,
        planned_duration: 30,
        period_kind: 'Calendar',
        period_days: 1,
        period_limit: 1,
        gap_minutes: 0,
        weekdays: [1, 2],
        equipment: 'Optional',
        risk: {
          disposition: 'Precautions',
          assessed_at: '2026-12-01 09:00:00',
          precautions: '步行时陪同',
          checks: [
            {
              key: 'fall',
              label: '跌倒风险与辅助保护',
              result: 'Precaution',
              finding: '',
            },
          ],
        },
      },
    };
    request.mockImplementation(async (url: string, { params }) => {
      if (url.endsWith('.get_review_requirement'))
        return { message: { required: false, reason: '' } };
      const refs: Record<string, string> = {
        linked_order_item: '运动功能训练',
        team: '运动治疗组',
        treatment_project: '步态与平衡训练',
      };
      const item = refs[params.kind];
      return { message: item ? [{ value: item, label: item }] : [] };
    });
    await render(
      <App>
        <OrderEditor
          context={context}
          kind="Treatment"
          initial={order}
          timezone="Asia/Shanghai"
          disabled={false}
          onAdd={add}
          onClose={vi.fn()}
          onDirty={vi.fn()}
        />
      </App>,
    );
    await expect
      .element(page.getByText('由开立医生本人确认并下达'))
      .toBeVisible();
    await page.getByRole('button', { name: '更新待开项目' }).click();
    const finding = page.getByLabelText('核对发现', { exact: true });
    await expect.element(finding).toBeVisible();
    await expect
      .poll(() => document.activeElement === finding.element())
      .toBe(true);
    expect(add).not.toHaveBeenCalled();
    expect(finding.element().getBoundingClientRect().right).toBeLessThanOrEqual(
      width,
    );
    await finding.fill('使用扶手并由治疗师陪同。');
    await page.getByRole('button', { name: '更新待开项目' }).click();
    await expect.poll(() => add.mock.calls.length).toBe(1);
    expect(add.mock.calls[0][0].prescription.risk.checks).toEqual([
      {
        key: 'fall',
        label: '跌倒风险与辅助保护',
        result: 'Precaution',
        finding: '使用扶手并由治疗师陪同。',
      },
    ]);
  },
);
