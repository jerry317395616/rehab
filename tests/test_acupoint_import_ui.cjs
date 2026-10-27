// Exercise the actual list-view handler with a synthetic browser and API.
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
let dialog, button, change, refreshes = 0;
const calls = [];
const notices = [];
const result = { value: '', text(v) { this.value = v; }, empty() { this.value = ''; } };
const upload = { append() {}, find() { return { on(_event, fn) { change = fn; } }; } };
const values = { company: 'TEST', source_reference: 'TEST only', source_version: 'v1' };
class Dialog {
  constructor(options) { Object.assign(this, options); this.fields_dict = {upload: {$wrapper: upload}, result: {$wrapper: result}}; dialog = this; }
  get_values() { return {...values}; }
  async set_value(key, value) { values[key] = value; }
  set_primary_action(label, fn) { this.label = label; this.handler = fn; }
  show() {}
  hide() { this.hidden = true; }
}
const frappe = {
  listview_settings: {}, user: {has_role: role => role === 'Rehab Manager'}, session: {user: 'test'},
  ui: {Dialog}, msgprint: text => notices.push(text),
  async call(request) {
    calls.push(request);
    if (request.method.endsWith('.ear_reference')) return {message: {content: 'EAR CSV', source_reference: 'EAR CC BY', source_version: 'ear-snapshot'}};
    if (request.method.endsWith('.reference')) return {message: {content: 'REFERENCE CSV', source_reference: 'CC BY 4.0', source_version: 'snapshot'}};
    return request.method.endsWith('.preview')
      ? {message: {count: 1, counts: {Meridian: 1, Body: 0, Ear: 0}, digest: 'digest'}}
      : {message: {count: 1}};
  },
};
vm.runInNewContext(fs.readFileSync('rehab/public/js/acupoint_import.js', 'utf8'), {frappe, TextDecoder, JSON});
frappe.listview_settings['Rehab Acupoint'].onload({page: {add_inner_button(_label, action) { button = action; }}, refresh() { refreshes++; }});
button();
const file = text => ({size: Buffer.byteLength(text), arrayBuffer: async () => Uint8Array.from(Buffer.from(text)).buffer});
(async () => {
  await dialog.primary_action();
  assert.equal(calls.length, 0); assert(notices.length);
  await change.call({files: [file('TEST CSV')]});
  await dialog.primary_action();
  assert.equal(calls.length, 1); assert.equal(dialog.label, '确认导入'); assert(result.value.includes('未启用草稿'));
  values.source_version = 'changed';
  await dialog.primary_action();
  assert.equal(calls.length, 1); assert(result.value.includes('重新预检'));
  await dialog.primary_action();
  assert.equal(calls.length, 2);
  await dialog.primary_action();
  assert.equal(calls.length, 3); assert.equal(calls[2].args.expected_digest, 'digest');
  assert.equal(refreshes, 1); assert(dialog.hidden);
  button();
  await dialog.fields.find(x => x.fieldname === 'reference').click();
  assert(result.value.includes('不含耳穴')); assert.equal(values.source_reference, 'CC BY 4.0');
  await dialog.primary_action();
  assert.equal(calls.at(-1).method, 'rehab.acupoint_import.preview');
  assert.equal(calls.at(-1).args.content, 'REFERENCE CSV');
  await dialog.fields.find(x => x.fieldname === 'ear_reference').click();
  assert(result.value.includes('不是国标编码')); assert.equal(dialog.label, '预检');
  await dialog.primary_action();
  assert.equal(calls.at(-1).args.content, 'EAR CSV');
  assert.equal(calls.at(-1).args.source_reference, 'EAR CC BY');
  console.log('PASS synthetic preview, invalidation, confirm and refresh');
})().catch(error => { console.error(error); process.exitCode = 1; });
