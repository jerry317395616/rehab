/* Actual 07-01 reference acceptance on the isolated V10 site.
 * 1440×810 CSS px at DPR 2 produces the same 2880×1620 canvas as image518–529.
 * Every mutation is initiated through the rendered UI; RPC helpers are read-only.
 * Credentials remain in the existing private QA fixture and never enter results.
 */
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { chromium } = require('playwright');

const O = '/home/zyd/frappe/operations/rehab-v10-20261106';
const OLD = '/home/zyd/frappe/operations/rehab-discharge-20261102';
const base = 'http://127.0.0.1:18096';
const fixture = JSON.parse(fs.readFileSync(path.join(OLD, 'v9-treatment-fixture.json'), 'utf8'));
const outputFixture = JSON.parse(fs.readFileSync(path.join(O, 'v10-output-request-fixture.json'), 'utf8'));
const consentFixture = JSON.parse(fs.readFileSync(path.join(O, 'v10-consent-extended-fixture.json'), 'utf8'));
assert(fixture.prefix.startsWith('QA-V9-TREATMENT-'));
assert(outputFixture.summary && outputFixture.consent_index);
const readonly = process.env.QA_REFERENCE_READONLY === '1';
const prepareDraft = process.env.QA_PREPARE_REFERENCE_DRAFT === '1';
assert(!(readonly && prepareDraft), 'Draft preparation and read-only capture are separate runs');
const out = path.join(O, prepareDraft ? 'v10-reference-preparation' : readonly ? 'v10-reference-final' : 'v10-reference-after');
fs.mkdirSync(out, { recursive: true, mode: 0o700 });
if (fs.existsSync(path.join(out, 'results.json'))) {
  fs.copyFileSync(path.join(out, 'results.json'), path.join(out, 'results-' + new Date().toISOString().replace(/[:.]/g, '-') + '.json'));
}
const report = { started_at: new Date().toISOString(), mode: prepareDraft ? 'prepare-draft' : readonly ? 'readonly' : 'full', checked: [], errors: [], failures: [], screenshots: [], created: {}, sources: {}, geometry: {}, visual_review: 'pending human/model image inspection' };
let browser, context, page, step = 'start', uiCommands = 0;
const baseScope = { p: fixture.patient, enc: fixture.encounter, ep: fixture.episode };
const pass = (label) => { report.checked.push(label); console.log('PASS', label); };
const args = (response) => { try { return response.request().postDataJSON() || {}; } catch { return {}; } };
const scoped = (record) => ({ p: record.patient, enc: record.encounter_key || record.encounter, ep: record.patient_episode || record.episode || '' });
const query = (values) => new URLSearchParams(Object.entries(values).filter(([, value]) => value !== undefined && value !== null && value !== '').map(([key, value]) => [key, String(value)]));
const readMethods = new Set(['bootstrap', 'options', 'queue', 'detail', 'preview', 'directory', 'source_options']);
async function rpc(method, data = {}) {
  assert(readMethods.has(method), 'Only read-only API helpers are allowed');
  const result = await page.evaluate(async ({ method, data }) => {
    const response = await fetch('/api/method/rehab.document_v10_api.' + method, {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-Frappe-CSRF-Token': document.querySelector('meta[name="frappe-csrf-token"]')?.content || '' },
      body: JSON.stringify(data),
    });
    return { status: response.status, body: await response.json() };
  }, { method, data });
  assert.equal(result.status, 200, 'Read-only ' + method + ' failed');
  assert(!result.body.exc, 'Read-only ' + method + ' failed');
  return result.body.message;
}
async function login() {
  await context.clearCookies();
  const response = await page.request.post(base + '/api/method/login', { form: { usr: fixture.users.doctor.user, pwd: fixture.users.doctor.password } });
  assert.equal(response.status(), 200, 'Dedicated doctor authentication');
  const who = await page.request.get(base + '/api/method/frappe.auth.get_logged_user');
  assert.equal(who.status(), 200);
  assert.equal((await who.json()).message, fixture.users.doctor.user, 'Actual browser actor must match fixture doctor');
  pass('fixed doctor authenticated after clearing browser cookies');
}
async function settle() {
  await page.waitForLoadState('networkidle');
  await page.evaluate(() => document.fonts.ready);
  await page.waitForFunction(() => !Array.from(document.querySelectorAll('.ant-spin-spinning')).some((node) => node.getClientRects().length), null, { timeout: 30000 });
  assert.equal(await page.getByText('操作未完成，请核对信息后重试。', { exact: true }).count(), 0);
}
async function go(view, record = '', scope = baseScope, filters = {}) {
  step = 'open ' + view;
  await page.goto(base + '/rehab/07/01?' + query({ ...scope, ...filters, docView: view, record }), { waitUntil: 'networkidle', timeout: 60000 });
  await page.getByTestId('document-center').waitFor();
  await page.getByTestId('document-center-' + view).waitFor();
  await settle();
}
async function snapshot(label, reference) {
  await settle();
  if (await page.locator('.ant-select-dropdown:visible').count()) await page.keyboard.press('Escape');
  await page.waitForFunction(() => !document.querySelector('.ant-select-dropdown:not(.ant-select-dropdown-hidden), .ant-message-notice'), null, { timeout: 15000 });
  await page.evaluate(() => window.scrollTo(0, 0));
  const filename = label + '.png';
  const image = await page.screenshot({ path: path.join(out, filename), animations: 'disabled', fullPage: false });
  const viewport = page.viewportSize();
  assert.equal(image.readUInt32BE(16), viewport.width * 2, 'DPR2 screenshot width');
  assert.equal(image.readUInt32BE(20), viewport.height * 2, 'DPR2 screenshot height');
  report.screenshots.push({ file: filename, reference: reference || null, css_viewport: viewport, device_scale_factor: 2 });
  report.geometry[label] = await page.evaluate(() => {
    const rect = (selector) => { const node = document.querySelector(selector); if (!node) return null; const b = node.getBoundingClientRect(); return { x: b.x, y: b.y, width: b.width, height: b.height }; };
    return { header: rect('.app-header'), sider: rect('.ant-layout-sider'), navigation: rect('.document-center-navigation'), title: rect('.document-center-header'), identity: rect('.document-center-identity'), columns: rect('.document-center-columns'), footer: rect('.document-center-footer'), drawer: rect('.document-center-drawer .ant-drawer-content-wrapper'), whole_page_overflow: document.documentElement.scrollWidth > innerWidth + 2 };
  });
}
async function command(action, click) {
  const pending = page.waitForResponse((response) => response.url().includes('/rehab.document_v10_api.command') && args(response).action === action, { timeout: 30000 });
  await click();
  const response = await pending;
  const body = await response.json();
  assert.equal(response.status(), 200, 'UI command ' + action + ' succeeded');
  assert(body.message?.found && body.message?.request_id, 'Durable UI receipt for ' + action);
  return body.message;
}
async function date(label, value, root = page) {
  const input = root.getByLabel(label, { exact: true });
  await input.fill(value); await input.press('Enter');
  const confirm = page.locator('.ant-picker-dropdown:visible .ant-picker-ok button');
  if (await confirm.count()) await confirm.click();
  await input.press('Tab');
}
async function select(label, value, root = page) {
  const control = root.getByLabel(label, { exact: true });
  await control.click();
  await page.locator('.ant-select-dropdown:visible .ant-select-item-option-content').filter({ hasText: value }).first().click();
}
async function sourceDetail(name) {
  const value = await rpc('detail', { menu: '01', name });
  assert(value.patient && value.encounter_key, 'Source has actual patient and encounter');
  assert(!value.unavailable && value.fresh !== false, 'Reference source is currently readable and fresh');
  return value;
}
async function communicationDraft() {
  const drafts = await rpc('queue', { menu: '01', filters: { patient: fixture.patient, encounter: fixture.encounter, type: 'CommunicationSummary', current_status: 'Draft' }, page: 1, page_size: 100 });
  for (const row of drafts.rows) {
    if (row.type !== 'Communication' || row.unavailable) continue;
    const detail = await sourceDetail(row.name);
    if (detail.permissions?.edit && detail.content?.communication_target && detail.content?.body && detail.content?.participants && detail.content?.occurred_at && detail.content?.response) return detail;
  }
  return null;
}
async function discovery() {
  const summary = await sourceDetail(outputFixture.summary);
  const consentPreview = await sourceDetail(outputFixture.consent_index);
  const versions = await sourceDetail(consentFixture.index_revision || consentFixture.index);
  const queue = await rpc('queue', { menu: '01', filters: { patient: fixture.patient, encounter: fixture.encounter, type: 'Assessment' }, page: 1, page_size: 100 });
  const assessmentRow = queue.rows.find((row) => row.name.startsWith('Rehab Assessment Task|') && !row.unavailable) || queue.rows.find((row) => row.type === 'Assessment' && !row.unavailable);
  assert(assessmentRow, 'Existing authorized assessment source is available');
  const assessment = await sourceDetail(assessmentRow.name);
  assert.equal(assessment.type || assessment.content?.type, 'Assessment', 'Assessment reference has the actual document type');
  const visible = await rpc('queue', { menu: '01', filters: { patient: fixture.patient, encounter: fixture.encounter, patient_episode: fixture.episode }, page: 1, page_size: 20 });
  const selected = visible.rows.find((row) => !row.unavailable);
  assert(selected, 'Reference list has an actually visible selectable row');
  const records = { assessment, consentPreview, summary, versions, selected };
  if (readonly) {
    records.communication = await communicationDraft();
    assert(records.communication, 'Existing complete actual communication draft is available for normal form reference');
  }
  report.sources = Object.fromEntries(Object.entries(records).map(([key, row]) => [key, { name: row.name, kind: row.kind || row.type, patient: row.patient, encounter: row.encounter_key, episode: row.patient_episode, revision: row.revision, fresh: row.fresh }]));
  assert(summary.summary?.source_name && summary.summary.checks?.length, 'Summary exposes real native evidence instead of invented values');
  pass('reference records resolve through actual authorized sources and immutable versions');
  return records;
}
async function referenceScreenshots(records) {
  const { assessment, consentPreview, summary, versions, selected } = records;
  const views = [
    ['518', '07-01-01-view1', 'list', '', baseScope, { docRow: selected.name }],
    ['519', '07-01-01-view2', 'filters', '', baseScope, { docRow: selected.name }],
    ['520', '07-01-02-view1', 'preview', assessment.name, scoped(assessment)],
    ['521', '07-01-02-view2', 'source', assessment.name, scoped(assessment)],
    ['522', '07-01-03-view1', 'new', '', baseScope],
    ['523', '07-01-04-view1', 'consent', '', baseScope],
    ['524', '07-01-04-view2', 'preview', consentPreview.name, scoped(consentPreview)],
    ['526', '07-01-06-view1', 'summary', summary.name, scoped(summary)],
    ['527', '07-01-06-view2', 'summary-source', summary.name, scoped(summary)],
    ['528', '07-01-07-view1', 'versions', versions.name, scoped(versions)],
    ['529', '07-01-08-view1', 'access', '', baseScope, { docRow: assessment.name }],
  ];
  for (const [reference, state, view, name, scope, filters] of views) {
    await go(view, name, scope, filters);
    const label = state + '-image' + reference + '-current';
    await snapshot(label, 'image' + reference + '.png');
    assert.equal(report.geometry[label].whole_page_overflow, false, view + ' desktop page fits');
    assert.equal(report.geometry[label].header.height, 51, 'Reference header geometry');
    assert.equal(report.geometry[label].sider.width, 171, 'Reference side navigation geometry');
    assert.equal(report.geometry[label].sider.y, 51, 'Sidebar starts immediately below the reference header');
    assert.equal(report.geometry[label].title.x, 171, 'Title is flush with the main workspace edge');
    assert.equal(report.geometry[label].title.y, 51, 'Shared page padding does not inset the reference title');
    assert.equal(report.geometry[label].navigation.y, 51, 'No empty ProLayout logo above navigation');
    if (view === 'list') assert.equal(await page.locator('.ant-table-row-selected').count(), 1, 'Reference list visibly selects a real current row');
    if (reference === '520') assert.equal((await page.locator('.document-paper .ant-table-thead th').first().innerText()).trim(), '评估项目', 'Assessment columns begin with the actual clinical item');
    if (reference === '524') {
      const paper = await page.locator('.document-paper').innerText();
      assert(paper.includes('单次最短时长（分钟）') && !paper.includes('"duration_max":'), 'Actual frozen prescription renders as readable fields, not raw JSON');
    }
    if (reference === '522') assert.equal(await page.locator('.document-center-columns > div').last().locator('.ant-table-tbody > tr').count(), 4, 'New page keeps the four actual source categories');
    assert.equal(await page.locator('.rehab-document-center-reference .ant-page-header').count(), 0, 'Shared title is not duplicated');
    assert.equal(await page.locator('.rehab-document-center-reference .clinical-context-selector').count(), 0, 'Old global context card is absent');
    pass('image' + reference + ' actual ' + view + ' at 1440x810 DPR2');
    if (reference === '523') {
      assert.equal(await page.getByLabel('具体活动', { exact: true }).isVisible(), false, 'Normal consent view keeps the reference verification table');
      const before = uiCommands;
      await page.getByRole('button', { name: '预览并签署', exact: true }).click();
      await page.getByLabel('具体活动', { exact: true }).waitFor({ state: 'visible' });
      await page.locator('.ant-form-item-explain-error').first().waitFor({ state: 'visible' });
      assert(await page.locator('.ant-form-item-explain-error').count() > 0, 'Incomplete consent reveals actionable field errors');
      assert.equal(uiCommands, before, 'Incomplete consent cannot issue a save-and-sign command');
      pass('consent missing source reveals editable controls and field errors without creating a record');
    }
    if (reference === '522') {
      await page.getByRole('button', { name: '打开授权任务选择', exact: true }).click();
      await page.waitForURL((url) => url.pathname.endsWith('/03/01') && url.searchParams.get('p') === fixture.patient && url.searchParams.get('ep') === fixture.episode);
      await page.getByTestId('clinical-assessment-queue').waitFor();
      pass('new assessment entry opens the authorized native task selection with the same context');
    }
  }
}
async function shellInteraction() {
  await go('list');
  const links = await page.locator('.document-center-navigation a').evaluateAll((nodes) => nodes.map((node) => node.getAttribute('href')));
  assert.deepEqual(links, ['01', '02', '03', '04', '05'].map((menu) => '/rehab/07/' + menu));
  assert.equal(await page.locator('.document-center-navigation').getByRole('button', { name: /应用导航$/ }).count(), 1);
  await page.getByRole('button', { name: '收起文书菜单', exact: true }).click();
  await page.waitForFunction(() => Math.round(document.querySelector('.ant-layout-sider').getBoundingClientRect().width) === 64);
  assert.equal(Math.round((await page.locator('.document-center-footer').boundingBox()).x), 64);
  await page.getByRole('button', { name: '展开文书菜单', exact: true }).click();
  await page.waitForFunction(() => Math.round(document.querySelector('.ant-layout-sider').getBoundingClientRect().width) === 171);
  assert.equal(Math.round((await page.locator('.document-center-footer').boundingBox()).x), 171);
  pass('reference navigation contains authorized document menus and footer follows real collapse width');
}
async function communicationFlow() {
  const options = await rpc('options', { patient: fixture.patient, encounter: fixture.encounter, episode: fixture.episode });
  assert(options.context?.patient === fixture.patient && options.context?.company, 'Current authorized clinical context');
  const suffix = Date.now().toString(36);
  const body = '【演示】V10原型验收 ' + suffix + '：仅验证软件沟通正文保存和签署流转，不代表临床诊疗事实。';
  const target = '患者本人';
  step = 'communication required target';
  await go('communication');
  await date('实际沟通时间', String(options.now).slice(0, 16));
  await page.getByLabel('实际参与人', { exact: true }).fill('【演示】隔离QA医护与测试患者');
  await page.getByLabel('沟通内容', { exact: true }).fill(body);
  await page.getByLabel('反馈与后续', { exact: true }).fill('【演示】后续继续软件验收，不产生诊疗安排。');
  await page.getByRole('button', { name: '保存并待签', exact: true }).click();
  await page.locator('.ant-form-item').filter({ has: page.getByLabel('沟通对象', { exact: true }) }).locator('.ant-form-item-explain-error').waitFor();
  assert.equal(new URL(page.url()).searchParams.get('docView'), 'communication');
  assert.equal(await page.getByLabel('沟通内容', { exact: true }).inputValue(), body);
  pass('communication target is required and validation preserves entered body');
  const beforeFailedSave = uiCommands;
  await page.getByRole('button', { name: /^取\s*消$/ }).click();
  const failedSaveModal = page.locator('.ant-modal:visible');
  await failedSaveModal.getByRole('button', { name: '保存草稿并切换', exact: true }).click();
  await page.locator('.ant-form-item').filter({ has: page.getByLabel('沟通对象', { exact: true }) }).locator('.ant-form-item-explain-error').waitFor();
  assert.equal(new URL(page.url()).searchParams.get('docView'), 'communication');
  assert.equal(new URL(page.url()).searchParams.get('record'), null);
  assert.equal(await page.getByLabel('沟通内容', { exact: true }).inputValue(), body);
  assert.equal(uiCommands, beforeFailedSave, 'Required object validation precedes a save command');
  await failedSaveModal.getByRole('button', { name: '继续填写', exact: true }).click();
  pass('failed save-and-leave keeps dirty form, exact input and original route');
  await select('沟通对象', target);
  await snapshot('07-01-05-view1-image525-current', 'image525.png');
  pass('image525 actual communication form at 1440x810 DPR2');

  step = 'protect unsaved communication';
  await page.getByRole('button', { name: /^取\s*消$/ }).click();
  const modal = page.locator('.ant-modal:visible');
  await modal.getByRole('button', { name: '继续填写', exact: true }).click();
  assert.equal(await page.getByLabel('沟通内容', { exact: true }).inputValue(), body);
  assert((await page.getByLabel('沟通对象', { exact: true }).evaluate((element) => element.closest('.ant-select').textContent)).includes(target));
  pass('canceling unsaved navigation preserves exact communication fields');

  step = 'persist draft without leaving form';
  const saved = await command('document_save', () => page.getByRole('button', { name: '保存草稿', exact: true }).click());
  const name = saved.name || saved.result?.name; assert(name); report.created.communication = name;
  await page.waitForURL((url) => url.searchParams.get('record') === name && url.searchParams.get('docView') === 'communication');
  await settle();
  const draft = await rpc('detail', { menu: '01', name });
  assert.equal(draft.content.body, body); assert.equal(draft.content.communication_target, target); assert.equal(draft.workflow_status || draft.status, 'Draft');
  assert.equal(await page.getByLabel('沟通内容', { exact: true }).inputValue(), body);
  await page.reload({ waitUntil: 'networkidle' });
  await page.getByTestId('document-center-communication').waitFor();
  await settle();
  await page.waitForFunction((expected) => Array.from(document.querySelectorAll('textarea')).some((element) => element.value === expected), body);
  assert((await page.getByLabel('沟通对象', { exact: true }).evaluate((element) => element.closest('.ant-select').textContent)).includes(target));
  assert.equal(await page.getByLabel('沟通内容', { exact: true }).inputValue(), body);
  await snapshot('communication-draft-persisted');
  pass('save draft stays on communication form and survives actual reload');

  step = 'restore list filters and selected row';
  const filters = { dcType: 'CommunicationSummary', dcSearch: name, dcStatus: 'Draft', dcPage: '1', dcSize: '20', docRow: name };
  await go('list', '', baseScope, filters);
  await page.getByRole('button', { name: '文书预览', exact: true }).click();
  await page.getByTestId('document-center-preview').waitFor();
  assert.equal(new URL(page.url()).searchParams.get('record'), name);
  await page.getByRole('button', { name: '返回清单', exact: true }).click();
  await page.getByTestId('document-center-list').waitFor();
  const returned = new URL(page.url()).searchParams;
  for (const [key, value] of Object.entries(filters)) assert.equal(returned.get(key), value, 'Restored ' + key);
  assert.equal(await page.getByRole('tab', { name: '沟通与小结', exact: true }).getAttribute('aria-selected'), 'true');
  assert.equal(await page.locator('.ant-table-row-selected').count(), 1);
  await snapshot('list-restored-selection');
  pass('preview returns exact list filters, category, page size and selected document');

  step = 'save and request responsible signatures';
  await go('communication', name);
  await command('document_save', () => page.getByRole('button', { name: '保存并待签', exact: true }).click());
  const drawer = page.locator('.ant-drawer:visible');
  await drawer.getByText('核对文书与责任签署', { exact: true }).waitFor();
  const beforeSubmit = await rpc('detail', { menu: '01', name });
  assert.equal(beforeSubmit.workflow_status || beforeSubmit.status, 'Draft', 'Opening responsibility check does not freeze draft');
  await drawer.getByRole('checkbox', { name: '已核对正文、患者、来源及签署责任，提交当前版本', exact: true }).check();
  await snapshot('responsibility-confirmation');
  await command('document_submit', () => drawer.getByRole('button', { name: '确认当前版本并提交待签', exact: true }).click());
  await page.waitForURL((url) => url.pathname.endsWith('/07/02') && url.searchParams.get('record') === name);
  await settle();
  const signed = await rpc('detail', { menu: '02', name });
  assert.equal(signed.status, 'Pending Signature');
  assert(signed.chain.some((row) => row.user === fixture.users.doctor.user), 'Actual doctor owns independent signature responsibility');
  assert.equal(await page.locator('.rehab-document-center-reference').count(), 0);
  assert.equal(Math.round((await page.locator('.app-header').boundingBox()).height), 64);
  assert.equal(Math.round((await page.locator('.ant-layout-sider').boundingBox()).width), 216);
  assert(await page.locator('.clinical-context-selector').count());
  await snapshot('signing-original-shell');
  pass('save and request signing requires explicit responsibility confirmation then opens unchanged 07-02 shell');
  return name;
}
async function printEntry(records) {
  step = 'read-only controlled print entry';
  const printable = [records.versions, records.summary, records.consentPreview].find((record) => record.permissions?.print);
  assert(printable, 'Existing authorized reference document has actual print permission');
  await go('preview', printable.name, scoped(printable));
  const before = uiCommands;
  await page.getByRole('button', { name: /打印预览$/ }).click();
  await page.waitForURL((url) => url.pathname.endsWith('/07/02') && url.searchParams.get('documentAction') === 'print');
  const drawer = page.locator('.ant-drawer:visible');
  await drawer.getByText('授权查询与文书导出', { exact: true }).waitFor();
  await settle();
  assert((await drawer.getByLabel('输出方式', { exact: true }).evaluate((element) => element.closest('.ant-select').textContent)).includes('授权打印'));
  assert.equal(uiCommands, before, 'Opening print form does not automatically generate or print a document');
  await snapshot('controlled-print-entry');
  await drawer.getByRole('button', { name: /^关\s*闭$/ }).last().click();
  await drawer.waitFor({ state: 'hidden' });
  assert.equal(uiCommands, before);
  pass('print preview opens permission-controlled print mode without automatic output command');
}
async function mobileAndShared(records, name) {
  await page.setViewportSize({ width: 824, height: 900 });
  await go('list');
  await page.waitForFunction(() => Math.round(document.querySelector('.ant-layout-sider').getBoundingClientRect().width) === 64);
  assert.equal(Math.round((await page.locator('.document-center-footer').boundingBox()).x), 64, 'Narrow desktop still has its real collapsed sidebar');
  await snapshot('compact-desktop-824');
  await page.setViewportSize({ width: 390, height: 844 });
  for (const [view, record, scope] of [['list', '', baseScope], ['preview', records.assessment.name, scoped(records.assessment)], ['communication', '', baseScope]]) {
    await go(view, record, scope);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 2), false, view + ' 390 layout');
    const footer = await page.locator('.document-center-footer').boundingBox();
    assert(footer && footer.x >= -1 && footer.x + footer.width <= 391, 'Mobile footer uses zero sidebar offset');
    await snapshot('mobile-' + view + '-390');
  }
  await page.goto(base + '/rehab/07/02?' + query({ ...baseScope, record: name }), { waitUntil: 'networkidle' });
  await page.locator('.document-workspace').waitFor();
  assert.equal(await page.locator('.rehab-document-center-reference').count(), 0);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 2), false);
  await snapshot('mobile-signing-original-shell-390');
  pass('390 list, preview, form, footer and original signing shell remain usable');
}
async function prepareReferenceDraft() {
  const existing = await communicationDraft();
  if (existing) {
    report.sources.communication = { name: existing.name, reused: true };
    await go('communication', existing.name, scoped(existing));
    await page.waitForFunction((expected) => Array.from(document.querySelectorAll('textarea')).some((node) => node.value === expected), existing.content.body);
    await snapshot('real-communication-reference-draft');
    assert.equal(uiCommands, 0);
    pass('existing actual complete communication Draft reused without mutations');
    return;
  }
  const options = await rpc('options', { patient: fixture.patient, encounter: fixture.encounter, episode: fixture.episode });
  assert(options.context?.patient === fixture.patient && options.context?.company);
  await go('communication');
  const body = '【演示】V10原型正常态 ' + Date.now().toString(36) + '：仅记录隔离软件验收的沟通表单保存操作，不代表临床诊疗事实。';
  await date('实际沟通时间', String(options.now).slice(0, 16));
  await select('沟通对象', '患者本人');
  await page.getByLabel('实际参与人', { exact: true }).fill('【演示】隔离QA医护与测试患者');
  await page.getByLabel('沟通内容', { exact: true }).fill(body);
  await page.getByLabel('反馈与后续', { exact: true }).fill('【演示】后续仅核对界面，不产生诊疗安排。');
  const saved = await command('document_save', () => page.getByRole('button', { name: '保存草稿', exact: true }).click());
  const name = saved.name || saved.result?.name;
  assert(name); report.created.communication = name;
  await page.waitForURL((url) => url.searchParams.get('record') === name && url.searchParams.get('docView') === 'communication');
  const detail = await sourceDetail(name);
  assert.equal(detail.content.body, body);
  assert.equal(detail.content.communication_target, '患者本人');
  assert.equal(detail.workflow_status || detail.status, 'Draft');
  await page.reload({ waitUntil: 'networkidle' });
  await page.getByTestId('document-center-communication').waitFor();
  await settle();
  await page.waitForFunction((expected) => Array.from(document.querySelectorAll('textarea')).some((node) => node.value === expected), body);
  assert.equal(await page.getByLabel('沟通内容', { exact: true }).inputValue(), body);
  assert.equal(new URL(page.url()).searchParams.get('record'), name);
  assert.equal(uiCommands, 1, 'Only the explicit UI draft save was issued');
  await snapshot('real-communication-reference-draft');
  pass('separate actual UI reference draft persists and remains Draft after reload');
}
async function main() {
  browser = await chromium.launch({ headless: true, executablePath: '/home/zyd/.cache/ms-playwright/chromium-1228/chrome-linux/chrome', args: ['--no-sandbox'] });
  context = await browser.newContext({ viewport: { width: 1440, height: 810 }, deviceScaleFactor: 2, locale: 'zh-CN' });
  page = await context.newPage();
  page.on('request', (request) => { if (request.url().includes('/rehab.document_v10_api.command')) uiCommands += 1; });
  page.on('pageerror', (error) => report.errors.push(error.message));
  page.on('response', (response) => { if (response.status() >= 400 && (response.url().includes('/api/method/rehab.') || response.url().includes('/assets/rehab/frontend/'))) report.failures.push({ status: response.status(), path: new URL(response.url()).pathname }); });
  await login();
  await go('list');
  report.loaded_assets = await page.evaluate(() => performance.getEntriesByType('resource').map((entry) => new URL(entry.name).pathname).filter((pathname) => pathname.startsWith('/assets/rehab/frontend/')));
  if (prepareDraft) {
    await prepareReferenceDraft();
    assert.deepEqual(report.errors, []); assert.deepEqual(report.failures, []);
    return;
  }
  const records = await discovery();
  await referenceScreenshots(records);
  await shellInteraction();
  let name;
  if (readonly) {
    const prior = JSON.parse(fs.readFileSync(path.join(O, 'v10-reference-after/results.json'), 'utf8'));
    name = prior.created.communication;
    assert(name && !prior.error && prior.checked.includes('save draft stays on communication form and survives actual reload'), 'Successful real workflow evidence is retained');
    await go('communication', records.communication.name, scoped(records.communication));
    await page.waitForFunction((body) => Array.from(document.querySelectorAll('textarea')).some((node) => node.value === body), records.communication.content.body);
    assert.equal(await page.locator('.ant-form-item-explain-error').count(), 0);
    await snapshot('07-01-05-view1-image525-current', 'image525.png');
    pass('image525 existing complete persisted communication draft at 1440x810 DPR2');
  } else name = await communicationFlow();
  assert.equal(report.screenshots.filter((item) => item.reference).length, 12, 'All 12 reference canvases captured');
  await printEntry(records);
  await mobileAndShared(records, name);
  if (readonly) assert.equal(uiCommands, 0, 'Final reference pass performs no business mutations');
  assert.deepEqual(report.errors, []); assert.deepEqual(report.failures, []);
  pass('real reference workflow has no browser exceptions or API/asset failures');
}
main().catch(async (error) => {
  report.error = { step, message: error.message };
  if (page) { await page.screenshot({ path: path.join(out, 'failure.png'), animations: 'disabled', fullPage: false }).catch(() => {}); report.visible = (await page.locator('body').innerText().catch(() => '')).slice(-6000); }
  console.error(JSON.stringify(report.error)); process.exitCode = 1;
}).finally(async () => {
  report.finished_at = new Date().toISOString();
  fs.writeFileSync(path.join(out, 'results.json'), JSON.stringify(report, null, 2), { mode: 0o600 });
  if (context) await context.close(); if (browser) await browser.close();
  console.log('V10_REFERENCE_CHECKS', report.checked.length);
});
