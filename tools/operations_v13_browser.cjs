const fs=require('node:fs');
const assert=require('node:assert/strict');
const {chromium}=require('C:/Users/ADMINIST/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const root='D:/frappe/.codex-tmp';
const output=root+'/v13-ui';
const base='http://127.0.0.1:18116';
const fixture=JSON.parse(fs.readFileSync(root+'/v13-qa-credentials.json','utf8'));
const data=JSON.parse(fs.readFileSync(root+'/v13-qa-result.json','utf8'));
fs.mkdirSync(output,{recursive:true});
const routes=[
  ['09/01','科室实时运营总览'],
  ['09/02','岗位工作量汇总'],
  ['09/03','报表目录与最近任务'],
  ['09/04','学科服务计划与成果总览'],
  ['10/01','设备资产与状态列表'],
  ['10/02','设备运维与工单队列'],
  ['10/03','设备接入与会话总览']
];
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
 const context=await browser.newContext({viewport:{width:1440,height:1000}});
 const page=await context.newPage();
 const errors=[],checks=[];
 page.on('pageerror',e=>errors.push(e.message));
 page.on('response',r=>{if(r.url().includes('/api/method/rehab.operations_v13_')&&r.status()>=400)errors.push(r.status()+' '+new URL(r.url()).pathname);});
 const user=fixture.users.manager;
 const qs=new URLSearchParams({company:fixture.company,department:data.department,start:data.day,end:data.day});
 async function open(route,title,extra=''){
   const response=await page.goto(base+'/rehab/'+route+'?'+qs.toString()+extra,{waitUntil:'networkidle',timeout:90000});
   assert.equal(response.status(),200);
   await page.getByRole('heading',{name:title,exact:true}).waitFor({timeout:30000});
   await page.waitForFunction(()=>!document.querySelector('.ant-spin-spinning,.ant-spin-blur,.ant-skeleton'));
 }
 try{
  const login=await context.request.post(base+'/api/method/login',{form:{usr:user.user,pwd:user.password}});
  assert.equal(login.status(),200);
  for(const [route,title] of routes.filter(([route])=>!process.argv.includes('--equipment-only')||route.startsWith('10/'))){
   await open(route,title);
   await page.screenshot({path:output+'/'+route.replace('/','-')+'-desktop.png',animations:'disabled'});
   checks.push(route+' role navigation and real data workbench render');
   console.log('PASS',route);
   if(route==='09/01'){
    await page.getByRole('button',{name:'患者明细',exact:true}).click();
    await page.getByRole('heading',{name:'患者与治疗指标明细',exact:true}).waitFor();
    await page.getByText('构成原指标的授权明细',{exact:true}).waitFor();
    checks.push('09/01 source-bound patient drill');
   }
   if(route==='09/03'){
    await page.getByText(data.ids.report,{exact:true}).first().click();
    await page.getByRole('button',{name:'查看选中报告',exact:true}).click();
    await page.getByRole('heading',{name:'报表预览与指标钻取',exact:true}).waitFor();
    await page.getByText('已冻结的指标分组',{exact:true}).waitFor();
    await page.screenshot({path:output+'/09-03-frozen-report.png'});
    checks.push('09/03 selects and renders actual generated report');
   }
   if(route==='10/01'){
    await page.getByRole('button',{name:'设备入库',exact:true}).click();
    await page.getByRole('dialog',{name:'设备入库登记'}).waitFor();
    await page.getByLabel('资产编码',{exact:true}).fill('仅验收保留输入');
    await page.keyboard.press('Escape');
    await page.getByRole('button',{name:'继续填写',exact:true}).click();
    assert.equal(await page.getByLabel('资产编码',{exact:true}).inputValue(),'仅验收保留输入');
    await page.getByRole('dialog',{name:'设备入库登记'}).getByRole('button',{name:/^取\s*消$/}).click();
    await page.getByRole('button',{name:'放弃修改',exact:true}).click();
    await page.getByRole('dialog',{name:'设备入库登记'}).waitFor({state:'hidden'});
    checks.push('10/01 Escape offers retaining or explicitly discarding draft inputs');
    await page.locator('tr[data-row-key="'+data.ids.device+'"]').click();
    await page.getByRole('button',{name:'设备档案',exact:true}).click();
    await page.getByRole('heading',{name:'设备档案与生命周期',exact:true}).waitFor();
    await page.getByText('入库、启用与报废记录',{exact:true}).waitFor();
    await page.screenshot({path:output+'/10-01-device-profile.png'});
    checks.push('10/01 ledger opens the selected actual device');
   }
  }
  await page.setViewportSize({width:390,height:844});
  await page.locator('.ant-pro-layout.screen-xs').waitFor();
  await page.locator('.ant-drawer-open').waitFor({state:'hidden'});
  await page.locator('.ant-drawer-mask:visible').waitFor({state:'hidden'});
  await page.waitForFunction(()=>document.documentElement.scrollWidth<=innerWidth+1);
  await page.screenshot({path:output+'/10-03-mobile.png'});
  checks.push('390px mobile has no page overflow');
  assert.deepEqual(errors,[]);
 }catch(e){
  errors.push(e.message);
  await page.screenshot({path:output+'/failure.png'}).catch(()=>{});
  process.exitCode=1;
 }finally{
  const resultName=process.argv.includes('--equipment-only')?'final-equipment-results.json':'results.json';
  fs.writeFileSync(output+'/'+resultName,JSON.stringify({checks,errors},null,2));
  console.log(JSON.stringify({checks,errors}));
  await context.close();await browser.close();
 }
})();
