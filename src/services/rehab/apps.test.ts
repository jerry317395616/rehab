import { describe, expect, it, vi } from 'vitest';
vi.mock('@umijs/max', () => ({ request: vi.fn() }));
import { filterApplications, safeApplicationPath } from './apps';

const apps = [
  { name: 'hrms', title: 'Frappe HR', route: '/desk/hr-setup' },
  { name: 'rehab', title: '康复系统', route: '/desk/rehab-home' },
];

describe('registered application navigation', () => {
  it('preserves same-origin app entry paths including queries and fragments', () => {
    expect(safeApplicationPath('/desk/hr-setup?view=team#people')).toBe('/desk/hr-setup?view=team#people');
  });
  it.each([undefined, null, '', 'javascript:alert(1)', 'https://outside.test/apps', '//outside.test',
    '/\\outside.test', '/%2f%2foutside.test', '/desk\n'])('rejects unsafe or missing entry %s', value => {
    expect(safeApplicationPath(value)).toBeUndefined();
  });
  it('searches only the applications supplied for the current user', () => {
    expect(filterApplications(apps, ' FRAPPE ')).toEqual([apps[0]]);
    expect(filterApplications(apps, '康复')).toEqual([apps[1]]);
    expect(filterApplications(apps, 'ERPNext')).toEqual([]);
    expect(filterApplications([], '')).toEqual([]);
    expect(apps).toHaveLength(2);
  });
});
