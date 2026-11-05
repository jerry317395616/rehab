const fs=require('node:fs');const assert=require('node:assert/strict');const {chromium}=require('playwright');
const O='/home/zyd/frappe/operations/rehab-discharge-20261102';const f=JSON.parse(fs.readFileSync(O+'/v8-clinical-fixture.json','utf8'));const base='http://127.0.0.1:18095';
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:'/home/zyd/.cache/ms-playwright/chromium-1228/chrome-linux/chrome',args:['--no-sandbox']});
 const context=await browser.newContext({viewport:{width:1920,height:1080}});const page=await context.newPage();const errors=[],failures=[],checked=[];let step='login';
 page.on('pageerror',e=>errors.push(e.message));page.on('response',r=>{if(r.status()>=500 || r.status()===403 || r.status()>=400&&r.url().includes('/assets/rehab/frontend/'))failures.push([r.status(),new URL(r.url()).pathname]);});
 const q=`?p=${encodeURIComponent(f.patient)}&enc=${encodeURIComponent(f.encounter)}&ep=${encodeURIComponent(f.episode)}`;
 const go=async(m,extra='')=>{step=m+extra;await page.goto(base+'/rehab/03/'+m+q+extra,{waitUntil:'networkidle',timeout:60000});await page.locator('.rehab-clinical').waitFor();await page.waitForTimeout(450);assert.equal(await page.getByText('操作未完成，请核对信息后重试。',{exact:true}).count(),0);};
 const capture=async(name)=>{await page.screenshot({animations:'disabled',path:O+'/v8-'+name+'.png',fullPage:false});checked.push(name);console.log('PASS',name);};
 const drawer=()=>page.locator('.ant-drawer:visible');const close=async()=>{await drawer().getByRole('button',{name:'关闭',exact:true}).last().click();await drawer().waitFor({state:'hidden'});};
 try{
  assert.equal((await page.request.post(base+'/api/method/login',{form:{usr:f.users.doctor.user,pwd:f.users.doctor.password}})).status(),200);
  for(const [m,testid] of [['01','clinical-assessment-queue'],['02','clinical-reports'],['03','clinical-plans'],['04','clinical-orders'],['05','clinical-paths'],['06','clinical-mdt']]){
   await go(m);await page.getByTestId(testid).waitFor();await capture(m+'-1920');
   for(const tab of await page.getByRole('tab').all()){await tab.click();await page.waitForTimeout(350);assert.equal(await page.getByText('操作未完成，请核对信息后重试。',{exact:true}).count(),0);checked.push(m+' tab');}
  }
  await go('01','&task='+encodeURIComponent(f.v8_task));await page.getByTestId('clinical-assessment-entry').waitFor();await capture('01-frozen');
  await go('02','&record='+encodeURIComponent(f.v8_task));await capture('02-report');
  for(const label of ['受控打印与导出','申请修订','申请作废']){const b=page.getByRole('button',{name:label,exact:true});if(await b.count()){await b.click();await drawer().waitFor();await capture('02-'+label);await close();}}
  await go('04','&record='+encodeURIComponent(f.v8_order));await capture('04-native');
  for(const label of ['停止范围与影响预览','治疗条码打印','医嘱变更链与任务']){const b=page.getByRole('button',{name:label,exact:true});if(await b.count()&&await b.isEnabled()){await b.click();await drawer().waitFor();await capture('04-'+label);await close();}}
  if(f.v8_path){await go('05','&record='+encodeURIComponent(f.v8_path));await capture('05-path');await page.getByRole('button',{name:'完整版本追溯',exact:true}).click();await drawer().waitFor();await capture('05-history');await close();}
  if(f.v8_mdt){await go('06','&record='+encodeURIComponent(f.v8_mdt));await capture('06-meeting');}
  await page.setViewportSize({width:1366,height:768});await go('01');await capture('01-1366');
  await page.setViewportSize({width:390,height:844});for(const m of ['01','02','03','04','05','06']){await go(m);assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth+2),false,'mobile overflow '+m);await capture(m+'-mobile');}
  assert.deepEqual(errors,[]);assert.deepEqual(failures,[]);fs.writeFileSync(O+'/v8-browser-results.json',JSON.stringify({checked,errors,failures}));console.log('V8_BROWSER_OK',checked.length);
 }catch(e){await page.screenshot({animations:'disabled',path:O+'/v8-browser-failed.png',fullPage:false});console.error(JSON.stringify({step,error:e.message,errors,failures,visible:(await page.locator('body').innerText()).slice(0,1200)}));process.exitCode=1;}
 finally{await context.close();await browser.close();}
})();
