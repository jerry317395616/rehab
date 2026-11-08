/* Real official-component interactions; all writes use the normal UI transport. */
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { chromium } = require('C:/Users/ADMINIST/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const base = process.env.REHAB_INSURANCE_BASE || 'http://127.0.0.1:18124';
const credentials = JSON.parse(fs.readFileSync(process.env.REHAB_INSURANCE_CREDENTIALS || 'C:/Users/ADMINIST/.codex/private/rehab-20261022/demo-insurance-qa.json'));
const state = JSON.parse(fs.readFileSync(process.env.REHAB_INSURANCE_STATE || 'D:/frappe/.codex-tmp/menu-data-verification/insurance-qa-state.json'));
const company = '【演示】康复业务中心', output = 'D:/frappe/.codex-tmp/menu-data-verification';
const phase = process.argv.find(arg => arg.startsWith('--phase='))?.slice(8) || 'encounters';
const suffix = base.startsWith('https') ? 'formal' : 'qa';
const reportFile = path.join(output, `insurance-native-${suffix}-${phase}.json`);
const previous = process.argv.includes('--resume') ? JSON.parse(fs.readFileSync(reportFile)) : undefined;
const report = { passed: false, stage: 'login', checks: previous?.checks || [], created: previous?.created || [], errors: [] };
const name = key => state.objects[key].name;
const safe = value => Object.values(credentials).reduce((v,u) => v.replaceAll(u.password,'[SECRET]'), String(value)).slice(0,1800);
const progress = setInterval(() => fs.writeFileSync(reportFile.replace('.json','-progress.json'), JSON.stringify(report)), 3000);
(async () => {
  let browser, context, page;let restoredPending=false;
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
      if(await input.evaluate(el=>el.closest('.ant-select')?.classList.contains('ant-select-multiple'))){if(await input.getAttribute('aria-expanded')==='true')await input.press('Escape');}else await input.press('Tab');
    };
    const open = async (role,record) => {
      if(context) await context.close();
      context=await browser.newContext({baseURL:base,viewport:{width:1600,height:1050},locale:'zh-CN'});
      const user=credentials[role];assert.equal((await context.request.post('/api/method/login',{form:{usr:user.user,pwd:user.password},maxRetries:2})).status(),200);
      page=await context.newPage();page.setDefaultTimeout(90000);const requests=new Map();page.on('request',r=>requests.set(r,new URL(r.url()).pathname));for(const event of ['requestfinished','requestfailed'])page.on(event,r=>requests.delete(r));page.on('close',()=>{report.unfinishedPaths=[...requests.values()];});page.on('pageerror',e=>report.errors.push(safe(e.message)));page.on('response',r=>{if(r.url().includes('billing_v11_api.preview')&&r.request().postData()?.includes('insurance.options'))report.pickerMetadataRequests=(report.pickerMetadataRequests||0)+1;});
      if(previous?.stage==='saved'&&previous.recovered_request&&!restoredPending&&role==='officer'){await context.addInitScript(({origin,pending})=>{if(location.origin===origin)sessionStorage.setItem('rehab-v11-pending-request',JSON.stringify(pending));},{origin:base,pending:{request:previous.recovered_request,action:'insurance.rule.save',time:new Date().toISOString()}});restoredPending=true;}const detail=record ? wait('detail') : null;
      await page.goto('/rehab/08/04?'+new URLSearchParams({company,...(record?{record}:{})}),{waitUntil:'domcontentloaded',timeout:180000});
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
    if(phase==='encounters') {
      let record=await open('officer',name('encounter-rule-0'));
      report.stage='edit-encounter';await drawer().getByRole('button',{name:'编辑草稿',exact:true}).click();
      const condition=drawer().locator('.ant-table-tbody > tr').filter({has:page.locator('input[value="encounter_units"]')});
      await condition.getByRole('button',{name:'条件设置',exact:true}).click();
      await choose(modal(),'统计周期','自然日');
      await choose(modal(),'统计周期','单次就诊（原住院／门诊接诊）');
      const basis=modal().getByRole('combobox',{name:/时间来源/});await basis.click();
      const owner=await basis.getAttribute('aria-controls');
      const popup=page.locator('.ant-select-dropdown:visible').filter({has:page.locator(`[id=${JSON.stringify(owner)}]`)});
      assert.equal(await popup.getByText('原始过账日期',{exact:true}).count(),0);
      await popup.getByText('服务时间',{exact:true}).click();await basis.press('Tab');
      await modal().getByRole('textbox',{name:/本条件上限/}).fill('3');
      await modal().getByRole('textbox',{name:/本条件上限/}).fill('1');
      await modal().getByRole('button',{name:'应用到当前草稿',exact:true}).click();
      await page.locator('.ant-modal:visible').waitFor({state:'hidden'});
      report.checks.push('Native period selector and time-source dependency preserve encounter counting');
      await shot('editor');record=await saveEditor();
      assert.equal(record.content.policy.rules.find(row=>row.key==='encounter_units').params.period,'Encounter');
      report.checks.push('Native editor saves an actual source-backed encounter policy draft');
      report.stage='trial';await drawer().getByRole('button',{name:'按样本试算',exact:true}).click();
      await choose(modal(),'本机构封存的原生校验样本',name('check-current-0'),true,true);
      const trial=await action(confirm());report.created.push(trial.name);
      assert.equal(trial.kind,'InsuranceTrial');const comparison=trial.content.rows[0];
      assert.equal(comparison.missing,false);assert.equal(comparison.changed,true);assert.ok(comparison.encounter_source_digest);
      assert.equal(comparison.after.findings.find(row=>row.rule==='encounter_units').observed,'2');
      report.checks.push('Real trial resolves the original admission and shows two planned services');
      await page.locator('.ant-modal:visible').waitFor({state:'hidden'});await shot('trial');
      await drawer().getByRole('button',{name:'查看关联规则',exact:true}).click();
      await drawer().getByRole('button',{name:'编辑草稿',exact:true}).waitFor();
      report.checks.push('Trial detail returns to its editable rule with real navigation');
      await open('officer');
      report.stage='query-page3';await page.getByPlaceholder('名称或业务编号',{exact:true}).fill('【演示】单次就诊限定规则');
      const pending=wait('queue');await page.getByRole('button',{name:/查\s*询/}).first().click();
      let queue=await result(pending);assert.ok(queue.total>=60);const ids=new Set(queue.rows.map(row=>row.name));
      const third=wait('queue');await page.locator('.ant-pagination-item[title="3"]').click();queue=await result(third);
      assert.equal(queue.rows.length,20);assert.ok(queue.rows.every(row=>!ids.has(row.name)));
      report.checks.push('Native query and page 3 expose at least 60 persisted encounter cases');await shot('page3');
    } else throw new Error('Unsupported phase');
    if(phase==='lists'){assert.equal(report.pickerMetadataRequests,1);report.checks.push('Native tabs and page changes reuse one picker metadata read');}assert.equal(report.errors.length,0,'Browser runtime errors');report.passed=true;report.stage='complete';
  } catch(error) {
    report.failure=safe(error.stack);process.exitCode=1;
    if(page){await page.screenshot({path:path.join(output,`insurance-native-${suffix}-${phase}-failure.png`),animations:'disabled'}).catch(()=>{});report.body=safe((await page.locator('body').innerText().catch(()=>'')).slice(-5000));report.dialog=safe(await page.locator('.ant-modal:visible').last().innerText({timeout:1000}).catch(()=>''));}
  } finally {
    clearInterval(progress);fs.writeFileSync(reportFile,JSON.stringify(report,null,2));console.log(JSON.stringify(report));
    if(context)await context.close();if(browser)await browser.close();
  }
})();
