/* Actual private-QA operations; all records come from the synthetic operations fixture. */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright');
const O='/home/zyd/frappe/operations/rehab-discharge-20261102',base='http://127.0.0.1:18115';
const f=JSON.parse(fs.readFileSync(O+'/admin-v11-fixture.json','utf8'));
const fixture=JSON.parse(fs.readFileSync(O+'/admin-v11-operations-fixture.json','utf8'));
assert.equal(fixture.synthetic,true);assert.equal(fixture.site,'test_rehab_adminv11_20261106');
const out=O+'/admin-v11-ui';const report={workflows:[],errors:[],screenshots:[]};
let browser,contexts=[],page,dialog,saved,step='login';
async function login(role){const context=await browser.newContext({viewport:{width:1366,height:900}});contexts.push(context);assert.equal((await context.request.post(base+'/api/method/login',{form:{usr:f.users[role].user,pwd:f.users[role].password}})).status(),200);const next=await context.newPage();next.on('pageerror',e=>report.errors.push(e.message));return{context,page:next};}
async function loaded(){await page.getByTestId('admin-v11-workspace').waitFor();await page.waitForFunction(()=>!document.querySelector('.ant-spin-spinning'));assert.deepEqual(await page.locator('.ant-alert-error').allTextContents(),[]);}
async function open(module,view,name){await page.goto(`${base}/rehab/12/${module}?view=${view}&record=${name}`,{waitUntil:'networkidle'});await loaded();}
async function detail(context,module,name){const r=await context.request.get(base+'/api/method/rehab.admin_api.detail',{params:{module,name}});assert.equal(r.status(),200);return(await r.json()).message;}
async function select(locator,text){const id=await locator.getAttribute('id');await locator.click();await page.getByText(text,{exact:true}).and(page.locator(`.ant-select-dropdown:has([id="${id}_list"]) .ant-select-item-option-content`)).click();}
async function screenshot(name){await page.screenshot({path:path.join(out,name+'.png'),fullPage:true,animations:'disabled'});report.screenshots.push(name+'.png');}
async function submitDialog(label){const dialog=page.getByRole('dialog');await dialog.getByRole('button',{name:label,exact:true}).click();await dialog.waitFor({state:'hidden'});await loaded();}
(async()=>{try{
 browser=await chromium.launch({headless:true,executablePath:'/home/zyd/.cache/ms-playwright/chromium-1228/chrome-linux/chrome',args:['--no-sandbox']});
 if(!process.env.ADMIN_V11_SECURITY_ONLY){
 const ops=await login('ops');page=ops.page;
 step='inspection draft retains incomplete checks without claiming completion';
 await open('07','12-07-05',fixture.inspection_in_progress);
 const inspectionPlan=await detail(ops.context,'07',fixture.inspection_in_progress);
 assert.equal(await page.getByRole('button',{name:'保存检查反馈草稿',exact:true}).isDisabled(),false);
 await page.getByRole('button',{name:'保存检查反馈草稿',exact:true}).click();
 dialog=page.getByRole('dialog');await dialog.waitFor();assert.equal(await dialog.locator('.admin-action-check').count(),inspectionPlan.data.checks.length);
 await dialog.locator('textarea[id="reason"]').fill('【演示】部分检查尚未完成，保存真实反馈草稿');
 await screenshot('inspection-draft-form');await submitDialog('保存检查反馈草稿');
 saved=await detail(ops.context,'07',fixture.inspection_in_progress);assert.equal(saved.status,'In Progress');assert.equal(saved.result.feedback_draft.inspection_checks.length,inspectionPlan.data.checks.length);assert(saved.result.feedback_draft.inspection_checks.every(r=>r.state==='NotChecked'));assert(!saved.result.inspection_report);
 console.log('INSPECTION_POST_SAVE_BUTTONS',JSON.stringify(await page.getByRole('button').allTextContents()),'URL',page.url());
 await page.getByRole('button',{name:'提交巡检报告',exact:true}).click();dialog=page.getByRole('dialog');await dialog.waitFor();
 assert((await dialog.locator('textarea[id="reason"]').inputValue()).includes('尚未完成'));
 await dialog.getByRole('button',{name:'提交巡检报告',exact:true}).click();assert((await dialog.innerText()).includes('尚未检查的项目不能正式提交'));
 await dialog.getByRole('button',{name:/取\s*消/}).click();await dialog.waitFor({state:'hidden'});
 report.workflows.push('inspection draft preserves NotChecked; formal submission cannot turn it into Pass');
 step='inspection issue opens the idempotent existing administrative incident';
 await open('07','12-07-05',fixture.inspection_reported);await page.getByRole('button',{name:'异常转工单',exact:true}).click();dialog=page.getByRole('dialog');
 await dialog.locator('input[id="check_key"]').click();await page.locator('.ant-select-dropdown:visible .ant-select-item-option-content').first().click();
 await dialog.locator('textarea[id="reason"]').fill('【演示】本次浏览器核对沿用原故障证据');await submitDialog('异常转工单');
 await page.waitForURL(/view=12-07-04/);assert([fixture.existing_incident,fixture.new_incident].includes(new URL(page.url()).searchParams.get('record')));
 report.workflows.push('inspection failure links to the actual incident without creating a duplicate');
 step='remote actual registration retains real evidence and external status';
 await open('06','12-06-04',fixture.remote_in_progress);const remote=await detail(ops.context,'06',fixture.remote_in_progress);
 await page.getByRole('button',{name:'登记实际会话与录像证据',exact:true}).click();dialog=page.getByRole('dialog');
 const plus=(value,seconds)=>new Date(new Date(value.replace(' ','T')+'Z').getTime()+seconds*1000).toISOString().slice(0,19).replace('T',' ');
 const start=plus(remote.reviewed_at.slice(0,19),2),end=plus(remote.reviewed_at.slice(0,19),30);
 await dialog.locator('input[id="session_id"]').fill('qa-ui-session-'+fixture.nonce);
 await dialog.locator('input[id="started_at"]').fill(start);await dialog.locator('input[id="started_at"]').press('Enter');
 await dialog.locator('input[id="finished_at"]').fill(end);await dialog.locator('input[id="finished_at"]').press('Enter');
 await dialog.locator('input[id="recording_reference"]').fill('【演示】院内录像关联-'+fixture.nonce);
 await dialog.locator('input[id="evidence_reference"]').fill('【演示】已上传会话PDF-'+fixture.nonce);
 await dialog.locator('textarea[id="reason"]').fill('【演示】核对实际授权窗口内的会话登记，不宣称外平台已连接');
 await screenshot('remote-actual-session-form');await submitDialog('登记实际会话与录像证据');
 saved=await detail(ops.context,'06',fixture.remote_in_progress);assert.equal(saved.status,'Pending Verification');assert.equal(saved.result.remote_session.recording_verified,false);assert.equal(saved.result.remote_session.external_connection_opened,false);
 report.workflows.push('remote session actual times and recording reference persisted without claiming provider verification');
 step='independent remote registration verification';
 const security=await login('security');page=security.page;await open('06','12-06-04',fixture.remote_pending_verification);
 await page.getByRole('button',{name:'核验会话登记',exact:true}).click();dialog=page.getByRole('dialog');
 await dialog.locator('input[id="evidence_reference"]').fill('【演示】独立登记核验PDF-'+fixture.nonce);await dialog.locator('textarea[id="reason"]').fill('【演示】核对批准范围、登记时段及已有PDF关联，不代替录像平台核验');
 await submitDialog('核验会话登记');saved=await detail(security.context,'06',fixture.remote_pending_verification);assert.equal(saved.status,'Completed');assert.equal(saved.result.recording_verified,false);
 report.workflows.push('independent reviewer completes registration verification while external recording remains unverified');
 }
 step='security remediation draft selects three actual independent PDF files';
 const responsible=await login('responsible');page=responsible.page;await open('06','12-06-09',fixture.security_issue_in_progress);const issue=await detail(responsible.context,'06',fixture.security_issue_in_progress);assert.equal(issue.result.attachments.length,3);
 await page.getByRole('button',{name:'保存反馈草稿',exact:true}).click();dialog=page.getByRole('dialog');
 for(const [index,key] of ['change_approval','implementation','selftest'].entries()){
  await dialog.locator(`input[id="${key}_reference"]`).fill('【演示】'+key+'-'+fixture.nonce);
  await select(dialog.locator(`input[id="classified_evidence_${key}"]`),issue.result.attachments[index].file_name);
 }
 await dialog.locator('textarea[id="reason"]').fill('【演示】保存分类实施证据，正式提交前仍需逐项核验');await screenshot('security-classified-evidence');await submitDialog('保存反馈草稿');
 saved=await detail(responsible.context,'06',fixture.security_issue_in_progress);assert.equal(saved.status,'In Progress');assert.equal(new Set(Object.values(saved.result.feedback_draft.classified_evidence)).size,3);
 await page.getByRole('button',{name:'提交复测',exact:true}).click();dialog=page.getByRole('dialog');await dialog.locator('input[id="evidence_reference"]').fill('【演示】三类实施证据-'+fixture.nonce);await submitDialog('提交复测');
 saved=await detail(responsible.context,'06',fixture.security_issue_in_progress);assert.equal(saved.status,'Pending Verification');assert.equal(new Set(Object.values(saved.result.implementation_details.classified_evidence)).size,3);
 report.workflows.push('security remediation retains classified independent PDFs through draft and formal feedback');
 assert.deepEqual(report.errors,[]);console.log('ADMIN_V11_OPERATIONS_BROWSER_PASS '+report.workflows.length+' workflows');
}catch(error){report.failure={step,message:String(error.message).slice(0,1800)};if(page)report.buttonState=await page.locator('.admin11-footer button').evaluateAll(nodes=>nodes.map(node=>({text:node.textContent,disabled:node.disabled,ancestors:[node,...function*(n){while(n.parentElement){n=n.parentElement;yield n;}}(node)].filter(n=>n.getAttribute('aria-hidden')||n.inert).map(n=>({tag:n.tagName,hidden:n.getAttribute('aria-hidden'),inert:n.inert}))})));console.error('ADMIN_V11_OPERATIONS_BROWSER_FAILED',JSON.stringify({ ...report.failure,buttonState:report.buttonState }));if(page)await screenshot('operations-failed');process.exitCode=1;}
finally{fs.writeFileSync(path.join(out,process.env.ADMIN_V11_SECURITY_ONLY?'operations-security-results.json':'operations-browser-results.json'),JSON.stringify(report,null,2));for(const c of contexts)await c.close();await browser?.close();}})();
