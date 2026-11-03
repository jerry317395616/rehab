'use strict';
const {chromium}=require(process.env.REHAB_TEST_PLAYWRIGHT||'playwright'),fs=require('fs'),assert=require('assert/strict');
const src=p=>fs.readFileSync(p,'utf8');
(async()=>{const browser=await chromium.launch({headless:true,...(process.env.REHAB_TEST_BROWSER?{executablePath:process.env.REHAB_TEST_BROWSER}:{})});try{for(const width of [390,1440]){
 const p=await browser.newPage({viewport:{width,height:850}}),errors=[];p.on('pageerror',e=>errors.push(e.message));await p.setContent('<html><meta charset="utf-8"><body><main id="root"></main></body></html>');await p.evaluate(()=>{window.route=['rehab-menu-guide','v3-03-03'];window.target=[];window.frappe={get_route:()=>route,set_route:(...r)=>target=r,ui:{make_app_page:({parent})=>({main:parent})}};});
 for(const file of ['rehab/public/js/clinical.js','rehab/public/js/menu_catalog.js','rehab/public/js/menu_guide.js'])await p.addScriptTag({content:src(file)});
 await p.evaluate(()=>{window.view=new RehabMenuGuide(document.getElementById('root'));view.show();});await p.getByRole('heading',{name:'目标与方案'}).waitFor();assert((await p.locator('body').innerText()).includes('完整功能尚未'));await p.getByRole('button',{name:'治疗计划'}).click();assert.deepEqual(await p.evaluate(()=>target),['List','Therapy Plan']);
 await p.evaluate(()=>{route=['rehab-menu-guide','v3-05-05'];view.show();});await p.getByRole('heading',{name:'VR认知训练'}).waitFor();assert((await p.locator('body').innerText()).includes('按医院采购'));assert.equal(await p.locator('button').count(),0);
 await p.evaluate(()=>{route=['rehab-menu-admin','v3-12-02'];view.show();});await p.getByRole('heading',{name:'角色与权限'}).waitFor();await p.getByRole('button',{name:'用户权限'}).click();assert.deepEqual(await p.evaluate(()=>target),['List','User Permission']);
 await p.evaluate(()=>{route=['rehab-menu-guide','invalid'];view.show();});assert((await p.locator('body').innerText()).includes('没有找到该功能入口'));assert.deepEqual(errors,[]);await p.close();console.log('BUSINESS_MENU_GUIDE_UI_PASS',width);
 }}finally{await browser.close();}})().catch(e=>{console.error(e);process.exitCode=1;});
