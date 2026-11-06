/* Read-only integration of the released native-login fix and the V11 admin app. */
const fs = require('node:fs');
const assert = require('node:assert/strict');
const { request } = require('playwright');
const root = '/home/zyd/frappe/operations/rehab-discharge-20261102';
const baseURL = 'http://127.0.0.1:18115';
(async () => {
  const context = await request.newContext({ baseURL });
  const guest = await request.newContext({ baseURL });
  const checks = [];
  try {
    const auth = JSON.parse(fs.readFileSync(root + '/admin-v11-fixture.json', 'utf8')).users.admin;
    assert.equal((await context.post('/api/method/login', { form: { usr: auth.user, pwd: auth.password } })).status(), 200);
    const paths = ['/12/01', '/12/02', '/02/01', '/03/01', '/07/01', '/08/01'];
    const tokens = await Promise.all(paths.map(async (path) => {
      const response = await context.get('/rehab' + path);
      assert.equal(response.status(), 200, path);
      const match = (await response.text()).match(/name="frappe-csrf-token" content="([^"]+)"/);
      assert.ok(match?.[1], path);
      return match[1];
    }));
    assert.equal(new Set(tokens).size, 1);
    checks.push('Six concurrent first-page requests share one native session token');
    const valid = await context.post('/api/method/frappe.auth.get_logged_user', { headers: { 'X-Frappe-CSRF-Token': tokens[0] }, form: {} });
    assert.equal(valid.status(), 200);
    assert.equal((await valid.json()).message, auth.user);
    checks.push('Native CSRF authorizes a harmless authenticated POST');
    const invalid = await context.post('/api/method/frappe.auth.get_logged_user', { headers: { 'X-Frappe-CSRF-Token': 'invalid-test-token' }, form: {} });
    assert.equal(invalid.status(), 400);
    checks.push('Native CSRF still refuses an invalid token');
    for (const method of ['admin_api.bootstrap', 'billing_v11_api.bootstrap']) {
      assert.equal((await guest.get('/api/method/rehab.' + method)).status(), 401);
    }
    checks.push('Both administration and billing still reject guest access');
    fs.writeFileSync(root + '/admin-v11-session-results.json', JSON.stringify({ checks, errors: [] }, null, 2));
    console.log('ADMIN_V11_MERGED_SESSION_PASS ' + checks.length);
  } finally {
    await context.dispose();
    await guest.dispose();
  }
})().catch((error) => { console.error(error.message); process.exitCode = 1; });
