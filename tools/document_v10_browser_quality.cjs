/* Actual UI acceptance on the explicitly isolated V10 QA site. No API mocks.
 * Fixture credentials are read privately and never included in reports. */
const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const O='/home/zyd/frappe/operations/rehab-v10-20261106';
const OLD='/home/zyd/frappe/operations/rehab-discharge-20261102';
const base='http://127.0.0.1:18096';
const f=JSON.parse(fs.readFileSync(OLD+'/v9-treatment-fixture.json','utf8'));
const prior=JSON.parse(fs.readFileSync(O+'/v10-quality-results.json','utf8'));
assert(prior.failures.length===0 && prior.created.rule && f.prefix.startsWith('QA-V9-TREATMENT-'));
const out=O+'/v10-ui-quality';fs.mkdirSync(out,{recursive:true,mode:0o700});
const report={checked:[],errors:[],failures:[],screenshots:[],created:{}};
let step='start',browser,page,context;
// Quality scope is the actual visit; these fixtures include sources without an episode link.
const query=new URLSearchParams({p:f.patient,enc:f.encounter}).toString();
const args=r=>{try{return r.request().postDataJSON()||{};}catch{return {};}};
const pass=s=>{report.checked.push(s);console.log('PASS',s);};
const shot=async(label,fullPage=false)=>{await page.screenshot({path:path.join(out,label+'.png'),animations:'disabled',fullPage});report.screenshots.push(label+'.png');};
const login=async(role)=>{assert.equal((await page.request.post(base+'/api/method/login',{form:{usr:f.users[role].user,pwd:f.users[role].password}})).status(),200);};
const rpc=async(method,data={})=>{
 const r=await page.evaluate(async({method,data})=>{const r=await fetch('/api/method/rehab.document_v10_api.'+method,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Frappe-CSRF-Token':document.querySelector('meta[name="frappe-csrf-token"]')?.content||''},body:JSON.stringify(data)});return {status:r.status,body:await r.json()};},{method,data});
 assert.equal(r.status,200,'RPC '+method);assert(!r.body.exc,'RPC '+method);return r.body.message;
};
async function go(menu,name=''){
 step='load '+menu;await page.goto(base+'/rehab/07/'+menu+'?'+query+(name?'&record='+encodeURIComponent(name):''),{waitUntil:'networkidle',timeout:60000});
 await page.locator('.qc-page').waitFor();
 assert.equal(await page.getByText('操作未完成，请核对信息后重试。',{exact:true}).count(),0);
}
async function command(action,click){
 const pending=page.waitForResponse(r=>r.url().includes('/rehab.document_v10_api.command')&&args(r).action===action,{timeout:30000});await click();const r=await pending;const body=await r.json();
 if(r.status()!==200)throw new Error('UI command '+action+' returned '+r.status()+' '+JSON.stringify(body._server_messages||body.exception||''));
 assert(body.message?.found&&body.message?.request_id,'Durable operation '+action);return body.message;
}
async function select(label,choice,root=page,search=choice){
 const control=root.getByLabel(label,{exact:true});await control.click();
 if(['规则责任人','预警责任人','整改责任人','独立复核人','指定独立专业审核人','源记录与版本','原始证据关联','规则与报表材料','培训、制度与系统说明材料'].includes(label)){await control.fill(search);}
 const listID=await control.getAttribute('aria-controls');const dropdown=listID?page.locator('.ant-select-dropdown:visible').filter({has:page.locator('[id="'+listID+'"]')}).last():page.locator('.ant-select-dropdown:visible').last();
 const option=dropdown.locator('.ant-select-item-option-content').filter({hasText:choice});await option.first().click();
}
async function date(label,value,root=page){const input=root.getByLabel(label,{exact:true});await input.fill(value);await input.press('Enter');const ok=page.locator('.ant-picker-dropdown:visible .ant-picker-ok button');if(await ok.count())await ok.click();await input.press('Tab');}
async function ready(menu,name){
 for(let i=0;i<45;i++){const d=await rpc('detail',{menu,name});if(!['Queued','Running'].includes(d.record.status)){assert.notEqual(d.record.status,'Failed',d.content.error||'Background job failure');return d;}await new Promise(resolve=>setTimeout(resolve,1000));}
 throw new Error('Background task did not finish within 45 seconds');
}
async function main(){
 browser=await chromium.launch({headless:true,executablePath:'/home/zyd/.cache/ms-playwright/chromium-1228/chrome-linux/chrome',args:['--no-sandbox']});
 context=await browser.newContext({viewport:{width:1920,height:1080},locale:'zh-CN'});page=await context.newPage();
 page.on('pageerror',e=>report.errors.push(e.stack||e.message));page.on('response',r=>{if(r.status()>=500||r.status()===403||r.status()>=400&&r.url().includes('/assets/rehab/frontend/'))report.failures.push({status:r.status(),path:new URL(r.url()).pathname});});
 await login('receiver');
 for(const width of [1920,1440,390]){await page.setViewportSize({width,height:width===390?844:1080});for(const menu of ['03','04','05']){await go(menu);assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+2),false,'Page overflow '+menu+' '+width);await shot(menu+'-list-'+width);pass(menu+' real queue layout '+width);}}
 await page.setViewportSize({width:1920,height:1080});
 for(const [menu,name,label] of [['03',prior.created.hit,'03-original-evidence'],['04',prior.created.issue,'04-existing-responsibility'],['05',prior.created.report,'05-fixed-report']]){await go(menu,name);await shot(label);}
 await go('04',prior.created.issue);await page.getByRole('button',{name:'闭环历史',exact:true}).click();await shot('04-closed-history');await page.getByRole('button',{name:'返回问题',exact:true}).click();
 if(await page.getByRole('button',{name:'关闭问题',exact:true}).isEnabled()){await page.getByRole('button',{name:'关闭问题',exact:true}).click();await shot('04-close-confirmation');await page.locator('.ant-drawer:visible').getByRole('button',{name:'返回问题',exact:true}).click();}
 await go('05');
 const opt=await rpc('options',{patient:f.patient,encounter:f.encounter,episode:f.episode});const company=opt.context?.company||opt.companies?.[0]?.name;assert(company);
 const directory=await rpc('directory',{company});const me=directory.find(r=>r.value===f.users.receiver.user);const doctor=directory.find(r=>r.value===f.users.doctor.user);assert(me&&doctor);
 step='create real metric definition';await page.getByRole('button',{name:'新增指标',exact:true}).click();
 const suffix=Date.now().toString(36);await page.getByLabel('指标名称',{exact:true}).fill('【演示】V10浏览器规则 '+suffix);await page.getByLabel('指标编码',{exact:true}).fill('QC-UI-'+suffix);
 await select('检查业务类型','评估时效');await page.getByLabel('分子定义',{exact:true}).fill('【演示】应完成时间前完成的评估任务');await page.getByLabel('分母定义',{exact:true}).fill('【演示】统计期间到期的授权评估任务');await page.getByLabel('排除条件（无排除也需明确说明）',{exact:true}).fill('取消任务排除，取数缺口分别列出');await page.getByLabel('去重口径',{exact:true}).fill('每个原始评估任务一次');
 await select('统计时间口径','原任务应完成时间');await page.getByLabel('允许时限（小时）',{exact:true}).fill('0');await select('规则责任人',me.label);assert(opt.context?.department,'Actual authorized visit department');await page.getByLabel('适用科室',{exact:true}).fill(opt.context.department);await select('预警动作','提示');await page.getByLabel('预警阈值（0–100）',{exact:true}).fill('80');await select('预警责任人',doctor.label);await select('通知渠道','站内通知');await page.getByLabel('同一事件去重间隔（小时）',{exact:true}).fill('24');
 await page.keyboard.press('Escape');await shot('05-definition-filled-1920',true);
 const saved=await command('metric_save',()=>page.getByRole('button',{name:'保存草稿',exact:true}).click());report.created.rule=saved.name;assert.equal((await rpc('detail',{menu:'05',name:saved.name})).content.rule_code,'QC-UI-'+suffix);pass('metric definition and warning persist through real UI command');
 await go('05',saved.name);await page.getByRole('button',{name:'预警规则',exact:true}).click();await shot('05-warning-1920');await page.getByRole('button',{name:'返回目录',exact:true}).click();
 const today=String(opt.date);const start=new Date(today+'T12:00:00Z');start.setUTCDate(start.getUTCDate()-2);const starts=start.toISOString().slice(0,10);const checkStart=new Date(today+'T12:00:00Z');checkStart.setUTCDate(checkStart.getUTCDate()-(3+Math.floor(Date.now()/1000)%60));const checkStarts=checkStart.toISOString().slice(0,10);
 await page.getByRole('button',{name:'试算预览',exact:true}).click();await date('统计开始日期',starts);await date('统计结束日期',today);
 const trial=await command('metric_trial',()=>page.getByRole('button',{name:'运行试算',exact:true}).click());report.created.trial=trial.name;const calc=await ready('05',trial.name);assert(calc.content.denominator>0);await go('05',trial.name);await shot('05-trial-1920');pass('actual trial runs and exposes reproducible denominator');
 await go('05',saved.name);await page.getByRole('button',{name:'版本发布申请',exact:true}).click();await page.getByText('规则版本逐字段比较',{exact:true}).waitFor();await select('指定独立专业审核人',doctor.label);await page.getByLabel('变更说明与申请依据',{exact:true}).fill('【演示】真实试算后提交独立专业审核，历史报表保留原口径。');await page.getByRole('checkbox').check();await shot('05-publication-1920',true);await command('metric_submit',()=>page.getByRole('button',{name:'提交独立专业审核',exact:true}).click());assert.equal((await rpc('detail',{menu:'05',name:saved.name})).record.status,'Pending Review');pass('actual publication request remains pending independent professional review');
 await go('05',prior.created.report);await shot('05-report-1920');await page.getByRole('button',{name:'查看指标明细',exact:true}).click();await shot('05-denominator-1920');
 await go('03');await page.getByRole('button',{name:'运行检查',exact:true}).click();const drawer=page.locator('.ant-drawer:visible');await date('统计开始日期',checkStarts,drawer);await date('统计结束日期',today,drawer);
 const rule=await rpc('detail',{menu:'05',name:prior.created.rule});await select('已生效检查规则',rule.record.title,drawer);await page.keyboard.press('Escape');await shot('03-run-form-1920');
 const batch=await command('qc_run',()=>drawer.getByRole('button',{name:'运行并预览',exact:true}).click());report.created.batch=batch.name;const checked=await ready('03',batch.name);assert(checked.hits.length>0);await go('03',batch.name);await shot('03-preview-1920');pass('real background QC run retains input snapshot and findings');
 await page.getByRole('button',{name:'确认生成问题',exact:true}).click();await drawer.getByRole('checkbox').check();const generated=await command('qc_generate_issues',()=>drawer.getByRole('button',{name:'确认生成问题',exact:true}).click());assert(generated.issue_names.length>0);report.created.issues=generated.issue_names;
 const issues=await rpc('queue',{menu:'04',filters:{company},page:1});let issue=issues.rows.find(r=>generated.issue_names.includes(r.name)&&['Unassigned','Assigned'].includes(r.status)&&r.content?.hit_snapshot?.facts?.completed_at);assert(issue,'Isolated completed-source browser issue available for UI assignment');
 await go('04',issue.name);await page.getByRole('button',{name:'分派问题',exact:true}).click();await select('整改责任人',doctor.label,drawer);await select('独立复核人',me.label,drawer);
 const tomorrow=new Date(today+'T12:00:00Z');tomorrow.setUTCDate(tomorrow.getUTCDate()+1);await date('整改截止',tomorrow.toISOString().slice(0,10)+' 16:00',drawer);await drawer.getByLabel('整改要求',{exact:true}).fill('【演示】浏览器验收真实分派，保留原始命中，不修改临床原文。');await shot('04-assignment-1920');await command('issue_assign',()=>drawer.getByRole('button',{name:'确认分派',exact:true}).click());
 issue=(await rpc('detail',{menu:'04',name:issue.name})).record;assert.equal(issue.status,'Assigned');assert.equal(issue.responsible,f.users.doctor.user);pass('new QC finding generates a distinct issue and actual UI assignment');
 await go('03',checked.hits[0].name);await shot('03-evidence-1920');await page.getByRole('button',{name:'误报复核',exact:true}).click();await drawer.getByText('原问题证据核查',{exact:true}).waitFor();await shot('03-exclusion-form-1920');await drawer.getByRole('button',{name:/^取\s*消$/}).click();
 const issueData=await rpc('detail',{menu:'04',name:issue.name});const sourceName=issueData.content.hit_snapshot.source_ref.name;report.created.issue=issue.name;
 await login('doctor');await go('04',issue.name);await page.getByRole('button',{name:'本人确认责任',exact:true}).click();await drawer.getByRole('checkbox').check();await command('issue_accept',()=>drawer.getByRole('button',{name:'本人确认接收',exact:true}).click());await go('04',issue.name);await page.getByRole('button',{name:'填写整改',exact:true}).click();
 await page.getByRole('button',{name:'提交复核',exact:true}).click();await page.locator('.ant-form-item-explain-error').first().waitFor();await shot('04-feedback-validation-1920');
 await page.getByLabel('原因分析',{exact:true}).fill('【演示】检查时存在时效逾期，原始命中保留。');await page.getByLabel('整改措施',{exact:true}).fill('【演示】核对已完成源评估及本版证据，完成时间取自真实原记录。');await date('实际完成时间',String(issueData.content.hit_snapshot.facts.completed_at).slice(0,16));await select('源记录与版本',sourceName);await page.keyboard.press('Escape');await page.getByRole('checkbox').check();await shot('04-feedback-filled-1920',true);
 await command('issue_feedback_submit',()=>page.getByRole('button',{name:'提交复核',exact:true}).click());assert.equal((await rpc('detail',{menu:'04',name:issue.name})).record.status,'Pending Review');assert.equal(await page.getByRole('button',{name:'独立复核',exact:true}).isEnabled(),false);pass('responsible actor submits actual source evidence and cannot self-review');
 await login('receiver');await go('04',issue.name);await page.getByRole('button',{name:'独立复核',exact:true}).click();await select('复核决定','退回补充');await page.getByLabel('具体缺项与补充要求',{exact:true}).fill('【演示】请补充核查范围说明，保留本轮已提交证据。');await date('补充截止',tomorrow.toISOString().slice(0,10)+' 16:00');await page.getByRole('checkbox').check();await shot('04-review-return-1920',true);await command('issue_review',()=>page.getByRole('button',{name:'退回补充',exact:true}).click());assert.equal((await rpc('detail',{menu:'04',name:issue.name})).record.status,'Returned');
 await login('doctor');await go('04',issue.name);await page.getByRole('button',{name:'填写整改',exact:true}).click();await page.getByLabel('整改措施',{exact:true}).fill('【演示】已补充：逐项核对同一患者、就诊、源评估版本和实际完成时间，原逾期事实不改写。');await page.getByRole('checkbox').check();await command('issue_feedback_submit',()=>page.getByRole('button',{name:'提交复核',exact:true}).click());
 await login('receiver');await go('04',issue.name);await page.getByRole('button',{name:'独立复核',exact:true}).click();assert((await page.getByText('一致',{exact:true}).count())>0,'Real evidence comparison');await select('复核决定','通过');await page.getByLabel('独立复核意见',{exact:true}).fill('【演示】原始证据、当前源版本、责任分离核对一致，独立复核通过。');await page.getByRole('checkbox').check();await shot('04-independent-review-1920',true);await command('issue_review',()=>page.getByRole('button',{name:'复核通过',exact:true}).click());assert.equal((await rpc('detail',{menu:'04',name:issue.name})).record.status,'Approved');
 await go('04',issue.name);await page.getByRole('button',{name:'关闭问题',exact:true}).click();await drawer.getByLabel('关闭意见',{exact:true}).fill('【演示】源记录实际已完成，独立复核通过后另行关闭。');await drawer.getByRole('checkbox').check();await shot('04-final-close-1920');await command('issue_close',()=>drawer.getByRole('button',{name:'确认关闭',exact:true}).click());const closed=await rpc('detail',{menu:'04',name:issue.name});assert.equal(closed.record.status,'Closed');assert.equal(closed.content.rounds.length,2);await go('04',issue.name);await page.getByRole('button',{name:'闭环历史',exact:true}).click();await shot('04-full-closure-history-1920',true);pass('return, supplementary submission, independent approval and separate closure preserve both evidence rounds');
 await login('doctor');await go('05',saved.name);await page.getByRole('button',{name:'专业审核待办',exact:true}).click();await select('审核决定','批准并安排生效');await page.getByLabel('专业审核意见',{exact:true}).fill('【演示】试算及同版定义预警配置核对通过，指定未来时间生效。');await date('生效时间',tomorrow.toISOString().slice(0,10)+' 09:00');await page.getByRole('checkbox').check();await shot('05-independent-review-1920',true);await command('metric_review',()=>page.getByRole('button',{name:'批准并安排生效',exact:true}).click());assert.equal((await rpc('detail',{menu:'05',name:saved.name})).record.status,'Scheduled');pass('independent professional UI approval schedules future effective version');
 await login('receiver');await go('05',prior.created.rule);await page.getByRole('button',{name:'建立新版本',exact:true}).click();await page.getByLabel('允许时限（小时）',{exact:true}).fill('1');const revision=await command('metric_save',()=>page.getByRole('button',{name:'保存草稿',exact:true}).click());report.created.revision=revision.name;await go('05',revision.name);await page.getByRole('button',{name:'版本发布申请',exact:true}).click();assert((await page.getByText('已变更',{exact:true}).count())>0);await shot('05-version-comparison-1920',true);pass('revised rule displays immutable baseline values and current changes');
 await go('05');await page.getByRole('button',{name:'评审归集',exact:true}).click();await page.getByLabel('评审任务名称',{exact:true}).fill('【演示】V10浏览器证据包 '+suffix);await page.getByLabel('材料用途与范围说明',{exact:true}).fill('【演示】按实际批准来源归集规则与已发布培训资料，记录清单和真实下载。');const ownedRule=(await rpc('detail',{menu:'05',name:saved.name})).record;await select('规则与报表材料',ownedRule.title,page,saved.name);await page.keyboard.press('Escape');
 const km=await rpc('preview',{menu:'05',action:'metric_material_options',data:{company}});const training=km.rows.find(r=>r.export_allowed);report.publishedMaterialCandidates=km.rows.length;if(training){await select('培训、制度与系统说明材料',training.title);await page.keyboard.press('Escape');report.created.material=training.name;}await shot('05-package-scope-1920',true);
 await page.getByRole('button',{name:'预览材料清单',exact:true}).click();await page.getByText('归集候选材料校验',{exact:true}).waitFor();await page.getByLabel('范围调整与缺项说明',{exact:true}).fill('【演示】仅纳入本次已核验来源；无额外未授权样本，不以空白材料补齐。');await page.getByRole('checkbox').check();await shot('05-package-preview-1920',true);const pack=await command('metric_package_generate',()=>page.getByRole('button',{name:'调整范围并生成',exact:true}).click());report.created.package=pack.name;await go('05',pack.name);await shot('05-package-result-1920',true);const downloadPending=page.waitForEvent('download');await page.getByText('下载材料包',{exact:true}).click();const download=await downloadPending;const zipPath=path.join(out,'ui-material-package.zip');await download.saveAs(zipPath);assert.equal(fs.readFileSync(zipPath).subarray(0,2).toString(),'PK');const packAfter=await rpc('detail',{menu:'05',name:pack.name});assert(packAfter.history.some(h=>h.action==='Package Downloaded'));pass('real scope preview, frozen package generation and actual audited ZIP download');
 for(const menu of ['03','04','05']){await page.setViewportSize({width:390,height:844});await go(menu,menu==='03'?checked.hits[0].name:menu==='04'?issue.name:saved.name);assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+2),false,'Detail overflow '+menu);await shot(menu+'-detail-390');}
 assert.deepEqual(report.errors,[],'No uncaught browser errors');assert.deepEqual(report.failures,[],'No source, asset or server failures');pass('all browser console and HTTP checks clean');
}
main().catch(async e=>{report.error={step,message:e.message};if(page){await shot('failure');report.visible=(await page.locator('body').innerText()).slice(-4500);}console.error(JSON.stringify(report.error));process.exitCode=1;}).finally(async()=>{fs.writeFileSync(out+'/results.json',JSON.stringify(report,null,2),{mode:0o600});if(context)await context.close();if(browser)await browser.close();console.log('V10_BROWSER_QUALITY_CHECKS',report.checked.length);});
