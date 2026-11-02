/* Private multidisciplinary notes. All clinical content is rendered as text. */
(() => {
 const FIELDS=[['assessment','评估与问题'],['goals','康复目标'],['treatment','治疗与护理经过'],['outcome','阶段结果'],['followup','后续建议与随访']];
 const ACTIONS={DraftCreated:'创建草稿',DraftEdited:'修改草稿',Archived:'系统内归档',Posted:'发布沟通',PrintPrepared:'准备打印',ExportPrepared:'准备导出'};
 const dataCanReply=item=>(item.status==='Posted'||item.status==='Archived')&&item.can_reply;
 const cleanSource=x=>({section:x.section,name:x.name,modified:x.modified,scope:x.scope});
 class CaseNotes{
  constructor(center){this.pc=center;this.C=center.C;this.patient=center.selected_patient;this.encounter=center.encounter;this.episode=center.episode_name||null;this.page=1;}
  alive(){return this.pc.selected_patient===this.patient&&this.pc.encounter===this.encounter&&(this.pc.episode_name||null)===this.episode&&this.pc.tab==='cases';}
  async render(){
   const pc=this.pc,C=this.C;pc.content.replaceChildren(C.notice('正在核对病例记录及来源权限…'));
   try{const data=await C.api('rehab.case_note_api.get_notes',{patient:this.patient,encounter:this.encounter,page_number:this.page,episode:this.episode});if(!this.alive())return;
    pc.content.replaceChildren();const card=pc.card('病例沟通与康复小结','按所选就诊与当前参与权限显示');
    card.body.append(C.notice(data.warning));if(this.episode)card.body.append(pc.el('p','pc-scope-note','当前仅显示已关联本次康复过程的记录。新建后请在“康复诊疗过程”中关联。'));const actions=pc.el('div','pc-case-actions');
    if(data.can_write)actions.append(pc.button('＋ 病例沟通',()=>this.chooseCompany('Discussion')),pc.button('＋ 康复小结',()=>this.chooseCompany('Summary'),true));card.body.append(actions);
    if(!data.rows.length)card.body.append(pc.el('p','pc-no-tasks','当前范围内没有可见病例记录。'));
    for(const item of data.rows)this.row(card.body,item);
    const pager=pc.el('div','pc-record-pager'),prev=pc.button('上一页',()=>{this.page--;this.render();}),next=pc.button('下一页',()=>{this.page++;this.render();});prev.disabled=this.page<=1;next.disabled=!data.has_more;pager.append(pc.el('span','',`第 ${this.page} 页`),prev,next);card.body.append(pager);pc.content.append(card.root);
   }catch(e){if(this.alive())pc.content.replaceChildren(C.notice(C.errorMessage(e),true));}
  }
  row(container,item){
   const pc=this.pc,r=pc.el('article','pc-record'),top=pc.el('div','pc-record-top');top.append(pc.el('strong','',item.payload.title),pc.tag(item.kind==='Discussion'?'病例沟通':item.status==='Draft'?'小结草稿':'系统内归档','teal'));
   r.append(top,pc.el('div','pc-record-meta',`${item.company} · ${item.encounter_key==='all'?'患者级':item.encounter_key} · ${this.C.userName(item.author)} · 版本 ${item.revision} · ${item.modified}`));
   if(item.payload.revision_reason)r.append(pc.el('p','pc-scope-note','修订原因及依据：'+item.payload.revision_reason));if(item.kind==='Discussion')r.append(pc.el('p','pc-case-text',item.payload.body));else for(const [key,label] of FIELDS)if(item.payload.summary[key])r.append(pc.el('h4','',label),pc.el('p','pc-case-text',item.payload.summary[key]));
   r.append(pc.el('p','pc-scope-note',item.payload.sources.length?`关联来源 ${item.payload.sources.length} 条${item.payload.sources.some(x=>x.changed)?'；部分来源已变化，归档前须重新核对':''}`:'未关联来源记录'));
   const buttons=pc.el('div','pc-case-actions');buttons.append(pc.button('查看历史',()=>this.history(item)));
   if(item.kind==='Summary'&&item.status==='Archived')buttons.append(pc.button('打印 / 保存 PDF',()=>this.output(item,'print')),pc.button('导出结构化 JSON',()=>this.output(item,'export')));
   if(item.can_edit){buttons.append(pc.button('编辑草稿',()=>this.editor(item.kind,item.company,item)),pc.button('核对并归档',()=>this.archive(item)));}
   if(dataCanReply(item))buttons.append(pc.button(item.kind==='Discussion'?'回复讨论':'建立修订稿',()=>this.editor(item.kind,item.company,null,item)));
   r.append(buttons);container.append(r);
  }
  chooseCompany(kind){
   if(!this.alive())return;const initial=this.pc.data.encounter?.company||'';
   const d=new frappe.ui.Dialog({title:'选择记录机构',fields:[{fieldname:'company',fieldtype:'Link',options:'Company',label:'机构',reqd:1,default:initial,read_only:!!initial}],primary_action_label:'继续',primary_action:values=>{d.hide();this.editor(kind,values.company);}});d.show();
  }
  async editor(kind,company,existing=null,parent=null){
   const C=this.C,pc=this.pc;
   try{const [options,sources]=await Promise.all([C.api('rehab.case_note_api.get_options',{patient:this.patient,company,encounter:this.encounter}),C.api('rehab.case_note_api.get_sources',{patient:this.patient,company,encounter:this.encounter})]);
    if(!this.alive())return;if(!options.can_write){frappe.msgprint('当前账号没有创建或编辑权限。');return;}
    const prior=existing?.payload||parent?.payload||null,isReply=!!parent,summary=prior?.summary||{},fields=[{fieldname:'notice',fieldtype:'HTML'},
     {fieldname:'title',fieldtype:'Data',label:'标题',reqd:1,default:prior?.title||''}];
    if(kind==='Summary'&&(parent||existing?.related_note))fields.push({fieldname:'revision_reason',fieldtype:'Small Text',label:'修订原因及依据',reqd:1,default:existing?.payload.revision_reason||''});
    if(kind==='Discussion')fields.push({fieldname:'body',fieldtype:'Small Text',label:'实际沟通内容',reqd:1});
    else for(const [key,label] of FIELDS)fields.push({fieldname:key,fieldtype:'Small Text',label,default:summary[key]||''});
    fields.push({fieldname:'participants',fieldtype:'HTML'},{fieldname:'sources',fieldtype:'HTML'});
    const d=new frappe.ui.Dialog({title:existing?'编辑小结草稿':isReply?(kind==='Discussion'?'回复病例沟通':'建立小结修订稿'):(kind==='Discussion'?'新建病例沟通':'新建康复小结'),size:'large',fields,primary_action_label:kind==='Discussion'?'发布沟通':'保存草稿',primary_action:async values=>{
     if(!this.alive()){frappe.msgprint('患者或就诊范围已切换，请重新打开。');return;}
     const selectedUsers=[...people.querySelectorAll('input:checked')].map(i=>i.value),selectedSources=[...sourceBox.querySelectorAll('input:checked')].map(i=>JSON.parse(i.dataset.source));
     const payload={title:values.title,body:kind==='Discussion'?values.body:'',summary:Object.fromEntries(FIELDS.map(([key])=>[key,kind==='Summary'?(values[key]||''):''])),participants:selectedUsers,sources:selectedSources,...(kind==='Summary'&&(parent||existing?.related_note)?{revision_reason:values.revision_reason||''}:{})};
     d.get_primary_btn().prop('disabled',true);
     try{if(existing)await C.api('rehab.case_note_api.edit',{name:existing.name,revision:existing.revision,payload});else await C.api('rehab.case_note_api.create',{patient:this.patient,company,encounter:this.encounter,kind,payload,related_note:parent?.name||null,request_id:requestId});d.hide();if(this.alive())await this.render();}
     catch(e){frappe.msgprint(C.errorMessage(e));}finally{d.get_primary_btn().prop('disabled',false);}
    }});
    const requestId='case_'+crypto.randomUUID().replaceAll('-','');
    const notice=d.fields_dict.notice.$wrapper[0];notice.append(C.notice(`${options.warning} 当前患者 ${this.patient}；机构 ${company}。${sources.truncated.length?'部分来源仅显示最近 20 条，请先在业务板块核对。':''}`));
    const people=d.fields_dict.participants.$wrapper[0];people.append(pc.el('h4','','参与人员（仅实际参与者可见；管理及审计按权限查看）'));
    const chosen=new Set(prior?.participants||[frappe.session.user]);
    for(const u of options.users){const label=pc.el('label','pc-case-choice'),input=document.createElement('input');input.type='checkbox';input.value=u.name;input.checked=chosen.has(u.name);input.disabled=u.name===frappe.session.user||isReply;label.append(input,document.createTextNode(' '+(u.full_name||u.name)+' · '+u.name));people.append(label);}
    for(const missing of chosen)if(!options.users.some(u=>u.name===missing)){const warning=pc.el('p','pc-case-warning','原参与人员当前不再具备权限，请核对人员后重试。');people.append(warning);d.get_primary_btn().prop('disabled',true);}
    const sourceBox=d.fields_dict.sources.$wrapper[0];sourceBox.append(pc.el('h4','','关联可见来源（可选，归档前须核对）'));
    const old=existing?.payload.sources||(kind==='Summary'&&parent?.payload.sources)||[],map=new Map(sources.sources.map(x=>[x.section+'|'+x.name,x]));
    for(const x of old)if(!map.has(x.section+'|'+x.name))map.set(x.section+'|'+x.name,{...x,title:x.section,scope_label:x.scope==='encounter'?'本次住院':'患者级记录'});
    for(const x of map.values()){const oldItem=old.find(y=>y.section===x.section&&y.name===x.name);const label=pc.el('label','pc-case-choice'),input=document.createElement('input');input.type='checkbox';input.value=x.name;input.checked=!!oldItem;input.dataset.source=JSON.stringify(cleanSource(oldItem||x));label.append(input,document.createTextNode(` ${x.title} · ${x.name} · ${x.scope_label}${oldItem?.changed?' · 来源已变化，须重新选择':''}`));if(oldItem?.changed)input.addEventListener('change',()=>{if(input.checked)input.dataset.source=JSON.stringify(cleanSource(x));});sourceBox.append(label);}
    if(kind==='Summary'){
     const assist=pc.el('div'),selected=()=>[...sourceBox.querySelectorAll('input:checked')].map(i=>JSON.parse(i.dataset.source));let assistSeq=0;
     sourceBox.append(pc.button('预览已选来源事实',async()=>{const request=++assistSeq,chosen=selected(),fingerprint=JSON.stringify(chosen);assist.replaceChildren();
      try{const data=await C.api('rehab.case_note_api.preview_summary_sources',{patient:this.patient,company,encounter:this.encounter,sources:chosen});if(!this.alive()||request!==assistSeq)return;if(fingerprint!==JSON.stringify(selected()))throw Error('所选来源已变化，请重新预览。');assist.append(C.notice(data.notice));for(const warning of data.warnings)assist.append(C.notice(warning));for(const [key,label] of FIELDS)if(data.summary[key])assist.append(pc.el('h4','',label+' 来源事实'),pc.el('p','pc-case-text',data.summary[key]));
       assist.append(pc.button('填入空白小结字段',async()=>{if(!this.alive()||fingerprint!==JSON.stringify(selected())){frappe.msgprint('患者、就诊或来源选择已变化，请重新预览。');return;}let count=0;for(const [key] of FIELDS)if(data.summary[key]&&!String(d.get_value(key)||'').trim()){await d.set_value(key,data.summary[key]);count++;}assist.append(C.notice(count?'已填入'+count+'个空白字段，请核对并补充临床内容后保存。':'相关字段已有内容，已保留原文。'));}));
      }catch(e){if(this.alive()&&request===assistSeq)assist.replaceChildren(C.notice(C.errorMessage(e),true));}
     }),assist);
    }
    d.show();
   }catch(e){frappe.msgprint(C.errorMessage(e));}
  }
  archive(item){
   if(!this.alive())return;const d=new frappe.ui.Dialog({title:'核对并归档小结',fields:[{fieldname:'notice',fieldtype:'HTML'},{fieldname:'confirmed',fieldtype:'Check',label:'已核对患者、就诊、小结内容及来源'}],primary_action_label:'确认系统内归档',primary_action:async values=>{
    if(!values.confirmed){frappe.msgprint('请先完成核对。');return;}if(!this.alive())return;d.get_primary_btn().prop('disabled',true);try{await this.C.api('rehab.case_note_api.archive',{name:item.name,revision:item.revision,confirmed:1});d.hide();if(this.alive())await this.render();}catch(e){frappe.msgprint(this.C.errorMessage(e));}finally{d.get_primary_btn().prop('disabled',false);}
   }});d.fields_dict.notice.$wrapper[0].append(this.C.notice('归档后内容冻结，修正须建立修订稿。此操作不代表医院病历归档或 CA 验签。'));d.show();
  }
  async output(item,mode){
   if(!this.alive())return;const popup=mode==='print'?window.open('about:blank','_blank'):null;
   if(mode==='print'&&!popup){frappe.msgprint('浏览器阻止了打印窗口，请允许弹窗后重试。');return;}
   try{const data=await this.C.api('rehab.case_note_api.prepare_summary_output',{name:item.name,mode});
    if(!this.alive()){if(popup)popup.close();frappe.msgprint('患者或就诊范围已切换，请重新操作。');return;}
    if(mode==='export'){
     const blob=new Blob([JSON.stringify(data,null,2)+'\n'],{type:'application/json;charset=utf-8'}),url=URL.createObjectURL(blob),a=document.createElement('a');
     a.href=url;a.download=(data.summary.id.replace(/[^A-Za-z0-9_-]/g,'_')||'rehab-summary')+'.json';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);return;
    }
    const doc=popup.document;doc.title='康复小结';const style=doc.createElement('style');style.textContent='body{font-family:Arial,"Microsoft YaHei",sans-serif;margin:24px;color:#111}h1{text-align:center}h2{font-size:15px;margin:18px 0 5px}p{white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.55}small{color:#555}.notice{border:1px solid #555;padding:10px}table{width:100%;border-collapse:collapse}td,th{border:1px solid #aaa;padding:6px;text-align:left;overflow-wrap:anywhere}@media print{body{margin:10mm}}';doc.head.append(style);
    const root=doc.body;root.replaceChildren();const el=(tag,text,klass='')=>{const n=doc.createElement(tag);n.textContent=text||'';if(klass)n.className=klass;return n;};
    root.append(el('h1','康复小结'),el('p',data.notice,'notice'),el('p',`患者：${data.patient.name}　患者编号：${data.patient.id}`),el('p',`机构：${data.company}　范围：${data.encounter.scope==='patient'?'患者级':data.encounter.kind+' '+data.encounter.name}`),el('p',`标题：${data.summary.title}　记录编号：${data.summary.id}`),el('p',`作者账号：${data.summary.author}　系统内归档：${data.summary.archived_at}　版本：${data.summary.revision}`));
    if(data.summary.sealed_payload?.revision_reason)root.append(el('p','修订原因及依据：'+data.summary.sealed_payload.revision_reason));for(const [key,label]of FIELDS){root.append(el('h2',label),el('p',data.summary.sections[key]||'未填写'));}
    root.append(el('h2','关联记录与来源版本'));for(const entry of data.lineage){root.append(el('p',`小结 ${entry.name} · 版本 ${entry.revision} · 摘要 ${entry.payload_sha256}`));if(!entry.sources.length)root.append(el('p','未关联来源'));for(const src of entry.sources)root.append(el('p',`${src.title} · ${src.name} · ${src.scope==='encounter'?'本次住院':'患者级'} · 记录版本 ${src.recorded_modified}${src.changed?' · 来源已变化，须核对':''}`));}
    root.append(el('small',`准备人：${data.prepared_by}　准备时间：${data.prepared_at}（${data.timezone}）。摘要用于核对记录内容，不是电子签名。`));popup.focus();popup.print();
   }catch(e){if(popup)popup.close();frappe.msgprint(this.C.errorMessage(e));}
  }
  async history(item){try{const data=await this.C.api('rehab.case_note_api.get_history',{name:item.name});if(!this.alive())return;const d=new frappe.ui.Dialog({title:'病例记录历史',size:'large',fields:[{fieldname:'content',fieldtype:'HTML'}]});const root=d.fields_dict.content.$wrapper[0];root.append(this.C.notice(data.warning));for(const h of data.rows){const box=this.pc.el('div','pc-record');if(h.payload.revision_reason)box.append(this.pc.el('p','pc-case-text','修订原因及依据：'+h.payload.revision_reason));box.append(this.pc.el('strong','',`版本 ${h.revision} · ${ACTIONS[h.action]||h.action} · ${h.event_time}`),this.pc.el('p','pc-case-text',h.payload.title),this.pc.el('p','pc-case-text',h.payload.body));for(const [key,label]of FIELDS)if(h.payload.summary[key])box.append(this.pc.el('p','pc-case-text',`${label}：${h.payload.summary[key]}`));root.append(box);}d.show();}catch(e){frappe.msgprint(this.C.errorMessage(e));}}
 }
 window.RehabCaseNotes=CaseNotes;
})();
