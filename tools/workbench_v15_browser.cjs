/* Browser acceptance against the dedicated V15 loopback site. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require(process.env.V15_PLAYWRIGHT || 'playwright');
const fixture = JSON.parse(fs.readFileSync(process.env.V15_QA_FIXTURE, 'utf8'));
const base = process.env.V15_QA_URL || 'http://127.0.0.1:18119';
assert(/^http:\/\/(127\.0\.0\.1|localhost):18119$/.test(base));
const out = process.env.V15_QA_SCREENSHOTS;
if (out) fs.mkdirSync(out, { recursive: true });
const query = (data) => new URLSearchParams(Object.entries(data).filter(([,v])=>v)).toString();
const checks = [];
const staticAssets = new Map();
const step = (label) => { checks.push(label); console.log('PASS',label); };
const action = (page, label) => page.locator('.v15-footer').getByRole('button',{name:label,exact:true});
const drawer = (page) => page.locator('.ant-drawer-open');

async function open(page, menu, view, values = {}, heading) {
  const url = base+'/rehab/01/'+menu+'?'+query({view,...values});
  await page.goto(url);
  await page.locator('.v15-title h1').filter({hasText: heading}).waitFor({timeout:90000});
  await page.locator('.v15-content .ant-skeleton').waitFor({state:'hidden',timeout:45000});
  const fatal = page.locator('.v15-content .ant-alert-error,.v15-content .ant-result-403');
  if (await fatal.count()) throw Error((await fatal.first().innerText()).slice(0,160));
}
async function shot(page, name) {
  if (out) await page.screenshot({path:path.join(out,name+'.png'),animations:'disabled'});
}
async function context(browser, label, viewport) {
  const ctx = await browser.newContext({viewport,acceptDownloads:true});
  ctx.setDefaultTimeout(60000);
  // Cold contexts still run independent auth, but use the exact build assets
  // previously fetched from this same test origin.
  await ctx.route(url=>url.origin===base&&url.pathname.startsWith('/assets/rehab/frontend/'),async route=>{
    const url=route.request().url();
    if(!staticAssets.has(url))staticAssets.set(url,(async()=>{
      const r=await route.fetch();
      const headers=r.headers();
      delete headers['content-encoding'];delete headers['content-length'];
      return {status:r.status(),headers,body:await r.body()};
    })().catch(e=>{staticAssets.delete(url);throw e;}));
    try{await route.fulfill(await staticAssets.get(url));}catch{await route.continue();}
  });
  const c = fixture.users[label];
  const login = await ctx.request.post(base+'/api/method/login',{form:{usr:c.user,pwd:c.password}});
  assert.equal(login.status(),200,'test user login');
  return ctx;
}

(async () => {
  const browser=await chromium.launch({executablePath:process.env.V15_EDGE||undefined,headless:true});
  const errors=[];
  try {
    const sender=await context(browser,'sender',{width:1440,height:900});
    const p=await sender.newPage();
    p.on('pageerror',e=>errors.push(e.message));
    await p.goto(base+'/rehab/');
    await p.waitForURL(/\/rehab\/01\/01/);
    await p.getByRole('heading',{name:'今日责任任务',exact:true}).waitFor();
    step('root selects first authorized workbench');
    const scope={company:fixture.company,department:fixture.department,day:fixture.day};
    const own={role:'Rehab Therapist',day:fixture.day};
    await open(p,'01','today',{...own,search:fixture.names.browser},'今日责任任务');
    await p.getByText(fixture.names.browser,{exact:false}).first().waitFor();
    await shot(p,'01-01-01');
    await open(p,'01','reminders',own,'近期提醒与责任事项');
    await shot(p,'01-01-01-reminders');
    await open(p,'01','detail',{...own,task:fixture.names.today,kind:'assessment'},'责任任务详情');
    await drawer(p).getByText(fixture.names.today,{exact:true}).first().waitFor();
    await shot(p,'01-01-02');
    await drawer(p).getByRole('button',{name:'任务来源与处理轨迹'}).click();
    await p.getByRole('heading',{name:'任务来源与处理轨迹'}).waitFor();
    await shot(p,'01-01-02-trace');
    step('responsibility drawer and source trace retain native identifier');
    await action(p,'开始评估').click();
    await p.waitForURL(url=>url.pathname.endsWith('/03/01')&&url.searchParams.get('task')===fixture.names.today);
    step('verified start opens the selected native assessment');

    await open(p,'01','patients',own,'我的患者'); await shot(p,'01-01-03');
    await open(p,'01','unfinished',{...own,search:fixture.names.overdue},'未完成事项与催办'); await shot(p,'01-01-04');
    await action(p,'发送催办').click();
    await p.locator('.ant-modal-confirm').getByRole('button',{name:/^确\s*定$/}).click();
    await p.getByRole('heading',{name:'催办送达回执'}).waitFor();
    await p.getByText('院内消息已保存。',{exact:false}).waitFor();
    const messageId=new URL(p.url()).searchParams.get('message');
    assert.ok(messageId);
    await shot(p,'01-01-08');
    step('overdue reminder yields its persisted delivery receipt');

    await open(p,'01','detail',{...own,task:fixture.names.browser,kind:'assessment'},'责任任务详情');
    await drawer(p).getByRole('button',{name:'转交任务'}).click();
    await p.getByRole('heading',{name:'转交任务确认',exact:true}).waitFor();
    const transferDrawer=drawer(p);
    const confirm=transferDrawer.getByRole('button',{name:'确认转交'});
    assert.equal(await confirm.isDisabled(),true);
    await shot(p,'01-01-05');
    const select=transferDrawer.getByRole('combobox');
    await select.click();
    await select.fill(fixture.users.receiver.user);
    await p.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden)').getByText('【演示】V15 receiver',{exact:true}).click();
    await transferDrawer.locator('textarea').fill('【演示】浏览器核对转交');
    await transferDrawer.getByRole('button',{name:'核对转交范围'}).click();
    await p.getByRole('heading',{name:'转交范围与责任交接核对'}).waitFor();
    await shot(p,'01-01-05-check');
    await p.getByRole('checkbox',{name:'已核对转交范围及责任交接条件'}).check();
    await p.getByRole('button',{name:'确认转交',exact:true}).click();
    await p.getByRole('heading',{name:'转交等待接收'}).waitFor();
    await p.getByText('转交申请等待接收，原责任人继续负责。',{exact:true}).waitFor();
    await shot(p,'01-01-09');
    step('transfer goes through eligibility and confirmation before pending receipt');
    const transferId=new URL(p.url()).searchParams.get('transfer');
    const receiver=await context(browser,'receiver',{width:1440,height:900});
    const r=await receiver.newPage();
    await open(r,'01','waiting',{transfer:transferId},'转交等待接收');
    await r.getByRole('checkbox',{name:'已核对患者、任务和本人责任'}).check();
    await r.getByRole('button',{name:'确认接收',exact:true}).click();
    await r.getByText('交接结果已登记，临床任务按原进度办理。',{exact:true}).waitFor();
    step('recipient confirms handoff using separate account');

    await open(p,'01','layout',own,'工作台岗位与布局');
    assert.equal(await p.getByRole('switch',{name:'责任任务',exact:true}).isDisabled(),true);
    await shot(p,'01-01-06');
    await action(p,'恢复岗位默认').click();
    await p.locator('.ant-modal-confirm').getByRole('button',{name:/^取\s*消$/}).click();
    step('required layout card is locked and restore can be cancelled');

    const mobile=await context(browser,'sender',{width:390,height:844});
    const m=await mobile.newPage();
    await open(m,'01','mobile',own,'我的床旁任务');
    await m.locator('.v15-touch-task').first().waitFor();
    await shot(m,'01-01-07-mobile');
    await action(m,'开始床旁评估').click();
    await m.getByRole('heading',{name:'处理前核对'}).waitFor();
    assert.equal(await action(m,'确认后开始床旁评估').isDisabled(),true);
    await shot(m,'01-01-07-bedside');
    step('mobile uses touch cards and blocks start before bedside confirmation');

    await open(p,'03','inbox',{},'消息收件箱'); await shot(p,'01-03-01');
    const row=p.locator('.v15-panel tbody tr').filter({hasText:messageId});
    await row.getByRole('checkbox').check();
    await action(p,'批量已读').click();
    const batch=drawer(p);
    assert.equal(await batch.getByRole('button',{name:'标记已读'}).isDisabled(),true);
    await shot(p,'01-03-03');
    await batch.getByRole('checkbox',{name:'已核对本次阅读处理范围'}).check();
    await batch.getByRole('button',{name:'标记已读'}).click();
    await p.getByRole('heading',{name:'消息处理记录'}).waitFor();
    await p.getByText('本次批量阅读处理结果',{exact:true}).waitFor();
    await shot(p,'01-03-04');
    step('message bulk read requires confirmation and displays per-item result');
    await open(p,'03','detail',{msg:messageId},'提醒详情与业务跳转'); await shot(p,'01-03-02');
    await p.getByRole('button',{name:'提醒触达与原任务状态',exact:true}).click();
    await p.getByRole('heading',{name:'提醒触达与原任务状态'}).waitFor();
    await shot(p,'01-03-02-trace');
    step('message delivery and task status are independently visible');
    assert.equal((await p.request.get(base+'/api/method/rehab.workbench_v15_api.failures?'+query({company:scope.company,department:scope.department}))).status(),403);
    step('unauthorized browser account cannot read operational queue');

    const manager=await context(browser,'manager',{width:1440,height:900});
    const d=await manager.newPage();
    d.on('pageerror',e=>errors.push(e.message));
    await open(d,'02','overview',scope,'科室当日运行概览'); await shot(d,'01-02-01');
    await d.waitForURL(url=>url.searchParams.has('cutoff'));
    const anchor=new URL(d.url()).searchParams.get('cutoff');
    assert.ok(anchor);
    await action(d,'当日任务明细').click();
    await d.getByRole('heading',{name:'当日评估与治疗明细'}).waitFor();
    assert.equal(new URL(d.url()).searchParams.get('cutoff'),anchor);
    await shot(d,'01-02-03');
    step('department drilldown retains original data cutoff');
    for (const [view,heading,name] of [
      ['patients','在治患者分布明细','01-02-02'],['resources','资源负荷与异常下钻','01-02-04'],
      ['staff','人员工作量排行','01-02-05'],['basis','工作量归属与统计口径','01-02-05-basis'],
      ['trend','七日业务趋势与口径','01-02-06'],
    ]) {
      await open(d,'02',view,{...scope,cutoff:anchor},heading); await shot(d,name);
    }
    assert.ok(await d.getByText('未结束，虚线与 * 标注',{exact:true}).isVisible());
    await d.getByRole('button',{name:'生成汇总报表',exact:true}).click();
    const download=d.getByRole('link',{name:'下载已生成报表'});
    await download.waitFor();
    assert.equal((await d.request.get(new URL(await download.getAttribute('href'),base).href)).status(),200);
    step('department alternate views and authorized report download');
    if(fixture.channels) {
      const failed=fixture.channels.Failed.attempt;
      await open(d,'03','failures',{...scope,attempt:failed},'推送失败与重试预览');await shot(d,'01-03-05');
      await action(d,'核验回执').click();
      await d.getByRole('heading',{name:'渠道回执与去重证据'}).waitFor();
      assert.equal(await action(d,'确认补发').isDisabled(),true);
      await shot(d,'01-03-06');
      await action(d,'查看原补发结果').click();
      await d.getByRole('heading',{name:'补发核验与送达结果'}).waitFor();
      await shot(d,'01-03-07');
      step('failed provider attempt and preserved in-app fallback result');
    }
    assert.deepEqual(errors,[]);
    console.log('V15 browser checks:',checks.length);
  } finally { await browser.close(); }
})().catch(e=>{console.error(e.message);process.exitCode=1;});
