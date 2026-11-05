const fs=require('node:fs');
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const O='/home/zyd/frappe/operations/rehab-discharge-20261102';
const f=JSON.parse(fs.readFileSync(O+'/v7-patient-fixture.json','utf8'));
const base='http://127.0.0.1:18095';
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:'/home/zyd/.cache/ms-playwright/chromium-1228/chrome-linux/chrome',args:['--no-sandbox']});
 const context=await browser.newContext({viewport:{width:1920,height:1080}});const page=await context.newPage();const errors=[];const failures=[];let step='login';const checked=[];
 page.on('pageerror',e=>errors.push(e.message));page.on('response',r=>{if(r.status()>=500 || r.status()===403 || r.status()>=400&&r.url().includes('/assets/rehab/frontend/'))failures.push([r.status(),new URL(r.url()).pathname]);});
 const ready=async()=>{await page.locator('.rehab-clinical').waitFor();await page.waitForTimeout(800);assert.equal(await page.getByText('操作未完成，请核对信息后重试。',{exact:true}).count(),0);};
 const go=async(menu,query='')=>{await page.goto(base+'/rehab/02/'+menu+query,{waitUntil:'networkidle',timeout:60000});await ready();};
 const q=`?p=${encodeURIComponent(f.patient)}&enc=${encodeURIComponent(f.encounter)}&ep=${encodeURIComponent(f.episode)}`;
 const capture=async(name)=>{await page.screenshot({animations:'disabled',path:O+'/v7-'+name+'.png',fullPage:false});checked.push(name);console.log('PASS',name);};
 const drawer=()=>page.locator('.ant-drawer:visible');
 const close=async()=>{await drawer().getByRole('button',{name:'关闭',exact:true}).last().click();await drawer().waitFor({state:'hidden'});};
 try{
  assert.equal((await page.request.post(base+'/api/method/login',{form:{usr:f.users.doctor.user,pwd:f.users.doctor.password}})).status(),200);
  step='patient list';await go('01');await page.getByTestId('patient-list').waitFor();await capture('01-1920');
  for(const tab of ['门诊当日','床旁患者','已出院','在治患者']){await page.getByRole('tab',{name:tab,exact:true}).click();await page.waitForTimeout(1200);checked.push('list '+tab);}
  await page.getByRole('button',{name:/高级筛选/}).click();await drawer().waitFor();await capture('01-advanced');await close();
  step='panorama';await go('02',q);await page.getByTestId('patient-panorama').waitFor();await capture('02-1920');
  for(const tab of ['诊断与风险','评估报告','医嘱与执行','文书签名','院后服务','沟通与康复小结','业务时间线','基本信息']){await page.getByRole('tab',{name:tab,exact:true}).click();await page.waitForTimeout(900);assert.equal(await page.getByText('操作未完成，请核对信息后重试。',{exact:true}).count(),0);checked.push('archive '+tab);}
  await page.getByRole('button',{name:'切换就诊',exact:true}).click();await drawer().waitFor();await capture('02-switch');await close();
  step='courses';await go('03',q);await page.getByTestId('patient-courses').waitFor();await capture('03-1920');
  for(const label of ['创建康复疗程','暂停设置','结束疗程','历史详情','关联原始记录','结束医嘱治疗']){const b=page.getByRole('button',{name:label,exact:true});if(await b.isEnabled()){await b.click();await drawer().waitFor();await page.waitForTimeout(700);await capture('03-'+label);await close();}}
  step='screening';await go('04');await page.getByTestId('patient-screening').waitFor();await capture('04-1920');
  for(const tab of ['高风险患者清单','来源患者与触发线索','风险分布看板']){await page.getByRole('tab',{name:tab,exact:true}).click();await page.waitForTimeout(600);checked.push('screen '+tab);}
  await page.getByRole('button',{name:'筛查结果导出',exact:true}).click();await drawer().waitFor();await capture('04-export');await close();
  step='referrals';await go('05','?referral='+encodeURIComponent(f.referral));await page.getByTestId('patient-referrals').waitFor();await capture('05-1920');
  await page.getByRole('button',{name:'查看申请',exact:true}).last().click();await drawer().waitFor();await capture('05-detail');await close();
  await page.getByRole('button',{name:'发起转介',exact:true}).click();await drawer().waitFor();await capture('05-new');await close();
  step='1366';await page.setViewportSize({width:1366,height:768});await go('02',q);await capture('02-1366');
  step='mobile';await page.setViewportSize({width:390,height:844});
  for(const m of ['01','02','03','04','05']){await go(m,['02','03'].includes(m)?q:'');assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth+2),false,'mobile overflow '+m);await capture(m+'-mobile');}
  assert.deepEqual(errors,[]);assert.deepEqual(failures,[]);fs.writeFileSync(O+'/v7-browser-results.json',JSON.stringify({checked,errors,failures}));console.log('V7_BROWSER_OK',checked.length);
 }catch(e){await page.screenshot({animations:'disabled',path:O+'/v7-browser-failed.png',fullPage:false});console.error(JSON.stringify({step,error:e.message,errors,failures,visible:(await page.locator('body').innerText()).slice(0,1000)}));process.exitCode=1;}
 finally{await context.close();await browser.close();}
})();
