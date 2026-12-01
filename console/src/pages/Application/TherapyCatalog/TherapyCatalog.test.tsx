import { App } from 'antd';
import { beforeEach, expect, it, vi } from 'vitest';
import { page, userEvent } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import TherapyCatalog from './index';
import type { Context, Rights, Treatment } from './service';

const remote = vi.hoisted(() => ({
  api: vi.fn(),
  mutate: vi.fn(),
  links: vi.fn(),
  propertiesApi: vi.fn(),
}));
vi.mock('@umijs/max', () => ({ request: vi.fn() }));
vi.mock('./service', async (original) => ({
  ...(await original<typeof import('./service')>()),
  ...remote,
}));

const fields = [
  'rehab_display_label',
  'rehab_treatment_code',
  'rehab_category_ref',
  'rehab_category',
  'rehab_short_name',
  'rehab_search_code',
  'rehab_project_kind',
  'rehab_assessment_template',
  'default_duration',
  'rehab_allow_outpatient',
  'rehab_allow_inpatient',
  'rehab_allow_bedside',
  'rehab_duration_min',
  'rehab_duration_max',
  'rehab_catalog_disabled',
  'description',
  'rehab_execution_mode',
  'rehab_booking_mode',
  'rehab_booking_limit',
  'rehab_booking_required',
  'rehab_gap_minutes',
  'rehab_requires_therapist',
  'rehab_therapist_count',
  'rehab_requires_equipment',
  'rehab_equipment_count',
  'rehab_equipment_mode',
  'rehab_room_buffer',
  'rehab_equipment_buffer',
  'rehab_departments',
  'rehab_order_items',
  'rehab_equipment_types',
  'rehab_is_package',
  'rehab_online_booking',
  'rehab_charge_on_execution',
];
const children = {
  rehab_departments: ['company', 'department', 'is_default'],
  rehab_order_items: ['order_item', 'item_name'],
  rehab_equipment_types: ['equipment_type', 'quantity'],
};
const baseline: Rights = {
  read_fields: fields,
  write_fields: fields,
  child_read_fields: children,
  child_write_fields: children,
  can_create: true,
  can_read_state: true,
  can_read_reference_prices: false,
  can_read_booking_rules: false,
  can_read_tasks: false,
  can_select_orders: true,
  can_read_categories: true,
  can_create_categories: true,
  can_select_categories: true,
  can_select_companies: true,
  can_select_departments: true,
  can_select_equipment_types: true,
  can_select_assessment_templates: true,
};
const balance: Treatment = {
  name: 'TT-001',
  modified: '2026-12-01 09:00:00',
  rehab_treatment_code: 'PT-001',
  rehab_display_label: '动态平衡训练',
  rehab_short_name: '平衡训练',
  rehab_search_code: 'DTPHXL',
  rehab_project_kind: 'Treatment',
  rehab_category: '运动治疗',
  rehab_category_ref: 'C-PT',
  category_label: '运动治疗',
  default_duration: 30,
  rehab_duration_min: 20,
  rehab_duration_max: 40,
  rehab_requires_therapist: 1,
  rehab_therapist_count: 1,
  rehab_requires_equipment: 0,
  rehab_booking_required: 1,
  rehab_booking_mode: 'Personnel',
  rehab_execution_mode: 'Serial',
  rehab_booking_limit: 1,
  rehab_gap_minutes: 5,
  rehab_allow_outpatient: 1,
  rehab_allow_inpatient: 1,
  rehab_allow_bedside: 0,
  rehab_order_items: [
    {
      _key: 'ord',
      name: 'ord',
      order_item: 'RX-01',
      item_name: '平衡功能训练',
    },
  ],
  rehab_departments: [
    {
      _key: 'dep',
      name: 'dep',
      department: '运动治疗室',
      company: '康复中心',
      is_default: 1,
    },
  ],
  rehab_equipment_types: [],
  enabled: true,
  can_edit: true,
};
const assessment: Treatment = {
  ...balance,
  name: 'TT-002',
  rehab_treatment_code: 'AS-002',
  rehab_display_label: '上肢功能评估',
  rehab_short_name: '上肢评估',
  rehab_search_code: 'SZGNPG',
  rehab_project_kind: 'Assessment',
  rehab_assessment_template: '上肢功能量表',
  rehab_category: '功能评估',
  category_label: '功能评估',
  rehab_category_ref: 'C-AS',
  default_duration: 20,
  enabled: false,
  rehab_catalog_disabled: 1,
};
const orderOptions = [
  {
    value: 'RX-01',
    item_name: '平衡功能训练',
    order_term: 'Long Term',
    default_sessions: 7,
  },
  {
    value: 'RX-02',
    item_name: '步态训练',
    order_term: 'Temporary',
    default_sessions: 1,
  },
  {
    value: 'RX-03',
    item_name: '运动功能评估',
    order_term: 'Temporary',
    default_sessions: 1,
  },
  {
    value: 'RX-04',
    item_name: '关节活动度训练',
    order_term: 'Long Term',
    default_sessions: 10,
  },
].map((option) => ({
  ...option,
  label: `${option.value} · ${option.item_name}`,
}));
const cases = [balance, assessment];
let existingLinks: Treatment['rehab_order_items'];
let hiddenLinks = false;
let failOrderSearch = false;
let rights: Rights;
let failListOnce = false;
beforeEach(() => {
  vi.resetAllMocks();
  rights = { ...baseline };
  failListOnce = false;
  existingLinks = balance.rehab_order_items;
  hiddenLinks = false;
  failOrderSearch = false;
  remote.api.mockImplementation(async (method, params = {}) => {
    if (method === 'get_options') return rights;
    if (method === 'get_treatment') {
      const item = cases.find((row) => row.name === params.name);
      if (!item) throw new Error('未知治疗项目');
      return {
        ...rights,
        item: { ...item, rehab_order_items: existingLinks },
        can_edit: rights.can_create,
        can_delete: false,
        native_disabled: false,
        hidden_links: hiddenLinks,
        definition: { schema_version: 1, attributes: {} },
      } satisfies Context;
    }
    if (method === 'get_treatments') {
      if (failListOnce) {
        failListOnce = false;
        throw new Error('目录读取失败');
      }
      const data = cases
        .filter(
          (row) =>
            (!params.keyword ||
              [
                row.rehab_display_label,
                row.rehab_search_code,
                row.rehab_treatment_code,
              ].some((value) => value?.includes(params.keyword))) &&
            (params.disabled == null ||
              Number(params.disabled) === Number(!row.enabled)) &&
            (!params.category || params.category === row.rehab_category_ref) &&
            (!params.project_kind ||
              params.project_kind === row.rehab_project_kind) &&
            (!params.care_setting ||
              (params.care_setting === 'Outpatient' &&
                row.rehab_allow_outpatient)) &&
            (!params.department ||
              row.rehab_departments?.some(
                (entry) => entry.department === params.department,
              )),
        )
        .map((row) => ({ ...row, can_edit: rights.can_create }));
      return { data, total: data.length, success: true };
    }
    throw new Error(`Unexpected method ${method}`);
  });
  remote.links.mockImplementation(async (field, keyword = '') => {
    if (field === 'order_item') {
      if (failOrderSearch) {
        failOrderSearch = false;
        throw new Error('医嘱项目查询失败');
      }
      return orderOptions.filter((option) => option.label.includes(keyword));
    }
    if (field === 'rehab_category_ref')
      return [
        { value: 'C-PT', label: '运动治疗' },
        { value: 'C-AS', label: '功能评估' },
      ];
    if (field === 'department')
      return [{ value: '运动治疗室', label: '运动治疗室' }];
    if (field === 'rehab_assessment_template')
      return [{ value: '评估表-A', label: '平衡评估表' }];
    return [];
  });
  remote.mutate.mockResolvedValue({ name: balance.name });
});
const drawer = page.getByRole('dialog');
const newButton = page.getByRole('button', { name: '新增治疗项目' });
const getProject = () =>
  page.getByRole('button', { name: '动态平衡训练', exact: true });
const save = drawer.getByRole('button', { name: '保存治疗项目' });
const tab = (name: string) => drawer.getByRole('tab', { name, exact: true });
function lastQuery() {
  return remote.api.mock.calls
    .filter(([method]) => method === 'get_treatments')
    .at(-1)?.[1];
}
async function mount(width = 1440) {
  await page.viewport(width, 900);
  await render(
    <App>
      <TherapyCatalog />
    </App>,
  );
}
it('looks up a project by pinyin, filters categories and status, and clears the directory filters', async () => {
  await mount();
  await expect.element(getProject()).toBeVisible();
  await page.getByRole('textbox', { name: '搜索治疗项目' }).fill('SZGNPG');
  await expect.poll(() => lastQuery()?.keyword).toBe('SZGNPG');
  await expect
    .element(page.getByRole('button', { name: '上肢功能评估' }))
    .toBeVisible();
  await page.getByRole('button', { name: '清除筛选' }).click();
  await expect.element(getProject()).toBeVisible();
  await page.getByRole('combobox', { name: '治疗分类' }).click();
  await page.getByText('运动治疗', { exact: true }).last().click();
  await expect.poll(() => lastQuery()?.category).toBe('C-PT');
  for (const [name, label, key, value] of [
    ['执行科室', '运动治疗室', 'department', '运动治疗室'],
    ['项目性质', '治疗', 'project_kind', 'Treatment'],
    ['适用场景', '门诊', 'care_setting', 'Outpatient'],
  ]) {
    await page.getByRole('combobox', { name }).click();
    await page.getByText(label, { exact: true }).last().click();
    await expect.poll(() => lastQuery()?.[key]).toBe(value);
  }
  await page.getByText('停用', { exact: true }).first().click();
  await expect.poll(() => Number(lastQuery()?.disabled)).toBe(1);
  await expect
    .element(page.getByText('未找到符合条件的治疗项目'))
    .toBeVisible();
  await page.getByRole('button', { name: '清除筛选' }).click();
  await expect.element(getProject()).toBeVisible();
  expect(lastQuery()?.disabled).toBeUndefined();
});
it('returns to the invalid tab and saves a new treatment with catalog defaults', async () => {
  await mount();
  await newButton.click();
  await tab('执行与预约属性').click();
  await save.click();
  await expect
    .element(tab('基本信息'))
    .toHaveAttribute('aria-selected', 'true');
  expect(remote.mutate).not.toHaveBeenCalled();
  await drawer.getByRole('textbox', { name: '治疗项目编码' }).fill('PT-030');
  await drawer
    .getByRole('textbox', { name: '治疗项目名称' })
    .fill('步态协调训练');
  await tab('资源配置').click();
  await save.click();
  await expect
    .poll(() => remote.mutate.mock.lastCall?.[1])
    .toMatchObject({
      values: {
        rehab_treatment_code: 'PT-030',
        rehab_display_label: '步态协调训练',
        default_duration: 30,
        rehab_project_kind: 'Treatment',
        rehab_requires_therapist: 1,
        rehab_booking_required: 1,
        rehab_execution_mode: 'Serial',
        rehab_booking_mode: 'Personnel',
      },
    });
  expect(remote.mutate.mock.lastCall?.[0]).toBe('save_treatment');
  expect(remote.mutate.mock.lastCall?.[1].values).not.toHaveProperty(
    'rehab_order_items',
  );
});
it('updates only the edited field without replacing linked orders or resources', async () => {
  await mount();
  await expect.element(getProject()).toBeVisible();
  await page
    .getByRole('button', { name: /编\s*辑/ })
    .first()
    .click();
  await expect
    .element(drawer.getByRole('textbox', { name: '治疗项目编码' }))
    .toBeDisabled();

  await drawer
    .getByRole('textbox', { name: '治疗项目名称' })
    .fill('动态平衡进阶训练');
  await tab('关联医嘱项目').click();
  expect(remote.mutate).not.toHaveBeenCalled();
  await save.click();
  await expect
    .poll(() => remote.mutate.mock.lastCall)
    .toEqual([
      'save_treatment',
      {
        name: balance.name,
        modified: balance.modified,
        values: { rehab_display_label: '动态平衡进阶训练' },
      },
    ]);
});
it('renders the mobile catalog and hides controls and fields outside the role’s scope', async () => {
  rights = {
    ...baseline,
    read_fields: ['rehab_display_label', 'default_duration'],
    write_fields: [],
    can_create: false,
    can_read_state: false,
    can_read_categories: false,
    can_select_categories: false,
    can_select_departments: false,
    child_read_fields: {},
    child_write_fields: {},
  };
  await mount(390);
  await expect.element(getProject()).toBeVisible();
  expect(newButton.elements()).toHaveLength(0);
  expect(
    page.getByRole('button', { name: '分类管理' }).elements(),
  ).toHaveLength(0);
  expect(page.getByRole('button', { name: /编\s*辑/ }).elements()).toHaveLength(
    0,
  );
  expect(
    page.getByRole('combobox', { name: '治疗分类' }).elements(),
  ).toHaveLength(0);
  expect(page.getByText('DTPHXL', { exact: true }).elements()).toHaveLength(0);
  expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(
    window.innerWidth + 1,
  );
  await getProject().click();
  await expect
    .element(drawer.getByRole('textbox', { name: '治疗项目名称' }))
    .toBeDisabled();
  expect(save.elements()).toHaveLength(0);
  expect(tab('关联医嘱项目').elements()).toHaveLength(0);
  expect(tab('资源配置').elements()).toHaveLength(0);
  expect(
    drawer.getByRole('textbox', { name: '治疗项目编码' }).elements(),
  ).toHaveLength(0);
  await expect
    .poll(() => drawer.element().getBoundingClientRect().right)
    .toBeLessThanOrEqual(window.innerWidth + 1);
});
it('can retry a directory query without leaving the catalog', async () => {
  failListOnce = true;
  await mount();
  await page.getByRole('button', { name: '重新查询' }).click();
  await expect.element(getProject()).toBeVisible();
  expect(
    remote.api.mock.calls.filter(([method]) => method === 'get_options'),
  ).toHaveLength(1);
});

it('keeps a changed draft when the user chooses to continue editing', async () => {
  await mount();
  await newButton.click();
  await drawer
    .getByRole('textbox', { name: '治疗项目名称' })
    .fill('手功能训练');
  await drawer.getByRole('button', { name: /取\s*消/ }).click();
  await expect
    .element(page.getByRole('button', { name: '继续编辑' }))
    .toBeVisible();
  await page.getByRole('button', { name: '继续编辑' }).click();
  await expect.poll(() => drawer.elements().length).toBe(1);
  await expect
    .element(drawer.getByRole('textbox', { name: '治疗项目名称' }))
    .toHaveValue('手功能训练');
  expect(remote.mutate).not.toHaveBeenCalled();
});

it('keeps linked orders and resource requirements accessible on a phone', async () => {
  await mount(390);
  await expect.element(getProject()).toBeVisible();
  const row = page.getByRole('row').filter({ has: getProject() });
  await row.getByText('执行与关联', { exact: true }).click();
  await expect
    .element(row.getByText('运动治疗室', { exact: false }))
    .toBeVisible();
  expect(row.element().getBoundingClientRect().right).toBeLessThanOrEqual(
    window.innerWidth + 1,
  );
});

const availableOrders = drawer.getByRole('region', { name: '可选医嘱项目' });
const selectedOrders = drawer.getByRole('region', { name: '已关联医嘱项目' });
const searchOrders = availableOrders.getByRole('textbox', {
  name: '搜索医嘱项目',
});
async function editOrderLinks() {
  await mount();
  await page
    .getByRole('button', { name: /编\s*辑/ })
    .first()
    .click();
  await tab('关联医嘱项目').click();
}

it('searches order candidates, prevents duplicates and saves selected codes in order from the basic tab', async () => {
  await mount();
  await newButton.click();
  await drawer.getByRole('textbox', { name: '治疗项目编码' }).fill('PT-031');
  await drawer
    .getByRole('textbox', { name: '治疗项目名称' })
    .fill('综合运动功能训练');
  await tab('关联医嘱项目').click();
  await expect
    .element(drawer.getByText('综合运动功能训练', { exact: true }))
    .toBeVisible();
  await searchOrders.fill('平衡');
  await userEvent.keyboard('{Enter}');
  await expect
    .poll(() =>
      remote.links.mock.calls.some(
        ([field, keyword]) => field === 'order_item' && keyword === '平衡',
      ),
    )
    .toBe(true);
  await availableOrders
    .getByRole('button', { name: '添加 平衡功能训练' })
    .click();
  await expect
    .element(
      availableOrders.getByRole('button', { name: '已关联 平衡功能训练' }),
    )
    .toBeDisabled();
  await searchOrders.fill('RX-02');
  await availableOrders.getByRole('button', { name: '添加 步态训练' }).click();
  await searchOrders.fill('');
  await expect
    .element(availableOrders.getByRole('button', { name: '添加 运动功能评估' }))
    .toBeVisible();
  await expect
    .element(selectedOrders.getByText('平衡功能训练', { exact: true }))
    .toBeVisible();
  await expect
    .element(selectedOrders.getByText('步态训练', { exact: true }))
    .toBeVisible();
  await expect.element(tab('关联医嘱项目')).toHaveTextContent('关联医嘱项目2');
  expect(remote.mutate).not.toHaveBeenCalled();
  await tab('基本信息').click();
  await expect
    .element(drawer.getByRole('textbox', { name: '治疗项目编码' }))
    .toHaveValue('PT-031');
  await tab('关联医嘱项目').click();
  await expect
    .element(selectedOrders.getByText('平衡功能训练', { exact: true }))
    .toBeVisible();
  await expect.element(tab('关联医嘱项目')).toHaveTextContent('关联医嘱项目2');
  await tab('基本信息').click();
  await save.click();
  await expect
    .poll(() => remote.mutate.mock.lastCall?.[1].values.rehab_order_items)
    .toEqual([{ order_item: 'RX-01' }, { order_item: 'RX-02' }]);
});

it('replaces and removes saved links without losing their identities or overwriting unrelated resources', async () => {
  existingLinks = [
    ...(balance.rehab_order_items || []),
    { _key: 'ord2', name: 'ord2', order_item: 'RX-02', item_name: '步态训练' },
  ];
  await editOrderLinks();
  await selectedOrders
    .getByRole('button', { name: '更换 平衡功能训练' })
    .click();
  await availableOrders
    .getByRole('button', { name: '替换为 运动功能评估' })
    .click();
  await selectedOrders.getByRole('button', { name: '移除 步态训练' }).click();
  await availableOrders.getByRole('button', { name: '添加 步态训练' }).click();
  await save.click();
  await expect
    .poll(() => remote.mutate.mock.lastCall?.[1])
    .toEqual({
      name: balance.name,
      modified: balance.modified,
      values: {
        rehab_order_items: [
          { name: 'ord', order_item: 'RX-03' },
          { name: 'ord2', order_item: 'RX-02' },
        ],
      },
    });
});

it('adds only displayed unlinked orders as a batch and keeps selected-list searches out of the saved payload', async () => {
  await editOrderLinks();
  await availableOrders.getByRole('switch', { name: '仅看未关联' }).click();
  await searchOrders.fill('训练');
  const addBatch = availableOrders.getByRole('button', {
    name: '批量添加 2 项',
  });
  await expect.element(addBatch).toBeEnabled();
  expect(
    availableOrders.getByText('平衡功能训练', { exact: true }).elements(),
  ).toHaveLength(0);
  await addBatch.click();
  await expect.element(tab('关联医嘱项目')).toHaveTextContent('关联医嘱项目3');
  const searchSelected = selectedOrders.getByRole('textbox', {
    name: '搜索已关联医嘱',
  });
  await searchSelected.fill('RX-04');
  await expect
    .element(selectedOrders.getByText('关节活动度训练', { exact: true }))
    .toBeVisible();
  expect(
    selectedOrders.getByText('步态训练', { exact: true }).elements(),
  ).toHaveLength(0);
  expect(remote.mutate).not.toHaveBeenCalled();
  await save.click();
  await expect
    .poll(() => remote.mutate.mock.lastCall?.[1])
    .toEqual({
      name: balance.name,
      modified: balance.modified,
      values: {
        rehab_order_items: [
          { name: 'ord', order_item: 'RX-01' },
          { order_item: 'RX-02' },
          { order_item: 'RX-04' },
        ],
      },
    });
});

it('can remove the last mapping without deleting the order item', async () => {
  await editOrderLinks();
  await selectedOrders
    .getByRole('button', { name: '移除 平衡功能训练' })
    .click();
  expect(remote.mutate).not.toHaveBeenCalled();
  await save.click();
  await expect
    .poll(() => remote.mutate.mock.lastCall)
    .toEqual([
      'save_treatment',
      {
        name: balance.name,
        modified: balance.modified,
        values: { rehab_order_items: [] },
      },
    ]);
});

it.each(['hidden links', 'no lookup permission', 'no child write permission'])(
  'keeps order links read-only and preserves them on save (%s)',
  async (restriction) => {
    hiddenLinks = restriction === 'hidden links';
    if (restriction === 'no lookup permission')
      rights.can_select_orders = false;
    if (restriction === 'no child write permission') {
      rights.child_write_fields = { ...children, rehab_order_items: [] };
    }
    await editOrderLinks();
    await expect
      .element(selectedOrders.getByText('平衡功能训练', { exact: true }))
      .toBeVisible();
    expect(searchOrders.elements()).toHaveLength(0);
    expect(
      selectedOrders.getByRole('button', { name: /移除|更换/ }).elements(),
    ).toHaveLength(0);
    expect(
      remote.links.mock.calls.filter(([field]) => field === 'order_item'),
    ).toHaveLength(0);
    await tab('基本信息').click();
    await drawer
      .getByRole('textbox', { name: '治疗项目名称' })
      .fill('平衡进阶训练');
    await save.click();
    await expect
      .poll(() => remote.mutate.mock.lastCall?.[1])
      .toEqual({
        name: balance.name,
        modified: balance.modified,
        values: { rehab_display_label: '平衡进阶训练' },
      });
  },
);

it('recovers a failed candidate search and fits both order panels on a phone', async () => {
  await mount(390);
  await newButton.click();
  await drawer
    .getByRole('textbox', { name: '治疗项目名称' })
    .fill('步态协调训练');
  await expect
    .poll(() => Math.round(drawer.element().getBoundingClientRect().left))
    .toBe(0);
  await tab('关联医嘱项目').click();

  await expect
    .element(availableOrders.getByRole('button', { name: '添加 步态训练' }))
    .toBeVisible();
  failOrderSearch = true;
  await searchOrders.fill('步态');
  await availableOrders.getByRole('button', { name: '重新查询' }).click();
  await availableOrders.getByRole('button', { name: '添加 步态训练' }).click();
  const selectPane = drawer.getByText('关联清单 1', { exact: true });
  await selectPane.click();
  await expect
    .element(selectedOrders.getByText('步态训练', { exact: true }))
    .toBeVisible();
  function expectFits(region: typeof selectedOrders) {
    const bounds = region.element().getBoundingClientRect();
    expect(bounds.width).toBeGreaterThan(200);
    expect(bounds.right).toBeLessThanOrEqual(window.innerWidth + 1);
    expect(bounds.left).toBeGreaterThanOrEqual(0);
    expect(region.element().scrollWidth).toBeLessThanOrEqual(
      Math.ceil(bounds.width) + 1,
    );
  }
  expectFits(selectedOrders);
  await selectedOrders.getByRole('button', { name: '更换 步态训练' }).click();
  await expect
    .element(drawer.getByRole('radio', { name: '候选目录' }))
    .toBeChecked();
  await expect
    .element(
      availableOrders.getByRole('button', { name: '替换为 运动功能评估' }),
    )
    .toBeVisible();
  expectFits(availableOrders);
});
