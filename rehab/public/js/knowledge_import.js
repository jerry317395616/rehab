/* Explicitly confirmed source batches; all imported knowledge remains draft. */
(() => {
  const C=window.rehab_clinical,{el,button,field,linkField,panel,notice,pairs,table}=C;
  const label=x=>({Professional:'专业资料',Education:'患者宣教',Original:'原创',Permission:'已获授权',Reference:'引用资料',Draft:'草稿','In Review':'待审核',Published:'已发布',Superseded:'已有新版本',Withdrawn:'已撤回',Discarded:'已弃用'}[x]||x||'—');
  const checkbox=title=>field(title,{type:'checkbox'});
  const proto=window.RehabKnowledge.prototype;
  proto.importEditor=function(){
    const box=panel('批量导入知识草稿','每批最多 20 篇、512 KiB；只接收结构化 JSON 文本，不自动抓取外部网站。');
    const company=linkField('导入机构','Company',''),note=field('来源及处理说明',{type:'textarea'}),input=field('知识草稿 JSON 数组',{type:'textarea'}),file=el('input'),preview=el('div'),history=el('div');
    file.type='file';file.accept='.json,application/json';file.setAttribute('aria-label','选择 UTF-8 JSON 文件');
    box.body.append(company.wrap,note.wrap,input.wrap,file,button('读取所选文件',()=>this.perform(async(seq)=>{
      const chosen=file.files?.[0];if(!chosen)throw Error('请选择 JSON 文件。');if(chosen.size>512*1024)throw Error('文件超过 512 KiB。');
      const data=await chosen.arrayBuffer();this.current(seq);try{input.input.value=new TextDecoder('utf-8',{fatal:true}).decode(data).replace(/^\uFEFF/,'');}catch(_){throw Error('文件不是有效的 UTF-8 文本。');}
      preview.replaceChildren();
    })));
    box.body.append(button('载入空白模板',()=>{input.input.value=JSON.stringify([{schema:'rehab-knowledge-v1',title:'',audience:'Professional',category:'',impairment:'',tags:[],summary:'',blocks:[{key:'b1',kind:'Paragraph',text:''}],references:[],rights_basis:'Original',rights_note:'',public_access:false,review_due_on:''}],null,2);preview.replaceChildren(notice('模板没有临床内容；请逐项填写实际资料与复审日期。'));}));
    const requestId=crypto.randomUUID().replaceAll('-','');
    box.body.append(button('预检全部草稿',()=>this.perform(async(seq)=>{
      await company.ready;this.current(seq);const value=await this.api('preview_import_batch',{company:company.get(),items:input.input.value,batch_note:note.input.value});
      const rights=checkbox('已逐篇核对来源及允许整理的使用权'),privacy=checkbox('已核对内容不包含可识别患者资料');
      preview.replaceChildren(notice(value.note),pairs([['机构',value.company],['篇数',value.count],['来源说明',value.batch_note]]),table(['标题','用途','分类','权属','来源','公开意向','复审日期'],value.articles,r=>[r.title,label(r.audience),r.category,label(r.rights_basis)+'：'+r.rights_note,r.references.map(x=>x.title+' · '+x.url+' · '+x.note).join('；')||'未列来源',r.public_access?'是，发布仍需单独审核':'否',r.review_due_on]),rights.wrap,privacy.wrap,
        button('确认建立全部草稿',()=>this.perform(async(inner)=>{await company.ready;this.current(inner);const result=await this.api('import_draft_batch',{company:company.get(),items:input.input.value,batch_note:note.input.value,expected_digest:value.digest,request_id:requestId,rights_confirmed:rights.input.checked,patient_data_checked:privacy.input.checked});this.importReceipt(result);}),true));
    }),true),preview);
    const list=async(page,seq)=>{await company.ready;this.current(seq);const data=await this.api('get_import_batches',{company:company.get(),page});
      history.replaceChildren(el('h4','','本人的导入记录'),table(['批次','篇数','时间','来源说明','操作'],data.batches,r=>[r.name,r.count,r.created_at,r.batch_note,button('查看批次',()=>this.go('import-batch',r.name))]));
      if(data.page>1)history.append(button('上一页',()=>this.perform(inner=>list(data.page-1,inner))));if(data.has_more)history.append(button('下一页',()=>this.perform(inner=>list(data.page+1,inner))));
    };
    box.body.append(button('查看本人导入记录',()=>this.perform(seq=>list(1,seq))),history,button('返回知识目录',()=>this.go()));this.body.replaceChildren(box.root);
  };
  proto.importReceipt=function(data){
    const box=panel(data.reused?'已有导入记录':'已建立知识草稿',data.note);
    box.body.append(pairs([['机构',data.company],['来源说明',data.batch_note],['建立时间',data.created_at],['篇数',data.articles.length]]),table(['标题','当前状态','内容已修改','操作'],data.articles,r=>[r.title,label(r.status),r.content_changed?'是':'否',button('查看资料',()=>this.go('article',r.name))]),notice('草稿不会自动发布、进入患者公开页或获得模型使用授权。请逐篇核对后按现有流程送审。'),button('继续导入',()=>this.go('import')),button('返回知识目录',()=>this.go()));this.body.replaceChildren(box.root);
  };
})();
