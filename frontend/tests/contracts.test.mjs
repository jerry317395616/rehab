import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
const catalog=JSON.parse(await readFile(new URL('../src/spec/catalog.json',import.meta.url),'utf8'));
test('V6 administration has seven routes and 72 unique state contracts',()=>{
  assert.deepEqual(catalog.map(m=>m.module),['01','02','03','04','05','06','07']);
  const states=catalog.flatMap(m=>m.states);assert.equal(states.length,72);assert.equal(new Set(states.map(s=>s.id)).size,72);
  assert.equal(states.flatMap(s=>s.views).length,114);
});
test('production build only loads app-owned local assets',async()=>{
  const manifest=JSON.parse(await readFile(new URL('../../rehab/public/frontend/manifest.json',import.meta.url),'utf8'));
  assert.ok(manifest.scripts.length>0);for(const url of [...manifest.scripts,...manifest.styles])assert.ok(url.startsWith('/assets/rehab/frontend/'));
});
test('browser does not persist sessions or management forms in local storage',async()=>{
  const source=await readFile(new URL('../src/services/api.ts',import.meta.url),'utf8');
  assert.ok(source.includes("credentials: 'same-origin'"));assert.ok(source.includes('X-Frappe-CSRF-Token'));assert.ok(!source.includes('localStorage'));
});
