import { App, ConfigProvider } from 'antd';
import { expect, it, vi } from 'vitest';
import { page, userEvent } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import PatientVisits from './index';

const api = vi.hoisted(() => vi.fn());
vi.mock('@umijs/max', () => ({ request: api }));

const existing = {
  key: 'pe:V18',
  name: 'V18',
  kind: 'outpatient',
  date: '2026-11-30',
  time: '09:30',
  company: '示例医院',
  department: '康复科',
  practitioner_name: '接诊医师',
  patient: 'P17',
  patient_name: '示例患者',
  status: 'Open',
};

function backend(withVisit: boolean) {
  const preview = vi.fn();
  api.mockReset().mockImplementation(async (url, config) => {
    const method = String(url).split('.').pop();
    const params = config.params;
    switch (method) {
      case 'get_options':
        return {
          message: {
            can_create: true,
            site_now: '2026-11-30 09:00:00',
            write_fields: ['patient'],
            companies: [],
            departments: [],
          },
        };
      case 'references':
        return { message: [] };
      case 'get_patients':
        expect(params).toMatchObject({
          keyword: '13700001111',
          status: 'Active',
        });
        return {
          message: {
            data: [{ name: 'P17', patient_name: '示例患者' }],
            total: 1,
            success: true,
          },
        };
      case 'get_visits':
        if (params.patient && params.view === 'current') {
          expect(params).toMatchObject({
            patient: 'P17',
            kind: 'outpatient',
            date_from: '2026-11-30',
            date_to: '2026-11-30',
          });
          return {
            message: {
              data: withVisit ? [existing] : [],
              total: withVisit ? 1 : 0,
              success: true,
            },
          };
        }
        return { message: { data: [], total: 0, success: true } };
      case 'get_detail':
        expect(params.key).toBe(existing.key);
        return {
          message: { row: existing, values: {}, related: {}, history: [] },
        };
      case 'preview_save':
        preview(config.data.data);
        return {
          message: { token: 'V19-token', notice: '核对接诊', changes: [] },
        };
      case 'confirm_save':
        throw new Error('保存后连接中断');
      case 'get_receipt':
        expect(params.request_id).toBe(preview.mock.calls[0][0].request_id);
        return { message: { key: 'pe:V19' } };
      default:
        throw new Error(String(method));
    }
  });
  return preview;
}

async function selectExistingPatient() {
  await page.getByRole('button', { name: '登记就诊' }).click();
  await page.getByRole('searchbox', { name: '查找患者' }).fill('13700001111');
  await page.getByRole('button', { name: '查找患者' }).click();
  await page.getByRole('button', { name: '选择患者' }).click();
}

it('shows the date query scope and clears it when the full visit list is available', async () => {
  backend(false);
  const fallback = api.getMockImplementation();
  if (!fallback) throw new Error('缺少就诊测试接口');
  const notice = '按日期仅显示门诊记录。';
  api.mockImplementation(async (url, config) => {
    if (String(url).endsWith('.get_visits')) {
      return {
        message: {
          data: [existing],
          total: 1,
          success: true,
          scope_notice: config.params.view === 'today' ? notice : undefined,
        },
      };
    }
    return fallback(url, config);
  });
  await render(
    <App>
      <PatientVisits />
    </App>,
  );
  await expect.element(page.getByText(notice)).toBeVisible();
  await page.getByText('全部就诊', { exact: true }).click();
  await expect.element(page.getByText(notice)).not.toBeInTheDocument();
  await expect
    .element(page.getByText(existing.patient_name, { exact: true }))
    .toBeVisible();
});

it('hands the patient returned by first-time registration to the visit form, even if the visit preview needs a retry', async () => {
  const visitPreview = backend(false);
  const visitApi = api.getMockImplementation();
  if (!visitApi) throw new Error('缺少就诊测试接口');
  const createPatient = vi.fn(() => ({
    message: { name: 'PAT-NEW', replayed: false },
  }));
  let failPreview = true;
  api.mockImplementation(async (url, config) => {
    const method = String(url).split('.').pop();
    if (String(url).includes('.patient_registration_console.')) {
      if (method === 'get_options')
        return {
          message: {
            can_create: true,
            read_fields: [],
            write_fields: ['first_name', 'sex'],
            genders: [{ value: 'Female', label: '女' }],
            countries: [],
            identity_types: [],
            sources: [],
          },
        };
      if (method === 'get_patients')
        return { message: { data: [], total: 0, success: true } };
      if (method === 'preview_save') {
        expect(config.data.data.values.sex).toBe('Female');
        return {
          message: {
            token: 'archive-token',
            can_confirm: true,
            candidates: [],
            changes: [],
            notice: '查重完成',
          },
        };
      }
      if (method === 'confirm_save') return createPatient();
    }
    if (method === 'get_visits' && config.params.patient === 'PAT-NEW')
      return { message: { data: [], total: 0, success: true } };
    if (method === 'preview_save' && failPreview) {
      failPreview = false;
      throw new Error('网络暂时不可用');
    }
    return visitApi(url, config);
  });
  await render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <App>
        <PatientVisits allowRegistration />
      </App>
    </ConfigProvider>,
  );
  await page.getByRole('button', { name: '登记就诊' }).click();
  await page.getByRole('searchbox', { name: '查找患者' }).fill('林宁');
  await page.getByRole('button', { name: '查找患者' }).click();
  await page.getByRole('button', { name: '新建患者档案' }).click();
  await page.getByLabelText('性别').click();
  await expect
    .element(page.getByRole('option', { name: '女' }))
    .toBeInTheDocument();
  await userEvent.keyboard('{Enter}');
  await page.getByRole('button', { name: '查重并预览' }).click();
  await page.getByRole('button', { name: '保存并继续登记' }).click();
  await page.getByRole('button', { name: '核对并预览' }).click();
  await expect
    .element(page.getByText('操作失败，请核对资料或重新加载。'))
    .toBeVisible();
  await page.getByRole('button', { name: '核对并预览' }).click();
  await expect
    .element(page.getByRole('button', { name: '确认保存接诊' }))
    .toBeVisible();
  expect(visitPreview.mock.calls[0][0].values.patient).toBe('PAT-NEW');
  expect(createPatient).toHaveBeenCalledOnce();
});

it('continues the exact same-day visit without creating another encounter', async () => {
  const preview = backend(true);
  const openDoctor = vi.fn();
  await render(
    <App>
      <PatientVisits onOpenWorkstation={openDoctor} />
    </App>,
  );
  await selectExistingPatient();
  await expect
    .element(page.getByText('接诊医师', { exact: true }))
    .toBeVisible();
  await expect
    .element(page.getByRole('button', { name: '另建一次门诊' }))
    .toBeVisible();
  await page.getByRole('button', { name: '继续本次就诊' }).click();
  await page.getByRole('button', { name: '进入医生工作站' }).click();
  expect(openDoctor).toHaveBeenCalledWith('pe:V18');
  expect(preview).not.toHaveBeenCalled();
});

it('retains the selected patient for a new visit and resolves an uncertain save by the original receipt', async () => {
  const preview = backend(false);
  const openDoctor = vi.fn();
  await render(
    <App>
      <PatientVisits onOpenWorkstation={openDoctor} />
    </App>,
  );
  await selectExistingPatient();
  await page.getByRole('button', { name: '核对并预览' }).click();
  await page.getByRole('button', { name: '确认保存接诊' }).click();
  await page.getByRole('button', { name: '进入医生工作站' }).click();
  expect(preview).toHaveBeenCalledTimes(1);
  expect(preview.mock.calls[0][0].values.patient).toBe('P17');
  expect(openDoctor).toHaveBeenCalledWith('pe:V19');
  await page.getByRole('button', { name: '继续登记下一位' }).click();
  await expect
    .element(page.getByRole('searchbox', { name: '查找患者' }))
    .toHaveValue('');
});
