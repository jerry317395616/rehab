import { expect, it } from 'vitest';
import type {
  ApplicationMenuItem,
  ApplicationModule,
} from '@/services/rehab/apps';
import { navigationEntries } from '../navigation';
import { intakeNavigation, intakeTab, intakeTitle } from './navigation';

const visits = {
  id: 'v',
  title: '患者就诊',
  target: { type: 'Report', name: 'Rehab Patient Visits' },
};
const profile = {
  id: 'p',
  title: '患者注册',
  target: { type: 'Report', name: 'Rehab Patient Registration' },
};
const doctor = {
  id: 'd',
  title: '医生工作站',
  target: { type: 'Report', name: 'Rehab Doctor Workstation' },
};

// The server returns targets on module.items, while navigation leaves only carry IDs.
function moduleWith(items: ApplicationMenuItem[]): ApplicationModule {
  return {
    name: 'Rehab',
    title: '康复',
    items,
    navigation: [
      {
        type: 'section',
        key: 'clinic',
        title: '患者与临床',
        icon: null,
        indent: true,
        collapsible: true,
        show_arrow: true,
        keep_closed: false,
        children: items.map(({ id, title }) => ({
          type: 'item',
          key: `node-${id}`,
          id,
          title,
          icon: null,
        })),
      },
    ],
  };
}

it('combines authorized entries under their existing section and keeps both bookmark IDs', () => {
  const menu = intakeNavigation(moduleWith([profile, visits, doctor]));
  expect(
    navigationEntries(menu).map(({ item, parents }) => [
      item.title,
      item.id,
      item.key,
      parents[0]?.key,
    ]),
  ).toEqual([
    [intakeTitle, 'v', 'node-v', 'clinic'],
    ['医生工作站', 'd', 'node-d', 'clinic'],
  ]);
  expect(menu.items.map(intakeTab)).toEqual(['profiles', 'visits', undefined]);
});

it.each([profile, visits])(
  'a single authorized entry keeps its own route ($id)',
  (item) => {
    const module = moduleWith([item]);
    expect(
      navigationEntries(intakeNavigation(module)).map(
        ({ item: entry }) => entry.id,
      ),
    ).toEqual([item.id]);
    expect(intakeNavigation(module).items).toEqual([item]);
  },
);

it('does not create an intake entry for accounts without either target', () => {
  const module = moduleWith([doctor]);
  expect(intakeNavigation(module)).toBe(module);
});
