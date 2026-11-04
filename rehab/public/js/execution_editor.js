/* Private end drafts and original-request reconciliation inside the native Desk. */
(() => {
  const KEYS=['time_mode','actual_end','entry_reason','amount','unit','result','reaction'];
  const equal=(a,b)=>KEYS.every(k=>(a?.[k]||'')===(b?.[k]||''));
  class EndEditor {
    constructor(app,data,card){
      this.app=app;this.data=data;this.U=app.U;this.card=card;this.state=data.execution_state;this.run=this.state.execution;
      this.kind=app.mode==='interrupt'?'Interrupt':'End';this.current=this.state.draft||null;this.fields={};this.pending=null;this.errors=[];
      this.memory=app.executionDraftMemory||=new Map();this.key=this.run.name+':'+this.kind;this.render();
    }
    active(){return this.app.editor===this&&this.app.detailData===this.data;}
    read(){const raw={};for(const key of KEYS)raw[key]=this.fields[key]?.input.value||'';if(raw.time_mode==='Now'){raw.actual_end='';raw.entry_reason='';}return raw;}
    dirty(){return !!this.fields.amount&&!equal(this.read(),this.baseline);}
    detach(forget=false){if(!forget&&this.dirty())this.memory.set(this.key,{raw:this.read(),revision:this.current?.name||'',actor:this.run.actor,based_on:this.run.modified});}
    api(method,args){return this.app.C.api('rehab.execution_draft_api.'+method,{name:this.data.task.name,...args});}
    button(label,fn,primary=false){return this.U.button(label,fn,primary);}
    note(text,error=false){this.status.replaceChildren(this.U.notice(text,error));}
    setBusy(value){this.busy=value;this.app.busy=value;this.card.body.inert=value;for(const b of this.app.actions.querySelectorAll('button'))b.disabled=value;}
    render(){
      const U=this.U,E=U.E;this.card.root.querySelector('h3').textContent='实际结束登记';this.card.body.replaceChildren();
      this.status=E('div','rv-execution-draft-status');this.card.body.append(this.status);
      this.summary=E('div','rv-execution-error-summary');this.summary.hidden=true;this.summary.setAttribute('role','alert');
      const layout=this.card.root.parentElement;layout.parentElement.insertBefore(this.summary,layout);
      if(this.app.mode==='recovery'||this.current?.status==='Prepared'){
        this.app.mode='recovery';this.app.title.textContent='重复提交与网络恢复结果核对';this.renderRecovery(this.data.execution_recovery_receipt||null);return;
      }
      if(!this.state.can_record||this.run.status!=='Running'){
        this.card.body.append(U.notice('当前只能核对原执行状态；草稿编辑仅供本次原执行人，已保存结束不能改回待执行。'));return;
      }
      const grid=E('div','rv-grid');
      grid.append(U.field('实际开始',{value:String(this.run.actual_start),readonly:true}).root);
      const definitions=[['time_mode','结束登记方式','text',[{value:'Now',label:'现场结束：首次确认时取院内当前时间'},{value:'Recorded',label:'补录实际结束：填写真实时间和说明'}]],['actual_end','实际结束','datetime-local'],['entry_reason','补录说明','textarea'],['amount','实际完成量','number'],['unit','实际量单位','text',[{value:'',label:'请选择实际量单位'},...(this.state.units||[]).map(x=>({value:x,label:x}))]],['result',this.kind==='Interrupt'?'中断经过、处置及待交接事项':'本次实际执行结果','textarea'],['reaction','患者反应','textarea']];
      for(const [key,label,type,options] of definitions){
        const f=U.field(label,{type,options});this.fields[key]=f;f.input.dataset.endField=key;
        if(['result','reaction','entry_reason'].includes(key))f.root.classList.add('rv-wide');
        if(type==='datetime-local')f.input.step='1';if(type==='number')f.input.step='any';
        f.help=E('small','rv-execution-field-error');f.help.id='end-error-'+crypto.randomUUID();f.help.hidden=true;f.root.append(f.help);
        f.input.addEventListener('input',()=>this.changed(key));if(options)f.input.addEventListener('change',()=>this.changed(key));grid.append(f.root);
      }
      this.fields.time_mode.input.value='Now';
      for(const [label,value]of [['实际执行人',this.run.actor_name],['实际地点',this.run.actual_location],['关联任务',this.data.task.name],['关联医嘱',this.run.rehab_order]])grid.append(U.field(label,{value,readonly:true}).root);
      this.card.body.append(grid,U.notice('院内时间 '+(this.state.time_zone||'以系统设置为准')+'。实际发生时间和录入时间分别保留；补录不能改变实际开始、原患者、就诊或疗程。'));
      this.baseline=this.read();
      if(this.current?.status==='Saved'&&this.current.form_kind===this.kind&&this.current.based_on===String(this.run.modified)){
        this.fill(this.current.content);this.baseline=this.read();this.note('已恢复本人草稿 V'+this.current.revision+' · '+this.current.recorded_at+'。尚未提交执行记录。');
      }else this.note(this.current?'最近确认版本 V'+this.current.revision+' · '+this.current.recorded_at+'；当前登记尚未提交。':'当前内容尚未保存为草稿或正式执行记录。');
      this.toggleTime();const memory=this.memory.get(this.key);
      if(memory&&memory.actor===this.run.actor&&memory.based_on===String(this.run.modified)&&!equal(memory.raw,this.read())){
        if(memory.revision===(this.current?.name||'')){this.fill(memory.raw);this.app.onsiteDirty=this.dirty();this.note('已保留本页未确认输入；最近服务器草稿仍独立保留。');}else this.compareMemory(memory);
      }
      this.renderActions();
    }
    fill(raw){for(const key of KEYS)if(this.fields[key]){const input=this.fields[key].input,value=raw?.[key]||'';
      if(key==='unit'&&value&&![...input.options].some(o=>o.value===value)){const option=this.U.E('option','','待核对：'+value);option.value=value;input.append(option);}
      input.value=value;if(['actual_end','amount'].includes(key)&&value&&!input.value){input.type='text';input.value=value;}
    }this.fields.time_mode.input.value=raw?.time_mode||'Now';this.toggleTime();}
    toggleTime(){const recorded=this.fields.time_mode.input.value==='Recorded';this.fields.actual_end.root.hidden=!recorded;this.fields.entry_reason.root.hidden=!recorded;}
    changed(key){
      if(this.busy||this.pending)return;this.toggleTime();this.app.onsiteDirty=this.dirty();
      this.note('本页修改尚未保存；可保存本人草稿，或核对完整内容后提交。');
      this.errors=this.errors.filter(e=>e.field!==key&&!(key==='time_mode'&&['actual_end','entry_reason'].includes(e.field)));this.showErrors(this.errors);
    }
    compareMemory(memory){
      const U=this.U,d=U.dialog('核对本页保留内容',{drawer:false});
      d.body.append(U.notice('本页还有未确认输入。请对照服务器当前版本，不会自动覆盖。'));
      for(const [title,raw]of [['服务器当前草稿',this.current?.content],['本页未确认输入',memory.raw]]){const c=U.card(title);c.body.append(U.pairs(KEYS.map(k=>[({time_mode:'登记方式',actual_end:'实际结束',entry_reason:'补录说明',amount:'实际量',unit:'单位',result:'结果或中断经过',reaction:'患者反应'})[k],raw?.[k]])));d.body.append(c.root);}
      d.actions.append(this.button('采用服务器草稿',()=>{this.memory.delete(this.key);this.baseline=this.read();this.app.onsiteDirty=false;
        if(this.current?.form_kind&&this.current.form_kind!==this.kind){d.finish();this.app.open(this.data.task.name,this.current.form_kind==='Interrupt'?'interrupt':'end');return;}
        this.fill(this.current?.content);this.baseline=this.read();this.note('已采用服务器当前草稿；尚未正式提交执行。');d.finish();
      }),this.button('保留本页输入继续核对',()=>{this.fill(memory.raw);this.app.onsiteDirty=this.dirty();this.note('已保留本页输入；重新保存时按当前服务器版本核对。');d.finish();}));
    }
    showErrors(errors){
      this.errors=errors;for(const f of Object.values(this.fields)){f.input.removeAttribute('aria-invalid');f.input.removeAttribute('aria-describedby');f.help.hidden=true;f.root.classList.remove('rv-field-invalid');}
      this.summary.replaceChildren();this.summary.hidden=!errors.length;if(!errors.length)return;
      this.app.title.textContent='执行记录缺项与时间错误';this.card.root.querySelector('h3').textContent='需要修正的字段';
      const aside=this.app.executionAside;if(aside){aside.querySelector('h3').textContent='提交状态';aside.querySelector('.rv-card-body').replaceChildren(this.U.pairs([['执行结果','尚未提交'],['已录过程','保留'],['费用请求','未由本次登记生成'],['可继续','修正后重新校验'] ]));}
      this.summary.append(this.U.E('strong','',errors.length+' 项内容需要修正'),this.U.E('span','','已输入内容继续保留；校验通过前不生成正式完成记录或费用。'));
      for(const e of errors){const f=this.fields[e.field];if(!f)continue;f.input.setAttribute('aria-invalid','true');f.input.setAttribute('aria-describedby',f.help.id);f.root.classList.add('rv-field-invalid');f.help.hidden=false;f.help.textContent=e.message;this.summary.append(this.button(e.message,()=>f.input.focus()));}
      this.fields[errors[0].field]?.input.focus();
    }
    renderActions(){
      if(this.app.mode==='recovery'){if(!this.app.actions.childElementCount)this.renderRecovery(this.recoveryResult||null);return;}
      const a=this.app.actions;a.replaceChildren();
      if(this.pending){a.append(this.button('查询原请求',()=>this.recover(),true));return;}
      if(this.state.can_record&&this.run.status==='Running')a.append(this.button(this.errors.length?'修正后提交':this.kind==='Interrupt'?'确认中断并保留执行':'提交执行记录',()=>this.submit(),true),this.button('保存草稿',()=>this.save()),this.button('返回过程',()=>this.leave('running')));
      else a.append(this.button('打开原执行记录',()=>this.openOriginal(),true));
    }
    async save(after=null){
      if(this.busy||this.pending)return false;
      const raw=this.read(),request={id:crypto.randomUUID(),raw,revision:this.current?.name||''};this.pendingSave=request;this.setBusy(true);
      try{
        const value=await this.api('save_draft',{expected_modified:this.run.modified,form_kind:this.kind,content_json:JSON.stringify(raw),request_id:request.id,draft_revision:request.revision});
        if(!this.active())return false;
        this.current=value.current_draft;if(!value.is_current){this.note('原保存请求已找到，但服务器已有其他版本。请先核对当前草稿；本页输入保留。',true);return false;}
        this.baseline=raw;this.memory.delete(this.key);this.app.onsiteDirty=false;this.showErrors([]);this.app.title.textContent=this.kind==='Interrupt'?'中断治疗与现场交接事实':'实际结束执行量与患者反应';this.card.root.querySelector('h3').textContent='实际结束登记';this.note('本人草稿 V'+this.current.revision+' 已保存 · '+this.current.recorded_at+'；未完成治疗、签署或计费。');this.pendingSave=null;
        if(after)after();return true;
      }catch(error){
        if(this.active()){this.note(this.app.C.errorMessage(error)+' 本页内容保留，草稿保存尚未确认。',true);this.status.append(this.button('核对服务器草稿',()=>this.checkDraft()));}return false;
      }finally{if(this.active()){this.setBusy(false);this.renderActions();}}
    }
    async checkDraft(){
      if(this.busy)return;this.setBusy(true);
      try{
        const value=await this.app.C.api('rehab.execution_api.get_execution',{name:this.data.task.name});if(!this.active())return;
        if(!value.can_record||value.execution?.name!==this.run.name){this.note('原执行状态或本人权限已变化，请返回原执行核对。',true);return;}
        this.current=value.draft;const wanted=this.pendingSave;
        if(this.current?.status==='Prepared'){this.state.draft=this.current;this.pending={id:this.current.submission_id,prepared:this.current,raw:this.current.content};this.renderRecovery();return;}
        if(this.current?.status==='Saved'&&wanted&&this.current.form_kind===this.kind&&equal(this.current.content,wanted.raw)){
          this.baseline=wanted.raw;this.pendingSave=null;this.app.onsiteDirty=this.dirty();this.note('已找到内容一致的本人草稿 V'+this.current.revision+'，不会生成执行记录或费用。');
        }else{
          this.note('已读取服务器当前草稿；本页输入继续保留，请对照后决定是否重新保存。');
          this.status.append(this.button('查看并核对两个版本',()=>this.compareMemory({raw:this.read()})));this.pendingSave=null;
        }
      }catch(error){if(this.active())this.note(this.app.C.errorMessage(error)+' 仍未确认保存结果；请保留当前页面。',true);}
      finally{if(this.active()){this.setBusy(false);this.renderActions();}}
    }
    async submit(){
      if(this.busy||this.pending)return;this.setBusy(true);
      const raw=this.read(),id=crypto.randomUUID();this.pending={id,raw,revision:this.current?.name||'',stage:'prepare'};
      try{
        const value=await this.api('prepare_finish',{expected_modified:this.run.modified,form_kind:this.kind,content_json:JSON.stringify(raw),request_id:id,draft_revision:this.pending.revision});
        if(!this.active())return;
        if(value.validation_errors){this.pending=null;this.current=value.draft;this.showErrors(value.validation_errors);return;}
        this.current=value.current_draft;
        if(!value.is_current||this.current?.status!=='Prepared'){this.pending=null;this.note('原请求已有结果或其他草稿版本，请核对原执行。',true);return;}
        this.pending.prepared=this.current;this.pending.stage='finish';await this.finishPrepared();
      }catch(error){if(this.active()){this.note(this.app.C.errorMessage(error)+' 本次提交尚未确认，先查询原请求。',true);this.renderRecovery();}}
      finally{if(this.active()){this.setBusy(false);this.renderActions();}}
    }
    async finishPrepared(){
      const p=this.pending,d=p.prepared,raw=d.content;
      const value=await this.app.C.api('rehab.execution_api.finish',{name:this.data.task.name,expected_modified:d.based_on,amount:raw.amount,unit:raw.unit,result:raw.result,reaction:raw.reaction,interrupted:d.form_kind==='Interrupt'?1:0,time_mode:raw.time_mode,actual_end:raw.actual_end,entry_reason:raw.entry_reason,request_id:p.id,draft_revision:d.name});
      if(!this.active())return;
      this.pending=null;this.app.onsiteDirty=false;this.baseline=this.read();this.memory.delete(this.key);this.setBusy(false);await this.app.open(this.data.task.name,this.kind==='Interrupt'?'recorded':'signing');
      this.app.message.replaceChildren(this.U.notice(value.recovered?'已找到原执行保存结果，未重复登记。':'本次实际执行已保存；临床文书、本人签署、患者确认与费用分别核对。'));
    }
    openOriginal(){return this.app.open(this.data.task.name,this.run.status==='Ended'?'signing':'recorded');}
    validateBindings(value){
      const source=value?.source,run=this.run;
      if(!source||source.name!==run.name||source.treatment_task!==this.data.task.name||!source.execution||source.execution.name!==run.name||source.execution.treatment_task!==this.data.task.name)throw Error('关联数据与本次原执行不一致，请重新核对。');
      for(const key of ['patient','company','rehab_order','episode','encounter_key'])if(!run[key]||source[key]!==run[key]||source.execution[key]!==run[key])throw Error('关联数据与原患者、就诊、疗程或医嘱不一致，已停止展示。');
      const clock=x=>String(x||'').replace('T',' ').replace(/(\.\d*?)0+$/,'$1').replace(/\.$/,'');
      for(const key of ['actual_start','actual_end'])if(!run[key]||clock(source.execution[key])!==clock(run[key]))throw Error('原执行时间已变化，请重新载入原执行后核对。');
      if(value.document){const original=value.document.source;if(!value.document.name||!original||original.name!==run.name||original.treatment_task!==this.data.task.name||['patient','company','rehab_order','episode','encounter_key'].some(k=>original[k]!==run[k]))throw Error('关联文书不属于原患者、就诊、疗程及执行，已停止展示。');}
      return value;
    }
    async refreshBindings(){
      if(this.bindingsLoading||this.run.status!=='Ended')return;
      const runName=this.run.name,seq=(this.bindingSeq||0)+1;this.bindingSeq=seq;this.bindingsLoading=true;this.bindingValue=null;this.bindingError='';this.data.execution_document_state=null;this.renderLinks();
      try{
        const value=await this.app.C.api('rehab.execution_document_api.get_state',{name:this.data.task.name});
        if(!this.active()||this.run.name!==runName||this.bindingSeq!==seq)return;
        this.bindingValue=this.validateBindings(value);this.data.execution_document_state=this.bindingValue;
      }catch(error){if(this.active()&&this.bindingSeq===seq)this.bindingError=this.app.C.errorMessage(error)+' 原执行保存结果保持不变，关联信息尚未核对。';}
      finally{if(this.active()&&this.bindingSeq===seq){this.bindingsLoading=false;this.renderLinks();}}
    }
    renderLinks(){
      const U=this.U,E=U.E,run=this.run;
      if(!this.links){this.links=U.card('关联去重结果');this.links.root.classList.add('rv-execution-recovery-links');this.card.root.parentElement.parentElement.append(this.links.root);this.refreshLinks=this.button('重新核对关联',()=>this.refreshBindings());this.links.head.append(this.refreshLinks);}
      this.refreshLinks.disabled=!!this.bindingsLoading||run.status!=='Ended';this.links.root.setAttribute('aria-busy',String(!!this.bindingsLoading));this.links.body.replaceChildren();
      const value=this.bindingValue,doc=value?.document,labels={Missing:'尚未绑定固定待签文书',Restricted:'文书需独立权限核对',Stale:'来源或授权已变化',Ambiguous:'多份关联，需核对',Legacy:'原任务旧版文书需核对',Open:'待各方本人采集',Collected:'已收齐采集，未验签',Declined:'已拒绝',Withdrawn:'已撤回',Cancelled:'已关闭'};
      const readLabel=this.bindingsLoading?'正在读取原关联':this.bindingError?'关联读取未完成':run.status==='Interrupted'?'中断事实另按异常交接处理':'关联信息尚未读取';
      const bills=value?.local_bills||[],records=value?.native_records||[],request=this.receiptRequest||'',noRequest=this.state.can_query_request===false?'当前岗位无原请求调阅权限':'原记录未提供请求标识';
      const rows=[
        ['临床执行',run.name,({Running:'进行中',Ended:'实际结束已登记',Interrupted:'已中断'})[run.status]||'待核对','沿用原执行流水，不新建治疗'],
        ['签署文书',doc?doc.name+' · 模板 V'+doc.version:'未取得可调阅文书标识',value?labels[value.binding_status]||'原文书状态待核对':readLabel,doc?'继续原固定版本；采集与验签分别核对':'从原执行继续核对文书，不自动发出第二份'],
        ['收费请求',bills.length?'本地原单：'+bills.map(b=>b.name).join('、'):'未取得可调阅收费请求标识',value?bills.length?'已找到本地单据；HIS回执未核对':value.fee?.label||'费用结果待独立核对':readLabel,'本地收费单不等于 HIS 回执；不重建或重复发送收费'],
        ['请求回执',request||noRequest,this.recoverySaved?'原请求保存结果已核对':this.recoveryResult?.status==='Conflict'?'此请求与已保存结果不符':'原请求尚未核对','保留原请求标识；只读查询不会再次提交结束']
      ];
      const wrap=E('div','rv-table-wrap'),table=E('table','rv-table'),head=E('thead'),tr=E('tr'),body=E('tbody');wrap.tabIndex=0;wrap.setAttribute('role','region');wrap.setAttribute('aria-label','关联结果表，可左右滚动');
      for(const label of ['对象','标识','现状','说明'])tr.append(E('th','',label));head.append(tr);table.append(head,body);
      for(const values of rows){const row=E('tr');for(const text of values)row.append(E('td','',text));body.append(row);}wrap.append(table);this.links.body.append(wrap);
      if(this.bindingError)this.links.body.append(U.notice(this.bindingError,true));
      if(value){
        if(value.reason)this.links.body.append(U.notice(value.reason));
        if(doc?.parties?.length){const parties=E('section','rv-recovery-parties');parties.append(E('h4','','原文书的本人采集状态'),U.pairs(doc.parties.map(p=>[p.role+' · '+p.name,p.status+' · '+p.method+(p.captured_at?' · '+p.captured_at:'')])));this.links.body.append(parties);}
        if(doc?.can_open)this.links.body.append(this.button('打开关联原文书',()=>frappe.set_route('rehab-consents','case',doc.name)));
        if(records.length)this.links.body.append(U.pairs([['可调阅原生治疗记录',records.map(r=>r.name+' · '+r.status).join('；')]]));
        if(bills.length)this.links.body.append(U.pairs([['可调阅本地收费单',bills.map(b=>b.name+' · '+({0:'草稿',1:'已提交本地单',2:'已取消本地单'}[b.docstatus]||'待核对')+' · '+b.status).join('；')]]));
        this.links.body.append(U.pairs([['归档回执',value.archive?.label||'尚无可核对的归档回执'],['HIS 收费回执',value.fee?.his_receipt?'须到计费工作台核对原回执':'尚无已核对回执，不推断成功或失败']]));
      }
    }
    renderRecovery(result=null){
      this.recoveryResult=result;
      const U=this.U,E=U.E;this.app.mode='recovery';this.app.title.textContent='重复提交与网络恢复结果核对';this.summary.hidden=true;
      const draft=result?.draft||this.current||this.state.draft;this.current=draft||this.current;
      if(!this.pending&&draft?.submission_id)this.pending={id:draft.submission_id,prepared:draft,raw:draft.content,stage:'finish'};
      if(result?.execution)this.run=result.execution;
      const saved=result?.status==='Saved'||!result&&this.run.status!=='Running'&&draft?.status==='Consumed';
      const knownWithoutReceipt=!result&&this.run.status!=='Running'&&!draft?.submission_id&&!this.pending?.id;
      this.recoverySaved=!!saved;const receiptRequest=result?.request_id||this.pending?.id||draft?.submission_id||'';if(this.receiptRequest!==receiptRequest)this.requestRecordedAt=null;this.receiptRequest=receiptRequest;this.requestRecordedAt=result?.request_recorded_at||(draft?.status==='Prepared'?draft.recorded_at:this.requestRecordedAt)||null;
      if(!this.bindingValue&&this.data.execution_document_state){try{this.bindingValue=this.validateBindings(this.data.execution_document_state);}catch(error){this.bindingError=this.data.execution_document_state.reason||this.app.C.errorMessage(error);}}
      this.state.execution=this.run;const layout=this.card.root.parentElement;layout.classList.add('rv-execution-recovery');if(this.app.executionAside)this.app.executionAside.hidden=true;
      this.card.root.querySelector('h3').textContent='原提交请求';this.card.body.replaceChildren();this.status=E('div','rv-execution-draft-status');this.card.body.append(this.status);
      const noRequest=this.state.can_query_request===false?'当前岗位无原请求调阅权限':'原记录未提供请求标识';
      this.recoveryBanner?.remove();const notice=U.notice(saved?'已找到原提交结果。沿用原执行流水，不产生第二份治疗或费用。':knownWithoutReceipt?this.state.can_query_request===false?'本任务已有已保存的实际执行；原请求仅供原执行人核对。':'本任务已有已保存的实际执行；原记录未提供请求标识，不能推断请求回执。':'本次提交结果尚未确认。请先查询原请求，保留原业务标识和录入内容。',!saved&&!knownWithoutReceipt);if(saved)notice.classList.add('rv-notice-success');this.recoveryBanner=notice;layout.parentElement.insertBefore(notice,layout);
      this.card.body.append(U.pairs([['任务',this.data.task.name],['执行流水',this.run.name],['请求标识',this.receiptRequest||noRequest],['原提交确认时间',this.requestRecordedAt||(this.receiptRequest?'待查询原请求':noRequest)],['实际结束时间',draft?.proposed_end||this.run.actual_end||'尚未确认'],['当前查询结果',saved?'原执行记录已保存':knownWithoutReceipt?'已保存执行事实；原请求尚未核对':({Prepared:'尚未发现结束保存，可沿用原请求重试',Superseded:'原待提交版本已被明确取消或替代',Conflict:'本任务已有其他已保存执行，请核对'})[result?.status]||'尚未确认成功'],['有效执行记录数',saved||knownWithoutReceipt?'1 份':'不推测成功']]));
      if(this.data.execution_recovery_reason)this.card.body.append(U.notice(this.data.execution_recovery_reason+' 原请求回执需要重新核对。',true));
      this.renderLinks();
      this.app.actions.replaceChildren();
      if(saved||result?.status==='Conflict'||knownWithoutReceipt){this.pending=null;this.baseline=this.read();this.memory.delete(this.key);this.app.onsiteDirty=false;this.app.actions.append(this.button('打开原执行记录',()=>this.openOriginal(),true));if(this.receiptRequest&&this.state.can_query_request!==false)this.app.actions.append(this.button('重新查询原回执',()=>this.recover()));this.app.actions.append(this.button('返回任务',()=>frappe.set_route('rehab-treatment-workstation','queue')));return;}
      this.app.actions.append(this.button('查询原请求',()=>this.recover(),true));
      if(result?.can_retry&&this.pending?.prepared)this.app.actions.append(this.button('沿用原请求重试',()=>this.retry()));
      if(result?.status==='Not Found'&&this.pending?.stage==='prepare')this.app.actions.append(this.button('沿用原请求确认提交',()=>this.retryPrepare()));
      if(draft?.status==='Prepared')this.app.actions.append(this.button('取消待提交版本并返回修改',()=>this.cancelPrepared()));
      this.app.actions.append(this.button('返回任务',()=>this.leave('queue')));
    }
    async recover(){
      const request=this.pending?.id||this.receiptRequest;if(this.busy||!request||this.state.can_query_request===false)return;this.setBusy(true);
      try{const value=await this.api('query_request',{method:this.pending?.stage==='prepare'?'prepare_finish':'finish',request_id:request});if(this.active()){if(this.pending)this.pending.prepared=value.draft?.status==='Prepared'?value.draft:this.pending.prepared;this.data.execution_recovery_reason='';this.renderRecovery(value);if(this.run.status==='Ended'&&['Saved','Conflict'].includes(value.status)){this.setBusy(false);await this.refreshBindings();}}}
      catch(error){if(this.active())this.note(this.app.C.errorMessage(error)+' 尚未确认原结果，不能创建新提交。请保留当前页面。',true);}
      finally{if(this.active())this.setBusy(false);}
    }
    async retry(){if(this.busy||!this.pending?.prepared)return;this.setBusy(true);try{await this.finishPrepared();}catch(error){if(this.active())this.note(this.app.C.errorMessage(error)+' 请继续核对同一原请求。',true);}finally{if(this.active())this.setBusy(false);}}
    async retryPrepare(){
      if(this.busy||!this.pending)return;this.setBusy(true);
      try{const p=this.pending,v=await this.api('prepare_finish',{expected_modified:this.run.modified,form_kind:this.kind,content_json:JSON.stringify(p.raw),request_id:p.id,draft_revision:p.revision});if(!this.active())return;
        if(v.validation_errors){this.note('原内容未通过校验，请核对本人草稿后返回修改。',true);return;}
        this.current=v.current_draft;if(v.is_current&&this.current?.status==='Prepared'){p.prepared=this.current;p.stage='finish';this.renderRecovery({status:'Prepared',draft:this.current,can_retry:true});}else this.renderRecovery({status:'Superseded',draft:this.current});
      }catch(error){if(this.active())this.note(this.app.C.errorMessage(error)+' 请继续查询原请求。',true);}finally{if(this.active())this.setBusy(false);}
    }
    async cancelPrepared(){
      if(this.busy||!this.current)return;const d=this.U.dialog('取消本次待提交版本',{drawer:false});
      d.body.append(this.U.notice('将先核对原执行。若尚未保存结束，取消当前待提交版本并返回修改；已保存的实际执行不能撤回。'));
      d.actions.append(this.button('继续核对',d.finish),this.button('确认取消并修改',async()=>{
        d.setBusy(true);try{const value=await this.api('discard_draft',{expected_modified:this.run.modified,draft_revision:this.current.name,request_id:crypto.randomUUID()});
          const raw={...this.current.content};if(raw.time_mode==='Now'&&this.current.proposed_end){raw.time_mode='Recorded';raw.actual_end=String(this.current.proposed_end).replace(' ','T');raw.entry_reason='';}
          this.memory.set(this.run.name+':'+(this.current.form_kind||this.kind),{raw,actor:this.run.actor,based_on:this.run.modified,revision:value.current_draft.name});this.pending=null;this.baseline=this.read();this.app.onsiteDirty=false;d.finish();await this.app.open(this.data.task.name,this.current.form_kind==='Interrupt'?'interrupt':'end');
        }catch(error){d.body.append(this.U.notice(this.app.C.errorMessage(error)+' 请查询是否已有原执行结果。',true));d.setBusy(false);}
      },true));
    }
    leave(mode){
      if(this.busy)return;
      const go=()=>mode==='queue'?frappe.set_route('rehab-treatment-workstation','queue'):this.app.open(this.data.task.name,mode==='refresh'?this.app.mode:mode);
      if(this.pending){const d=this.U.dialog('原提交结果待核对',{drawer:false});d.body.append(this.U.notice('原请求仍须核对。已确认的待提交版本由服务器保留，返回后请继续查询原结果。'));d.actions.append(this.button('留在本页',d.finish),this.button('保留原请求并返回',()=>{d.finish();go();}));return;}
      if(!this.dirty()){go();return;}
      const d=this.U.dialog('保留未完成的结束登记',{drawer:false});d.body.append(this.U.notice('当前修改尚未确认保存。可以保存本人草稿后返回，或放弃本页未保存修改；已确认服务器草稿持续保留。'));
      d.actions.append(this.button('继续编辑',d.finish),this.button('保存草稿后返回',async()=>{d.setBusy(true);const ok=await this.save();d.setBusy(false);if(ok){d.finish();go();}}),this.button('放弃本页修改并返回',()=>{this.baseline=this.read();this.memory.delete(this.key);this.app.onsiteDirty=false;d.finish();go();}));
    }
  }
  window.RehabExecutionEditor=EndEditor;
})();
