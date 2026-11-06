/* Read-only regression of existing patient and clinical workspaces on QA. */
const fs=require('node:fs');const assert=require('node:assert/strict');const {chromium}=require('playwright');
const O='/home/zyd/frappe/operations/rehab-v10-20261106';const base='http://127.0.0.1:18096';
const f=JSON.parse(fs.readFileSync('/home/zyd/frappe/operations/rehab-discharge-20261102/v8-clinical-fixture.json','utf8'));
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:'/home/zyd/.cache/ms-playwright/chromium-1228/chrome-linux/chrome',args:['--no-sandbox']});
 const context=await browser.newContext({viewport:{width:1366,height:900}});const page=await context.newPage();const checks=[],errors=[];
 page.on('pageerror',e=>errors.push(e.message));page.on('response',r=>{if(r.status()>=500)errors.push(r.status()+' '+new URL(r.url()).pathname);});
 try{
  assert.equal((await page.request.post(base+'/api/method/login',{form:{usr:f.users.doctor.user,pwd:f.users.doctor.password}})).status(),200);
  const query=new URLSearchParams({p:f.patient,enc:f.encounter,ep:f.episode});
  const sections={'02':['patient-list','patient-panorama','patient-courses','patient-screening','patient-referrals'],
   '03':['clinical-assessment-queue','clinical-reports','clinical-plans','clinical-orders','clinical-paths','clinical-mdt'],
   '04':['treatment-schedule','treatment-checkin','treatment-workstation','treatment-handover','treatment-nursing','treatment-records']};
  for(const [section,menus] of Object.entries(sections))for(let i=0;i<menus.length;i++){
   await page.goto(base+`/rehab/${section}/0${i+1}?${query}`,{waitUntil:'networkidle',timeout:60000});
   await page.getByTestId(menus[i]).waitFor();await page.getByText('院内服务已连接',{exact:true}).waitFor();
   assert.equal(await page.getByText('操作未完成，请核对信息后重试。',{exact:true}).count(),0);
   checks.push(section+'-'+(i+1));console.log('PASS original workspace '+section+'-'+(i+1));
  }
  assert.deepEqual(errors,[]);console.log('V10_EXISTING_WORKSPACES_OK',checks.length);
 }catch(e){errors.push(e.message);process.exitCode=1;console.error('V10_REGRESSION_FAILED',e.message);}
 finally{fs.writeFileSync(O+'/v10-existing-workspaces-results.json',JSON.stringify({checks,errors}));await context.close();await browser.close();}
})();
