/* Full documented state/view coverage. Writes only marked drafts in private QA. */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright');
const O='/home/zyd/frappe/operations/rehab-discharge-20261102';
const base='http://127.0.0.1:18115';
const f=JSON.parse(fs.readFileSync(O+'/admin-v11-fixture.json','utf8'));
const ui=JSON.parse(fs.readFileSync(O+'/admin-v11-ui-fixture.json','utf8'));
const screens=JSON.parse(fs.readFileSync(O+'/admin-v11-manifest.json','utf8'));
assert.equal(screens.length,72);
const out=O+'/admin-v11-ui';fs.mkdirSync(out,{recursive:true,mode:0o700});
const report={views:[],workflows:[],errors:[],screenshots:[]};
const captures=new Set(['12-01-01','12-01-03','12-02-03','12-02-04','12-03-06','12-04-05','12-04-08','12-05-04','12-06-02','12-06-06','12-07-08','12-07-10']);
let browser,context,page,step='login';
function route(screen,view){
 const q=new URLSearchParams({view:screen.id,tab:view.key});
 if(screen.layout!=='list'&&screen.layout!=='login'){
  if(screen.source&&ui.sources[screen.source]){q.set('native',ui.sources[screen.source]);q.set('source',screen.source);}
  else if(ui.records[screen.kind])q.set('record',ui.records[screen.kind]);
 }
 return base+'/rehab/12/'+screen.id.slice(3,5)+'?'+q;
}
async function loaded(){
 await page.getByTestId('admin-v11-workspace').waitFor({timeout:30000});
 await page.waitForFunction(()=>!document.querySelector('.ant-spin-spinning'),{timeout:30000});
 const errors=await page.locator('.ant-alert-error').allTextContents();
 assert.deepEqual(errors,[],errors.join(' | '));
}
async function saveShot(name){const filename=name+'.png';await page.screenshot({path:path.join(out,filename),animations:'disabled',fullPage:true});report.screenshots.push(filename);}
(async()=>{
 browser=await chromium.launch({headless:true,executablePath:'/home/zyd/.cache/ms-playwright/chromium-1228/chrome-linux/chrome',args:['--no-sandbox']});
 context=await browser.newContext({viewport:{width:1366,height:900}});page=await context.newPage();
 page.on('pageerror',error=>report.errors.push({step,message:error.message}));
 page.on('response',response=>{if(response.status()>=500)report.errors.push({step,status:response.status(),path:new URL(response.url()).pathname});});
 try{
  assert.equal((await context.request.post(base+'/api/method/login',{form:{usr:f.users.admin.user,pwd:f.users.admin.password}})).status(),200);
  for(const screen of screens)for(const view of screen.views){
   step=screen.id+'/'+view.key;
   await page.goto(route(screen,view),{waitUntil:'networkidle',timeout:60000});await loaded();
   const body=await page.locator('body').innerText();assert(body.includes(screen.title),step+' title');
   if(screen.layout!=='login')assert(body.includes(view.main.title)||body.includes('选择本次办理对象'),step+' main panel');
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+2),false,step+' horizontal overflow');
   if(captures.has(screen.id)&&screen.views[0].key===view.key)await saveShot(screen.id+'-1366');
   report.views.push(step);console.log('PASS view '+step);
  }
  assert.equal(report.views.length,114);
  step='draft tabs and staged role navigation';
  await page.goto(base+'/rehab/12/02?view=12-02-02',{waitUntil:'networkidle'});await loaded();
  const input=page.locator('input[id$="role_name"]');await input.fill('【演示】浏览器分阶段岗位 '+Date.now());
  await page.getByRole('button',{name:'配置功能权限',exact:true}).click();
  await page.waitForURL(/view=12-02-03/);await loaded();assert(new URL(page.url()).searchParams.get('record'));
  const roleRecord=new URL(page.url()).searchParams.get('record');
  await page.getByRole('button',{name:'配置数据范围',exact:true}).click();await page.waitForURL(/view=12-02-04/);await loaded();
  assert.equal(new URL(page.url()).searchParams.get('record'),roleRecord);report.workflows.push('staged role preserves one draft');
  step='viewport 1920';await page.setViewportSize({width:1920,height:1080});
  await page.goto(route(screens.find(s=>s.id==='12-07-08'),screens.find(s=>s.id==='12-07-08').views[0]),{waitUntil:'networkidle'});await loaded();await saveShot('release-1920');
  step='tablet';await page.setViewportSize({width:1024,height:768});await page.reload({waitUntil:'networkidle'});await loaded();
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+2),false);await saveShot('release-tablet');report.workflows.push('desktop and tablet no page overflow');
  step='public authentication help';const guest=await browser.newContext();const help=await guest.newPage();
  await help.goto(base+'/rehab-login-help',{waitUntil:'networkidle'});assert((await help.locator('body').innerText()).includes('查看核实指引'));
  assert.equal((await guest.request.get(base+'/api/method/rehab.admin_v11_api.workspace?module=01&view=12-01-01')).status(),401);
  report.workflows.push('public help contains no administrative access');await guest.close();
  assert.deepEqual(report.errors,[]);console.log('ADMIN_V11_BROWSER_PASS '+report.views.length+' views / '+report.workflows.length+' workflows');
 }catch(error){report.failure={step,message:String(error.message).slice(0,1800)};console.error('ADMIN_V11_BROWSER_FAILED',JSON.stringify(report.failure));await saveShot('failed');process.exitCode=1;}
 finally{fs.writeFileSync(path.join(out,'results.json'),JSON.stringify(report,null,2));await context?.close();await browser?.close();}
})();
