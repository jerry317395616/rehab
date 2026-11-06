/* Run only after treatment_v9_qa_schedule_nursing.py in the isolated QA site.
 * Uses synthetic fixture credentials privately; never logs sessions or passwords.
 * Browser writes only the two independently created V9 browser task sources.
 */
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const O = process.env.REHAB_QA_DIR || '/home/zyd/frappe/operations/rehab-discharge-20261102';
const base = 'http://127.0.0.1:18095';
const f = JSON.parse(fs.readFileSync(path.join(O, 'v9-treatment-fixture.json'), 'utf8'));
assert(f.prefix?.startsWith('QA-V9-TREATMENT-') && f.v9_browser_task && f.v9_browser_nursing);
const output = path.join(O, 'v9-ui');
fs.mkdirSync(output, { recursive: true, mode: 0o700 });
const from = process.env.REHAB_QA_BROWSER_FROM || '';
assert(['', 'nursing'].includes(from), 'Unsupported resume point');
const prior = from && fs.existsSync(path.join(output, 'results.json'))
  ? JSON.parse(fs.readFileSync(path.join(output, 'results.json'), 'utf8')) : undefined;
if (from) assert(prior?.checked?.length, 'Resuming requires retained original browser evidence');
const reports = prior || { checked: [], errors: [], failures: [], artifacts: [] };
if (reports.error) {
  reports.attempts = [...(reports.attempts || []), reports.error];
  delete reports.error;
}
if (from) reports.resumes = [...(reports.resumes || []), { from, at: new Date().toISOString() }];
const query = new URLSearchParams({ p: f.patient, enc: f.encounter, ep: f.episode }).toString();
const menus = [
  ['01', 'treatment-schedule'], ['02', 'treatment-checkin'], ['03', 'treatment-workstation'],
  ['04', 'treatment-handover'], ['05', 'treatment-nursing'], ['06', 'treatment-records'],
];
let browser, step = 'setup', activePage;
const contexts = [];
function passed(label) { reports.checked.push(label); console.log('PASS', label); }
const argumentsOf = (response) => {
  try { return response.request().postDataJSON() || {}; } catch { return {}; }
};
async function login(key, monitor = true) {
  const context = await browser.newContext({ viewport: { width: 1920, height: 1080 }, locale: 'zh-CN' });
  contexts.push(context);
  const page = await context.newPage();
  const res = await page.request.post(base + '/api/method/login', { form: { usr: f.users[key].user, pwd: f.users[key].password } });
  assert.equal(res.status(), 200, 'QA staff login: ' + key);
  if (monitor) {
    page.on('pageerror', (e) => reports.errors.push({ role: key, message: e.message }));
    page.on('response', (r) => {
      if (r.status() >= 500 || r.status() === 403 || r.status() >= 400 && r.url().includes('/assets/rehab/frontend/')) {
        reports.failures.push({ role: key, status: r.status(), path: new URL(r.url()).pathname });
      }
    });
  }
  return page;
}
async function rpc(page, method, data = {}, allowed = false) {
  const response = await page.evaluate(async ({ method, data }) => {
    const response = await fetch('/api/method/rehab.' + method, {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-Frappe-CSRF-Token': document.querySelector('meta[name="frappe-csrf-token"]')?.content || '' },
      body: JSON.stringify(data),
    });
    return { status: response.status, body: await response.json() };
  }, { method, data });
  if (allowed) return response;
  assert.equal(response.status, 200, 'RPC ' + method);
  assert(!response.body.exc, 'RPC controlled error: ' + method);
  return response.body.message;
}
async function go(page, menu, selected = '') {
  activePage = page;
  step = 'load menu ' + menu;
  await page.goto(base + '/rehab/04/' + menu + '?' + query + (selected ? '&record=' + encodeURIComponent(selected) : ''), { waitUntil: 'networkidle', timeout: 60000 });
  await page.getByTestId(menus.find((m) => m[0] === menu)[1]).waitFor();
  assert.equal(await page.getByText('操作未完成，请核对信息后重试。', { exact: true }).count(), 0, 'No silent server error');
}
async function capture(page, label) {
  const file = label.replace(/[^a-zA-Z0-9_-]/g, '-') + '.png';
  await page.screenshot({ path: path.join(output, file), animations: 'disabled', fullPage: false });
  reports.artifacts.push(file);
}
const drawer = (page) => page.locator('.ant-drawer:visible');
async function close(page) {
  await drawer(page).getByRole('button', { name: '关闭', exact: true }).first().click();
  await drawer(page).waitFor({ state: 'hidden' });
}
async function select(page, label, choice) {
  const control = drawer(page).getByLabel(label, { exact: true });
  await control.click();
  // Ant keeps the previous dropdown during its closing animation and also renders
  // an accessibility-only option copy. Target the newly opened visual option.
  const listID = await control.getAttribute('aria-controls');
  const popup = listID
    ? page.locator('.ant-select-dropdown:visible').filter({ has: page.locator('[id="' + listID + '"]') }).last()
    : page.locator('.ant-select-dropdown:visible').last();
  await popup.locator('.ant-select-item-option-content').filter({ hasText: new RegExp('^' + choice.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '$') }).last().click();
}
async function dateTime(page, label, value) {
  const input = drawer(page).getByLabel(label, { exact: true });
  await input.fill(value.slice(0, 16));
  await input.press('Enter');
  const ok = page.locator('.ant-picker-dropdown:visible .ant-picker-ok button');
  if (await ok.count()) await ok.click();
  await input.press('Tab');
}
async function command(page, action, click) {
  const pending = page.waitForResponse((r) => r.url().includes('/rehab.treatment_v9_api.command') && argumentsOf(r).action === action, { timeout: 45000 });
  await click();
  const response = await pending;
  const body = await response.json();
  assert.equal(response.status(), 200, 'Actual UI command ' + action);
  assert(body.message?.request_id && !body.exc, 'Actual durable command receipt ' + action);
  return { result: body.message, args: argumentsOf(response) };
}
async function detail(page, menu, name) { return rpc(page, 'treatment_v9_api.detail', { menu, name }); }
async function loadedQueue(page, menu, filters = {}, pageNumber = 1) {
  return rpc(page, 'treatment_v9_api.queue', {
    menu, filters: { patient: f.patient, encounter: f.encounter, episode: f.episode, patient_episode: f.episode, date: f.v9_date, scope: 'visible', ...filters }, page: pageNumber,
  });
}
async function waitQueue(page, menu, match, click) {
  const pending = page.waitForResponse((r) => r.url().includes('/rehab.treatment_v9_api.queue') && argumentsOf(r).menu === menu && match(argumentsOf(r)), { timeout: 30000 });
  await click();
  const response = await pending;
  assert.equal(response.status(), 200);
  return (await response.json()).message;
}
async function run() {
  browser = await chromium.launch({ headless: true, executablePath: process.env.REHAB_QA_CHROMIUM || '/home/zyd/.cache/ms-playwright/chromium-1228/chrome-linux/chrome', args: ['--no-sandbox'] });
  let nurse, patientName;
  if (from !== 'nursing') {
  const doctor = await login('doctor');
  for (const width of [1920, 1366]) {
    await doctor.setViewportSize({ width, height: width === 1920 ? 1080 : 768 });
    for (const [menu] of menus) {
      await go(doctor, menu);
      const current = await loadedQueue(doctor, menu);
      assert(current && typeof current === 'object', 'Real queue returned ' + menu);
      assert.equal(await doctor.evaluate(() => document.documentElement.scrollWidth > innerWidth + 2), false, 'Page-level horizontal overflow ' + menu);
      await capture(doctor, menu + '-' + width);
      passed(menu + ' real queue and layout ' + width);
    }
  }
  await doctor.setViewportSize({ width: 1920, height: 1080 });
  await go(doctor, '01', f.v9_browser_task);
  const original = await detail(doctor, '01', f.v9_browser_task);
  assert.equal(original.task.name, f.v9_browser_task);
  assert(original.patient_timeline && original.risk_sources, 'Patient busy time and risk sources are projected');
  for (const [view, label] of [['therapist', '治疗师'], ['patient', '患者'], ['group', '治疗组'], ['resource', '场地设备'], ['outpatient', '门诊当日'], ['events', '出院与停嘱事件']]) {
    const tab = doctor.getByRole('tab', { name: label, exact: true });
    if (await tab.getAttribute('aria-selected') !== 'true') {
      const result = await waitQueue(doctor, '01', (a) => a.filters?.view === view, () => tab.click());
      assert(Array.isArray(result.rows), 'Real view data ' + view);
    }
  }
  passed('01 six schedule view controls issue scoped queue queries');
  await doctor.getByRole('button', { name: '个人显示设置', exact: true }).click();
  await drawer(doctor).waitFor();
  await select(doctor, '默认视角', '治疗师');
  await drawer(doctor).getByLabel('开始小时', { exact: true }).fill('0');
  await drawer(doctor).getByLabel('结束小时', { exact: true }).fill('24');
  await select(doctor, '显示精度', '30 分钟');
  const preference = await command(doctor, 'schedule_preferences', () => drawer(doctor).getByRole('button', { name: '保存个人偏好', exact: true }).click());
  assert(preference.result.name || preference.result.record?.name);
  await close(doctor);
  const savedPreference = await loadedQueue(doctor, '01');
  const preferences = savedPreference.preferences?.content || savedPreference.preferences;
  assert.equal(preferences.start_hour, 0);
  assert.equal(preferences.end_hour, 24);
  passed('01 personal calendar preference persists through server read');
  const hardPreview = await rpc(doctor, 'treatment_v9_api.preview', { menu: '01', action: 'schedule_candidates', data: { rows: [{ rehab_order: f.v9_order, assigned_to: f.users.therapist.user, starts_at: original.task.starts_at, ends_at: original.task.ends_at, room: '__QA_INVALID_RESOURCE__' }] } });
  assert.equal(hardPreview.ready, 0);
  assert.equal(hardPreview.rows[0].ok, false);
  const pageTwo = await loadedQueue(doctor, '01', {}, 2);
  assert.equal(pageTwo.page, 2);
  assert(!pageTwo.rows.some((r) => savedPreference.rows.some((first) => first.name === r.name)), 'Second page must not repeat first page');
  passed('01 candidate hard failure and real pagination do not fabricate reservations');
  await capture(doctor, '01-patient-sources');

  nurse = await login('nurse');
  await go(nurse, '02', f.v9_browser_task);
  let source = await detail(nurse, '02', f.v9_browser_task);
  const identity = source.identity || source.patient || {};
  patientName = identity.patient_name || source.task.patient_name || original.task.patient_name;
  assert(patientName?.startsWith('【演示】'));
  assert(['Not Arrived', undefined, null, ''].includes(source.arrival?.status), 'Use a fresh V9 browser fixture to keep this workflow independent');
  await nurse.getByRole('button', { name: '人工签到', exact: true }).click();
  await drawer(nurse).getByLabel('核对患者号', { exact: true }).fill(f.patient);
  await drawer(nurse).getByLabel('本人姓名', { exact: true }).fill(patientName);
  await drawer(nurse).getByLabel('人工登记原因', { exact: true }).fill('【演示】V9浏览器独立流程验收，当面核对模拟患者及预约。');
  await drawer(nurse).getByRole('checkbox', { name: '已当面核对患者本人及本次预约', exact: true }).check();
  const arrive = await command(nurse, 'checkin_arrive', () => drawer(nurse).getByRole('button', { name: '确认登记', exact: true }).click());
  const replay = await rpc(nurse, 'treatment_v9_api.command', arrive.args);
  assert.equal(replay.request_id, arrive.result.request_id);
  assert.equal(replay.name, arrive.result.name);
  await close(nurse);
  source = await detail(nurse, '02', f.v9_browser_task);
  const queueNumber = source.arrival.queue_number;
  assert.equal(source.arrival.status, 'Waiting');
  assert(queueNumber);
  for (const [action, label, state] of [
    ['call', '叫号 / 再次呼叫', 'Called'], ['call', '叫号 / 再次呼叫', 'Called'],
    ['miss', '标记过号', 'Missed'], ['requeue', '过号重排', 'Waiting'],
    ['cancel', '取消到达', 'Cancelled'], ['restore', '恢复原到达', 'Waiting'],
  ]) {
    step = '02 ' + action;
    await nurse.getByRole('button', { name: label, exact: true }).click();
    await drawer(nurse).getByLabel('处理说明', { exact: true }).fill('【演示】V9实际界面测试：' + label);
    await command(nurse, 'checkin_' + action, () => drawer(nurse).getByRole('button', { name: '确认登记', exact: true }).click());
    await close(nurse);
    source = await detail(nurse, '02', f.v9_browser_task);
    assert.equal(source.arrival.status, state);
    assert.equal(source.arrival.queue_number, queueNumber);
    assert.equal(source.task.status, 'Scheduled', 'Arrival/call must not execute treatment');
  }
  passed('02 actual manual arrival, idempotency, repeated calls, missed/requeue/cancel/restore retain original queue and task');
  await capture(nurse, '02-arrival-audit');
  await go(nurse, '02');
  const filtered = await waitQueue(nurse, '02', (a) => a.filters?.search === f.v9_browser_task, async () => {
    const input = nurse.getByPlaceholder('患者 / 任务 / 排队号');
    await input.fill(f.v9_browser_task); await input.press('Enter');
  });
  assert.equal(filtered.rows.length, 1);
  assert.equal(filtered.rows[0].name, f.v9_browser_task);
  passed('02 patient/task filter changes actual server result');
  }

  if (!nurse) nurse = await login('nurse');
  await go(nurse, '05', f.v9_browser_nursing);
  if (!patientName) {
    const identity = await detail(nurse, '05', f.v9_browser_nursing);
    patientName = identity.identity?.patient_name || identity.nursing?.patient_name;
    assert(patientName?.startsWith('【演示】'));
  }
  await nurse.getByRole('button', { name: '医嘱核对', exact: true }).click();
  for (const label of ['患者与本次就诊身份', '医嘱项目及版本', '频次与有效范围']) await select(nurse, label, '已逐项核对一致');
  await drawer(nurse).getByLabel('核对依据与不一致说明', { exact: true }).fill('【演示】仅对隔离验收库原始康复医嘱逐项核对，未声明HIS接通。');
  await command(nurse, 'nursing_check', () => drawer(nurse).getByRole('button', { name: '保存逐项核对结果', exact: true }).click());
  await drawer(nurse).waitFor({ state: 'hidden' });
  let nursing = await detail(nurse, '05', f.v9_browser_nursing);
  assert.equal(nursing.nursing.identity_checked, 1);
  assert.equal(nursing.nursing.project_checked, 1);
  assert.equal(nursing.nursing.frequency_checked, 1);
  const now = (await rpc(nurse, 'treatment_v9_api.options', { patient: f.patient, encounter: f.encounter, episode: f.episode })).now;
  await nurse.getByRole('button', { name: '新增护理观察', exact: true }).click();
  await dateTime(nurse, '实际观察时间', now);
  await drawer(nurse).getByLabel('观察事实与患者主诉', { exact: true }).fill('【演示】V9浏览器观察事实：模拟患者到场后坐位休息，逐项核对原始记录。');
  await drawer(nurse).getByLabel('脉搏（次/分）', { exact: true }).fill('72');
  await drawer(nurse).getByLabel('补录原因与原始依据（非即时记录时必填）', { exact: true }).fill('【演示】录入验收，实际时间按系统本地时间登记。');
  const draft = await command(nurse, 'nursing_observation_save', () => drawer(nurse).getByRole('button', { name: '暂存护理草稿', exact: true }).click());
  assert.equal(draft.result.status, 'Draft');
  nursing = await detail(nurse, '05', f.v9_browser_nursing);
  assert(nursing.observations.some((r) => r.name === draft.result.name && r.status === 'Draft'));
  const submitted = await command(nurse, 'nursing_observation_submit', () => drawer(nurse).getByRole('button', { name: '保存正式护理观察', exact: true }).click());
  await drawer(nurse).waitFor({ state: 'hidden' });
  assert.equal(submitted.result.name, draft.result.name);
  assert.equal(submitted.result.status, 'Completed');
  nursing = await detail(nurse, '05', f.v9_browser_nursing);
  const observation = nursing.observations.find((r) => r.name === submitted.result.name);
  assert.equal(observation.content.vitals.pulse, 72);
  assert(!('temperature' in observation.content.vitals), 'Unmeasured observations must not become zero values');
  assert.equal(nursing.task.status, 'Scheduled');
  await nurse.getByRole('tab', { name: '治疗前后观察', exact: true }).click();
  const observationRow = nurse.getByRole('row').filter({ hasText: observation.name });
  await observationRow.locator('.ant-table-row-expand-icon').click();
  await observationRow.locator('xpath=following-sibling::tr[1]').getByText('72', { exact: true }).waitFor();
  await capture(nurse, '05-observation-values');
  passed('05 three-point source check and observation draft/submit preserve actual vitals and separate execution');

  await nurse.getByRole('button', { name: '风险交接', exact: true }).click();
  await dateTime(nurse, '事实发生时间', now);
  await drawer(nurse).getByLabel('具体异常事实与来源', { exact: true }).fill('【演示】V9风险交接流程验收，模拟事实来自本次观察，不作临床诊断。');
  await drawer(nurse).getByLabel('已采取处理与待交接事项', { exact: true }).fill('【演示】保留原事实，请指定接收医师本人接收并记录实际复核。');
  const staffInput = drawer(nurse).getByLabel('实际接收医师', { exact: true });
  await staffInput.fill(f.users.receiver.label);
  await nurse.locator('.ant-select-dropdown:visible').getByText(f.users.receiver.label, { exact: true }).click();
  const handoff = await command(nurse, 'nursing_handover', () => drawer(nurse).getByRole('button', { name: '确认提交', exact: true }).click());
  await drawer(nurse).waitFor({ state: 'hidden' });
  assert.equal(handoff.result.status, 'Pending');
  const receiver = await login('receiver');
  await go(receiver, '05', f.v9_browser_nursing);
  for (const [action, label, field, status] of [
    ['accept', '本人接收', '本人接收说明', 'Accepted'],
    ['review', '专业处理', '专业复核及实际处理意见', 'Reviewed'],
  ]) {
    await receiver.getByRole('tab', { name: '风险交接与回执', exact: true }).click();
    await receiver.getByRole('row').filter({ hasText: handoff.result.name }).getByRole('button', { name: label, exact: true }).click();
    await drawer(receiver).getByLabel(field, { exact: true }).fill('【演示】实际指定接收医师本人操作：' + label);
    await drawer(receiver).getByRole('checkbox').check();
    const result = await command(receiver, 'nursing_handover_' + action, () => drawer(receiver).getByRole('button', { name: '确认提交', exact: true }).click());
    assert.equal(result.result.status, status);
    await drawer(receiver).waitFor({ state: 'hidden' });
  }
  await go(nurse, '05', f.v9_browser_nursing);
  await nurse.getByRole('tab', { name: '风险交接与回执', exact: true }).click();
  await nurse.getByRole('row').filter({ hasText: handoff.result.name }).getByRole('button', { name: '护理复看', exact: true }).click();
  await drawer(nurse).getByLabel('护理复看事实与结果', { exact: true }).fill('【演示】原责任护士本人记录复看，不以通知送达替代处理。');
  await drawer(nurse).getByRole('checkbox').check();
  const closed = await command(nurse, 'nursing_handover_recheck', () => drawer(nurse).getByRole('button', { name: '确认提交', exact: true }).click());
  assert.equal(closed.result.status, 'Rechecked');
  await drawer(nurse).waitFor({ state: 'hidden' });
  nursing = await detail(nurse, '05', f.v9_browser_nursing);
  const finalHandoff = nursing.handovers.find((r) => r.name === handoff.result.name);
  assert.deepEqual(finalHandoff.content.events.map((r) => r.action), ['accept', 'review', 'recheck']);
  assert.deepEqual(finalHandoff.content.events.map((r) => r.actor), [f.users.receiver.user, f.users.receiver.user, f.users.nurse.user]);
  await capture(nurse, '05-real-handover-closure');
  passed('05 actual recipient can read exact bound source, accept/review; original nurse rechecks with distinct actor events');

  await nurse.getByRole('button', { name: '护理条码打印', exact: true }).click();
  await drawer(nurse).getByLabel('本次打印用途', { exact: true }).fill('【演示】V9私有条码打印核验，供隔离验收。');
  await drawer(nurse).getByLabel('重打原因（重打时填写）', { exact: true }).fill('【演示】浏览器验收留样。');
  const printed = await command(nurse, 'nursing_print', () => drawer(nurse).getByRole('button', { name: '生成护理条码打印文件', exact: true }).click());
  reports.browser_records = { observation: observation.name, handoff: handoff.result.name, output: printed.result.name };
  await drawer(nurse).getByRole('link', { name: '打开受控打印文件', exact: true }).waitFor();
  const file = await nurse.request.get(base + printed.result.download_url);
  assert.equal(file.status(), 200);
  const content = await file.text();
  assert(content.includes('护理条码核对单') && content.includes('RHB-NURSE:') && content.includes(f.v9_browser_nursing));
  assert(!content.includes(patientName), 'Code-only document must not add patient name');
  const barcode = await rpc(nurse, 'treatment_v9_nursing.resolve_print', { code: 'RHB-NURSE:' + printed.result.name });
  assert.equal(barcode.nursing_task, f.v9_browser_nursing);
  assert.equal(barcode.current, true);
  await capture(nurse, '05-private-print-ready');
  const outsider = await login('outsider', false);
  await go(outsider, '05');
  const deniedDetail = await rpc(outsider, 'treatment_v9_api.detail', { menu: '05', name: f.v9_browser_nursing }, true);
  assert([400, 403].includes(deniedDetail.status));
  const deniedFile = await outsider.request.get(base + printed.result.download_url);
  assert([400, 403].includes(deniedFile.status()));
  const outsiderQueue = await loadedQueue(outsider, '05');
  assert(!outsiderQueue.rows.some((r) => r.name === f.v9_browser_nursing));
  const guest = await browser.newContext(); contexts.push(guest);
  assert([400, 401, 403].includes((await guest.request.get(base + printed.result.download_url)).status()));
  assert([400, 401, 403].includes((await guest.request.post(base + '/api/method/rehab.treatment_v9_api.queue', { data: { menu: '05', filters: {}, page: 1 } })).status()));
  passed('05 actual private HTML barcode download, source resolution, unrelated nurse/Guest source and file denial');
  reports.browser_records = { observation: observation.name, handoff: handoff.result.name, output: printed.result.name };
  assert.deepEqual(reports.errors, []);
  assert.deepEqual(reports.failures, []);
}
(async () => {
  try { await run(); console.log('V9_BROWSER_OK', reports.checked.length); }
  catch (e) {
    reports.error = { step, message: e.message, stack: e.stack };
    if (activePage && !activePage.isClosed()) await capture(activePage, 'failed').catch(() => {});
    console.error('V9_BROWSER_FAILED', step, e.message);
    process.exitCode = 1;
  } finally {
    fs.writeFileSync(path.join(output, 'results.json'), JSON.stringify(reports, null, 2), { mode: 0o600 });
    for (const context of contexts) await context.close().catch(() => {});
    if (browser) await browser.close();
  }
})();
