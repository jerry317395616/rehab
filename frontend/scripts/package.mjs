import { createHash } from 'node:crypto';
import { cp, mkdir, readdir, readFile, rm, writeFile } from 'node:fs/promises';
import path from 'node:path';

const root = path.resolve(import.meta.dirname, '../..');
const dist = path.join(root, 'frontend/dist');
const target = path.join(root, 'rehab/public/frontend');
await mkdir(target, { recursive: true });
// Remove only this app's previous generated build, preserving no unrelated paths.
for (const entry of await readdir(target))
  await rm(path.join(target, entry), { recursive: true, force: true });
await cp(dist, target, { recursive: true });
const files = {};
async function walk(dir, prefix = '') {
  for (const item of await readdir(dir, { withFileTypes: true })) {
    const name = `${prefix}${item.name}`;
    if (item.isDirectory()) await walk(path.join(dir, item.name), `${name}/`);
    else
      files[name] = createHash('sha256')
        .update(await readFile(path.join(dir, item.name)))
        .digest('hex');
  }
}
await walk(target);
const html = await readFile(path.join(target, 'index.html'), 'utf8');
const scripts = [...html.matchAll(/<script[^>]+src="([^"]+)"/g)].map((x) => x[1]);
const styles = [...html.matchAll(/<link[^>]+href="([^"]+\.css)"/g)].map((x) => x[1]);
if (!scripts.length || scripts.some((s) => !s.startsWith('/assets/rehab/frontend/')))
  throw new Error('Unexpected SPA asset paths');
await writeFile(
  path.join(target, 'manifest.json'),
  JSON.stringify({ schema: 1, version: 'v11-administration-billing-20261106', scripts, styles, files }, null, 2),
);
console.log(`Packaged ${Object.keys(files).length} frontend assets.`);
