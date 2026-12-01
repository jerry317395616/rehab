import { App } from 'antd';
import { expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import Personnel from './index';

const api = vi.hoisted(() => ({ listPeople: vi.fn() }));
vi.mock('./service', () => api);
vi.mock('./PersonnelDrawer', () => ({ default: () => null }));
vi.mock('./PersonnelJobsDrawer', () => ({ default: () => null }));
vi.mock('@umijs/max', () => ({ Link: () => null }));
vi.mock('../ChargeCatalog/feedback', () => ({ errorMessage: String }));

const scopes = [
  ['user', '有账号', '用户管理'],
  ['employee', '员工', '员工管理'],
  ['practitioner', '医务人员', '医务人员管理'],
] as const;

it.each(scopes)(
  '只具备 %s 读取权限时从全部人员进入对应专项',
  async (source, label, directory) => {
    api.listPeople.mockResolvedValue({
      data: [],
      total: 0,
      success: true,
      rights: { [`can_read_${source}`]: true },
    });
    await render(
      <App>
        <Personnel
          initialView="all"
          renderDirectory={(key) => <span>{key}</span>}
        />
      </App>,
    );
    await expect
      .element(page.getByRole('radio', { name: '全部人员' }))
      .toBeChecked();
    const tabLabel = page.getByText(label, { exact: true });
    await expect.element(tabLabel).toBeVisible();
    for (const [other, otherLabel] of scopes) {
      if (other !== source)
        await expect
          .element(page.getByRole('radio', { name: otherLabel }))
          .not.toBeInTheDocument();
    }
    await expect
      .element(page.getByRole('button', { name: '新增人员' }))
      .not.toBeInTheDocument();
    await tabLabel.click();
    await vi.waitFor(() =>
      expect(api.listPeople).toHaveBeenCalledWith(
        expect.objectContaining({ view: source }),
      ),
    );
    await page.getByRole('button', { name: '专项管理' }).click();
    await page.getByText(directory, { exact: true }).click();
    await expect.element(page.getByText(source, { exact: true })).toBeVisible();
  },
);
