import { App, ConfigProvider } from 'antd';
import { expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-react';
import PatientOutcome from './index';

const api = vi.hoisted(() => vi.fn());
vi.mock('@umijs/max', () => ({ request: api }));
it('keeps encounter-scoped outcome tabs read-only for a consultation user', async () => {
  const encounter = 'pe:ENC-1';
  const patient = 'P-03';
  const episode = {
    name: 'EP-1',
    title: '康复疗程',
    modified: 'v1',
    status: 'Active',
  };
  api.mockImplementation(async (url, config) => {
    expect(config.method).toBe('GET');
    expect(config.params).toMatchObject({ patient, encounter });
    if (url.endsWith('.episodes')) return { message: [episode] };
    expect(url).toMatch(/workspace$/);
    expect(config.params.episode).toBe(episode.name);
    return {
      message: {
        episode,
        actor: 'viewer',
        assessments: null,
        summaries: [],
        documents: [],
        templates: [],
        can_write_document: false,
        can_write_summary: false,
        can_manage: false,
      },
    };
  });
  await page.viewport(1000, 800);
  await render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <App>
        <PatientOutcome patient={patient} encounterKey={encounter} />
      </App>
    </ConfigProvider>,
  );
  await expect
    .element(page.getByText('当前没有可新建的文书，请选择已有记录查看'))
    .toBeVisible();
  await page.getByRole('tab', { name: '评估对照' }).click();
  await expect.element(page.getByText('当前账号无权读取评估')).toBeVisible();
  await page.getByRole('tab', { name: '疗程小结' }).click();
  await expect.element(page.getByText('请选择已有小结查看')).toBeVisible();
  await page.getByRole('tab', { name: '疗程结案' }).click();
  await expect.element(page.getByText('当前账号无结案权限')).toBeVisible();
  await expect
    .element(page.getByRole('button', { name: '确认结案' }))
    .not.toBeInTheDocument();
  await page.getByRole('tab', { name: '随访交接' }).click();
  await expect
    .element(page.getByText(/门诊后续安排请填写在疗程小结/))
    .toBeVisible();
  expect(api).toHaveBeenCalledTimes(2);
});
