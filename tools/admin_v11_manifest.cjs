// Evaluate only local declarative TypeScript screen specifications for QA coverage.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.resolve(__dirname, '..');
const ts = require(path.join(root, 'frontend/node_modules/typescript'));
function load(name, exported) {
  const source = fs.readFileSync(path.join(root, 'frontend/src/admin', name), 'utf8');
  const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
  const sandbox = { exports: {} };
  vm.runInNewContext(code, sandbox, { filename: name });
  return sandbox.exports[exported];
}
const screens = [...load('peopleAccessDictionary.ts', 'screensA'), ...load('rulesInterfacesOperations.ts', 'screensB')];
if (screens.length !== 72 || screens.reduce((n, s) => n + s.views.length, 0) !== 114) throw new Error('V11 state/view coverage changed');
const target = process.argv[2];
if (!target) throw new Error('Provide a manifest output path');
fs.writeFileSync(target, JSON.stringify(screens, null, 2));
console.log('V11 administration manifest: 72 states / 114 views');
