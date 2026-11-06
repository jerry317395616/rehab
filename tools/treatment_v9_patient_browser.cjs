// Isolated live HTTP UI acceptance. Credentials and the current short-lived scan
// payload arrive over stdin and are never logged or included in screenshots.
const fs = require('node:fs');
const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const O = '/home/zyd/frappe/operations/rehab-discharge-20261102';
const base = 'http://127.0.0.1:18095';
const fixture = JSON.parse(fs.readFileSync(0, 'utf8'));
const checked = [], failures = [], errors = [];
let step = 'browser setup';
(async () => {
  const browser = await chromium.launch({headless:true,executablePath:'/home/zyd/.cache/ms-playwright/chromium-1228/chrome-linux/chrome',args:['--no-sandbox']});
  const contexts = [];
  const yes = (label) => { checked.push(label); console.log('PASS', label); };
  const loaded = async page => {
    await page.waitForLoadState('networkidle');
    await page.waitForFunction(()=>!document.querySelector('.ant-spin-spinning'));
  };
  async function findOption(page, label) {
    const popup = page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden)');
    const choice = popup.locator('.ant-select-item-option').filter({hasText:label});
    const scroll = popup.locator('.ant-select-dropdown-list-holder');
    await scroll.hover();await page.mouse.wheel(0,-10000);
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    for(let i=0;i<12 && !(await choice.count());i++) {
      await page.mouse.wheel(0,200);
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    }
    if(await choice.count()){await choice.first().click();return true;}
    return false;
  }
  async function login(key, route, viewport={width:1280,height:900}) {
    const ctx = await browser.newContext({viewport});
    contexts.push(ctx);
    const page = await ctx.newPage();
    page.on('pageerror', e => errors.push(e.message));
    const credential = key === 'doctor' ? fixture.doctor : fixture.users[key];
    assert.equal((await page.request.post(base+'/api/method/login',{form:{usr:credential.user,pwd:credential.password}})).status(),200);
    await page.goto(base+route,{waitUntil:'networkidle',timeout:60000});
    return {ctx,page};
  }
  try {
    step = 'patient own authorization surface';
    const own = await login('patient','/rehab/my-visit',{width:430,height:932});
    let ownOptions;
    async function ownLoad(action, page=ownOptions?.page||1, terminalPage=ownOptions?.station_page||1) {
      const response=own.page.waitForResponse(r=>{
        if(!r.url().endsWith('/api/method/rehab.treatment_v9_patient.get_options'))return false;
        const data=r.request().postDataJSON();
        return data?.name===fixture.access && Number(data.page)===page && Number(data.terminal_page)===terminalPage;
      });
      const [actual]=await Promise.all([response,action()]);const result=await actual.json();
      assert.equal(actual.status(),200,'Patient scoped options must load successfully');
      ownOptions=result.message;await loaded(own.page);
      await own.page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
      await own.page.getByText(`安排第 ${page} 页`,{exact:true}).waitFor();
    }
    await own.page.getByText('本人发出的照护者授权',{exact:true}).waitFor();
    await own.page.getByRole('combobox').first().click();
    await ownLoad(()=>own.page.getByText(`本人 · ${fixture.patient_name} · ${fixture.company}`,{exact:true}).click());
    await own.page.getByRole('combobox').first().press('Escape');
    await loaded(own.page);
    const taskCard=own.page.locator('.patient-mobile-record').filter({hasText:fixture.task_starts});
    for(let i=0;i<100 && !(await taskCard.count());i++) {
      const next=own.page.getByRole('button',{name:'下一页安排',exact:true});
      assert.ok(ownOptions.has_more,'Current task must be reachable: page='+ownOptions.page+' rows='+ownOptions.tasks.length+' target_in_response='+ownOptions.tasks.some(r=>r.name===fixture.other_task));
      await ownLoad(()=>next.click(),ownOptions.page+1);
    }
    await taskCard.first().getByRole('button',{name:'选择本次预约',exact:true}).click();
    yes('patient reaches the actual current task through paginated today plans');
    let terminalChosen=false;
    for(let i=0;i<100 && !terminalChosen;i++) {
      await own.page.locator('.ant-select').filter({has:own.page.getByText('选择就诊现场终端',{exact:true})}).getByRole('combobox').click();
      terminalChosen=await findOption(own.page,fixture.station_label);
      if(!terminalChosen){
        await own.page.keyboard.press('Escape');
        const next=own.page.getByRole('button',{name:'下一页终端',exact:true});
        assert.ok(ownOptions.station_has_more,'Exact live station must be reachable through scoped pagination');
        await ownLoad(()=>next.click(),ownOptions.page,ownOptions.station_page+1);
      }
    }
    assert.ok(terminalChosen);
    await own.page.getByRole('button',{name:'授权照护者代办',exact:true}).click();
    const dialog=own.page.getByRole('dialog');
    await dialog.getByLabel('照护者患者服务账号',{exact:true}).fill(fixture.users.caregiver.user);
    const until=dialog.getByLabel('授权截止时间（院内时间）',{exact:true});
    await until.fill(fixture.task_ends.slice(0,16));await until.press('Enter');
    const pickerOK=own.page.locator('.ant-picker-dropdown:not(.ant-picker-dropdown-hidden) .ant-picker-ok button');
    if(await pickerOK.count() && await pickerOK.isVisible())await pickerOK.click();
    await until.press('Tab');
    await dialog.getByRole('button',{name:'核对人员及授权范围',exact:true}).click();
    await dialog.getByText('【演示】V9受托照护者',{exact:true}).waitFor();
    await dialog.getByRole('checkbox').check();
    assert.ok(await dialog.getByRole('button',{name:'确认授权本次代办',exact:true}).isEnabled());
    yes('patient authorization form verifies live caregiver and selected task before explicit consent');
    await dialog.locator('button.ant-modal-close').click();
    await loaded(own.page);
    assert.ok(await own.page.getByText('【演示】V9受托照护者',{exact:true}).count());
    assert.ok(await own.page.getByRole('button',{name:'撤回授权',exact:true}).count());
    assert.equal(await own.page.locator('[data-testid="treatment-schedule"]').count(),0);
    yes('patient mobile shows own plan and explicit revocable caregiver authorizations');
    await own.page.screenshot({path:O+'/v9-patient-own-430.png',fullPage:true,animations:'disabled'});

    step = 'terminal actual delegated scan and safe idle';
    const terminal = await login('terminal','/rehab/checkin-terminal',{width:1280,height:900});
    await terminal.page.getByLabel('扫描就诊码').fill(fixture.value);
    await terminal.page.getByRole('button',{name:'扫描就诊码',exact:true}).click();
    await terminal.page.getByText('实际代办人',{exact:true}).waitFor();
    await terminal.page.getByText('【演示】V9受托照护者',{exact:true}).waitFor();
    assert.equal(await terminal.page.getByRole('button',{name:'信息正确，确认到达',exact:true}).isEnabled(),false);
    assert.ok(!(await terminal.page.locator('body').innerText()).includes(fixture.patient_name));
    assert.ok(!(await terminal.page.locator('body').innerText()).includes(fixture.patient));
    yes('terminal scan shows authorized caregiver and masked patient; arrival waits explicit confirmation');
    await terminal.page.screenshot({path:O+'/v9-patient-terminal-preview.png',fullPage:true,animations:'disabled'});
    await terminal.page.clock.install();
    await terminal.page.clock.fastForward(46000);
    await terminal.page.getByRole('heading',{name:'请扫描就诊码签到',exact:true}).waitFor();
    assert.equal(await terminal.page.getByLabel('扫描就诊码').inputValue(),'');
    assert.equal(await terminal.page.getByText('实际代办人',{exact:true}).count(),0);
    yes('45 second idle clears previous patient and token without claiming arrival');
    await terminal.ctx.setOffline(true);
    await terminal.page.getByText('终端离线，请前往导诊台。当前未取得签到成功回执。',{exact:true}).waitFor();
    assert.ok(!(await terminal.page.locator('body').innerText()).includes('签到成功，请到指定区域候诊'));
    yes('offline terminal gives manual guidance without a success receipt');
    await terminal.page.screenshot({path:O+'/v9-patient-terminal-offline.png',fullPage:true,animations:'disabled'});
    await terminal.ctx.setOffline(false);

    step = 'caregiver own authenticated mobile QR';
    const caregiver = await login('caregiver','/rehab/my-visit',{width:430,height:932});
    await caregiver.page.getByRole('combobox').first().click();
    // Exercise a real active delegated scope with the display identity provided
    // by the server; Python separately verifies its exact task/station binding.
    const option = caregiver.page.locator('.ant-select-item-option').filter({hasText:`代办人 【演示】V9受托照护者 · 授权患者 ${fixture.patient_name}`}).filter({hasText:fixture.task_starts});
    assert.ok(await option.count());
    await option.last().click();
    await caregiver.page.getByText('受托代办的本次到达',{exact:true}).waitFor();
    await caregiver.page.getByRole('checkbox',{name:'我以本人照护者账号代办以上授权患者的本次行政到达'}).check();
    await caregiver.page.getByRole('button',{name:'生成就诊码',exact:true}).click();
    const qr = caregiver.page.getByAltText('本次受控就诊码',{exact:true});
    await qr.waitFor({timeout:15000});
    assert.ok((await qr.getAttribute('src')).startsWith('data:image/png;base64,'));
    assert.equal(await caregiver.page.getByRole('button',{name:'授权照护者代办',exact:true}).count(),0);
    assert.equal(await caregiver.page.getByText('本人签到记录',{exact:true}).count(),0);
    yes('caregiver generates actual short-lived QR in own identity and cannot grant or read patient history');
    await caregiver.page.screenshot({path:O+'/v9-patient-caregiver-430.png',fullPage:true,animations:'disabled',mask:[qr]});
    await caregiver.ctx.setOffline(true);
    await qr.waitFor({state:'detached'});
    await caregiver.page.getByText('连接已断开，到诊码已隐藏；请联网重新核对。',{exact:true}).waitFor();
    yes('caregiver offline transition immediately hides the valid code');
    await caregiver.ctx.setOffline(false);

    step = 'public waiting screen privacy';
    const screen = await login('doctor','/rehab/waiting-display',{width:1920,height:1080});
    const institution = screen.page.getByRole('combobox',{name:'展示机构'});
    if (await institution.count()) {
      await institution.click();
      assert.ok(await findOption(screen.page,fixture.company));
    }
    await screen.page.getByTestId('treatment-waiting-display').waitFor();
    await screen.page.getByText(fixture.queue_number,{exact:true}).waitFor({timeout:15000});
    const body = await screen.page.locator('body').innerText();
    assert.ok(!body.includes(fixture.patient_name));
    assert.ok(!body.includes(fixture.patient));
    assert.ok(!body.includes(fixture.users.caregiver.user));
    assert.ok(!body.includes(fixture.users.patient.user));
    yes('public waiting screen exposes no full patient identity or account identifier');
    await screen.page.screenshot({path:O+'/v9-patient-waiting-1920.png',fullPage:true,animations:'disabled'});
    assert.deepEqual(errors,[],'No runtime errors in independent arrival surfaces');
  } catch (e) {
    failures.push({step,error:e.message});
    console.error('FAIL',step,e.message);
  } finally {
    for (const context of contexts) await context.close();
    await browser.close();
    fs.writeFileSync(O+'/v9-patient-browser-results.json',JSON.stringify({checked,failures,errors},null,2),{mode:0o600});
    console.log('RESULT',checked.length,'passed',failures.length,'failed');
    if(failures.length || errors.length)process.exitCode=1;
  }
})().catch(e=>{console.error('FAIL browser process',e.message);process.exitCode=1;});
