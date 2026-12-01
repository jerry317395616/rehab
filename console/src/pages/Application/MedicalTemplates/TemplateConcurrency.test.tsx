import { App } from 'antd';
import { expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import MedicalTemplates from './index';
import type { Detail } from './service';
import WriterEditor from './WriterEditor';

const api = vi.hoisted(() => ({
  options: vi.fn(),
  directory: vi.fn(),
  detail: vi.fn(),
  sync: vi.fn(),
}));
vi.mock('@umijs/max', () => ({ request: vi.fn() }));
vi.mock('./service', async (original) => ({
  ...(await original<typeof import('./service')>()),
  ...api,
}));
const makeRow = (name: string): Detail => ({
  name,
  template_title: name,
  company: '示范医院',
  category: 'C',
  document_kind: 'Communication',
  scope: 'Personal',
  revision: 1,
  status: 'Draft',
  authored_by: '编制医师',
  modified: 'v1',
  can_edit: false,
  can_revise: false,
  can_review: false,
  can_withdraw: false,
  history: [],
});
it('retains the most recently opened template if a previous detail request finishes last', async () => {
  await page.viewport(1440, 900);
  const a = makeRow('甲模板'),
    b = makeRow('乙模板');
  api.options.mockResolvedValue({
    companies: [],
    departments: [],
    categories: [],
    placeholders: {},
    writer_ready: true,
    can_manage_categories: false,
  });
  api.directory.mockResolvedValue({ rows: [a, b], total: 2 });
  let release: ((value: Detail) => void) | undefined;
  api.detail.mockImplementation(async (name) =>
    name === a.name
      ? new Promise<Detail>((resolve) => {
          release = resolve;
        })
      : b,
  );
  await render(
    <App>
      <MedicalTemplates />
    </App>,
  );
  await page
    .getByRole('row')
    .filter({ hasText: '甲模板' })
    .getByRole('button', { name: /查\s*看/ })
    .click();
  await page
    .getByRole('row')
    .filter({ hasText: '乙模板' })
    .getByRole('button', { name: /查\s*看/ })
    .click();
  const modal = page.getByRole('dialog');
  await expect
    .element(modal.getByRole('textbox', { name: /模板名称/ }))
    .toHaveValue('乙模板');
  release?.(a);
  await new Promise<void>((resolve) =>
    requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
  );
  await expect
    .element(modal.getByRole('textbox', { name: /模板名称/ }))
    .toHaveValue('乙模板');
});
it('inserts the chosen field, retains Writer content after a failed sync and sends only one retry', async () => {
  await page.viewport(390, 844);
  const updated = makeRow('门诊模板');
  api.sync.mockRejectedValueOnce(new Error('同步失败'));
  let complete: ((row: Detail) => void) | undefined;
  api.sync.mockImplementationOnce(
    () =>
      new Promise<Detail>((resolve) => {
        complete = resolve;
      }),
  );
  const saved = vi.fn();
  await render(
    <App>
      <WriterEditor
        name="T1"
        session={{ url: '/writer/w/qa-body', modified: 'v1' }}
        fields={{ patient_name: '患者姓名' }}
        onClose={vi.fn()}
        onSave={saved}
      />
    </App>,
  );
  const frame = document.querySelector<HTMLIFrameElement>(
    'iframe[title="Frappe Writer"]',
  );
  await expect
    .poll(() => frame?.contentDocument?.location.pathname)
    .toBe('/writer/w/qa-body');
  const doc = frame?.contentDocument;
  if (!doc) throw new Error('未载入嵌入页');
  const el = doc.createElement('div');
  el.className = 'tiptap ProseMirror';
  el.contentEditable = 'true';
  const insert = vi.fn((token: string) => {
    el.textContent = token;
    return true;
  });
  Object.assign(el, {
    editor: {
      getHTML: () => el.innerHTML,
      commands: { focus: vi.fn(), insertContent: insert },
    },
  });
  doc.body.appendChild(el);
  await page.getByRole('combobox', { name: '模板字段' }).click();
  await page.getByText('患者姓名', { exact: true }).last().click();
  await page.getByRole('button', { name: '插入字段' }).click();
  expect(insert).toHaveBeenCalledWith('{{patient_name}}');
  const save = page.getByRole('button', { name: /保存模板正文/ });
  await save.click();
  await expect.element(page.getByRole('alert')).toBeVisible();
  await expect
    .poll(() => save.element().classList.contains('ant-btn-loading'))
    .toBe(false);
  const button = save.element() as HTMLButtonElement;
  button.click();
  button.click();
  await expect.poll(() => api.sync.mock.calls.length).toBe(2);
  expect(api.sync.mock.lastCall).toEqual(['T1', 'v1', '{{patient_name}}']);
  complete?.(updated);
  await expect.poll(() => saved.mock.calls.length).toBe(1);
  expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(391);
});
