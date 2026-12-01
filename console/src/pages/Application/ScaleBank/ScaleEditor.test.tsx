import { App } from 'antd';
import { expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import ScaleEditor from './ScaleEditor';
import type { EditorData } from './service';

const api = vi.hoisted(() => ({ save: vi.fn(), submit: vi.fn() }));
vi.mock('@umijs/max', () => ({ request: vi.fn() }));
vi.mock('./service', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./service')>()),
  ...api,
}));

it.each([390, 1280])(
  'locates a missing item score from another tab at %i pixels and permits an incomplete draft',
  async (width) => {
    await page.viewport(width, 840);
    api.save.mockResolvedValue({
      profile: { name: 'PF-1', modified: 'v1', version: 1 },
    });
    const data: EditorData = {
      template: '',
      stamp: '',
      reviewers: [],
      values: {
        title: '步态训练评估',
        description: '',
        reviewer: '审核医师',
        source_reference: '院内评估指引',
        items: [
          {
            parameter: '平地步态',
            description: '',
            kind: 'Range',
            minimum: 0,
            maximum: null,
            options: [],
          },
        ],
      },
    };
    await render(
      <App>
        <ScaleEditor
          data={data}
          onSave={vi.fn()}
          onSubmit={vi.fn()}
          onClose={vi.fn()}
        />
      </App>,
    );
    const editor = page.getByRole('dialog');
    await editor.getByRole('button', { name: '提交审核' }).click();
    await expect
      .element(editor.getByText('第 1 题：最高分须填写且不小于最低分。'))
      .toBeVisible();
    await expect
      .element(editor.getByRole('spinbutton', { name: '最高分' }))
      .toHaveFocus();
    expect(api.submit).not.toHaveBeenCalled();
    const table = editor.getByRole('table').element().getBoundingClientRect();
    expect(table.right).toBeLessThanOrEqual(width + 1);
    await editor.getByRole('button', { name: '保存草稿' }).click();
    await expect
      .poll(() => api.save.mock.lastCall?.[0].values.items[0].maximum)
      .toBe(null);
    expect(api.submit).not.toHaveBeenCalled();
  },
);

it('retains an edited rule strategy when toggled off and back on before saving', async () => {
  await page.viewport(1280, 840);
  await render(
    <App>
      <ScaleEditor
        data={{
          template: '',
          stamp: '',
          reviewers: [],
          values: {
            title: '量表',
            description: '',
            source_reference: '',
            reviewer: '',
            items: [],
          },
        }}
        onSave={vi.fn()}
        onSubmit={vi.fn()}
        onClose={vi.fn()}
      />
    </App>,
  );
  const editor = page.getByRole('dialog');
  await editor.getByRole('tab', { name: '规则配置' }).click();
  const toggle = editor.getByRole('switch', { name: '启用量表规则' });
  await toggle.click();
  const minimum = editor.getByRole('spinbutton', { name: '最低有效作答题数' });
  await minimum.fill('3');
  await toggle.click();
  await editor.getByRole('tab', { name: '量表信息' }).click();
  await editor.getByRole('tab', { name: '规则配置' }).click();
  await toggle.click();
  await expect.element(minimum).toHaveValue('3');
});
