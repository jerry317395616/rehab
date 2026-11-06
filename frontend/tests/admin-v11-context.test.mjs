import assert from 'node:assert/strict';
import fs from 'node:fs';
import { createRequire } from 'node:module';
import test from 'node:test';
import vm from 'node:vm';
import ts from 'typescript';

const require = createRequire(import.meta.url);
function load(name) {
  const source = fs.readFileSync(new URL(`../src/admin/${name}`, import.meta.url), 'utf8');
  const compiled = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const exports = {};
  vm.runInNewContext(compiled, {
    exports,
    require: (name) => name === 'dayjs' ? require(name) : {},
    URLSearchParams,
  });
  return exports;
}
const { objectRoute, nativeDefaults, outputScreen } = load('context.ts');
const { serializeActionExtra, actionChecklists } = load('ActionForm.tsx');
const plain = (value) => JSON.parse(JSON.stringify(value));

test('同对象视图切换保留草稿，换对象、来源或办理模式必须重新核对', () => {
  assert.equal(objectRoute('/rehab/12/01', '?view=12-01-04&native=A&source=staff&tab=identity'), objectRoute('/12/01', '?tab=materials&source=staff&native=A&view=12-01-04'));
  assert.equal(objectRoute('/12/01', '?view=12-01-04&native=A&source=staff&tab=identity'), objectRoute('/12/01', '?tab=materials&source=staff&native=A&view=12-01-04'));
  for (const search of ['?view=12-01-04&native=B&source=staff', '?view=12-01-04&native=A&source=employees', '?view=12-01-04&native=A&source=staff&workflow=other']) {
    assert.notEqual(objectRoute('/12/01', '?view=12-01-04&native=A&source=staff'), objectRoute('/12/01', search));
  }
});

test('人员来源版本与绑定只来自所选原生记录，不猜测缺失院区', () => {
  const value = nativeDefaults('staff', { name: 'P-1', modified: '2026-11-06 08:00:00', practitioner_name: '测试人员', user_id: 'staff@example.invalid' }, {});
  assert.equal(value.staff, 'P-1');
  assert.equal(value.expected_source_version, '2026-11-06 08:00:00');
  assert.equal(value.user, 'staff@example.invalid');
  assert.equal(Object.hasOwn(value, 'company'), false);
});

test('复制原生角色保留矩阵所有列，标准权限转换为明确布尔值', () => {
  const value = nativeDefaults('roles', { name: '现有角色' }, { matrix: [{ parent: 'Rehab Treatment Task', read: 1, write: 0, export: 1, print: 0, permlevel: 1, custom_dimension: '保留' }] });
  assert.deepEqual(plain(value.matrix[0]), { parent: 'Rehab Treatment Task', doctype: 'Rehab Treatment Task', read: true, write: false, export: true, print: false, permlevel: 1, custom_dimension: '保留', create: false, submit: false, cancel: false, delete: false, share: false, if_owner: false });
  assert.equal(value.role_name, '');
  assert.equal(value.role_code, '');
});

test('人员输出授权保持原有状态编号，待审核必须重新选择互斥结论', () => {
  const base = { id: '12-02-05', kind: 'role_profile', views: [], actions: [] };
  const draft = outputScreen(base, { status: 'Draft' });
  const pending = outputScreen(base, { status: 'Pending Review' });
  assert.equal(draft.id, base.id);
  assert.equal(draft.kind, 'export_permission');
  assert.equal(draft.layout, 'form');
  assert.equal(pending.layout, 'review');
  assert.deepEqual(plain(pending.actions.map((action) => action.action)), ['approve', 'return']);
  assert.equal(pending.views[0].side.fields.find((field) => field.key === 'review_comment').required, true);
});

test('实际执行序列化保留失败、不生成完成时间或成功结论', () => {
  assert.deepEqual(plain(serializeActionExtra('record_execution', { reason: ' 实际失败 ', outcome: 'Failed', started_at: '2026-11-05 10:00:00', finished_at: undefined, isolated_confirmed: false })), { reason: '实际失败', outcome: 'Failed', started_at: '2026-11-05 10:00:00', isolated_confirmed: false });
  const checks = actionChecklists.verify_restore.map((item) => ({ key: item.key, passed: false, evidence: ' 实际失败证据 ' }));
  const value = serializeActionExtra('verify_restore', { checks });
  assert.equal(value.checks.every((row) => row.passed === false), true);
  assert.equal(value.checks[0].evidence, '实际失败证据');
  assert.throws(() => serializeActionExtra('verify_restore', { checks: checks.slice(1) }), /核验清单/);
});

test('巡检草稿序列化保留未检查与实际失败，不补写结果或时间', () => {
  const value = serializeActionExtra('save_feedback', { inspection_checks: [{ key: 'login', state: 'NotChecked' }, { key: 'link', state: 'Fail', occurred_at: '2026-11-05 10:00:00', evidence: '实际失败记录' }] });
  assert.deepEqual(plain(value.inspection_checks), [{ key: 'login', state: 'NotChecked' }, { key: 'link', state: 'Fail', occurred_at: '2026-11-05 10:00:00', evidence: '实际失败记录' }]);
});
