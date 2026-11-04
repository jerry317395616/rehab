/* Clinical decision support. The native server transaction always rechecks. */
(() => {
  if(window.RehabInsuranceAction)return;
  const request=async(method,args)=>{const r=await fetch('/api/method/rehab.insurance_action_api.'+method,{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/json','X-Frappe-CSRF-Token':frappe.csrf_token},body:JSON.stringify(args)}),d=await r.json();window.rehab_clinical?.registerUserNames(d._rehab_user_names);if(!r.ok||d.exc_type||d.message===undefined)throw d;return d.message;};
  const el=(tag,text,cls='')=>{const n=document.createElement(tag);n.textContent=text??'';n.className=cls;return n;};
  const labels={Pass:'本版已配置条件未触发风险',Risk:'本次存在提示级风险',Blocked:'本次存在阻断或来源未知',NotAssessed:'本环节没有适用规则','Self Pay':'已核对自费归属',Unknown:'来源未知',Block:'阻断',Warn:'提示',Order:'医嘱',Schedule:'排程',Execution:'执行',Billing:'计费'};
  const style=document.createElement('style');style.textContent=`
    .rehab-insurance-action-dialog{inset:0!important;width:100vw!important;margin:0!important;padding:0!important;transform:none!important;z-index:2200!important;background:rgba(0,0,0,.25)}
    .rehab-insurance-action-dialog .modal-dialog{width:min(800px,calc(100vw - 24px))!important;max-width:calc(100vw - 24px)!important;margin:12px auto!important;left:auto!important;right:auto!important;transform:none!important}
    .rehab-insurance-action-dialog .modal-content{max-height:calc(100dvh - 24px);display:flex;flex-direction:column;overflow:hidden}
    .rehab-insurance-action-dialog .modal-body{overflow:auto;min-height:0;max-height:none!important}
    .rehab-insurance-action-dialog td{overflow-wrap:anywhere}
    @media(max-width:600px){.rehab-insurance-action-dialog table,.rehab-insurance-action-dialog tbody,.rehab-insurance-action-dialog tr,.rehab-insurance-action-dialog td{display:block;width:100%!important}.rehab-insurance-action-dialog thead{display:none}.rehab-insurance-action-dialog tbody tr{padding:8px;margin-bottom:8px;border-bottom:1px solid var(--border-color,#ddd)}.rehab-insurance-action-dialog td{border:0!important;padding:4px!important}.rehab-insurance-action-dialog td::before{content:attr(data-label);display:block;font-weight:600}}
  `;document.head.append(style);
  const message=e=>window.rehab_clinical?.errorMessage(e)||e?.message||'本次核验未能完成，原输入仍保留。';
  async function review(result){
    return new Promise(resolve=>{
      const risk=result.result.status==='Risk',dialog=new frappe.ui.Dialog({title:labels[result.result.status]||'实时医保核验',size:'large',animate:false,fields:[{fieldname:'summary',fieldtype:'HTML'},...(risk?[{fieldname:'reason',fieldtype:'Small Text',label:'本次实际风险处理说明',reqd:1},{fieldname:'confirmed',fieldtype:'Check',label:'已核对本次全部提示及处理说明，确认仅适用于本次一致内容',default:0}]:[])]});
      dialog.$wrapper.addClass('rehab-insurance-action-dialog');
      let settled=false,accepted=false,busy=false,page=1;const totalPages=Math.max(1,Math.ceil(result.risk_count/20)),visited=new Set([1]),root=dialog.fields_dict.summary.$wrapper[0],rows=el('div'),progress=el('p'),error=el('div');
      root.append(el('p','本次按机构已审核规则及本系统康复来源核验。原生权限、CA、护理、资源、价格和额度仍独立校验。','text-muted'),el('p',`患者：${result.document.patient}；环节：${labels[result.document.stage]}。共有 ${result.risk_count} 条风险条件；已执行 ${result.result.applied_checks} 项条件。`),rows,progress,error);
      if(result.batch){const b=result.batch;root.insertBefore(el('p',`整批 ${b.intent_count} 项，分 ${b.group_count} 组；当前第 ${b.group_index} 组核对 ${b.target_intent_count} 项。累计统计同时包含整批当前操作。`),rows);}
      const finish=value=>{if(settled)return;settled=true;resolve(value);};
      const update=()=>{progress.textContent=`当前第 ${page}/${totalPages} 页，已核对 ${visited.size}/${totalPages} 页。`;if(risk)dialog.get_primary_btn().prop('disabled',busy||visited.size<totalPages||!dialog.get_value('confirmed')||!String(dialog.get_value('reason')||'').trim());};
      const render=data=>{rows.replaceChildren();const titles=['本次业务','条件','级别','核对说明'],table=el('table','','table table-bordered'),head=el('thead'),tr=el('tr');for(const title of titles)tr.append(el('th',title));head.append(tr);table.append(head);const body=el('tbody');for(const row of data){const tr=el('tr');[row.target,row.condition,labels[row.severity]||row.severity,row.message].forEach((text,i)=>{const td=el('td',text);td.dataset.label=titles[i];tr.append(td);});body.append(tr);}table.append(body);rows.append(table);const buttons=el('div');const button=(label,fn)=>{const b=el('button',label,'btn btn-default btn-sm');b.type='button';b.addEventListener('click',fn);return b;};if(page>1)buttons.append(button('上一页风险',()=>load(page-1)));if(page<totalPages)buttons.append(button('下一页风险',()=>load(page+1)));rows.append(buttons);update();};
      const load=async next=>{if(busy)return;busy=true;update();try{const r=await request('get_findings',{name:result.document.name,kind:'risks',page_number:next});page=next;visited.add(page);render(r.rows);}catch(e){error.replaceChildren(el('p',message(e),'text-danger'));}finally{busy=false;update();}};
      dialog.set_primary_action(risk?'确认本次风险并继续':'返回原业务',async()=>{
        if(!risk){dialog.hide();return;}
        if(busy||visited.size<totalPages||!dialog.get_value('confirmed')||!String(dialog.get_value('reason')||'').trim())return;
        busy=true;update();error.replaceChildren();try{await request('acknowledge',{name:result.document.name,reason:dialog.get_value('reason'),request_id:crypto.randomUUID().replaceAll('-',''),confirmed:true});accepted=true;dialog.hide();}catch(e){error.append(el('p',message(e),'text-danger'));}finally{busy=false;update();}
      });
      dialog.$wrapper.on('hidden.bs.modal',()=>finish(accepted));dialog.show();render(result.risks||[]);if(risk){dialog.fields_dict.reason.$input.on('input',update);dialog.fields_dict.confirmed.$input.on('change',update);update();}
    });
  }
  async function guard(context){
    const status=await request('get_status',context);if(status.active===false)return true;
    const r=await request('preview',{...context,request_id:crypto.randomUUID().replaceAll('-',''),confirmed:true});
    return reviewGroups(r.active===false?[]:[r]);
  }
  async function reviewGroups(groups){
    for(const r of groups){
      if(r.source_current&&(['Pass','Self Pay'].includes(r.result?.status)||r.result?.status==='Risk'&&r.acknowledgement))continue;
      if(r.source_current&&await review(r))continue;
      throw Error('本次业务未保存，原输入仍保留；请核对来源后重新执行。');
    }
    return true;
  }
  async function guardMethod(method,args){
    let context;
    if(method==='rehab.schedule_change_api.confirm'){
      if(args.action==='Cancel')return true;
      const values=Object.fromEntries(['action','name','expected_modified','episode','preview_token','reason','request_id','starts_at','ends_at','room','equipment','therapy_team','next_step','followup_of','assigned_to'].filter(k=>args[k]!==undefined).map(k=>[k,args[k]]));
      const response=await frappe.call({method:'rehab.schedule_change_api.insurance_context',args:values,type:'POST',silent:true});if(response.exc||!response.message)throw Error('本次预约变更预核验未完成，原输入继续保留。');return response.message.active===false?true:guard(response.message.context);
    }
    if(method==='rehab.transfer_api.accept'){
      const response=await frappe.call({method:'rehab.transfer_api.preview_accept',args:{name:args.name,expected_digest:args.expected_digest,request_id:crypto.randomUUID().replaceAll('-',''),confirmed:1},type:'POST',silent:true});
      if(response.exc||!response.message)throw Error('本次接收预核验未完成，请保留原交接后重试。');return reviewGroups(response.message.groups);
    }
    if(['rehab.care_api.save_record','rehab.care_api.submit_record','rehab.care_workbench_api.save_record','rehab.care_workbench_api.submit_record','rehab.nursing_workbench_api.save_record','rehab.nursing_workbench_api.submit_record'].includes(method)){
      const {name,...values}=args;return guard({doctype:'Rehab Clinical Record',name,action:method.endsWith('.submit_record')?'submit':'save',values});
    }
    if(['rehab.optimization_api.apply_run','rehab.optimizer_workbench_api.apply_run'].includes(method)){
      const status=await request('get_run_status',{name:args.name});if(status.active===false)return true;
      const r=await request('preview_run',{...args,request_id:crypto.randomUUID().replaceAll('-',''),confirmed:true});return reviewGroups(r.groups);
    }
    if(method==='rehab.api.submit_order')context={doctype:'Rehab Order',name:args.name,action:'submit'};
    else if(method==='rehab.api.review_order'&&args.decision==='accept')context={doctype:'Rehab Order',name:args.name,action:'review',values:{comment:args.comment||''}};
    else if(method.startsWith('rehab.scheduling_api.')){
      const m=method.split('.').pop();if(m==='schedule')context={doctype:'Rehab Treatment Task',name:null,action:'schedule',values:args};
      else if(m==='change_task'&&['accept','complete'].includes(args.action)){const {name,action,...values}=args;context={doctype:'Rehab Treatment Task',name,action,values};}
      else if(m==='reschedule'){const {name,...values}=args;context={doctype:'Rehab Treatment Task',name,action:m,values};}
    }else if(method==='rehab.insurance_pricing_api.create_invoice')context={doctype:'Sales Invoice',name:args.task,action:'create',values:{expected_modified:args.expected_modified}};
    if(context)return guard(context);return true;
  }
  const invoiceFields=['patient','company','customer','posting_date','due_date','currency','conversion_rate','selling_price_list','price_list_currency','plc_conversion_rate','ignore_pricing_rule','disable_rounded_total','naming_series','items','taxes','taxes_and_charges','discount_amount','additional_discount_percentage','apply_discount_on','set_posting_time','posting_time','is_pos','update_stock','set_warehouse','cost_center','debit_to','territory','customer_address','shipping_address_name','contact_person','company_address','payment_terms_template','payment_schedule','terms','tc_name','remarks'];
  function invoiceDocument(doc){const value={};for(const key of invoiceFields){if(doc[key]===undefined)continue;const df=frappe.meta.get_docfield('Sales Invoice',key);if(df?.fieldtype==='Table'){const allowed=new Set(['name','idx',...(frappe.get_meta(df.options)?.fields||[]).map(f=>f.fieldname)]);value[key]=doc[key].map(row=>Object.fromEntries(Object.entries(row).filter(([k])=>allowed.has(k)&&!(k==='name'&&row.__islocal))));}else value[key]=doc[key];}return value;}
  window.RehabInsuranceAction={guard,guardMethod,request,review,invoiceDocument};
})();
