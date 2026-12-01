import { App } from 'antd';
import { beforeEach, expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import ChargeInvoice from './ChargeCatalog/ChargeInvoice';
import PriceManager from './ChargeCatalog/PriceManager';
import SchemeList from './ChargeCatalog/SchemeList';
import MedicalMappings from './DepartmentList/MedicalMappings';
import MedicalDepartments from './MedicalDepartments';
import MedicalTemplates from './MedicalTemplates';
import CategoryDirectory from './MedicalTemplates/CategoryDirectory';
import ScaleBank from './ScaleBank';

const request = vi.hoisted(() => vi.fn());
vi.mock('@umijs/max', () => ({
  request,
  useLocation: () => ({ search: '', pathname: '/' }),
  history: { push: vi.fn() },
}));
const company = '机构甲';
const templateOptions = {
  companies: [{ label: company, value: company }],
  departments: [],
  categories: [
    {
      name: 'c1',
      category_title: '门诊文书',
      company,
      enabled: 1,
      modified: '1',
    },
    {
      name: 'c2',
      parent_category: 'c1',
      category_title: '治疗计划',
      company,
      enabled: 1,
      modified: '2',
    },
  ],
  placeholders: {},
  writer_ready: true,
  can_manage_categories: true,
};
const medicalRights = {
  can_create: true,
  can_edit: true,
  read_fields: ['department', 'rehab_disabled'],
  write_fields: ['department'],
};
const queue = {
  name: 'TR-01',
  patient_name: '示例患者',
  therapy_type: '物理治疗',
  company,
  practitioner_name: '治疗师',
  start_date: '2026-12-01',
  start_time: '11:00:00.123456',
  invoice: 'INV-1',
  state: 'Draft',
  settlement: 'Draft',
  can_review: false,
};
beforeEach(async () => {
  await page.viewport(1280, 820);
  request
    .mockReset()
    .mockImplementation(
      async (url: string, options: { params?: Record<string, unknown> }) => {
        const action = url.split('.').pop();
        let message: unknown;
        switch (action) {
          case 'options':
            message = templateOptions;
            break;
          case 'directory':
            message = { rows: [], total: 0 };
            break;
          case 'get_entries':
            message = {
              ...medicalRights,
              success: true,
              data: [
                {
                  name: '康复一科',
                  rehab_disabled: 0,
                  can_edit: true,
                  can_state: true,
                  modified: '2026-12-01',
                },
              ],
              total: 1,
            };
            break;
          case 'get_catalog':
            message = { data: [], total: 0, can_author: true, can_new: true };
            break;
          case 'get_editor':
            message = {
              values: {
                title: '',
                description: '',
                source_reference: '',
                items: [],
                reviewer: '',
              },
              reviewers: [],
            };
            break;
          case 'get_mappings':
            message = {
              data: [],
              total: 0,
              success: true,
              company,
              organization_active: true,
              company_configured: false,
              can_create: true,
            };
            break;
          case 'search_organizations':
            message = [{ label: '组织一部', value: 'ORG-1' }];
            break;
          case 'search_medical_departments':
            message = [{ label: '康复一科', value: 'MED-1' }];
            break;
          case 'save_mapping':
            message = { name: 'MAP-1' };
            break;
          case 'get_prices':
            message = {
              success: true,
              total: 1,
              data: [
                {
                  name: 'PRICE-1',
                  price_list: '售价 A',
                  uom: '次',
                  currency: 'CNY',
                  price_list_rate: 0,
                  valid_from: '2026-12-01',
                  can_change: true,
                  can_edit: false,
                },
              ],
            };
            break;
          case 'get_schemes':
            message = { data: [], total: 0, success: true, can_create: true };
            break;
          case 'get_queue':
            message = {
              data: options.params?.view === 'Billed' ? [queue] : [],
              total: options.params?.view === 'Billed' ? 1 : 0,
              success: true,
            };
            break;
          case 'search_scheme_options':
            message = [{ value: 'RX-01', label: 'RX-01' }];
            break;
          case 'detail':
            message = {
              invoice: {
                name: 'INV-1',
                docstatus: 0,
                total: '68.00',
                currency: 'CNY',
              },
              actions: ['submit'],
              refund_sources: [],
              offset_sources: [],
              modes: [],
              credits: [],
              payments: [],
              items: [],
              history: [],
            };
            break;
          default:
            throw new Error(`Unexpected test request: ${url}`);
        }
        return { message };
      },
    );
});

it('filters clinical templates at the server and opens a grouped draft form', async () => {
  await render(
    <App>
      <MedicalTemplates />
    </App>,
  );
  await page.getByRole('tab', { name: '待审核' }).click();
  await vi.waitFor(() =>
    expect(request).toHaveBeenCalledWith(
      expect.stringContaining('medical_templates.directory'),
      expect.objectContaining({
        params: expect.objectContaining({ status: 'In Review' }),
      }),
    ),
  );
  await page.getByRole('button', { name: '新增模板' }).click();
  const editor = page.getByRole('dialog');
  await expect
    .element(editor.getByText('模板归属', { exact: true }))
    .toBeVisible();
  await expect
    .element(editor.getByText('正文与预览', { exact: true }))
    .toBeVisible();
  await editor.getByRole('textbox', { name: /模板名称/ }).fill('治疗小结');
  await expect
    .element(editor.getByRole('button', { name: '用 Writer 编辑正文' }))
    .toBeDisabled();
});

it('folds and expands category branches on a phone and retains the parent when adding', async () => {
  await page.viewport(390, 844);
  await render(
    <App>
      <CategoryDirectory initialOptions={templateOptions} />
    </App>,
  );
  await expect
    .element(page.getByText('治疗计划', { exact: true }))
    .toBeVisible();
  await page.getByRole('button', { name: '收起全部' }).click();
  await expect
    .element(page.getByText('治疗计划', { exact: true }))
    .not.toBeInTheDocument();
  await page.getByRole('button', { name: '展开全部' }).click();
  await page.getByRole('button', { name: '新增子分类' }).click();
  await expect
    .element(page.getByRole('dialog').getByText('门诊文书', { exact: true }))
    .toBeVisible();
  await expect
    .element(
      page.getByRole('dialog').getByRole('textbox', { name: /分类名称/ }),
    )
    .toBeVisible();
  expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(391);
});

it('sends the selected department state and exposes only permitted row operations', async () => {
  await render(
    <App>
      <MedicalDepartments />
    </App>,
  );
  await page.getByRole('tab', { name: '已启用' }).click();
  await vi.waitFor(() =>
    expect(request).toHaveBeenCalledWith(
      expect.stringContaining('medical_departments.get_entries'),
      expect.objectContaining({
        params: expect.objectContaining({ disabled: '0' }),
      }),
    ),
  );
  await page.viewport(390, 844);
  await page.getByRole('button', { name: '康复一科的更多操作' }).click();
  await expect
    .element(page.getByRole('menuitem', { name: '全局停用' }))
    .toBeVisible();
  await expect
    .element(page.getByRole('menuitem', { name: '删除' }))
    .not.toBeInTheDocument();
  expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(391);
});

it('opens scale rules from the editorial queue and expands the default strategy', async () => {
  await render(
    <App>
      <ScaleBank />
    </App>,
  );
  await page.getByRole('tab', { name: '草稿', exact: true }).click();
  await vi.waitFor(() =>
    expect(request).toHaveBeenCalledWith(
      expect.stringContaining('scale_bank.get_catalog'),
      expect.objectContaining({
        params: expect.objectContaining({ status: 'Draft' }),
      }),
    ),
  );
  await page.getByRole('button', { name: '新增量表' }).click();
  const editor = page.getByRole('dialog');
  await editor.getByRole('tab', { name: '规则配置' }).click();
  await editor.getByRole('switch', { name: '启用量表规则' }).click();
  await expect
    .element(editor.getByText('最低有效作答题数', { exact: true }))
    .toBeVisible();
});

it('uses the selected order code for scheme lookup and preserves the scheme creator', async () => {
  await render(
    <App>
      <SchemeList />
    </App>,
  );
  await page.getByRole('combobox').first().click();
  await page.getByText('RX-01', { exact: true }).last().click();
  await page.getByRole('button', { name: /查\s*询/ }).click();
  await vi.waitFor(() =>
    expect(request).toHaveBeenCalledWith(
      expect.stringContaining('charge_scheme.get_schemes'),
      expect.objectContaining({
        params: expect.objectContaining({ order_item: 'RX-01' }),
      }),
    ),
  );
  await page.getByRole('button', { name: '新增方案' }).click();
  await expect
    .element(
      page.getByRole('dialog').getByText('适用范围与有效期', { exact: true }),
    )
    .toBeVisible();
});

it('opens a billed treatment and offers exactly the authorized settlement actions before the line list', async () => {
  await render(
    <App>
      <ChargeInvoice />
    </App>,
  );
  await page.getByRole('tab', { name: '收费记录' }).click();
  await page.getByRole('button', { name: '查看详情' }).click();
  const editor = page.getByRole('dialog');
  await expect
    .element(editor.getByText('款项与凭证', { exact: true }))
    .toBeVisible();
  const submit = editor.getByRole('button', { name: '提交收费单' });
  await expect.element(submit).toBeVisible();
  expect(submit.element().getBoundingClientRect().top).toBeLessThan(
    editor
      .getByText('收费明细', { exact: true })
      .element()
      .getBoundingClientRect().top,
  );
  await expect
    .element(editor.getByRole('button', { name: '登记收款' }))
    .not.toBeInTheDocument();
});

it.each(['organization', 'medical'] as const)(
  'creates a mapping from the %s entry while retaining the anchored side',
  async (direction) => {
    const fromOrganization = direction === 'organization';
    await page.viewport(390, 844);
    await render(
      <App>
        <MedicalMappings
          department={fromOrganization ? 'ORG-1' : undefined}
          medicalDepartment={fromOrganization ? undefined : 'MED-1'}
        />
      </App>,
    );
    await page.getByRole('tab', { name: '启用中' }).click();
    await vi.waitFor(() =>
      expect(request).toHaveBeenCalledWith(
        expect.stringContaining('department_mapping.get_mappings'),
        expect.objectContaining({
          params: expect.objectContaining({ disabled: '0' }),
        }),
      ),
    );
    await page
      .getByRole('button', {
        name: fromOrganization ? '关联医疗科室' : '关联组织部门',
      })
      .click();
    const modal = page.getByRole('dialog');
    await expect
      .element(
        modal.getByText(fromOrganization ? 'ORG-1' : 'MED-1', { exact: true }),
      )
      .toBeVisible();
    await modal.getByRole('combobox').click();
    await page
      .getByText(fromOrganization ? '康复一科' : '组织一部', { exact: true })
      .last()
      .click();
    await modal.getByRole('button', { name: '保存对应关系' }).click();
    await vi.waitFor(() =>
      expect(request).toHaveBeenCalledWith(
        expect.stringContaining('department_mapping.save_mapping'),
        expect.objectContaining({
          data: {
            data: {
              department: 'ORG-1',
              medical_department: 'MED-1',
              disabled: 0,
            },
          },
        }),
      ),
    );
    expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(391);
  },
);

it('retains a zero price and opens the history-preserving change without revealing hidden currency', async () => {
  const fields = ['price_list', 'uom', 'price_list_rate', 'valid_from'];
  await render(
    <App>
      <PriceManager
        itemCode="SF-1"
        capabilities={{
          can_read: true,
          can_write: true,
          can_create: true,
          can_delete: false,
          read_fields: fields,
          write_fields: fields,
        }}
        onSaved={vi.fn()}
      />
    </App>,
  );
  await expect
    .element(page.getByRole('cell', { name: '0', exact: true }))
    .toBeVisible();
  await expect
    .element(page.getByText('CNY', { exact: true }))
    .not.toBeInTheDocument();
  await page.getByRole('button', { name: /调\s*价/ }).click();
  const modal = page.getByRole('dialog');
  await expect.element(modal.getByText('SF-1', { exact: true })).toBeVisible();
  await expect
    .element(modal.getByRole('textbox', { name: /输入完整收费编码以确认/ }))
    .toBeVisible();
});
