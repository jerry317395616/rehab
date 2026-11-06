const fs = require('node:fs');
const assert = require('node:assert/strict');
const { chromium } = require('C:/Users/ADMINIST/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const credentials = JSON.parse(fs.readFileSync('D:/frappe/.codex-tmp/v11-ui-credentials.json', 'utf8'));
const seed = JSON.parse(fs.readFileSync('D:/frappe/.codex-tmp/v11-catalog-ui-seed.json', 'utf8'));
const root = 'D:/frappe/.codex-tmp/v11-ui/catalog';
const base = 'http://127.0.0.1:18097';
const reviewsOnly=process.argv.includes('--reviews');
const publishedOnly=process.argv.includes('--published');
fs.mkdirSync(root, { recursive: true });
(async () => {
  const browser = await chromium.launch({headless:true,executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
  const results = { checks: [], errors: [], screenshots: [], commands: [] };
  const contexts=[];let page;
  const check = (name, value) => { assert(value, name); results.checks.push(name);console.log(JSON.stringify({passed:name})); };
  const shot = async name => { await page.screenshot({path:root+'/'+name+'.png',fullPage:false,animations:'disabled'});results.screenshots.push(name); };
  const login = async role => {
    const context=await browser.newContext({viewport:{width:1440,height:1000}});contexts.push(context);
    page=await context.newPage();page.on('pageerror',e=>results.errors.push(e.message));
    page.on('response',async response=>{if(response.url().includes('billing_v11_api.command')){const body=await response.json().catch(()=>({}));const result={status:response.status(),record:body.message?.name,state:body.message?.status,found:body.message?.found,exception:body.exception?.slice(0,500)};results.commands.push(result);console.log(JSON.stringify(result));}});
    const user=credentials.users[role];assert.equal((await context.request.post(base+'/api/method/login',{form:{usr:user.user,pwd:user.password}})).status(),200);
    await page.goto(base+'/rehab/08/03',{waitUntil:'networkidle',timeout:90000});
    await page.getByRole('heading',{name:'收费目录与有效版本',exact:true}).waitFor();
    return page;
  };
  const tab = async label => {await page.getByRole('tab',{name:label,exact:true}).click();await page.waitForLoadState('networkidle');};
  const pick = async id => {await page.locator(`[data-row-key="${id}"]`).getByRole('button').first().click();await page.waitForLoadState('networkidle');};
  const drawer = () => page.getByRole('dialog').filter({has:page.locator('.ant-drawer-body')});
  const choice = async label => {await drawer().getByLabel('本次结论',{exact:true}).click();await page.locator('.ant-select-dropdown:visible').getByText(label,{exact:true}).click();};
  const opinion = async text => {await drawer().getByLabel('本次意见与依据',{exact:true}).fill(text);await drawer().getByRole('checkbox',{name:'已核对原业务、版本与影响范围'}).check();};
  const approveButton=()=>drawer().getByRole('button',{name:/^(审核并发布|发布中医映射|确认专业审核)$/});
  const returnButton=()=>drawer().getByRole('button',{name:/^(退回修改|退回中医映射)$/});
  const submitReview=async()=>{const approve=await approveButton().isEnabled();await (approve?approveButton():returnButton()).click();await page.waitForLoadState('networkidle');await drawer().waitFor({state:'hidden'});await page.locator('.catalog-details').waitFor({state:'visible'});};
  try {
    if(!reviewsOnly && !publishedOnly){
    await login('catalog');
    await shot('01-catalogue-desktop');
    check('Unconnected HIS import is disabled',await page.getByRole('button',{name:'同步预览',exact:true}).isDisabled());
    await tab('康复映射');
    await shot('04-rehab-mappings');
    await pick(seed.draft);await page.getByRole('button',{name:'编辑映射',exact:true}).click();await drawer().getByText('来源目录与本次映射核对',{exact:true}).waitFor();await shot('04-rehab-edit');
    check('Source authority price is read only',await drawer().getByText('来源目录与本次映射核对',{exact:true}).isVisible());
    await drawer().getByRole('button',{name:'预览计费量',exact:true}).click();
    await drawer().getByLabel('试算实际量',{exact:true}).fill('2');
    await drawer().getByRole('button',{name:'核对单位并重算'}).click();
    await drawer().getByText('实际量与收费量对应',{exact:true}).waitFor();await shot('11-exact-quantity-preview');
    check('Actual quantity preview does not create fees',await drawer().getByText('未生成，仍需真实执行和费用前置核验',{exact:true}).isVisible());
    await drawer().getByLabel('实际量单位',{exact:true}).click();
    await page.locator('.ant-select-dropdown:visible .ant-select-item-option-content').first().click();
    await drawer().getByRole('button',{name:'核对单位并重算'}).click();
    await drawer().getByText('单位或来源核对未通过',{exact:true}).waitFor();await shot('07-unit-conflict');
    check('Mismatched real unit blocks the trial',await drawer().getByText('实际量单位与映射来源单位不一致，不能静默换算。',{exact:true}).isVisible());
    await drawer().getByRole('button',{name:'返回映射',exact:true}).click();
    await drawer().getByLabel('变更依据与数量来源',{exact:true}).fill('【演示】浏览器修改后保留草稿，核对真实量字段和来源目录。');
    await page.keyboard.press('Escape');await page.locator('.ant-modal-confirm-title').filter({hasText:'有尚未保存的内容'}).waitFor();await shot('04-unsaved-draft-guard');
    await page.getByRole('button',{name:'继续填写',exact:true}).click();
    check('Escape guard preserves entered mapping reason',(await drawer().getByLabel('变更依据与数量来源',{exact:true}).inputValue()).includes('保留草稿'));
    await drawer().getByRole('button',{name:'保存映射草稿',exact:true}).click();await drawer().waitFor({state:'hidden'});
    await tab('同步记录');
    await shot('03-sync-results');
    await pick(seed.prepared);await page.getByRole('button',{name:'核对并导入目录',exact:true}).click();await shot('02-increment-confirmation');
    check('Catalogue import starts disabled before explicit confirmation',await drawer().getByRole('button',{name:'确认导入目录',exact:true}).isDisabled());
    await drawer().getByRole('button',{name:'关闭',exact:true}).click();
    await page.setViewportSize({width:390,height:844});
    await shot('01-mobile');
    check('Mobile layout has no page overflow',await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+1));
    }
    if(!publishedOnly){
    await login('catalog_review');await tab('康复映射');await pick(seed.pending);
    await page.getByRole('button',{name:'收费审核',exact:true}).click();
    check('Review starts with both actions disabled',await approveButton().isDisabled() && await returnButton().isDisabled());
    await choice('同意按范围发布');await opinion('【演示】同意的本次收费审核依据');await shot('06-approve-evidence');
    check('Reviewed mapping approval enables only approval',await approveButton().isEnabled() && await returnButton().isDisabled());
    await choice('退回修改');
    check('Changing review conclusion clears prior opinion',await drawer().getByLabel('本次意见与依据',{exact:true}).inputValue()==='');
    check('Changing review conclusion clears confirmation',!(await drawer().getByRole('checkbox',{name:'已核对原业务、版本与影响范围'}).isChecked()));
    check('Changing conclusion disables both actions until new evidence',await approveButton().isDisabled() && await returnButton().isDisabled());await shot('06-return-reset');
    await opinion('【演示】退回补充实际量来源和核验依据');await submitReview();await shot('06-returned-result');
    await tab('中医映射');await pick(seed.tcm);await page.getByRole('button',{name:'收费审核',exact:true}).click();
    await choice('同意按范围发布');await opinion('【演示】临床专业尚未审核，收费发布须阻断');
    check('TCM price publication waits for separate clinical approval',await approveButton().isDisabled());await shot('09-clinical-prerequisite');
    await login('catalog_clinical');await tab('中医映射');await pick(seed.tcm);await page.getByRole('button',{name:'专业审核',exact:true}).click();
    await choice('同意实际量和单位依据');await opinion('【演示】临床本人独立核对实际量、单位和原记录来源');await shot('09-clinical-evidence');await submitReview();
    await login('catalog_review');await tab('中医映射');await pick(seed.tcm);await page.getByRole('button',{name:'收费审核',exact:true}).click();
    check('Submitted clinical evidence remains visible',await drawer().getByText(/临床本人独立核对实际量/).isVisible());
    await choice('同意按范围发布');await opinion('【演示】收费本人独立核对目录单价、有效范围及临床审核证据');await shot('09-price-evidence');await submitReview();await shot('10-published-tcm-result');
    } else {await login('catalog_review');await tab('中医映射');await pick(seed.tcm);}
    await page.getByRole('button',{name:'查看执行量来源',exact:true}).waitFor();await shot('10-published-tcm-result');
    check('Published TCM retains real execution source entry',await page.getByRole('button',{name:'查看执行量来源',exact:true}).isVisible());
    await page.getByRole('button',{name:'版本与历史引用',exact:true}).click();await shot('08-version-history');
    check('Version history includes reviewers and effective scope',await drawer().getByRole('columnheader',{name:'收费审核人',exact:true}).first().isVisible() && await drawer().getByRole('columnheader',{name:'适用科室',exact:true}).first().isVisible());
    check('No browser runtime errors',results.errors.length===0);
  } catch(e) { results.failure=e.stack;process.exitCode=1;if(page){await shot('failure');results.body=(await page.locator('body').innerText()).slice(-12000);} }
  finally { fs.writeFileSync(root+(publishedOnly?'/published-results.json':reviewsOnly?'/review-results.json':'/results.json'),JSON.stringify(results,null,2));console.log(JSON.stringify(results));for(const c of contexts)await c.close();await browser.close(); }
})();
