const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const {chromium}=require('C:/Users/ADMINIST/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const output='D:/frappe/.codex-tmp/menu-data-verification';
const fields=fs.readFileSync('C:/Users/ADMINIST/.codex/private/rehab-20261022/康复系统登录资料.txt','utf8').split(/\r?\n/).flatMap(line=>{
  const match=line.match(/^\s*(?:[-*]\s+)?([^:：=]+?)\s*[:：=]\s*(.+?)\s*$/);
  return match?[{label:match[1],value:match[2].replace(/^`([^`]+)`$/,'$1')}]:[];
});
const user=fields.find(row=>/账号|帐号|用户名|username|admin_user/i.test(row.label))?.value;
const password=fields.find(row=>/密码|password|admin_password/i.test(row.label))?.value;assert.ok(user&&password);
const safe=value=>String(value).replaceAll(password,'[SECRET]').replaceAll(user,'[USER]').split('Call log:')[0].slice(0,650);
const report={passed:false,stage:'login',interactions:[],errors:[],screenshots:[],created:[]};
const company='【演示】康复业务中心';fs.mkdirSync(output,{recursive:true});
(async()=>{
  let browser,context,page;
  try {
    browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
    context=await browser.newContext({baseURL:'https://rehab.myyr.top',viewport:{width:1700,height:1150},locale:'zh-CN'});
    assert.ok((await context.request.post('/api/method/login',{form:{usr:user,pwd:password}})).ok());
    page=await context.newPage();page.setDefaultTimeout(40000);page.on('pageerror',error=>report.errors.push(safe(error.message)));
    const get=async(method,args={})=>{
      const url=new URL('/api/method/rehab.knowledge_api.'+method,'https://rehab.myyr.top');
      for(const [key,value]of Object.entries(args))url.searchParams.set(key,String(value));
      const response=await context.request.get(url.toString());const body=await response.json();
      assert.ok(response.ok()&&!body.exc,`Native ${method} failed`);return body.message;
    };
    const choose=async(scope,name,text)=>{
      const input=scope.locator(`input[id="${name}"],input[id$="_${name}"]`);await input.click();
      if(await input.isEditable())await input.fill(text);
      const owner=await input.getAttribute('aria-controls');assert.ok(owner);
      const popup=page.locator('.ant-select-dropdown:visible').filter({has:page.locator(`[id=${JSON.stringify(owner)}]`)});
      await popup.locator('.ant-select-item-option-content').getByText(text,{exact:true}).click();await input.press('Tab');
    };
    const drawer=()=>page.locator('.ant-drawer-open').last();
    const modal=()=>page.locator('.ant-modal:visible').last();
    const editorField=name=>drawer().locator(`[id="knowledge_editor_Education_${name}"]`);
    let sample;
    for(const [audience,route]of [['Professional','/rehab/11/03'],['Education','/rehab/06/03']]){
      report.stage='list_'+audience;await page.goto(route,{waitUntil:'domcontentloaded',timeout:60000});
      await page.locator('.ant-table-tbody .ant-table-row').first().waitFor();
      const old=await page.locator('.ant-table-tbody .ant-table-row').first().innerText();
      await page.locator('.ant-pagination-item[title="3"]').click();
      await page.waitForFunction(text=>document.querySelector('.ant-table-tbody .ant-table-row')?.innerText!==text,old);
      await page.screenshot({path:path.join(output,'knowledge-'+audience+'-list.png'),fullPage:false});report.screenshots.push('knowledge-'+audience+'-list.png');
      const response=page.waitForResponse(r=>r.url().includes('knowledge_api.get_article'));
      await page.locator('.ant-table-tbody .ant-table-row').first().getByRole('button',{name:'查看',exact:true}).click();
      const value=(await(await response).json()).message;assert.ok(value.media.length>=2);
      await drawer().locator('video').waitFor();
      await drawer().locator('video').evaluate(async video=>{if(video.readyState<1)await new Promise((resolve,reject)=>{
        if(video.error)return reject(new Error('Video bytes not playable'));
        const timer=setTimeout(()=>reject(new Error('Video metadata unavailable')),20000);
        video.addEventListener('loadedmetadata',()=>{clearTimeout(timer);resolve();},{once:true});
        video.addEventListener('error',()=>{clearTimeout(timer);reject(new Error('Video bytes not playable'));},{once:true});
      });});
      assert.ok(await drawer().locator('video').evaluate(video=>video.duration>0&&video.videoWidth>0));
      await page.waitForFunction(()=>[...document.querySelectorAll('.ant-drawer-open img')].some(image=>image.complete&&image.naturalWidth>0));
      await drawer().locator('video').evaluate(async video=>{await video.play();});
      await page.waitForFunction(()=>[...document.querySelectorAll('.ant-drawer-open video')].some(video=>video.currentTime>0));
      await drawer().locator('video').evaluate(video=>video.pause());
      await drawer().getByRole('tab',{name:'操作历史',exact:true}).click();
      await drawer().locator('.ant-table-tbody .ant-table-row').first().waitFor();
      await drawer().getByRole('tab',{name:'素材',exact:true}).click();
      await drawer().locator('.ant-tabs-tabpane-active .ant-table-tbody .ant-table-row').first().waitFor();
      const refreshed=page.waitForResponse(r=>r.url().includes('knowledge_api.get_materials'));
      await drawer().getByRole('img',{name:'reload',exact:true}).click();assert.ok((await refreshed).ok());
      await drawer().getByRole('button',{name:'预览',exact:true}).first().click();await modal().waitFor();
      await modal().getByRole('button',{name:/Close|关闭/}).click();
      await drawer().getByRole('button',{name:/Close|关闭/}).click();await page.locator('.ant-drawer-open').waitFor({state:'hidden'});
      report.interactions.push({audience,page_three:true,image_bytes:true,video_playback:true,materials_preview:true,materials_reload_from_server:true,native_history:true});
      if(audience==='Education')sample=value;
    }
    report.stage='create';await page.getByRole('button',{name:/新建资料/}).click();await editorField('title').waitFor();
    const title='【演示】原生知识库业务操作核验 '+Date.now();
    await choose(drawer(),'company',company);await editorField('title').fill(title);await editorField('category').fill('【演示】交互核验');
    await editorField('impairment').fill('【演示】软件操作，不作临床诊断');await editorField('summary').fill('【演示】通过原生界面核验实际存储、图片引用、编辑和版本操作。');
    const due=new Date();due.setDate(due.getDate()+30);await editorField('review_due_on').fill(due.toISOString().slice(0,10));await editorField('review_due_on').press('Enter');
    await drawer().getByRole('tab',{name:'正文与图文视频',exact:true}).click();await editorField('blocks_0_text').fill('【演示】原创软件操作内容，不包含患者资料或临床治疗建议。');
    await drawer().getByRole('tab',{name:'来源与权属',exact:true}).click();await editorField('rights_note').fill('【演示】原创软件测试内容和测试色板，仅供演示。');
    let response=page.waitForResponse(r=>r.url().includes('knowledge_api.create_article')&&r.request().method()==='POST');
    await drawer().getByRole('button',{name:'保存资料草稿',exact:true}).click();let result=(await(await response).json()).message;
    assert.ok(result?.article?.name);const original=result.article.name;report.created.push(original);
    await page.waitForFunction(()=>document.querySelectorAll('.ant-drawer-open').length===1);
    report.stage='upload';await drawer().getByRole('tab',{name:'素材',exact:true}).click();await drawer().getByRole('button',{name:/上传素材/}).click();
    const image=sample.media.find(row=>row.media_kind==='Image');const binary=await context.request.get(image.url);assert.ok(binary.ok());
    await modal().locator('input[type="file"]').setInputFiles({name:'DEMO-native-upload.png',mimeType:'image/png',buffer:await binary.body()});
    await choose(modal(),'rights_basis','原创');await modal().locator('[id="knowledge_upload_Education_rights_note"]').fill('【演示】原创软件测试色板，不含患者资料。');
    await modal().getByText('已核对并去除可识别患者信息',{exact:true}).click();
    response=page.waitForResponse(r=>r.url().includes('knowledge_api.upload_media')&&r.request().method()==='POST');
    await modal().getByRole('button',{name:'上传并保存素材',exact:true}).click();const uploadResponse=await response;
    assert.ok(uploadResponse.ok(),`Multipart upload HTTP ${uploadResponse.status()} (${uploadResponse.headers()['content-type']||'unknown'})`);
    result=(await uploadResponse.json()).message;assert.ok(result?.media?.name);
    await page.locator('.ant-modal:visible').waitFor({state:'hidden'});await drawer().getByText('DEMO-native-upload.png',{exact:true}).waitFor();
    report.stage='reference_image';await drawer().getByRole('button',{name:'编辑草稿',exact:true}).click();await editorField('title').waitFor();
    await drawer().getByRole('tab',{name:'正文与图文视频',exact:true}).click();await drawer().getByRole('button',{name:/添加内容/}).click();
    await choose(drawer(),'blocks_1_kind','图片、视频或 PDF');await choose(drawer(),'blocks_1_media','DEMO-native-upload.png · 图片');
    await editorField('blocks_1_caption').fill('【演示】实际上传并引用的软件测试图片。');
    response=page.waitForResponse(r=>r.url().includes('knowledge_api.update_article')&&r.request().method()==='POST');
    await drawer().getByRole('button',{name:'保存资料草稿',exact:true}).click();result=(await(await response).json()).message;assert.equal(result.media.length,1);
    await page.waitForFunction(()=>document.querySelectorAll('.ant-drawer-open').length===1);await drawer().locator('img[alt="DEMO-native-upload.png"]').waitFor();
    await page.screenshot({path:path.join(output,'knowledge-native-detail.png'),fullPage:false});report.screenshots.push('knowledge-native-detail.png');
    report.stage='copy';await drawer().getByRole('button',{name:'复制新版本',exact:true}).click();await editorField('title').waitFor();
    response=page.waitForResponse(r=>r.url().includes('knowledge_api.create_article')&&r.request().method()==='POST');
    await drawer().getByRole('button',{name:'保存资料草稿',exact:true}).click();const copied=(await(await response).json()).message;assert.equal(copied.article.family,result.article.family);assert.ok(copied.article.version>result.article.version);report.created.push(copied.article.name);
    await page.waitForFunction(()=>document.querySelectorAll('.ant-drawer-open').length===1);
    report.stage='discard';await drawer().getByRole('button',{name:'删除草稿',exact:true}).click();await modal().locator('[id="knowledge_operation_Education_reason"]').fill('【演示】结束版本复制核验，保留历史。');
    response=page.waitForResponse(r=>r.url().includes('knowledge_api.change_article')&&r.request().method()==='POST');await modal().getByRole('button',{name:'删除草稿',exact:true}).click();
    assert.equal((await(await response).json()).message.article.status,'Discarded');
    await page.locator('.ant-modal:visible').waitFor({state:'hidden'});
    await drawer().getByRole('tab',{name:'操作历史',exact:true}).click();await drawer().getByText('【演示】结束版本复制核验，保留历史。',{exact:true}).waitFor();
    report.interactions.push({native_create:true,private_file_upload:true,body_reference_saved:true,copy_retains_family:true,discard_retains_history:true});
    // Open an independent reviewer selector and submit the original real draft.
    report.stage='submit';await drawer().getByRole('button',{name:/Close|关闭/}).click();await page.locator('.ant-drawer-open').waitFor({state:'hidden'});
    const input=page.getByPlaceholder('标题、正文、要点、标签或素材说明');await input.fill(title);await page.getByRole('button',{name:'查 询',exact:true}).click();
    await page.locator('.ant-table-tbody .ant-table-row').filter({hasText:title}).getByRole('button',{name:'查看',exact:true}).click();
    await drawer().getByRole('button',{name:'提交审核',exact:true}).click();
    const directory=await get('get_options',{company,reviewer_search:'演示'});
    const reviewer=directory.reviewers.find(row=>row.name==='rehab_demo_reviewer_20261025@example.invalid');assert.ok(reviewer);
    await choose(modal(),'assigned_reviewer',reviewer.full_name);await modal().locator('[id="knowledge_operation_Education_reason"]').fill('【演示】交由独立审核人核验原创软件演示内容。');
    response=page.waitForResponse(r=>r.url().includes('knowledge_api.change_article')&&r.request().method()==='POST');await modal().getByRole('button',{name:'提交审核',exact:true}).click();
    assert.equal((await(await response).json()).message.article.status,'In Review');
    report.interactions.push({independent_review_submission:true});
    report.stage='batch_submit';
    await page.locator('.ant-modal:visible').waitFor({state:'hidden'});
    await drawer().getByRole('button',{name:/Close|关闭/}).click();await page.locator('.ant-drawer-open').waitFor({state:'hidden'});
    const batchTitle='【演示】知识库批量交互核验 '+Date.now();
    const token=await page.locator('meta[name="frappe-csrf-token"]').getAttribute('content');
    for(let index=0;index<2;index++){
      const content={...sample.content,title:batchTitle+' '+index,blocks:[{key:'test',kind:'Paragraph',text:'【演示】原创软件批量送审核验，不含患者资料。'}]};
      const reply=await context.request.post('/api/method/rehab.knowledge_api.create_article',{headers:{'X-Frappe-CSRF-Token':token},data:{company,content,request_id:crypto.randomUUID()}});
      const value=(await reply.json()).message;assert.ok(reply.ok()&&value?.article?.name);report.created.push(value.article.name);
    }
    await input.fill(batchTitle);await page.getByRole('button',{name:'查 询',exact:true}).click();
    const batchRows=page.locator('.ant-table-tbody .ant-table-row').filter({hasText:batchTitle});await batchRows.first().waitFor();assert.equal(await batchRows.count(),2);
    await batchRows.nth(0).getByRole('checkbox').check();await batchRows.nth(1).getByRole('checkbox').check();
    await page.getByRole('button',{name:'批量提交审核',exact:true}).click();await choose(modal(),'assigned_reviewer',reviewer.full_name);
    await modal().getByText('已核对所选 2 条草稿及独立审核人',{exact:true}).click();
    await modal().locator('[id="knowledge_operation_Education_reason"]').fill('【演示】批量交由独立审核人，保持未发布状态。');
    response=page.waitForResponse(r=>r.url().includes('knowledge_api.submit_for_review_batch')&&r.request().method()==='POST');
    await modal().getByRole('button',{name:'批量提交审核',exact:true}).click();const batch=(await(await response).json()).message;assert.equal(batch.count,2);assert.ok(batch.articles.every(row=>row.status==='In Review'));
    report.interactions.push({native_batch_selection:true,batch_independent_review:true});assert.deepEqual(report.errors,[]);report.passed=true;
  } catch(error) { report.failure=safe(error.message);if(page)await page.screenshot({path:path.join(output,'knowledge-browser-failure.png'),fullPage:false}).catch(()=>{}); }
  finally {
    if(context)await context.request.get('/api/method/logout').catch(()=>{});if(browser)await browser.close();
    fs.writeFileSync(path.join(output,'knowledge-catalog-results.json'),JSON.stringify(report,null,2));
    process.stdout.write(JSON.stringify(report,null,2)+'\n');if(!report.passed)process.exitCode=1;
  }
})();
