/* Versioned authoring and clinical review; all rendered content is literal text. */
(() => {
  if(window.RehabKnowledge)return;
  const C=window.rehab_clinical,{el,button,field,linkField,panel,notice,pairs,table,errorMessage}=C;
  const stale=()=>Object.assign(new Error('页面已变化，请在当前页面重新操作。'),{stale:true});
  const denied=e=>[401,403].includes(e?.status)||['PermissionError','AuthenticationError','AuthorizationError'].includes((e?.responseJSON||e)?.exc_type);
  const labels={Draft:'草稿','In Review':'待临床审核',Published:'已发布',Superseded:'已有新版本',Withdrawn:'已撤回',Discarded:'已弃用',
    Professional:'专业资料',Education:'患者宣教',Original:'原创',Permission:'已获授权',Reference:'引用资料',Heading:'标题',Paragraph:'正文',Bullets:'要点',Media:'图片、视频或附件',
    created:'建立草稿',edited:'编辑内容',assign_editor:'调整编辑负责人',submit:'送审',return:'退回修改',publish:'审核发布',superseded:'新版本替代',withdraw:'撤回',discard:'弃用草稿',media_uploaded:'上传素材',restricted:'受限记录'};
  const label=x=>labels[x]||x||'—';
  const choices=(items,blank=true)=>[...(blank?[{value:'',label:'请选择'}]:[]),...items.map(x=>({value:x,label:label(x)}))];
  const uuid=()=>crypto.randomUUID().replaceAll('-','');
  const checkbox=(title,value=false)=>{const f=field(title,{type:'checkbox'});f.input.checked=!!value;return f;};
  const empty=()=>({schema:'rehab-knowledge-v1',title:'',audience:'Professional',category:'',impairment:'',tags:[],summary:'',blocks:[],references:[],rights_basis:'',rights_note:'',public_access:false,review_due_on:''});

  class RehabKnowledge {
    constructor(wrapper){
      this.page=frappe.ui.make_app_page({parent:wrapper,title:'康复知识库',single_column:true});
      this.root=el('div','rehab-clinical rc-knowledge');this.page.main.append(this.root);this.seq=0;this.busy=false;this.active=false;this.userNames=new Map();this.reviewSelection=new Map();this.filters={status:'Published'};this.pageNumber=1;
    }
    current(seq){if(!this.active||seq!==this.seq)throw stale();}
    async api(method,args={}){
      const seq=this.seq;this.current(seq);method='rehab.knowledge_api.'+method;
      try{
        if(window.RehabInsuranceAction)await window.RehabInsuranceAction.guardMethod(method,args);
        this.current(seq);const response=await frappe.call({method,args,type:'POST',silent:true});this.current(seq);
        if(response.exc||response.exc_type)throw response;
        if(response.message===undefined)throw Error('服务器返回无效结果，请刷新后重试。');
        for(const id of response._rehab_user_name_ids||[])this.userNames.delete(id);
        for(const [id,name]of Object.entries(response._rehab_user_names||{}))this.userNames.set(id,name);
        return response.message;
      }catch(e){this.current(seq);throw e;}
    }
    actorName(id){return !id?'—':this.userNames.get(id)||(id===this.options?.self?'本人':id==='Administrator'?'系统管理员':'账号：'+id);}
    clearPrivate(){
      for(const media of this.root.querySelectorAll('video,audio,img')){if(media.pause)media.pause();media.removeAttribute('src');if(media.load)media.load();}
      this.body?.replaceChildren();this.userNames.clear();this.materials=[];this.options=null;
    }
    hide(){this.active=false;this.seq++;this.refreshAfterBusy=false;this.reviewSelection.clear();this.clearPrivate();this.root.replaceChildren();this.options=null;}
    go(...parts){const next=['rehab-knowledge',...parts];if(JSON.stringify(next)===JSON.stringify(frappe.get_route()))this.show();else frappe.set_route(...next);}
    async perform(fn){if(this.busy||!this.active)return;const seq=this.seq;this.busy=true;this.message.replaceChildren();try{await fn(seq);}catch(e){
      if(!e?.stale&&this.active&&seq===this.seq){if(denied(e)){this.reviewSelection.clear();this.clearPrivate();}this.message.replaceChildren(notice(denied(e)?'当前读取或操作权限已变化，页面内容已清除。请刷新后重试。':errorMessage(e),true));}}
      finally{this.busy=false;if(this.refreshAfterBusy&&this.active){this.refreshAfterBusy=false;this.show();}}}
    async show(){
      this.active=true;const seq=++this.seq;this.clearPrivate();this.root.replaceChildren();const bar=el('div','rc-actions');
      bar.append(button('知识目录',()=>this.go()),button('我的待审核',()=>{this.reviewSelection.clear();this.filters={status:'In Review',only_my_reviews:true};this.pageNumber=1;this.go();}),button('患者宣教页',()=>window.open('/rehab-education','_blank','noopener')),button('刷新',()=>this.show()));
      this.message=el('div');this.body=el('div');this.root.append(bar,this.message,this.body);this.body.append(notice('正在读取知识资料…'));
      if(this.busy){this.refreshAfterBusy=true;return;}
      try{this.options=await this.api('get_options');if(seq!==this.seq)return;const [,view,name]=frappe.get_route();
        if(view==='import'){if(!this.options.can_create)throw Error('当前账号没有新建知识草稿的权限。');this.importEditor();return;}
        if(view==='import-batch'){const data=await this.api('get_import_batch',{name});if(seq===this.seq)this.importReceipt(data);return;}
        if(view==='new'){if(!this.options.can_create)throw Error('当前账号没有新建知识草稿的权限。');this.editor(null);return;}
        if(view==='article'||view==='edit'){const data=await this.api('get_article',{name});if(seq!==this.seq)return;
          const options=await this.api('get_options',{company:data.article.company});if(seq!==this.seq)return;this.options=options;
          if(view==='edit'&&data.can_edit){const material=await this.api('get_materials',{name});if(seq===this.seq)this.editor(data,false,material.media);}
          else this.detail(data);
        }else if(view==='history'){const data=await this.api('get_history',{name,page:this.historyPage||1});if(seq===this.seq)this.history(name,data);}
        else {const data=await this.api('get_catalog',{...this.filters,page:this.pageNumber});if(seq===this.seq)this.catalog(data);}
      }catch(e){if(!e?.stale&&this.active&&seq===this.seq){this.reviewSelection.clear();this.clearPrivate();this.body.replaceChildren(notice(denied(e)?'当前读取权限不足，未展示知识内容。':errorMessage(e),true));}}
    }
    catalog(data){
      this.body.replaceChildren();const box=panel('专业资料与患者宣教','按类型、功能障碍、分类或正文检索。有效发布数量仅统计当前发布且尚未到复审日期的版本。');
      const toolbar=el('div','rk-form-grid');
      const search=field('知识检索',{value:this.filters.search||''}),audience=field('资料用途',{options:[{value:'',label:'全部用途'},...choices(['Professional','Education'],false)],value:this.filters.audience||''});
      const status=field('发布状态',{options:[{value:'',label:'全部状态'},...choices(['Draft','In Review','Published','Superseded','Withdrawn','Discarded'],false)],value:this.filters.status||''});
      const category=field('资料分类',{value:this.filters.category||''}),impairment=field('功能障碍分类',{value:this.filters.impairment||''}),company=linkField('机构（可选）','Company',this.filters.company||''),mine=checkbox('仅我负责的待审核',!!this.filters.only_my_reviews);
      mine.input.addEventListener('change',()=>{if(mine.input.checked)status.input.value='In Review';});toolbar.append(search.wrap,audience.wrap,status.wrap,category.wrap,impairment.wrap,company.wrap,mine.wrap);box.body.append(toolbar);
      const actions=el('div','rc-actions');actions.append(button('检索',()=>{if(mine.input.checked&&status.input.value!=='In Review'){this.message.replaceChildren(notice('本人待审核筛选须选择待临床审核状态。',true));return;}this.reviewSelection.clear();this.filters={search:search.input.value,audience:audience.input.value,status:status.input.value,category:category.input.value,impairment:impairment.input.value,company:company.get(),only_my_reviews:mine.input.checked};this.pageNumber=1;this.show();}));
      if(data.can_create)actions.append(button('新建知识',()=>this.go('new')),button('批量导入草稿',()=>this.go('import')));box.body.append(actions);
      const count=kind=>Number.isInteger(data.valid_published_counts?.[kind])?data.valid_published_counts[kind]:'无法核定';
      box.body.append(pairs([['专业资料有效发布',count('Professional')],['患者宣教有效发布',count('Education')]]));
      if(!data.counts_available&&data.counts_reason)box.body.append(notice(data.counts_reason));
      let changed=false;for(const r of data.articles){const old=this.reviewSelection.get(r.name);if(old&&(!r.can_submit||old.modified!==r.modified||old.content_digest!==r.content_digest||old.company!==r.company)){this.reviewSelection.delete(r.name);changed=true;}}
      if(changed)box.body.append(notice('部分所选草稿状态或内容已变化，已取消这些选择，请重新核对。',true));
      const selectionCount=el('span'),update=()=>{selectionCount.textContent=`已选择 ${this.reviewSelection.size} / 20 份草稿`;};update();
      if(data.can_create)box.body.append(selectionCount,button('清空草稿选择',()=>{this.reviewSelection.clear();this.catalog(data);}),button('批量准备送审',()=>this.perform(async()=>{if(!this.reviewSelection.size)throw Error('请先选择同一机构的知识草稿。');const selected=[];for(const old of this.reviewSelection.values()){const current=await this.api('get_article',{name:old.name});if(!current.can_edit||current.article.status!=='Draft'||current.article.modified!==old.modified||current.article.content_digest!==old.content_digest){this.reviewSelection.delete(old.name);throw Error('所选草稿或编辑权限已变化，请刷新并重新选择。');}selected.push(current);}this.options=await this.api('get_options',{company:selected[0].article.company});this.batchReviewEditor(selected);})));
      box.body.append(table(['选择送审','标题','用途','分类','功能障碍','状态','版本','复审日期','操作'],data.articles,r=>{const pick=checkbox('选择草稿 '+r.name,this.reviewSelection.has(r.name));pick.input.disabled=!r.can_submit;pick.input.addEventListener('change',()=>{if(pick.input.checked){if(this.reviewSelection.size>=20){pick.input.checked=false;this.message.replaceChildren(notice('每批最多选择20份草稿。',true));return;}if([...this.reviewSelection.values()].some(x=>x.company!==r.company)){pick.input.checked=false;this.message.replaceChildren(notice('同一批草稿须属于同一机构。',true));return;}this.reviewSelection.set(r.name,{name:r.name,company:r.company,modified:r.modified,content_digest:r.content_digest});}else this.reviewSelection.delete(r.name);update();});return[pick.wrap,r.title,label(r.audience),r.category,r.impairment,label(r.status),r.version,r.review_due_on,button('查看资料',()=>this.go('article',r.name))];}));
      if(!data.articles.length)box.body.append(notice('当前权限和筛选范围内没有知识资料。'));
      const nav=el('div','rc-actions');if(data.page>1)nav.append(button('上一页',()=>{this.pageNumber--;this.show();}));if(data.has_more)nav.append(button('下一页',()=>{this.pageNumber++;this.show();}));box.body.append(nav);this.body.append(box.root);
    }
    batchReviewEditor(selected){const box=panel('批量准备临床审核','请逐份核对来源与使用范围。此次只送审，审核人仍须逐篇阅读并独立审核。'),reviewers=this.reviewerPicker(selected[0].article.company),reason=field('共同送审说明',{type:'textarea'}),confirmed=checkbox('已核对所选草稿及指定审核人');box.body.append(table(['标题','用途','复审日期','权属依据','专业来源'],selected,d=>[d.article.title,label(d.article.audience),d.article.review_due_on,d.content.rights_note,d.content.references.map(r=>r.title+' · '+r.url+' · '+r.note).join('；')||'未填写专业来源']),notice('临床内容及素材权属仍须指定审核人独立核对；未填写专业来源的专业资料不能发布。'),reviewers.root,reason.wrap,confirmed.wrap);const submit=button('确认批量送审',()=>this.perform(async()=>{const result=await this.api('submit_for_review_batch',{items:selected.map(d=>({name:d.article.name,modified:d.article.modified})),assigned_reviewer:reviewers.get(),reason:reason.input.value,confirmed:confirmed.input.checked});this.reviewSelection.clear();const done=panel('已提交独立审核',result.note);done.body.append(table(['资料','状态','操作'],result.articles,r=>[r.title,label(r.status),button('查看资料',()=>this.go('article',r.name))]),button('返回知识目录',()=>this.go()));this.body.replaceChildren(done.root);}),true);reviewers.bindSubmit(submit);box.body.append(submit,button('返回知识目录',()=>this.go()));this.body.replaceChildren(box.root);}
    detail(data){
      this.body.replaceChildren();const a=data.article,c=data.content,box=panel(a.title,'知识资料按版本审核。用于个人诊疗时，仍须结合当前评估、医嘱和临床判断。');
      box.body.append(pairs([['用途',label(a.audience)],['机构',a.company],['版本',a.version],['状态',label(a.status)],['分类',a.category],['功能障碍',a.impairment],
        ['作者',this.actorName(a.created_by)],['最近编辑人',this.actorName(a.last_edited_by)],['草稿编辑负责人',this.actorName(a.draft_editor)],['指定审核人',this.actorName(a.reviewer)],['审核时间',a.reviewed_at],['复审日期',a.review_due_on],['允许患者公开页展示',a.public_access?'是':'否']]));
      if(data.review_overdue)box.body.append(notice('已到复审期限：公开宣教页已停止展示，请建立新版本并完成复审。',true));
      if(a.status==='Superseded'||a.status==='Withdrawn'||a.status==='Discarded')box.body.append(notice('此版本用于历史追溯，请查阅当前有效发布版本。'));
      const actions=el('div','rc-actions');if(data.can_edit)actions.append(button('编辑草稿',()=>this.go('edit',a.name)));
      if(data.can_copy)actions.append(button('复制为新版本',()=>this.perform(async()=>{
        const current=await this.api('get_article',{name:a.name});
        if(!current.can_copy)throw Error('当前版本已不允许复制，请刷新资料。');
        this.options=await this.api('get_options',{company:current.article.company});
        const material=await this.api('get_materials',{name:a.name});this.editor(current,true,material.media);
      })));
      box.body.append(actions);window.RehabKnowledgeView.render(box.body,c,data.media,c.references);
      box.body.append(pairs([['权属方式',label(c.rights_basis)],['权属及使用说明',c.rights_note],['最近审核意见',a.review_note],['撤回或弃用原因',a.withdraw_reason]]));
      if(data.can_edit||data.can_review||data.can_withdraw||data.can_assign_editor){
        const reason=field('审核、撤回或弃用说明',{type:'textarea'});box.body.append(reason.wrap);
        const run=(action,extra={})=>this.perform(async()=>{const result=await this.api('change_article',{name:a.name,expected_modified:a.modified,action,reason:reason.input.value,...extra});this.go('article',result.article.name);});
        if(data.can_assign_editor){const editors=this.reviewerPicker(a.company,'编辑负责人');
          box.body.append(notice('可交接给已有本机构权限的医生、治疗师、护士或临床审核人员；作者、最近编辑人和当前编辑负责人不能审核发布本版。'),editors.root);
          const assign=button('指定草稿编辑负责人',()=>run('assign_editor',{assigned_editor:editors.get()}));editors.bindSubmit(assign);box.body.append(assign);
          if(a.draft_editor)box.body.append(button('清除编辑负责人',()=>run('assign_editor',{assigned_editor:null})));}
        if(data.can_edit){const reviewers=this.reviewerPicker(a.company);box.body.append(reviewers.root);
          const submit=button('送临床审核',()=>run('submit',{assigned_reviewer:reviewers.get()}));reviewers.bindSubmit(submit);
          box.body.append(submit,button('弃用草稿',()=>run('discard')));}
        if(data.can_review){
          const rights=checkbox('已核对内容和素材权属'),clinical=checkbox('已核对临床内容和适用范围'),publicScope=checkbox('已核对允许公开的宣教范围');box.body.append(rights.wrap,clinical.wrap);
          if(a.public_access)box.body.append(publicScope.wrap);
          box.body.append(button('退回草稿修改',()=>run('return')),button('审核并发布',()=>run('publish',{rights_confirmed:rights.input.checked,clinical_confirmed:clinical.input.checked,public_confirmed:publicScope.input.checked})));}
        if(data.can_withdraw)box.body.append(button('撤回已发布版本',()=>run('withdraw')));
      }
      box.body.append(el('h4','','操作记录'),this.events(data.history),button('查看全部操作历史',()=>{this.historyPage=1;this.go('history',a.name);}));this.body.append(box.root);
    }
    reviewerPicker(company,kind='临床审核人'){
      const root=el('section','rk-reviewers'),search=field(kind+'姓名或账号关键词'),select=field(kind,{options:[]}),message=el('div'),nav=el('div','rc-actions');
      const directory=kind==='编辑负责人'?'editor':'reviewer';
      let submit=null,available=false,loadedSearch='';const selection=()=>{if(submit)submit.disabled=!available||select.input.disabled||!select.input.value;};
      const clearSelection=()=>{
        const blank=el('option','','请重新检索并选择'+kind);blank.value='';select.input.replaceChildren(blank);select.input.disabled=true;available=false;
        nav.replaceChildren();selection();
      };
      const draw=data=>{
        available=!!data.reviewers_available;loadedSearch=data.reviewers_search||'';
        select.input.replaceChildren();for(const item of [{name:'',full_name:'请选择'+kind},...(data.reviewers||[])]){const o=el('option','',item.full_name||item.name);o.value=item.name;select.input.append(o);}
        select.input.value='';select.input.disabled=!available;message.replaceChildren();nav.replaceChildren();
        if(!available)message.append(notice(data.reviewers_reason||'当前权限不能读取人员目录。'));
        else if(!data.reviewers.length)message.append(notice('当前机构、关键词和读取权限范围内没有符合条件的人员。'));
        else message.append(notice(`${kind}第 ${data.reviewers_page} 页；每页最多 20 人。更换检索条件或页码后须重新选择。`));
        if(data.reviewers_page>1)nav.append(button('上一页人员',()=>load(data.reviewers_page-1)));
        if(data.reviewers_has_more)nav.append(button('下一页人员',()=>load(data.reviewers_page+1)));
        selection();
      };
      const load=page=>this.perform(async()=>{clearSelection();nav.replaceChildren();const term=search.input.value.trim();if(term!==loadedSearch)page=1;
        const data=await this.api('get_options',{company,reviewer_page:page,reviewer_search:term,directory});
        if(!data.reviewers_available){draw(data);return;}
        if(search.input.value.trim()!==term){message.replaceChildren(notice('关键词已变化，请重新检索人员。'));return;}draw(data);});
      search.input.addEventListener('input',clearSelection);search.input.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();load(1);}});select.input.addEventListener('change',selection);
      root.append(search.wrap,button('检索'+kind,()=>load(1)),select.wrap,message,nav);
      draw(directory==='editor'?{reviewers:[],reviewers_available:false,reviewers_reason:'请检索可接手的人员。',reviewers_page:1,reviewers_search:'',reviewers_has_more:false}:this.options);
      return {root,get:()=>select.input.value,bindSubmit:button=>{submit=button;selection();}};
    }
    events(rows){return table(['操作','人员','时间','说明'],rows,r=>[label(r.action),this.actorName(r.actor),r.event_time,r.reason]);}
    history(name,data){this.body.replaceChildren();const box=panel('知识操作历史','逐页查看建立、编辑、素材、审核、发布和撤回记录。');box.body.append(button('返回知识资料',()=>this.go('article',name)),this.events(data.events));
      const nav=el('div','rc-actions');if(data.page>1)nav.append(button('较新记录',()=>{this.historyPage--;this.show();}));if(data.has_more)nav.append(button('较早记录',()=>{this.historyPage++;this.show();}));box.body.append(nav);this.body.append(box.root);}
    editor(data=null,copy=false,materials=[]){
      this.body.replaceChildren();const source=data?.article,c=data?structuredClone(data.content):empty();this.materials=materials;
      const box=panel(copy?'建立知识新版本':source?'编辑知识草稿':'新建知识草稿','正文可组合标题、段落、要点、图片与视频。先保存草稿，再上传及插入素材。');
      const company=linkField('知识所属机构','Company',source?.company||frappe.defaults.get_user_default('Company')||'');
      if(source){company.control.df.read_only=1;company.control.refresh();}
      const title=field('知识标题',{value:c.title}),audience=field('知识用途',{options:choices(['Professional','Education'],false),value:c.audience});
      const category=field('知识分类',{value:c.category}),impairment=field('对应功能障碍',{value:c.impairment}),tags=field('标签（逗号分隔）',{value:c.tags.join('，')});
      const due=field('复审日期',{type:'date',value:c.review_due_on}),summary=field('知识摘要',{type:'textarea',value:c.summary});
      const rights=field('内容权属方式',{options:choices(['Original','Permission','Reference']),value:c.rights_basis}),rightsNote=field('内容权属与使用依据',{type:'textarea',value:c.rights_note});
      const publicScope=checkbox('允许患者公开页展示',c.public_access);const toggle=()=>{publicScope.input.disabled=audience.input.value!=='Education';if(publicScope.input.disabled)publicScope.input.checked=false;};toggle();audience.input.addEventListener('change',toggle);
      const grid=el('div','rk-form-grid');grid.append(company.wrap,title.wrap,audience.wrap,category.wrap,impairment.wrap,tags.wrap,due.wrap,rights.wrap);box.body.append(grid,summary.wrap,rightsNote.wrap,publicScope.wrap);
      const blockArea=el('div'),blocks=[];const refsArea=el('div'),refs=[];let pdfSelect=null;
      const drawBlocks=()=>{blockArea.replaceChildren();blocks.forEach((b,index)=>{
        const head=el('div','rk-block-head'),tools=el('div','rc-actions');head.append(el('strong','',`${index+1}. ${label(b.kind)}`));
        if(index>0)tools.append(button('上移',()=>{[blocks[index-1],blocks[index]]=[blocks[index],blocks[index-1]];drawBlocks();}));
        if(index<blocks.length-1)tools.append(button('下移',()=>{[blocks[index+1],blocks[index]]=[blocks[index],blocks[index+1]];drawBlocks();}));
        tools.append(button('移除内容块',()=>{blocks.splice(index,1);drawBlocks();}));head.append(tools);b.wrap.replaceChildren(head,...b.inputs.map(f=>f.wrap));blockArea.append(b.wrap);
      });};
      const updateMediaOptions=()=>{for(const b of blocks.filter(b=>b.kind==='Media')){const old=b.inputs[0].input.value;const input=b.inputs[0].input;input.replaceChildren();for(const opt of [{value:'',label:'请选择已上传素材'},...this.materials.map(m=>({value:m.name,label:m.title+' · '+m.media_kind}))]){const node=el('option','',opt.label);node.value=opt.value;input.append(node);}input.value=old;}if(pdfSelect){const old=pdfSelect.input.value;pdfSelect.input.replaceChildren();for(const m of [{name:'',title:'请选择已上传 PDF'},...this.materials.filter(m=>m.mime_type==='application/pdf')]){const o=el('option','',m.title);o.value=m.name;pdfSelect.input.append(o);}pdfSelect.input.value=old;}};
      const addBlock=(kind,value={})=>{
        if(blocks.length>=100){this.message.replaceChildren(notice('每篇最多 100 个内容块。',true));return;}
        const b={key:value.key||'b_'+uuid().slice(0,18),kind,wrap:el('section','rk-block')};
        if(kind==='Media'){b.inputs=[field('正文素材',{options:[{value:'',label:'请选择已上传素材'},...this.materials.map(m=>({value:m.name,label:m.title+' · '+m.media_kind}))],value:value.media||''}),field('素材说明或替代文本',{type:'textarea',value:value.caption||''})];}
        else b.inputs=[field(kind==='Bullets'?'要点（每行一条）':kind==='Heading'?'正文小标题':'正文段落',{type:kind==='Heading'?'text':'textarea',value:kind==='Bullets'?(value.items||[]).join('\n'):value.text||''})];
        blocks.push(b);drawBlocks();
      };
      for(const b of c.blocks)addBlock(b.kind,b);if(!blocks.length)addBlock('Paragraph');
      const addRow=el('div','rc-actions');for(const kind of ['Heading','Paragraph','Bullets','Media'])addRow.append(button('增加'+label(kind),()=>addBlock(kind)));
      box.body.append(el('h4','','知识正文'),blockArea,addRow,el('h4','','资料来源'));
      const addReference=value=>{const r={wrap:el('div','rk-block'),title:field('来源标题',{value:value?.title||''}),url:field('来源 HTTPS 链接',{type:'url',value:value?.url||''}),note:field('引用或使用范围说明',{type:'textarea',value:value?.note||''})};
        r.wrap.append(r.title.wrap,r.url.wrap,r.note.wrap,button('移除来源',()=>{refs.splice(refs.indexOf(r),1);r.wrap.remove();}));refs.push(r);refsArea.append(r.wrap);};
      for(const r of c.references)addReference(r);box.body.append(refsArea,button('增加资料来源',()=>addReference()));
      if(source&&!copy&&data.can_edit){const upload=panel('上传私有素材',`当前单个文件上限 ${Math.floor(this.options.max_file_bytes/1048576)} MB。图片会移除元数据；视频支持 H.264 MP4、WebM。PDF 可下载或按页提取文字供人工核对。`);
        const file=field('选择素材文件',{type:'file'});file.input.accept='.png,.jpg,.jpeg,.webp,.mp4,.webm,.pdf';
        const basis=field('素材权属方式',{options:choices(['Original','Permission'])}),note=field('素材权属与使用依据',{type:'textarea'});
        const phi=field('包含可识别患者资料',{options:[{value:'',label:'请明确选择'},{value:'No',label:'已核对，不包含'},{value:'Yes',label:'包含，需先去标识'}]}),consent=field('素材使用授权补充说明',{type:'textarea'});
        let uploadId=uuid();file.input.addEventListener('change',()=>{uploadId=uuid();});upload.body.append(file.wrap,basis.wrap,note.wrap,phi.wrap,consent.wrap);
        upload.body.append(button('上传素材',()=>this.perform(async(seq)=>{const selected=file.input.files[0];if(!selected)throw Error('请选择素材文件。');
          const form=new FormData();for(const [key,value]of Object.entries({name:source.name,expected_modified:source.modified,rights_basis:basis.input.value,rights_note:note.input.value,contains_patient_information:phi.input.value,consent_reference:consent.input.value,request_id:uploadId}))form.append(key,value);form.append('file',selected);
          const response=await fetch('/api/method/rehab.knowledge_api.upload_media',{method:'POST',headers:{'X-Frappe-CSRF-Token':frappe.csrf_token},body:form});this.current(seq);
          const result=await response.json();this.current(seq);if(!response.ok||result.exc_type)throw {...result,status:response.status};
          const current=await this.api('get_materials',{name:source.name});this.materials=current.media;updateMediaOptions();this.message.replaceChildren(notice('素材已保存，可通过“增加图片、视频或附件”插入正文。'));file.input.value='';uploadId=uuid();
        })));box.body.append(upload.root);
        const pdf=panel('从已授权 PDF 整理正文','仅处理本草稿系列的 PDF。普通提取每次 1–10 页，扫描识别每次 1–3 页；均须有权使用，识别结果须逐页核对并独立临床审核。');
        pdfSelect=field('PDF 素材',{options:[]});updateMediaOptions();if(!this.options.ocr_available)pdf.body.append(notice('本地 OCR 尚未配置；扫描页可人工录入。'));
        const method=field('文字处理方式',{options:[{value:'text',label:'提取 PDF 文本'},...(this.options.ocr_available?[{value:'ocr',label:'识别扫描页（本地 OCR）'}]:[])]}),first=field('起始页',{type:'number',value:'1'}),last=field('结束页',{type:'number',value:'1'}),rightsConfirmed=checkbox('已核对所选页允许提取、编辑并用于本知识草稿'),preview=el('div');
        pdf.body.append(pdfSelect.wrap,method.wrap,first.wrap,last.wrap,rightsConfirmed.wrap,button('预览 PDF 文字',()=>this.perform(async()=>{
          const selected=pdfSelect.input.value,start=first.input.value,end=last.input.value,chosen=method.input.value;if(!selected)throw Error('请选择已授权 PDF。');
          const result=await this.api('preview_pdf_text',{name:source.name,expected_modified:source.modified,media_name:selected,first_page:start,last_page:end,rights_confirmed:rightsConfirmed.input.checked,mode:chosen});
          if(pdfSelect.input.value!==selected||first.input.value!==start||last.input.value!==end||method.input.value!==chosen||!rightsConfirmed.input.checked)throw Error('页码、素材、处理方式或授权确认已变化，请重新预览。');
          preview.replaceChildren(notice(result.note),el('p','',`文档共 ${result.total_pages} 页；本次 ${result.pages.length} 页。`));const sourceLink=el('a','','下载原 PDF 逐页核对');sourceLink.href='/api/method/rehab.knowledge_api.media?name='+encodeURIComponent(result.source.name);sourceLink.target='_blank';sourceLink.rel='noopener';preview.append(sourceLink);
          for(const page of result.pages){const shown=field(`第 ${page.page} 页提取文字`,{type:'textarea',value:page.text});shown.input.readOnly=true;preview.append(shown.wrap);if(!page.text)preview.append(notice(`第 ${page.page} 页未识别到文字；可尝试切换本地 OCR 或人工录入。`));}
          if(result.pages.some(page=>page.text))preview.append(button('插入预览文字到草稿',()=>{
            if(pdfSelect.input.value!==selected||first.input.value!==start||last.input.value!==end||method.input.value!==chosen||!rightsConfirmed.input.checked){this.message.replaceChildren(notice('页码、素材、处理方式或授权确认已变化，请重新预览。',true));return;}
            const additions=[{kind:'Media',media:result.source.name,caption:`来源 PDF：${result.source.title}；页码 ${start}–${end}；${chosen==='ocr'?'扫描识别（须人工核对）':'文本提取'}；SHA-256 ${result.source.sha256}`}];
            for(const page of result.pages){if(!page.text)continue;additions.push({kind:'Heading',text:`${result.source.title.slice(0,110)} · 第 ${page.page} 页${chosen==='ocr'?'（扫描识别）':''}`});
              let rest=page.text;while(rest.length){let length=Math.min(4800,rest.length);if(length<rest.length&&/[\uD800-\uDBFF]/.test(rest[length-1]))length--;const part=rest.slice(0,length);rest=rest.slice(length);if(part.trim())additions.push({kind:'Paragraph',text:part});}}
            if(blocks.length+additions.length>100){this.message.replaceChildren(notice('内容块超过 100 个，请缩小页码范围或先整理草稿。',true));return;}
            for(const item of additions)addBlock(item.kind,item);preview.replaceChildren(notice('文字已插入编辑区，尚未保存。请核对每页、权属和临床内容，再保存并送独立审核。'));
          }));
        })),preview);box.body.append(pdf.root);
      }
      const values=()=>({schema:'rehab-knowledge-v1',title:title.input.value,audience:audience.input.value,category:category.input.value,impairment:impairment.input.value,
        tags:tags.input.value.split(/[,，]/).map(s=>s.trim()).filter(Boolean),summary:summary.input.value,rights_basis:rights.input.value,rights_note:rightsNote.input.value,
        public_access:publicScope.input.checked,review_due_on:due.input.value,blocks:blocks.map(b=>b.kind==='Media'?{key:b.key,kind:b.kind,media:b.inputs[0].input.value,caption:b.inputs[1].input.value}:b.kind==='Bullets'?{key:b.key,kind:b.kind,items:b.inputs[0].input.value.split('\n').map(s=>s.trim()).filter(Boolean)}:{key:b.key,kind:b.kind,text:b.inputs[0].input.value}),
        references:refs.map(r=>({title:r.title.input.value,url:r.url.input.value,note:r.note.input.value}))});
      const requestId=uuid();box.body.append(button('保存知识草稿',()=>this.perform(async(seq)=>{await company.ready;this.current(seq);let result;
        if(source&&!copy)result=await this.api('update_article',{name:source.name,expected_modified:source.modified,content:values()});
        else result=await this.api('create_article',{company:company.get(),content:values(),request_id:requestId,copy_from:copy?source.name:null});this.go('article',result.article.name);
      })));this.body.append(box.root);
    }
  }
  window.RehabKnowledge=RehabKnowledge;
})();
