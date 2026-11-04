const fs=require('fs'),assert=require('assert/strict'),{chromium}=require('playwright');
(async()=>{const browser=await chromium.launch({headless:true,executablePath:process.env.REHAB_TEST_BROWSER});try{
 const page=await browser.newPage({viewport:{width:1440,height:1000}});await page.setContent('<main id="app"></main>');
 for(const file of ['consent_document.js','consent_admin.js'])await page.addScriptTag({content:fs.readFileSync('rehab/public/js/'+file,'utf8')});
 await page.evaluate(async()=>{window.app=new RehabConsentAdmin(document.querySelector('#app'));app.company='C';app.api=async(method,args)=>{window.saved={method,args};return{};};app.show=async()=>{};await app.editor(app.host,app.seq);});
 await page.getByLabel('文书用途',{exact:true}).selectOption('TreatmentSigning');
 assert.equal(await page.getByLabel('要求治疗师签署',{exact:true}).isChecked(),true);assert.equal(await page.getByLabel('要求治疗师签署',{exact:true}).isDisabled(),true);
 assert.equal(await page.getByLabel('要求医师签署',{exact:true}).isChecked(),false);assert.equal(await page.getByLabel('要求护士签署',{exact:true}).isChecked(),false);
 await page.getByLabel('文书标题',{exact:true}).fill('【演示】执行记录');await page.getByLabel('模板系列',{exact:true}).fill('【演示】系列');await page.getByLabel('医院编写的完整正文',{exact:true}).fill('【演示】医院审核正文');await page.getByRole('button',{name:'保存为草稿',exact:true}).click();
 assert.deepEqual(await page.evaluate(()=>saved.args.content.parties),['Patient','Therapist']);
 await page.evaluate(async()=>{app.host.replaceChildren();app.copy={content:{title:'原三方模板',purpose:'TreatmentSigning',body:'原审核正文',parties:['Patient','Physician','Therapist']},template:{family:'原系列',version:1}};await app.editor(app.host,app.seq);});
 assert.equal(await page.getByLabel('要求医师签署',{exact:true}).isChecked(),true);assert.equal(await page.getByLabel('要求治疗师签署',{exact:true}).isChecked(),true);
 await page.getByRole('button',{name:'保存为草稿',exact:true}).click();assert.deepEqual(await page.evaluate(()=>saved.args.content.parties),['Patient','Physician','Therapist']);
 console.log('CONSENT_POLICY_DEFAULT_TWO_PARTIES_AND_EXISTING_THREE_PARTY_COPY_PRESERVED_OK');await page.close();
}finally{await browser.close();}})().catch(e=>{console.error(e);process.exitCode=1});
