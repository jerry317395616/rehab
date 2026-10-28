/* Explicit acknowledgement; reading or polling never creates a receipt. */
(()=>{'use strict';
 const labels={Unread:'待确认已阅',Read:'已确认已阅',Handled:'团队已登记处理'},actions={Read:'确认已阅',Handled:'登记已处理',Reopened:'重新待处理'};
 const displayTime=value=>String(value).replace(/(\d{2}:\d{2}:\d{2})\.\d+$/,'$1');
 window.RehabMessageReceipts={mount(area,row,o){
  const r=row.receipt,root=o.el('section',o.patient?'rp-message-receipt':'rc-message-receipt');area.append(root);
  if(!r?.available){root.append(o.el('p','','留言回执暂不可用，请刷新核对。'));return;}
  const caption=row.direction==='Patient'?(o.patient?'团队收件状态':'本人收件状态'):(o.patient?'本人收件状态':'患者收件状态');
  root.append(o.el('p','',caption+'：'+labels[r.state]));
  if(r.read_at)root.append(o.el('p','', '确认已阅时间：'+displayTime(r.read_at)));
  if(r.handled_at)root.append(o.el('p','', '登记处理时间：'+displayTime(r.handled_at)));
  if(r.last_action==='Reopened')root.append(o.el('p','','团队已重新登记为待处理。'));
  if(r.note){const note=o.el('p','',r.note);note.style.whiteSpace='pre-wrap';note.style.overflowWrap='anywhere';root.append(note);}
  const controls=o.el('div',o.patient?'rp-actions':'rc-actions');
  const command=(action,noteInput)=>{
   const request=crypto.randomUUID().replaceAll('-','');
   const b=o.button(actions[action],()=>o.perform(async()=>{
    b.disabled=true;
    try{await o.api('receipt.acknowledge',{message:row.name,action,expected_version:r.version,request_id:request,note:noteInput?.value||''});await o.refresh();}
    catch(e){if(e.status===403||e._http_status===403||e.exc_type==='PermissionError')o.onDenied?.();throw e;}
    finally{if(b.isConnected)b.disabled=false;}
   }));controls.append(b);
  };
  if(r.can_acknowledge)command('Read');
  if(r.can_handle||r.can_reopen){
   const label=o.el('label',o.patient?'rp-field':'rc-field','患者可见的处理说明'),input=o.el('textarea');input.maxLength=1000;input.rows=3;input.setAttribute('aria-label','患者可见的处理说明');input.style.width='100%';label.append(input);root.append(label,o.el('p','','登记处理仅表示完成本次留言处理，不改变评估、治疗或收费状态。'));
   command(r.can_handle?'Handled':'Reopened',input);
  }
  const history=o.el('div');root.append(controls,history);
  const load=async page=>{
   o.historyState?.set(row.name,page);
   history.replaceChildren(o.el('p','','正在核对回执历史…'));
   try{
    const data=await o.api('receipt.get_history',{message:row.name,page_number:page});
    if(!history.isConnected||o.isCurrent?.()===false)return;
    history.replaceChildren(o.el('p','','实际回执历史 · 医院时区 '+data.timezone));
    if(!data.events.length)history.append(o.el('p','','当前没有本人确认或处理回执。'));
    const list=o.el('ol');history.append(list);
    for(const event of data.events){const li=o.el('li'),text=o.el('p','',event.sequence+' · '+actions[event.action]+' · '+displayTime(event.acted_at));li.append(text);if(event.note){const note=o.el('p','',event.note);note.style.whiteSpace='pre-wrap';note.style.overflowWrap='anywhere';li.append(note);}list.append(li);}
    const paging=o.el('div',o.patient?'rp-actions':'rc-actions');history.append(paging);
    if(page>1)paging.append(o.button('上一页回执',()=>load(page-1)));
    if(data.has_more)paging.append(o.button('下一页回执',()=>load(page+1)));
    paging.append(o.button('收起回执历史',()=>{o.historyState?.delete(row.name);history.replaceChildren();}));
   }catch(e){if(history.isConnected)history.replaceChildren(o.el('p','',o.error(e)));}
  };
  controls.append(o.button('查看回执历史',()=>load(1)));
  if(o.historyState?.has(row.name))load(o.historyState.get(row.name));
 }};
})();
