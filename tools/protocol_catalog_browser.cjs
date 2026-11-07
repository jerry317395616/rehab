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
const password=fields.find(row=>/密码|password|admin_password/i.test(row.label))?.value;
assert.ok(user&&password);
const safe=value=>String(value).replaceAll(password,'[SECRET]').replaceAll(user,'[USER]').split('Call log:')[0].slice(0,600);
const report={passed:false,interactions:[],errors:[],screenshots:[]};
const company='【演示】康复业务中心';
const created=[];
fs.mkdirSync(output,{recursive:true});
(async()=>{
  let browser,context,page;
  try{
    browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
    context=await browser.newContext({baseURL:'https://rehab.myyr.top',viewport:{width:1700,height:1150},locale:'zh-CN'});
    assert.ok((await context.request.post('/api/method/login',{form:{usr:user,pwd:password}})).ok());
    page=await context.newPage();page.setDefaultTimeout(40000);
    page.on('pageerror',error=>report.errors.push(safe(error.message)));
    await page.goto('/rehab/11/02',{waitUntil:'domcontentloaded',timeout:60000});
    await page.locator('.ant-table-tbody .ant-table-row').first().waitFor();
    const get=async(method,args={})=>{
      const url=new URL('/api/method/rehab.protocol_api.'+method,'https://rehab.myyr.top');
      for(const [key,value]of Object.entries(args))url.searchParams.set(key,String(value));
      const response=await context.request.get(url.toString());const body=await response.json();
      assert.ok(response.ok()&&!body.exc,`Native ${method} failed`);return body.message;
    };
    const choices=await get('get_options',{company});
    const project=choices.therapies.find(row=>row.name.includes('【演示】全菜单业务样例'));
    assert.ok(project);
    const catalog=await get('get_catalog',{company,kind:'Recommendation',search:'【演示】全菜单业务样例评估结果匹配方案'});
    assert.ok(catalog.total>=60);
    const recipe=await get('get_protocol',{name:catalog.protocols[0].name});
    let source;
    for(let number=1;number<=100;number++){
      const sourcePage=await get('recommendation_sources',{company,page:number});
      source=sourcePage.rows.find(row=>row.assessment_template===recipe.content.rule.template&&row.template_digest===recipe.content.rule.template_digest&&row.total_score>=recipe.content.rule.minimum&&row.total_score<=recipe.content.rule.maximum);
      if(source||!sourcePage.has_more)break;
    }
    assert.ok(source,'Missing persisted assessment source for recommendation');
    const before=await page.locator('.ant-table-tbody .ant-table-row').first().innerText();
    await page.locator('.ant-pagination-item[title="3"]').click();
    await page.waitForFunction(old=>document.querySelector('.ant-table-tbody .ant-table-row')?.innerText!==old,before);
    await page.screenshot({path:path.join(output,'protocol-catalog-list.png'),fullPage:false});report.screenshots.push('protocol-catalog-list.png');
    report.interactions.push({native_pagination_page:3,at_least_sixty_published_match_scenarios:true});
    const choose=async(scope,name,text)=>{
      const input=scope.locator(`input[id="${name}"],input[id$="_${name}"]`);
      await input.click();
      if(await input.isEditable())await input.fill(text);
      const owner=await input.getAttribute('aria-controls');
      assert.ok(owner,'Native Select did not expose its popup owner');
      const popup=page.locator('.ant-select-dropdown:visible').filter({has:page.locator(`[id=${JSON.stringify(owner)}]`)});
      await popup.locator('.ant-select-item-option-content').getByText(text,{exact:true}).click();
      await input.press('Tab');
    };
    const drawer=()=>page.locator('.ant-drawer:visible').last();
    const drawerField=name=>drawer().locator(`[id="protocol_editor_${name}"]`);
    const modal=()=>page.locator('.ant-modal:visible').last();
    let response;
    if(!process.env.PROTOCOL_MATCH_ONLY){
    report.stage='create_template';
    await page.getByRole('button',{name:/新建模板/}).click();
    await drawerField('title').waitFor();
    const title='【演示】原生模板操作核验 '+Date.now();
    await choose(drawer(),'company',company);
    await drawerField('title').fill(title);
    await drawerField('category').fill('【演示】原生控件交互核验');
    await drawerField('impairment').fill('【演示】软件操作，不作临床诊断');
    await drawerField('description').fill('【演示】仅测试新增、项目默认值、版本复制和删除；不记录患者治疗事实。');
    await drawerField('reference').fill('【演示】原创软件操作测试数据。');
    const due=new Date();due.setDate(due.getDate()+30);
    await drawerField('review_due_on').fill(due.toISOString().slice(0,10));
    await drawerField('review_due_on').press('Enter');
    await drawer().getByRole('tab',{name:'项目与默认值',exact:true}).click();
    await drawerField('items_0_title').fill('【演示】默认值录入测试');
    await choose(drawer(),'items_0_therapy_type',project.name);
    await drawerField('items_0_sessions_planned').fill('3');
    await drawerField('items_0_frequency').fill('【演示】待临床核定');
    await drawerField('items_0_clinical_notes').fill('【演示】不作为临床处方。');
    await drawer().getByText('排程默认值（可选）',{exact:true}).click();
    await drawerField('items_0_defaults_duration_min').fill('20');
    await drawerField('items_0_defaults_duration_max').fill('30');
    await drawerField('items_0_defaults_gap_minutes').fill('0');
    response=page.waitForResponse(r=>r.url().includes('protocol_api.create_protocol')&&r.request().method()==='POST');
    await drawer().getByRole('button',{name:'保存模板草稿',exact:true}).click();
    let result=(await (await response).json()).message;
    assert.ok(result?.protocol?.name,'Template create did not persist');
    created.push(result.protocol.name);
    assert.equal(result.content.items[0].defaults.gap_minutes,0);
    assert.equal(result.content.items[0].defaults.duration_min,20);
    assert.equal(result.content.items[0].defaults.duration_max,30);
    report.interactions.push({create_persisted:true,zero_and_duration_defaults_preserved:true});
    console.log('PROTOCOL_BROWSER_CREATE_OK');report.stage='edit_template';
    await page.getByRole('button',{name:'编辑模板',exact:true}).click();
    await drawerField('title').fill(title+'（已编辑）');
    response=page.waitForResponse(r=>r.url().includes('protocol_api.update_protocol')&&r.request().method()==='POST');
    await drawer().getByRole('button',{name:'保存模板草稿',exact:true}).click();
    result=(await (await response).json()).message;
    assert.equal(result.protocol.title,title+'（已编辑）');
    await page.getByRole('button',{name:'复制为新版本',exact:true}).click();
    await drawerField('title').fill(title+'（新版本）');
    response=page.waitForResponse(r=>r.url().includes('protocol_api.create_protocol')&&r.request().method()==='POST');
    await drawer().getByRole('button',{name:'保存模板草稿',exact:true}).click();
    const copy=(await (await response).json()).message;
    assert.equal(copy.protocol.family,result.protocol.family);assert.equal(copy.protocol.version,result.protocol.version+1);created.push(copy.protocol.name);
    report.interactions.push({edit_persisted:true,copy_created_next_family_version:true});
    console.log('PROTOCOL_BROWSER_COPY_OK');report.stage='delete_template';
    await page.getByRole('button',{name:'删除版本',exact:true}).click();
    await modal().locator('textarea[id="protocol_operation_reason"]').fill('【演示】完成原生界面核验，删除测试草稿并保留历史。');
    response=page.waitForResponse(r=>r.url().includes('protocol_api.change_protocol')&&r.request().method()==='POST');
    await modal().getByRole('button',{name:'删除当前版本',exact:true}).click();
    const deleted=(await (await response).json()).message;
    assert.equal(deleted.protocol.status,'Deleted');
    const history=await get('get_history',{name:copy.protocol.name});assert.ok(history.total>=2);
    assert.ok(!(await get('get_catalog',{company,search:copy.protocol.title,include_deleted:false})).protocols.some(row=>row.name===copy.protocol.name));
    report.interactions.push({delete_removed_from_available_list:true,history_retained:true});
    console.log('PROTOCOL_BROWSER_DELETE_OK');report.stage='match_assessment';
    await page.keyboard.press('Escape');
    await page.locator('.ant-drawer-open').waitFor({state:'hidden'});
    }
    await page.getByRole('button',{name:'按评估结果匹配',exact:true}).click();
    report.stage='match_company';
    await choose(modal(),'company',company);
    report.stage='match_source';
    const sourceInput=modal().locator('input[id$="source_assessment"]');
    await sourceInput.click();await sourceInput.fill(source.name);
    await page.locator('.ant-select-dropdown:visible .ant-select-item-option-content').filter({hasText:source.name}).first().click();
    await modal().locator('input[id$="_category"],input[id="category"]').fill(recipe.content.category);
    await modal().locator('input[id$="_impairment"],input[id="impairment"]').fill(recipe.content.impairment);
    response=page.waitForResponse(r=>r.url().includes('protocol_api.get_recommendations')&&r.ok());
    await modal().getByRole('button',{name:'匹配治疗方案',exact:true}).click();
    const matched=(await (await response).json()).message;
    assert.ok(matched.recommendations.some(row=>row.name===recipe.protocol.name));
    assert.equal(matched.default_protocol,recipe.protocol.name);
    await modal().getByText(recipe.protocol.title,{exact:true}).waitFor();
    await page.screenshot({path:path.join(output,'protocol-result-matching.png'),fullPage:false});report.screenshots.push('protocol-result-matching.png');
    report.interactions.push({real_archived_assessment_matched_published_protocol:true,default_recommendation_verified:true});
    report.stage='recommendation_editor';
    await modal().getByRole('button',{name:'查看方案',exact:true}).click();
    await page.getByRole('button',{name:'复制为新版本',exact:true}).click();
    await drawerField('title').fill('【演示】推荐规则原生表单核验 '+Date.now());
    await drawer().getByRole('tab',{name:'评估结果与推荐',exact:true}).click();
    await drawerField('recommend_enabled').click();
    assert.equal(await drawerField('recommend_default').getAttribute('aria-checked'),'false');
    assert.ok(await drawerField('recommend_default').isDisabled());
    await drawerField('recommend_enabled').click();
    assert.ok(!(await drawerField('recommend_default').isDisabled()));
    response=page.waitForResponse(r=>r.url().includes('protocol_api.create_protocol')&&r.request().method()==='POST');
    await drawer().getByRole('button',{name:'保存模板草稿',exact:true}).click();
    const recommendation=(await (await response).json()).message;
    assert.ok(recommendation?.protocol?.name,'Recommendation editor did not persist');created.push(recommendation.protocol.name);
    assert.equal(recommendation.content.rule.template_digest,recipe.content.rule.template_digest);
    assert.equal(recommendation.content.rule.minimum,recipe.content.rule.minimum);
    assert.equal(recommendation.content.rule.maximum,recipe.content.rule.maximum);
    assert.equal(recommendation.content.recommend_enabled,true);
    assert.equal(recommendation.content.recommend_default,false);
    assert.equal(new URL(page.url()).pathname,'/rehab/11/02');
    report.interactions.push({result_mapping_preserved:true,recommendation_toggle_and_default_dependency_persisted:true,all_actions_stay_in_native_ant_page:true});
    report.passed=report.errors.length===0;
  }catch(error){report.errors.push(safe(error.message));report.call_log=String(error.message).replaceAll(password,'[SECRET]').replaceAll(user,'[USER]').slice(-1600);if(page){await page.screenshot({path:path.join(output,'protocol-browser-error.png')}).catch(()=>{});report.feedback=safe(await page.locator('body').innerText());}}
  finally{
    if(page&&created.length){
      for(const name of created){
        try{
          const result=await page.evaluate(async name=>{
            const url='/api/method/rehab.protocol_api.';
            const original=await fetch(url+'get_protocol?name='+encodeURIComponent(name),{credentials:'same-origin'});
            const value=await original.json();
            if(!original.ok||value.exc||!value.message?.protocol)return false;
            if(value.message.protocol.status==='Deleted')return true;
            if(value.message.protocol.status!=='Draft')return false;
            const response=await fetch(url+'change_protocol',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Frappe-CSRF-Token':document.querySelector('meta[name="frappe-csrf-token"]').content},body:JSON.stringify({name,expected_modified:value.message.protocol.modified,action:'delete',reason:'【演示】界面核验结束，撤销测试草稿并保留历史。'})});
            const result=await response.json();return response.ok&&!result.exc&&result.message?.protocol.status==='Deleted';
          },name);
          assert.ok(result);report.interactions.push({test_draft_removed_through_native_api:true});
        }catch(error){report.errors.push('Cleanup: '+safe(error.message));report.passed=false;}
      }
    }
    if(context){await context.request.post('/api/method/logout').catch(()=>{});await context.close();}
    if(browser)await browser.close();
    fs.writeFileSync(path.join(output,'protocol-catalog-results.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report));
    if(!report.passed)process.exitCode=1;
  }
})();
