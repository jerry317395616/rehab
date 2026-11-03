'use strict';
const {chromium}=require(process.env.REHAB_TEST_PLAYWRIGHT||'playwright'),fs=require('fs'),assert=require('assert/strict');
(async()=>{const browser=await chromium.launch({headless:true,...(process.env.REHAB_TEST_BROWSER?{executablePath:process.env.REHAB_TEST_BROWSER}:{})});try{
 const p=await browser.newPage();await p.setContent('<div id="root"></div>');await p.addScriptTag({content:fs.readFileSync('rehab/public/js/clinical.js','utf8')});
 await p.addScriptTag({content:fs.readFileSync('rehab/public/js/analysis.js','utf8')});
 await p.evaluate(()=>{window.view=Object.create(RehabAnalysis.prototype);view.body=document.getElementById('root');view.paging=()=>{};view.census({name:'synthetic',status:'Completed',company:'test',department:null,requested_at:'t',as_of:'t',finished_at:'t',complete_scope:false,unavailable_rules:1,digest:'synthetic',rows:[],summary:{patients:45,states:{Matched:20},risk:{High:17,Review:5},regions:{Trunk:9},diseases:{'示例疾病':11},departments:{'示例科室':45}}});});
 await p.getByText('风险等级分布（患者可能属于多个等级）',{exact:true}).waitFor();assert((await p.locator('#root').innerText()).includes('高风险'));assert((await p.locator('#root').innerText()).includes('17'));assert((await p.locator('#root').innerText()).includes('仅为可见子集'));console.log('SCREENING_FULL_SNAPSHOT_RISK_SCOPE_UI_PASS');
 }finally{await browser.close();}})().catch(e=>{console.error(e);process.exitCode=1});
