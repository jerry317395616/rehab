const fs=require('node:fs');const assert=require('node:assert/strict');const {chromium}=require('playwright');
const O='/home/zyd/frappe/operations/rehab-discharge-20261102';const f=JSON.parse(fs.readFileSync(O+'/v8-clinical-fixture.json','utf8'));const base='http://127.0.0.1:18095';
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:'/home/zyd/.cache/ms-playwright/chromium-1228/chrome-linux/chrome',args:['--no-sandbox']});
 const context=await browser.newContext({viewport:{width:1366,height:900}});const page=await context.newPage();let step='login';const checked=[],errors=[];
 page.on('pageerror',e=>errors.push(e.message));const yes=label=>{checked.push(label);console.log('PASS',label);};
 const api=async(method,args)=>{const r=await page.request.post(base+'/api/method/rehab.clinical_v8_api.'+method,{data:args,headers:{'X-Frappe-CSRF-Token':await page.locator('meta[name="frappe-csrf-token"]').getAttribute('content')}});const body=await r.json();assert.equal(r.status(),200,method);return body.message;};
 const task=f.v8_browser_task;
 try{
  assert.equal((await page.request.post(base+'/api/method/login',{form:{usr:f.users.receiver.user,pwd:f.users.receiver.password}})).status(),200);
  await page.goto(base+`/rehab/03/01?p=${encodeURIComponent(f.patient)}&enc=${encodeURIComponent(f.encounter)}&ep=${encodeURIComponent(f.episode)}&task=${encodeURIComponent(task)}`,{waitUntil:'networkidle'});await page.getByTestId('clinical-assessment-entry').waitFor();
  await page.getByText('实际评估时间（医院时间）',{exact:true}).waitFor();
  const original=await api('detail',{menu:'01',name:task});
  step='encrypt offline';await context.setOffline(true);await page.getByLabel('本次观察记录',{exact:true}).fill('【演示】仅本设备的床旁观察');
  await page.getByRole('button',{name:'加密床旁草稿',exact:true}).click();await page.getByLabel('草稿解锁口令').fill('demo-offline-strong-20261105');await page.getByRole('button',{name:'加密保存本设备草稿',exact:true}).click();await page.getByText('仅保存了本设备加密草稿，尚未同步或提交。',{exact:true}).waitFor();
  const envelope=await page.evaluate(()=>new Promise((resolve,reject)=>{const r=indexedDB.open('rehab-encrypted-bedside-v8',1);r.onsuccess=()=>{const db=r.result;const g=db.transaction('drafts').objectStore('drafts').getAll();g.onsuccess=()=>{resolve(g.result.map(x=>({keys:Object.keys(x),id:x.id,cipherLength:x.cipher.byteLength,raw:JSON.stringify(x)})));db.close();};g.onerror=reject;};r.onerror=reject;}));
  assert.equal(envelope.length,1);assert(!envelope[0].raw.includes(f.patient)&&!envelope[0].raw.includes(task)&&!envelope[0].raw.includes('床旁观察'));assert(envelope[0].cipherLength>100);yes('offline persists ciphertext without patient identifiers or phrase');
  step='wrong phrase';await context.setOffline(false);await page.getByRole('button',{name:'加密床旁草稿',exact:true}).click();await page.getByLabel('草稿解锁口令').fill('wrong-phrase-20261105');await page.getByRole('button',{name:'联网核对并解锁草稿',exact:true}).click();await page.getByText(/草稿解锁失败/).last().waitFor();yes('wrong phrase rejects without deleting original ciphertext');
  const values={};for(const k of ['answers','conclusion','recommendations','problem','goal','review_on','observed_at','notes'])values[k]=original.content[k];values.notes='【演示】服务器上的另一份观察';
  await api('command',{action:'assessment_save',request:crypto.randomUUID(),data:{name:task,expected_modified:original.workspace_record.modified,native_modified:original.task.modified,content:values}});
  await page.getByLabel('草稿解锁口令').fill('demo-offline-strong-20261105');await page.getByRole('button',{name:'联网核对并解锁草稿',exact:true}).click();await page.getByText('逐项处理草稿冲突',{exact:true}).last().waitFor();yes('reconnection detects changed server draft before overwrite');
  const conflict=page.locator('.ant-modal:visible');await conflict.getByLabel('冲突题项notes',{exact:true}).click();await page.locator('.ant-select-dropdown:visible .ant-select-item-option-content').filter({hasText:/^保留服务器$/}).click();await conflict.getByRole('button',{name:'保存合并草稿',exact:true}).click();await conflict.waitFor({state:'hidden'});
  let latest=await api('detail',{menu:'01',name:task});assert.equal(latest.content.notes,'【演示】服务器上的另一份观察');yes('explicit scalar conflict choice preserves selected server content');
  step='real UI completion';const content={};for(const k of ['answers','conclusion','recommendations','problem','goal','review_on','observed_at','notes'])content[k]=latest.content[k];content.answers=content.answers.map((r,i)=>({idx:r.idx,state:'Answered',score:i,reason:''}));content.observed_at=latest.now;content.problem='【演示】行政流程问题';content.conclusion='【演示】不作为临床结论';content.recommendations='【演示】工程操作验证';content.review_on=latest.now.slice(0,10);
  await api('command',{action:'assessment_save',request:crypto.randomUUID(),data:{name:task,expected_modified:latest.workspace_record.modified,native_modified:latest.task.modified,content}});await page.reload({waitUntil:'networkidle'});
  await page.getByRole('button',{name:'下一步结论',exact:true}).click();await page.getByText('专业结论与目标关联',{exact:true}).waitFor();await page.getByRole('button',{name:'复核提交',exact:true}).click();await page.getByText('提交前完整性复核',{exact:true}).waitFor();
  await page.getByRole('checkbox',{name:'已核对本次患者、题项、结论及实际评估时间'}).check();await page.getByRole('button',{name:'提交至签署',exact:true}).click();await page.getByText('待本人签署的冻结报告',{exact:true}).waitFor();
  latest=await api('detail',{menu:'01',name:task});assert.equal(latest.workspace_record.status,'Pending Signature');assert.equal(latest.signature.verified,false);yes('real UI completeness confirmation submits once into pending signatures');
  assert(await page.getByRole('button',{name:'查看报告与版本',exact:true}).isEnabled());await page.getByRole('button',{name:'查看报告与版本',exact:true}).click();await page.getByTestId('clinical-reports').waitFor();yes('frozen report navigation remains usable');
  assert.deepEqual(errors,[]);fs.writeFileSync(O+'/v8-browser-offline-results.json',JSON.stringify({checked,errors}));console.log('V8_OFFLINE_BROWSER_OK',checked.length);
 }catch(e){await page.screenshot({path:O+'/v8-offline-failed.png',fullPage:false});console.error(JSON.stringify({step,error:e.message,errors,visible:(await page.locator('body').innerText()).slice(-1700)}));process.exitCode=1;}
 finally{await context.close();await browser.close();}
})();
