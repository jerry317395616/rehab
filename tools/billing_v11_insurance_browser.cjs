const fs=require('node:fs');const assert=require('node:assert/strict');
const {chromium}=require('C:/Users/ADMINIST/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const credentials=JSON.parse(fs.readFileSync('D:/frappe/.codex-tmp/v11-ui-credentials.json','utf8'));
const seed=JSON.parse(fs.readFileSync('D:/frappe/.codex-tmp/v11-insurance-ui-fixture.json','utf8'));
const root='D:/frappe/.codex-tmp/v11-ui/insurance';const base='http://127.0.0.1:18097';fs.mkdirSync(root,{recursive:true});
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
 const results={checks:[],errors:[],screenshots:[]};const contexts=[];let page;
 const check=(n,v)=>{assert(v,n);results.checks.push(n);};
 const shot=async n=>{await page.screenshot({path:root+'/'+n+'.png',fullPage:true});results.screenshots.push(n);};
 const settle=async()=>{await page.waitForLoadState('networkidle');};
 const login=async role=>{const context=await browser.newContext({viewport:{width:1440,height:1000}});contexts.push(context);page=await context.newPage();page.on('pageerror',e=>results.errors.push(e.message));const u=credentials.users[role];assert.equal((await context.request.post(base+'/api/method/login',{form:{usr:u.user,pwd:u.password}})).status(),200);await page.goto(base+'/rehab/08/04',{waitUntil:'networkidle',timeout:90000});await page.getByRole('tab',{name:'规则库',exact:true}).waitFor();return context;};
 const tab=async label=>{await page.getByRole('tab',{name:label,exact:true}).click();await settle();};
 const pick=async id=>{await page.locator(`[data-row-key="${id}"]`).getByRole('button').first().click();await page.getByText('当前业务号',{exact:true}).waitFor();await settle();};
 const drawer=()=>page.getByRole('dialog').filter({has:page.locator('.ant-drawer-body')});
 const choice=async(label,name)=>{await drawer().getByLabel(label,{exact:true}).click();await page.locator('.ant-select-dropdown:visible .ant-select-item-option-content').getByText(name,{exact:true}).click();};
 const opinion=async text=>{await drawer().getByLabel('本次意见与依据',{exact:true}).fill(text);await drawer().getByRole('checkbox',{name:'已核对原业务、版本与影响范围'}).check();};
 try{
   await login('insurance');await shot('01-rule-library');
   await tab('项目编码');await pick(seed.code);await shot('02-approved-native-code');
   check('Published native coding is independently identified',await page.getByRole('columnheader',{name:'医保编码',exact:true}).first().isVisible() && await page.getByRole('button',{name:'申请下一版本',exact:true}).isVisible());
   await page.getByRole('button',{name:'申请下一版本',exact:true}).click();await drawer().getByLabel('版本名称',{exact:true}).fill('【演示】未保存编码修订');await shot('02-code-mapping-edit');
   await page.keyboard.press('Escape');await page.locator('.ant-modal-confirm-title').filter({hasText:'有尚未保存的内容'}).waitFor();await shot('02-unsaved-escape');
   await page.getByRole('button',{name:'继续填写',exact:true}).click();await page.locator('.ant-modal-confirm-title').waitFor({state:'detached'});check('Escape preserves entered coding revision',(await drawer().getByLabel('版本名称',{exact:true}).inputValue()).includes('未保存编码修订'));
   await page.keyboard.press('Escape');await page.locator('.ant-modal-confirm-title').waitFor();await page.getByRole('button',{name:'放弃修改',exact:true}).click();await page.locator('.ant-modal-confirm-title').waitFor({state:'detached'});await drawer().waitFor({state:'hidden'});
   await tab('试算与处置');await pick(seed.trial);await shot('04-upgrade-trial');
   check('Trial explicitly retains historical sample identity',await page.getByText(seed.check,{exact:true}).isVisible());
   await page.setViewportSize({width:390,height:844});await shot('04-mobile');check('Mobile no document overflow',await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
   const reviewContext=await login('insurance_review');await pick(seed.rule);await page.getByRole('button',{name:'核对证据并审核',exact:true}).click();
   check('Approval initially disabled',await drawer().getByRole('button',{name:'提交本次审核结论'}).isDisabled());
   await choice('本次结论','同意按范围生效');await opinion('【演示】独立审核本次规则范围及真实封存试算证据');await shot('05-rule-approval');
   await choice('本次结论','退回修改');check('Switching decision clears approval opinion',(await drawer().getByLabel('本次意见与依据',{exact:true}).inputValue())==='');
   check('Switching decision clears confirmation',!(await drawer().getByRole('checkbox',{name:'已核对原业务、版本与影响范围'}).isChecked()));check('Return requires new reason',await drawer().getByRole('button',{name:'提交本次审核结论'}).isDisabled());await shot('05-return-clears-approval');
   await choice('本次结论','同意按范围生效');await opinion('【演示】本次重新确认实际编码、范围、版本和试算，无自动收费');await drawer().getByRole('button',{name:'提交本次审核结论'}).click();await drawer().waitFor({state:'hidden'});await settle();await shot('09-published-version');
   await tab('校验异常');await pick(seed.check);await shot('06-original-exception');await page.getByRole('button',{name:'人工复核',exact:true}).click();
   await choice('处置方式','保留阻断并交责任人核对');await drawer().getByLabel('实际复核依据',{exact:true}).fill('【演示】保留原异常，核对真实业务证据，不以人工意见放行');
   await drawer().getByLabel('选择私有PDF证据',{exact:true}).setInputFiles('D:/frappe/.codex-tmp/v11-insurance-evidence.pdf');
   await drawer().getByRole('link',{name:'v11-insurance-evidence.pdf',exact:true}).waitFor({timeout:30000});await shot('07-private-evidence-review');
   const href=await drawer().getByRole('link',{name:'v11-insurance-evidence.pdf',exact:true}).getAttribute('href');
   const fileResponse=await reviewContext.request.get(base+href);check('Controlled original-source download returns PDF',fileResponse.status()===200 && (await fileResponse.body()).subarray(0,5).toString()==='%PDF-');
   await drawer().getByRole('button',{name:'确认提交',exact:true}).click();await drawer().waitFor({state:'hidden'});await settle();await shot('07-saved-review');
   await tab('校验异常');await pick(seed.check);check('Original review evidence remains available',await page.getByRole('link',{name:'查看原私有证据',exact:true}).isVisible());
   await page.getByRole('button',{name:'按原规则重新校验',exact:true}).click();await settle();await page.getByRole('button',{name:'进入计费核对',exact:true}).waitFor();
   check('Risk result does not advance to billing as a pass',await page.getByRole('button',{name:'进入计费核对',exact:true}).isDisabled());await shot('08-original-rule-recheck');
   check('No browser errors',results.errors.length===0);
 }catch(e){results.failure=e.stack;process.exitCode=1;if(page){await shot('failure');results.body=(await page.locator('body').innerText()).slice(-12000);}}
 finally{fs.writeFileSync(root+'/results.json',JSON.stringify(results,null,2));console.log(JSON.stringify(results));for(const c of contexts)await c.close();await browser.close();}
})();
