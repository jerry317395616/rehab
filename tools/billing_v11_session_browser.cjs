/* Native login/CSRF checks: no financial writes and no token output. */
const fs=require('node:fs'),assert=require('node:assert/strict');
const{request}=require('C:/Users/ADMINIST/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const base='http://127.0.0.1:18097',root='D:/frappe/.codex-tmp';
(async()=>{const context=await request.newContext({baseURL:base}),guest=await request.newContext({baseURL:base}),checks=[];
try{
 const auth=JSON.parse(fs.readFileSync(root+'/v11-ui-credentials.json','utf8')).users.billing;
 const login=await context.post('/api/method/login',{form:{usr:auth.user,pwd:auth.password}});if(login.status()!==200){const failure=await login.json();console.log(JSON.stringify({error_type:failure.exc_type,messages:failure._server_messages}));}assert.equal(login.status(),200,'Native login');
 const pages=await Promise.all(Array.from({length:6},async(_,i)=>{const response=await context.get('/rehab/08/01?parallel_read='+i);assert.equal(response.status(),200);const html=await response.text();const token=html.match(/name="frappe-csrf-token" content="([^"]+)"/);assert.ok(token?.[1]);return token[1];}));
 assert.equal(new Set(pages).size,1);checks.push('Six concurrent first-page requests succeed with one native session token');
 const valid=await context.post('/api/method/frappe.auth.get_logged_user',{headers:{'X-Frappe-CSRF-Token':pages[0]},form:{}});assert.equal(valid.status(),200,'Valid native CSRF POST: '+(await valid.json()).exc_type);assert.equal((await valid.json()).message,auth.user);checks.push('The shared native token authenticates a harmless POST');
 const invalid=await context.post('/api/method/frappe.auth.get_logged_user',{headers:{'X-Frappe-CSRF-Token':'invalid-test-token'},form:{}});assert.equal(invalid.status(),400,'Bad native CSRF POST');checks.push('Incorrect token remains rejected by native CSRF validation');
 assert.equal((await guest.get('/api/method/rehab.billing_v11_api.bootstrap')).status(),401);checks.push('Guest remains denied protected billing data');
 fs.writeFileSync(root+'/v11-session-browser-results.json',JSON.stringify({checks,errors:[]},null,2));console.log(JSON.stringify({checks,errors:[]}));
}finally{await context.dispose();await guest.dispose();}})().catch(e=>{console.error(e.message);process.exitCode=1;});
