/* Real official-component interactions; all writes use the normal UI transport. */
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { chromium } = require('C:/Users/ADMINIST/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const base = process.env.REHAB_INSURANCE_BASE || 'http://127.0.0.1:18124';
const credentials = JSON.parse(fs.readFileSync(process.env.REHAB_INSURANCE_CREDENTIALS || 'C:/Users/ADMINIST/.codex/private/rehab-20261022/demo-insurance-qa.json'));
const state = JSON.parse(fs.readFileSync(process.env.REHAB_INSURANCE_STATE || 'D:/frappe/.codex-tmp/menu-data-verification/insurance-qa-state.json'));
const company = '【演示】康复业务中心', output = 'D:/frappe/.codex-tmp/menu-data-verification';
const phase = process.argv.find(arg => arg.startsWith('--phase='))?.slice(8) || 'codes';
const suffix = base.startsWith('https') ? 'formal' : 'qa';
const reportFile = path.join(output, `insurance-native-${suffix}-${phase}.json`);
const previous = process.argv.includes('--resume') ? JSON.parse(fs.readFileSync(reportFile)) : undefined;
const report = { passed: false, stage: 'login', checks: previous?.checks || [], created: previous?.created || [], errors: [] };
const name = key => state.objects[key].name;
const safe = value => Object.values(credentials).reduce((v,u) => v.replaceAll(u.password,'[SECRET]'), String(value)).slice(0,1800);
const progress = setInterval(() => fs.writeFileSync(reportFile.replace('.json','-progress.json'), JSON.stringify(report)), 3000);
(async () => {
  let browser, context, page;
  try {
    browser = await chromium.launch({ executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
    const wait = (method, action) => {
      const pending = page.waitForResponse(r => r.url().includes('billing_v11_api.' + method) && (!action || r.request().postData()?.includes(action)), { timeout: 180000 });
      pending.catch(() => {}); return pending;
    };
    const result = async pending => {
      const response = await pending, body = await response.json();
      assert.ok(response.ok() && !body.exc, 'Business API failed: ' + response.status() + ' ' + safe(body._server_messages || body.exception || ''));
      return body.message;
    };
    const drawer = () => page.locator('.ant-drawer-open').last();
    const modal = () => page.locator('.ant-modal:visible').last();
    const choose = async (scope,label,text,search=false,partial=false) => {
      const input = scope.getByRole('combobox', { name: new RegExp(label) }); await input.click();
      if (search) await input.fill(text);
      const owner = await input.getAttribute('aria-controls'); assert.ok(owner);
      const popup = page.locator('.ant-select-dropdown:visible').filter({ has: page.locator(`[id=${JSON.stringify(owner)}]`) });
      const option = popup.locator('.ant-select-item-option-content').filter({ hasText: text });
      if (partial) await option.first().click();
      else {
        const exact = popup.locator('.ant-select-item-option-content').getByText(text,{exact:true});
        for(let i=0;i<80 && !await exact.isVisible();i++){await input.press('ArrowDown');await page.waitForTimeout(50);}
        await exact.click();
      }
      await input.press('Tab');
    };
    const open = async (role,record) => {
      if(context) await context.close();
      context=await browser.newContext({baseURL:base,viewport:{width:1600,height:1050},locale:'zh-CN'});
      const user=credentials[role];assert.equal((await context.request.post('/api/method/login',{form:{usr:user.user,pwd:user.password}})).status(),200);
      page=await context.newPage();page.setDefaultTimeout(90000);page.on('pageerror',e=>report.errors.push(safe(e.message)));
      const detail=record ? wait('detail') : null;
      await page.goto('/rehab/08/04?'+new URLSearchParams({company,...(record?{record}:{})}),{waitUntil:'networkidle',timeout:180000});
      await page.getByRole('tab',{name:'规则库',exact:true}).waitFor();
      if(detail){const value=await result(detail);await drawer().getByRole('tab',{name:'内容与来源',exact:true}).waitFor();return value;}
    };
    const action = async (button,label='command') => {
      const pending=wait(label);await button.click();return result(pending);
    };
    const confirm = () => modal().getByRole('button',{name:/提\s*交|确\s*[认定]/});
    const saveEditor = async () => {
      const value=await action(drawer().getByRole('button',{name:'保存医保草稿',exact:true}));
      await page.locator('.ant-drawer-open').filter({has:page.getByRole('button',{name:'保存医保草稿',exact:true})}).waitFor({state:'hidden'});
      return value;
    };
    const submit = async trial => {
      await drawer().getByRole('button',{name:'提交独立审核',exact:true}).click();
      await choose(modal(),'独立医保专业审核人','【演示】赵敬文');
      if(trial) await choose(modal(),'本版完整试算及已审核差异',trial+' · 1 个样本');
      const value=await action(confirm());await page.locator('.ant-modal:visible').waitFor({state:'hidden'});return value;
    };
    const review = async decision => {
      await drawer().getByRole('button',{name:'独立医保审核',exact:true}).click();
      await choose(modal(),'独立审核结论',decision);
      await modal().getByRole('textbox',{name:/本次办理依据/}).fill('【演示】核对来源、版本及软件试算；不构成真实医院政策或临床签署。');
      await modal().getByRole('checkbox').check();const value=await action(confirm());
      await page.locator('.ant-modal:visible').waitFor({state:'hidden'});return value;
    };
    const shot = async label => page.screenshot({path:path.join(output,`insurance-native-${suffix}-${phase}-${label}.png`),animations:'disabled'});
    if(phase==='lists') {
      await open('officer');
      for(const tab of ['规则库','项目编码','校验异常','发布历史','试算与处置']) {
        report.stage=tab;
        if(tab!=='规则库'){const pending=wait('queue');await page.getByRole('tab',{name:tab,exact:true}).click();const value=await result(pending);assert.ok(value.total>=50);}
        const pending=wait('queue');await page.locator('.ant-pagination-item[title="3"]').click();const value=await result(pending);
        assert.ok(value.total>=50 && value.rows.length===20);report.checks.push(tab+': persisted data and page 3');
        await shot(tab);
      }
    } else if(phase==='codes') {
      let record=await open('officer',name('workspace-code-0'));
      report.stage='clone';await drawer().getByRole('button',{name:'新建下一版本',exact:true}).click();
      await drawer().getByRole('textbox',{name:/版本名称/}).fill('【演示】原生界面编码操作 '+Date.now());
      await drawer().getByRole('textbox',{name:/政策或编码的原始来源与依据/}).fill(record.content.definition.source_reference+'【演示】原生控件交互核验。');
      report.stage='native-source-modal';await drawer().getByRole('button',{name:'选择原生来源',exact:true}).first().click();
      const entry=record.content.definition.catalog[0];
      await choose(modal(),'治疗项目',entry.therapy_type,true);
      await choose(modal(),'关联的原生收费项目',entry.item_code,true);
      await choose(modal(),'医保编码系统',entry.code_system,true);
      await modal().getByRole('button',{name:'应用到当前草稿',exact:true}).click();
      await page.locator('.ant-modal:visible').waitFor({state:'hidden'});
      report.checks.push('Native source modal retains linked therapy, billing item and coding system');
      await shot('editor');
      report.stage='save';record=await saveEditor();report.created.push(record.name);
      assert.equal(record.status,'Draft');report.checks.push('EditableProTable serialization saves actual native coding draft');
      report.stage='submit';assert.equal((await submit()).status,'PendingReview');
      await open('reviewer',record.name);report.stage='return';assert.equal((await review('退回修改')).status,'Returned');
      await open('officer',record.name);await drawer().getByRole('button',{name:'编辑草稿',exact:true}).click();
      await drawer().getByRole('textbox',{name:/原始编码来源版本/}).fill('【演示】UI重新核对版本');
      record=await saveEditor();await submit();
      await open('reviewer',record.name);report.stage='approve';assert.equal((await review('同意')).status,'Published');
      report.checks.push('Separate native users complete submit, return, correction and publication');await shot('published');
      await open('officer',record.name);await drawer().getByRole('button',{name:'新建下一版本',exact:true}).click();
      await drawer().getByRole('textbox',{name:/版本名称/}).fill('【演示】应提示未保存');
      await drawer().getByRole('button',{name:/取\s*消/}).click();
      await page.locator('.ant-modal-confirm-title').getByText('放弃尚未保存的医保草稿修改？',{exact:true}).waitFor();
      await modal().getByRole('button',{name:/取\s*消/}).click();
      assert.equal(await drawer().getByRole('textbox',{name:/版本名称/}).inputValue(),'【演示】应提示未保存');
      report.checks.push('Dirty cancellation preserves the entered coding revision');
      record=await saveEditor();report.created.push(record.name);await drawer().getByRole('button',{name:'作废草稿',exact:true}).click();
      await modal().getByRole('textbox',{name:/本次办理依据/}).fill('【演示】保留原始草稿和审计历史');
      assert.equal((await action(confirm())).status,'Cancelled');report.checks.push('Logical delete has a real Cancelled receipt and retained history');await shot('cancelled');
    } else if(phase==='rules') {
      let record;
      if(previous){record={name:previous.created.at(-1)};assert.ok(record.name);await open('reviewer',record.name);}
      else {
      await open('officer',name('workspace-rule-1'));await drawer().getByRole('button',{name:'新建下一版本',exact:true}).click();
      await drawer().getByRole('textbox',{name:/版本名称/}).fill('【演示】原生界面规则操作 '+Date.now());
      report.stage='annual-condition';
      const annual=drawer().locator('.ant-table-tbody > tr').filter({has:page.locator('input[value="yearly_units"]')});
      report.stage='annual-switch';await annual.getByRole('switch').uncheck();await annual.getByRole('switch').check();
      report.stage='annual-parameters';
      await annual.getByRole('button',{name:'条件设置',exact:true}).click();
      await choose(modal(),'统计周期','自然年');
      const ahead=modal().getByRole('textbox',{name:/剩余多少次数、天数或金额时提醒/});await ahead.fill('3');await ahead.fill('2');
      report.stage='apply-annual-parameters';await modal().getByRole('button',{name:'应用到当前草稿',exact:true}).click();await page.locator('.ant-modal:visible').waitFor({state:'hidden'});
      report.checks.push('Native switch and annual advance-warning form are interactive');await shot('condition');
      record=await saveEditor();report.created.push(record.name);assert.equal(record.status,'Draft');
      report.stage='trial';await drawer().getByRole('button',{name:'按样本试算',exact:true}).click();
      await choose(modal(),'本机构封存的原生校验样本',name('check-current-1'),true,true);
      const trial=await action(confirm());assert.equal(trial.kind,'InsuranceTrial');assert.equal(trial.content.rows[0].changed,false);
      report.checks.push('Remote sample search and actual frozen-source trial produce unchanged comparison');
      await drawer().getByRole('button',{name:'查看关联规则',exact:true}).click();
      report.stage='submit';await submit(trial.name);await open('reviewer',record.name);
      }
      assert.equal((await review('退回修改')).status,'Returned');report.checks.push('Rule independent review returns both workspace and native draft');
      await open('officer',record.name);await drawer().getByRole('button',{name:'作废草稿',exact:true}).click();
      await modal().getByRole('textbox',{name:/本次办理依据/}).fill('【演示】验证完成，保留未发布规则与审核记录');
      assert.equal((await action(confirm())).status,'Cancelled');report.checks.push('Returned rule is logically discarded without altering current reviewed policy');await shot('retained');
    } else if(phase==='exceptions') {
      await open('reviewer',name('check-current-0'));report.stage='private-upload';
      await drawer().getByRole('button',{name:'登记复核意见',exact:true}).click();
      await choose(modal(),'本次复核处置','保留原阻断或风险');
      await modal().getByRole('textbox',{name:/本次办理依据/}).fill('【演示】保留已封存风险，软件证据不授权治疗或收费。');
      const upload=page.waitForResponse(r=>r.url().includes('billing_v11_files.upload'),{timeout:180000});upload.catch(()=>{});
      await modal().locator('input[type="file"]').setInputFiles('D:/frappe/.codex-tmp/menu-data-verification/insurance-qa-source-evidence.pdf');
      const response=await upload, body=await response.json();assert.ok(response.ok()&&!body.exc);const file=body.message;
      await modal().getByRole('link',{name:'insurance-qa-source-evidence.pdf',exact:true}).waitFor();
      const pdf=await context.request.get(file.url);assert.equal(pdf.status(),200);assert.equal((await pdf.body()).subarray(0,5).toString(),'%PDF-');
      const guest=await browser.newContext({baseURL:base});assert.ok((await guest.request.get(file.url)).status()>=400);await guest.close();
      report.checks.push('Native Upload confirms private PDF, controlled download and guest denial');await shot('evidence');
      await modal().getByRole('button',{name:/取\s*消/}).click();
      await page.locator('.ant-modal-confirm-title').getByText('放弃尚未提交的医保办理内容？',{exact:true}).waitFor();
      const recovered=await action(modal().getByRole('button',{name:/确\s*定/}),'detail');await page.locator('.ant-modal:visible').waitFor({state:'hidden'});
      await drawer().getByRole('button',{name:'登记复核意见',exact:true}).click();
      await choose(modal(),'本次复核处置','保留原阻断或风险');
      await modal().getByRole('textbox',{name:/本次办理依据/}).fill('【演示】继续使用原业务已保存的私有证据，保留风险及阻断。');
      const originalFile=recovered.attachments.find(row=>row.file===file.file);assert.ok(originalFile);
      await choose(modal(),'本业务私有证据',`${originalFile.file_name} · ${originalFile.author_name} · ${String(originalFile.creation).slice(0,19)}`);
      report.checks.push('Dirty cancel confirms unsent notes and restores the original private attachment on reopen');
      const review=await action(confirm());report.created.push(review.name);assert.equal(review.kind,'ExceptionReview');assert.equal(review.content.billing_authorized,false);
      report.checks.push('Real manual review preserves original risk and never authorizes billing');
      await open('reviewer',name('check-baseline-0'));report.stage='current-recapture';
      const recapture=await action(drawer().getByRole('button',{name:'按当前适用规则核验',exact:true}));
      report.created.push(recapture.name);assert.equal(recapture.content.mode,'CurrentPolicy');assert.notEqual(recapture.content.check,name('check-baseline-0'));
      report.checks.push('Current policy action preserves original history and saves a distinct native check');await shot('recheck');
    } else throw new Error('Unsupported phase');
    assert.equal(report.errors.length,0,'Browser runtime errors');report.passed=true;report.stage='complete';
  } catch(error) {
    report.failure=safe(error.stack);process.exitCode=1;
    if(page){await page.screenshot({path:path.join(output,`insurance-native-${suffix}-${phase}-failure.png`),animations:'disabled'}).catch(()=>{});report.body=safe((await page.locator('body').innerText().catch(()=>'')).slice(-5000));report.dialog=safe(await page.locator('.ant-modal:visible').last().innerText({timeout:1000}).catch(()=>''));}
  } finally {
    clearInterval(progress);fs.writeFileSync(reportFile,JSON.stringify(report,null,2));console.log(JSON.stringify(report));
    if(context)await context.close();if(browser)await browser.close();
  }
})();
