import { App } from 'antd';
import { beforeEach, expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import Devices from '../EquipmentCatalog';
import InspectionEditor from '../EquipmentCatalog/InspectionEditor';
import InspectionPlans from '../EquipmentCatalog/InspectionPlans';
import Records from '../EquipmentCatalog/InspectionRecords';
import Types from '../EquipmentCatalog/TypeList';
import RosterSlots from '../RosterSlots';
import StaffProjects from '../StaffProjects';
import TherapyTeams from '../TherapyTeams';
import TreatmentDispatch from '../TreatmentDispatch';
import DispatchChange from '../TreatmentDispatch/ChangeModal';
import TreatmentResources from '../TreatmentResources';
import RosterPlans from './index';

const server = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('@umijs/max', () => ({ request: vi.fn(), history: { push: vi.fn() } }));
vi.mock('../ChargeCatalog/service', async (original) => ({
  ...(await original<typeof import('../ChargeCatalog/service')>()),
  ...server,
}));
const options = {
  companies: [{ label: '示例医院', value: 'ORG' }],
  departments: [],
  starts_on: '2026-12-01',
  ends_on: '2026-12-07',
  read_fields: ['enabled', 'resource_name', 'result'],
  link_fields: [],
  write_fields: [],
  plan_fields: [],
  site_timezone: 'Asia/Shanghai',
  timezone: 'Asia/Shanghai',
  can_create: false,
  can_read_holds: true,
};
const empty = { data: [], success: true, total: 0, read_fields: ['result'] };
const team = {
  name: 'TEAM-01',
  team_name: '运动治疗一组',
  company: 'ORG',
  department: '康复科',
  enabled: 1,
  members: [],
  can_edit: false,
};
beforeEach(async () => {
  await page.viewport(1320, 860);
  server.get.mockReset();
  server.post.mockReset();
  server.get.mockImplementation(async (_module, method) => {
    if (method === 'get_options') return options;
    if (['search_options', 'references', 'search_devices'].includes(method))
      return [];
    return empty;
  });
});
it.each([
  {
    page: <RosterPlans />,
    title: '排班规则目录',
    module: 'roster_console',
    method: 'get_plans',
  },
  {
    page: <RosterSlots />,
    title: '人员班次',
    module: 'roster_detail_console',
    method: 'get_slots',
  },
  {
    page: <TreatmentDispatch />,
    title: '分派队列',
    module: 'dispatch_console',
    method: 'get_orders',
  },
  {
    page: <StaffProjects />,
    title: '人员项目范围',
    module: 'staff_project_console',
    method: 'get_profiles',
  },
  {
    page: <TherapyTeams />,
    title: '治疗组目录',
    module: 'team_console',
    method: 'get_teams',
  },
  {
    page: <TreatmentResources />,
    title: '场地目录',
    module: 'resource_console',
    method: 'list_rooms',
  },
  {
    page: <Devices />,
    title: '设备目录',
    module: 'equipment_console',
    method: 'get_devices',
  },
  {
    page: <Types />,
    title: '设备类型目录',
    module: 'equipment_console',
    method: 'get_types',
  },
  {
    page: <InspectionPlans />,
    title: '巡检计划清单',
    module: 'inspection_console',
    method: 'get_plans',
  },
  {
    page: <Records />,
    title: '巡检结果',
    module: 'inspection_console',
    method: 'get_inspections',
  },
])(
  'opens $title with its original server query and read-only controls',
  async (entry) => {
    await render(<App>{entry.page}</App>);
    await expect
      .element(page.getByRole('heading', { name: entry.title }))
      .toBeVisible();
    await expect
      .poll(() =>
        server.get.mock.calls.some(
          ([m, f]) => m === entry.module && f === entry.method,
        ),
      )
      .toBe(true);
    expect(
      page.getByRole('button', { name: /新增|新建|配置人员项目/ }).elements(),
    ).toHaveLength(0);
  },
);
it.each([false, true])(
  'loads the dispatch staff selector only with directory access (%s)',
  async (canFilter) => {
    server.get.mockImplementation(async (_module, method) => {
      if (method === 'get_options')
        return { ...options, can_filter_therapist: canFilter };
      return method === 'references' ? [] : empty;
    });
    await render(
      <App>
        <TreatmentDispatch />
      </App>,
    );
    await expect
      .element(page.getByRole('heading', { name: '分派队列' }))
      .toBeVisible();
    const requestKinds = () =>
      server.get.mock.calls
        .filter(([, method]) => method === 'references')
        .map(([, , p]) => p.kind);
    await expect
      .poll(() =>
        server.get.mock.calls.some(([, method]) => method === 'get_orders'),
      )
      .toBe(true);
    const expand = page.getByText(/^(展开|Expand)$/);
    if (expand.elements().length) await expand.first().click();
    if (canFilter) {
      await expect
        .element(page.getByRole('combobox', { name: /^责任治疗师/ }))
        .toBeVisible();
    } else {
      await expect
        .element(page.getByRole('combobox', { name: /^责任治疗师/ }))
        .not.toBeInTheDocument();
      expect(requestKinds()).not.toContain('person');
    }
  },
);
it('filters therapist groups on the server, renders labeled mobile rows and opens a read-only detail', async () => {
  await page.viewport(390, 844);
  server.get.mockImplementation(async (_m, method) => {
    if (method === 'get_options') return options;
    if (method === 'medical_options') return [];
    if (method === 'get_team') return team;
    return { data: [team], total: 1, success: true };
  });
  await render(
    <App>
      <TherapyTeams />
    </App>,
  );
  const identity = page.getByRole('button', { name: team.team_name });
  await expect.element(identity).toBeVisible();
  await page
    .getByRole('radiogroup', { name: '筛选启停状态' })
    .getByText('启用', { exact: true })
    .click();
  await expect
    .poll(() =>
      server.get.mock.calls.some(
        ([, method, params]) =>
          method === 'get_teams' && params.enabled === '1',
      ),
    )
    .toBe(true);
  const row = identity.element().closest('tr');
  if (!row) throw new Error('Missing team row');
  await expect.poll(() => getComputedStyle(row).display).toBe('grid');
  const identityCell = row.querySelector('td[data-field="治疗组名称"]');
  if (!identityCell) throw new Error('Missing mobile column label');
  expect(getComputedStyle(identityCell, '::before').content).not.toBe('none');
  expect(row.getBoundingClientRect().right).toBeLessThanOrEqual(391);
  expect(row.querySelectorAll('[data-field]').length).toBeGreaterThan(4);
  await identity.click();
  await expect
    .element(page.getByRole('dialog').getByText('治疗组归属与负责人'))
    .toBeVisible();
  await expect
    .element(
      page.getByRole('dialog').getByRole('textbox', { name: '治疗组名称' }),
    )
    .toBeDisabled();
  expect(server.post).not.toHaveBeenCalled();
});
it.each([1440, 390])(
  'reveals invalid roster identity fields from its weekly tab at %ipx',
  async (width) => {
    await page.viewport(width, 900);
    server.get.mockImplementation(async (_m, method) =>
      method === 'get_options'
        ? { ...options, can_create: true }
        : method === 'get_plans'
          ? empty
          : [],
    );
    await render(
      <App>
        <RosterPlans />
      </App>,
    );
    await page.getByRole('button', { name: /新增排班计划/ }).click();
    const drawer = page.getByRole('dialog');
    await expect.element(drawer.getByText('计划归属与有效期')).toBeVisible();
    const title = drawer.getByRole('textbox', { name: '计划名称' });
    await title.fill('周排班');
    await drawer.getByRole('tab', { name: /每周班次/ }).click();
    await drawer.getByRole('button', { name: '保存计划' }).click();
    await expect
      .element(drawer.getByRole('tab', { name: '基本信息' }))
      .toHaveAttribute('aria-selected', 'true');
    await expect.element(title).toHaveValue('周排班');
    expect(drawer.element().getBoundingClientRect().width).toBeLessThanOrEqual(
      width + 1,
    );
    expect(drawer.element().scrollWidth).toBeLessThanOrEqual(width + 1);
    expect(server.post).not.toHaveBeenCalled();
  },
);
it('keeps inspection entries separate and counts only answered items', async () => {
  server.get.mockImplementation(async () => ({
    plan: { name: 'P1', plan_title: '设备日检' },
    schema: [
      { key: 'a', label: '供电' },
      { key: 'b', label: '制动' },
    ],
    can_inspect: true,
    timezone: 'Asia/Shanghai',
    now: '2026-12-01 08:30:00',
  }));
  await render(
    <App>
      <InspectionEditor name="P1" onClose={() => {}} onSaved={() => {}} />
    </App>,
  );
  await expect.element(page.getByText('已填写 0 / 2 项检查结果')).toBeVisible();
  await page.getByRole('radio', { name: '合格', exact: true }).first().click();
  await expect.element(page.getByText('已填写 1 / 2 项检查结果')).toBeVisible();
  expect(server.post).not.toHaveBeenCalled();
});
it('saves a device type using only writable fields', async () => {
  server.get.mockResolvedValue({
    ...empty,
    can_create: true,
    write_fields: ['equipment_type_name'],
    read_fields: ['equipment_type_name'],
  });
  server.post.mockResolvedValue({});
  await render(
    <App>
      <Types />
    </App>,
  );
  await page.getByRole('button', { name: /新增设备类型/ }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('textbox').fill('平衡训练类');
  expect(dialog.getByText('说明', { exact: true }).elements()).toHaveLength(0);
  await dialog.getByRole('button', { name: '保存设备类型' }).click();
  await expect
    .poll(() => server.post.mock.calls)
    .toEqual([
      [
        'equipment_console',
        'save_type',
        {
          name: undefined,
          modified: undefined,
          values: { equipment_type_name: '平衡训练类' },
        },
      ],
    ]);
});
it('requires an up-to-date dispatch preview before confirming', async () => {
  const row = {
    name: 'ORD-01',
    modified: 'v1',
    patient: 'P1',
    patient_name: '示例患者',
    company: 'ORG',
    clinical_department: '康复科',
    care_setting: 'Outpatient',
    therapy_type: '平衡训练',
    status: 'Authorized',
    frequency: '1',
    starts_on: '2026-12-01',
    dispatch_status: 'Assigned',
    responsibility: '张老师',
    team_label: '一组',
    assignment_token: 'assignment-v1',
    counts: { planned: 1, used: 0, completed: 0, reserved: 0, remaining: 1 },
    can_assign: false,
    can_clear: true,
    can_enqueue: false,
    can_withdraw: false,
    can_book: false,
  };
  const saved = vi.fn();
  server.post.mockImplementation(async (_app, method) =>
    method === 'preview_change'
      ? {
          token: 'checked',
          before: row,
          after: { responsibility: '待分派' },
          can_confirm: true,
          warnings: [],
        }
      : {},
  );
  await render(
    <App>
      <DispatchChange
        row={row}
        action="clear"
        options={{
          companies: [],
          departments: [],
          timezone: 'Asia/Shanghai',
          site_now: '2026-12-01 08:00:00',
          can_write: true,
        }}
        onClose={() => {}}
        onSaved={saved}
      />
    </App>,
  );
  const dialog = page.getByRole('dialog');
  const confirm = dialog.getByRole('button', { name: '确认变更' });
  const reason = dialog.getByRole('textbox');
  await expect.element(confirm).toBeDisabled();
  await reason.fill('调整负责小组');
  await dialog.getByRole('button', { name: '预览变更' }).click();
  await expect.element(confirm).toBeEnabled();
  expect(server.post).toHaveBeenLastCalledWith(
    'dispatch_console',
    'preview_change',
    expect.objectContaining({
      name: 'ORD-01',
      reason: '调整负责小组',
      action: 'clear',
      assignment_token: 'assignment-v1',
    }),
  );
  await reason.fill('更换负责小组');
  await expect.element(confirm).toBeDisabled();
  await dialog.getByRole('button', { name: '预览变更' }).click();
  await confirm.click();
  expect(server.post).toHaveBeenLastCalledWith(
    'dispatch_console',
    'confirm_change',
    { token: 'checked' },
  );
  expect(saved).toHaveBeenCalledOnce();
});
