/* Explicit clinician-entered constraints; no inferred doses or risk findings. */
(() => {
  if (window.rehab_prescription) return;
  const labels={Calendar:'固定日历周期',Rolling:'滚动时间窗',Required:'必须使用设备',Optional:'设备非必需',Clear:'未发现已知风险',Precautions:'有注意事项', 'Do Not Treat':'暂不治疗',Precaution:'需注意',Contraindicated:'存在禁忌',Unknown:'尚未核实'};
  const days=['星期一','星期二','星期三','星期四','星期五','星期六','星期日'];
  const choices=values=>[{value:'',label:'请选择'},...values.map(value=>({value,label:labels[value]}))];
  const el=(tag,text)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n;};
  function payload(frm){try{return JSON.parse(frm.doc.prescription_json || 'null');}catch(_){return null;}}
  function render(frm){
    const host=frm.fields_dict.prescription_summary?.$wrapper?.[0];if(!host)return;host.replaceChildren();const value=payload(frm),legacy=frm.doc.status!=='Draft'&&!['rehab-order-v3','rehab-order-v4'].includes(frm.doc.content_schema)&&!frm.is_new();
    const box=el('div');box.style.cssText='padding:14px;border:1px solid var(--border-color);border-radius:8px;line-height:1.8;overflow-wrap:anywhere';
    if(!value)box.append(el('p',legacy?'历史医嘱保留原始文字内容，不自动推定或补写剂量；新增治疗和收费前须重新开立结构化医嘱并完成临床确认和签章。':'新医嘱提交前，请填写治疗时长、频次上限、最少间隔、允许星期、设备需求和临床风险核对。'));
    else{
      const lines=[['单次时长',`${value.duration_min}–${value.duration_max} 分钟`],['频次上限',`${labels[value.period_kind]}，每 ${value.period_days} 天最多 ${value.period_limit} 次`],
        ['周期口径',value.period_kind==='Calendar'?`以医嘱开始日期 ${frm.doc.start_date || '待填写'} 为周期起点`:'任意连续时间窗，跨午夜仍合并计数'],
        ['结束后最少间隔',`${value.gap_minutes} 分钟`],['允许星期',(value.weekdays || []).map(i=>days[i]).join('、')],['设备需求',labels[value.equipment]],
        ['临床核对时间',value.risk?.assessed_at],['核对结论',labels[value.risk?.disposition]],['注意及处置方案',value.risk?.precautions || '—']];
      const list=el('dl');for(const [name,text] of lines){list.append(el('dt',name),el('dd',text || '—'));}box.append(list);
      for(const row of value.risk?.checks || [])box.append(el('p',`${row.label}：${labels[row.result] || row.result}；${row.finding || '未记录额外发现'}`));
    }
    const editable=(frm.doc.status || 'Draft')==='Draft'&&(frappe.session.user==='Administrator'||frappe.user.has_role('Rehab Manager')||frappe.user.has_role('Rehab Physician'));
    if(editable){const button=el('button',value?'修改结构化治疗规则':'填写结构化治疗规则');button.type='button';button.className='btn btn-default btn-sm';button.addEventListener('click',()=>edit(frm));box.append(button);}
    host.append(box);
  }
  async function edit(frm){
    const old=payload(frm);let preset=null;try{preset=JSON.parse(frm.doc.protocol_defaults_json||'null');}catch(_){}
    const field=(name,label,type='Int',extra={})=>({fieldname:name,label,fieldtype:type,reqd:1,...extra});
    const dialog=new frappe.ui.Dialog({title:'结构化治疗规则与临床风险核对',size:'extra-large',fields:[
      {fieldtype:'HTML',fieldname:'notice'},field('duration_min','单次最短时长（分钟）'),field('duration_max','单次最长时长（分钟）'),
      field('period_kind','频次周期口径','Select',{options:choices(['Calendar','Rolling'])}),field('period_days','频次周期（天）'),field('period_limit','每周期最多次数'),field('gap_minutes','上次结束后最少间隔（分钟）'),
      {fieldtype:'HTML',fieldname:'weekdays'},field('equipment','设备需求','Select',{options:choices(['Required','Optional'])}),
      {fieldtype:'Section Break',label:'临床风险核对'},field('assessed_at','临床核对时间','Datetime'),field('disposition','本次风险结论','Select',{options:choices(['Clear','Precautions','Do Not Treat'])}),
      {fieldname:'checks',label:'适应证、禁忌与注意事项核对',fieldtype:'Table',reqd:1,in_place_edit:1,cannot_add_rows:false,data:(old?.risk?.checks || []).map(row=>({...row})),fields:[
        field('key','项目标识','Data',{reqd:0,hidden:1}),field('label','核对项目','Data',{in_list_view:1,columns:3}),
        field('result','核对结果','Select',{options:choices(['Clear','Precaution','Contraindicated','Unknown']),in_list_view:1,columns:2}),
        field('finding','核对发现','Small Text',{reqd:0,in_list_view:1,columns:5})]},
      {fieldname:'precautions',label:'注意及处置方案',fieldtype:'Small Text'},field('acknowledged','已按原医嘱和实际临床情况逐项核对以上规则','Check')],
      primary_action_label:'写入医嘱草稿',primary_action:async values=>{
        if(!values.acknowledged){frappe.msgprint('请先核对全部规则及临床发现。');return;}
        const chosen=checkboxes.flatMap((input,i)=>input.checked?[i]:[]);
        if(!chosen.length){frappe.msgprint('请至少选择一个允许治疗的星期。');return;}
        const checks=(values.checks || []).filter(row=>['label','result','finding'].some(key=>String(row[key] || '').trim()));
        if(!checks.length || checks.some(row=>!String(row.label || '').trim() || !row.result || (row.result!=='Clear'&&!String(row.finding || '').trim()))){frappe.msgprint('请完整填写每项风险的核对项目、结果及必要的核对发现。');return;}
        const value={schema:'rehab-prescription-v1',...Object.fromEntries(['duration_min','duration_max','period_kind','period_days','period_limit','gap_minutes','equipment'].map(key=>[key,values[key]])),weekdays:chosen,
          risk:{disposition:values.disposition,assessed_at:values.assessed_at,checks:checks.map((r,i)=>({key:'r'+String(i+1).padStart(3,'0'),label:r.label,result:r.result,finding:r.finding || ''})),precautions:values.precautions || ''}};
        await frm.set_value('prescription_json',JSON.stringify(value));render(frm);dialog.hide();frappe.show_alert('规则已写入草稿，请保存医嘱；服务端保存及提交时将再次校验。');
      }});
    const notice=el('p','固定周期以医嘱开始日期为起点；滚动窗口跨午夜连续计数。此处填写上限与约束，不会从频次说明推算剂量，也不会自动生成临床风险结论。禁忌或未核实事项须选择暂不治疗。');
    dialog.fields_dict.notice.$wrapper[0].append(notice);
    const weekdays=dialog.fields_dict.weekdays.$wrapper[0];weekdays.append(el('p','允许治疗的星期（必须明确选择）'));
    const checkboxes=days.map((text,i)=>{const label=el('label'),input=el('input');input.type='checkbox';input.checked=(old?.weekdays??preset?.weekdays??[]).includes(i);input.setAttribute('aria-label','允许'+text);label.style.cssText='display:inline-flex;gap:6px;margin:0 14px 10px 0';label.append(input,document.createTextNode(text));weekdays.append(label);return input;});
    if(old||preset)await dialog.set_values({...Object.fromEntries(['duration_min','duration_max','period_kind','period_days','period_limit','gap_minutes','equipment'].map(key=>[key,(old??preset)[key]??null])),
      assessed_at:old?.risk?.assessed_at||'',disposition:old?.risk?.disposition||'',precautions:old?.risk?.precautions||'',acknowledged:0});dialog.show();
  }
  window.rehab_prescription={render,edit};
})();
