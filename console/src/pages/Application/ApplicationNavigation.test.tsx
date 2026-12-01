import type { ReactNode } from 'react';
import { expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import ApplicationNavigation from './ApplicationNavigation';

vi.mock('@umijs/max', () => ({
  Link: ({
    to,
    children,
    onClick,
  }: {
    to: string;
    children: ReactNode;
    onClick?: () => void;
  }) => (
    <a
      href={to}
      onClick={(event) => {
        event.preventDefault();
        onClick?.();
      }}
    >
      {children}
    </a>
  ),
}));
it('搜索保留原菜单位置并只显示已提供的授权入口', async () => {
  const navigate = vi.fn();
  await render(
    <ApplicationNavigation
      appName="rehab"
      userId="user"
      modules={[
        {
          name: 'Rehab',
          title: '康复管理',
          items: [],
          navigation: [
            {
              type: 'section',
              key: 'section',
              title: '排班与分派',
              icon: null,
              indent: true,
              collapsible: true,
              show_arrow: true,
              keep_closed: true,
              children: [
                {
                  key: 'slot-visit',
                  id: 'slots',
                  type: 'item',
                  title: '排班明细',
                  icon: null,
                },
              ],
            },
          ],
        },
      ]}
      collapsed={false}
      onNavigate={navigate}
    />,
  );
  const field = page.getByRole('textbox', { name: '搜索菜单' });
  await field.fill('收费');
  await expect.element(page.getByText('没有匹配的菜单')).toBeVisible();
  await field.fill('排班');
  const link = page.getByRole('list', { name: '匹配的菜单' }).getByRole('link');
  await expect
    .element(link)
    .toHaveAttribute('href', '/apps/rehab/Rehab/slots?node=slot-visit');
  await link.click();
  expect(navigate).toHaveBeenCalledTimes(1);
  await expect.element(field).toHaveValue('');
});
