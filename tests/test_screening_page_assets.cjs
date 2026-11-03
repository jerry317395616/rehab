'use strict';
const assert=require('assert/strict'),fs=require('fs'),vm=require('vm');
(async()=>{for(const [name,path,ready,instance] of [['rehab-screening','rehab/rehab/page/rehab_screening/rehab_screening.js','rehab_screening_ready','rehab_screening'],['rehab-referrals','rehab/rehab/page/rehab_referrals/rehab_referrals.js','referrals_ready','referrals']]){
 const loaded=[],context={window:{RehabScreening:class{show(){}},RehabReferrals:class{show(){}}},frappe:{pages:{[name]:{}},require:items=>{for(const src of Array.isArray(items)?items:[items]){let path=src;if(path.includes('?'))path=path.split('?').slice(-1)[0];const extension=path.split('.').slice(-1)[0];assert(['js','css'].includes(extension),`Frappe asset loader cannot resolve ${src}`);loaded.push(src);}return Promise.resolve();}}};
 vm.runInNewContext(fs.readFileSync(path,'utf8'),context);const wrapper={};context.frappe.pages[name].on_page_load(wrapper);await wrapper[ready];assert(wrapper[instance]);await context.frappe.pages[name].on_page_show(wrapper);assert(loaded.some(x=>x.includes('screening.css')));console.log('FRAPPE_PAGE_ASSET_LOADER_PASS',name);
}})().catch(e=>{console.error(e);process.exitCode=1;});
