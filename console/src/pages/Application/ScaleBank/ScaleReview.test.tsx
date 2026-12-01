import { App } from 'antd';
import { expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import ScaleReview from './ScaleReview';
import type { Version } from './service';

const api = vi.hoisted(() => ({ review: vi.fn() }));
vi.mock('@umijs/max', () => ({ request: vi.fn() }));
vi.mock('./service', async (original) => ({
  ...(await original<typeof import('./service')>()),
  ...api,
}));
const version: Version = {
  profile: {
    name: 'QA-1',
    title: '步态评估',
    modified: 'm1',
    version: 1,
    status: 'Pending Review',
    created_by: '编制员',
  },
  content: { title: '步态评估', source_reference: '院内规则', items: [] },
  can_review: true,
  can_withdraw: false,
  source_current: true,
  versions: [],
  events: [],
};
it('requires both review checks and a reason, preserves a failed review and allows the authorized reviewer to retry', async () => {
  await page.viewport(390, 844);
  const onChange = vi.fn();
  api.review
    .mockRejectedValueOnce(new Error('暂时不能提交'))
    .mockResolvedValueOnce({
      ...version,
      profile: { ...version.profile, status: 'Published' },
    });
  await render(
    <App>
      <ScaleReview detail={version} onBack={vi.fn()} onChange={onChange} />
    </App>,
  );
  const approve = page.getByRole('button', { name: '审核通过' });
  await expect.element(approve).toBeDisabled();
  await page
    .getByRole('textbox', { name: '审核意见' })
    .fill('依据与适用范围均已核实');
  await page.getByRole('checkbox', { name: /题目、逐项评分/ }).click();
  await expect.element(approve).toBeDisabled();
  await page.getByRole('checkbox', { name: /评分依据与内容权属/ }).click();
  await approve.click();
  await page
    .getByRole('dialog')
    .getByRole('button', { name: /确\s*认/ })
    .click();
  await expect.poll(() => api.review.mock.calls.length).toBe(1);
  await expect
    .element(page.getByRole('textbox', { name: '审核意见' }))
    .toHaveValue('依据与适用范围均已核实');
  await expect
    .element(page.getByRole('alert').filter({ hasText: /失败/ }))
    .toBeVisible();
  await approve.click();
  await page
    .getByRole('dialog')
    .getByRole('button', { name: /确\s*认/ })
    .click();
  await expect.poll(() => onChange.mock.calls.length).toBe(1);
  expect(api.review.mock.lastCall?.[0]).toMatchObject({
    decision: 'approve',
    modified: 'm1',
    clinical_confirmed: true,
    rights_confirmed: true,
  });
  expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(391);
});
it('does not expose review actions in a read-only version', async () => {
  await page.viewport(1440, 900);
  await render(
    <App>
      <ScaleReview
        detail={{ ...version, can_review: false }}
        onBack={vi.fn()}
        onChange={vi.fn()}
      />
    </App>,
  );
  await expect
    .element(page.getByRole('button', { name: '返回量表列表' }))
    .toBeVisible();
  expect(
    page.getByRole('button', { name: '审核通过' }).elements(),
  ).toHaveLength(0);
  expect(
    page.getByRole('textbox', { name: '审核意见' }).elements(),
  ).toHaveLength(0);
});
