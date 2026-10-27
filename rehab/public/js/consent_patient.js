(()=>{'use strict';const {el,button,field,label}=window.RehabConsentUI;
class ConsentPatient{
 constructor(host,access){this.host=host;this.access=access;this.page=1;this.seq=0;this.document=null;this.destroyed=false;this.busy=false;host.classList.add('rc-root');}
 async api(method,args={}){const csrf=document.querySelector('meta[name="csrf-token"]').content,r=await fetch('/api/method/rehab.consent_patient_api.'+method,{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/json','X-Frappe-CSRF-Token':csrf},body:JSON.stringify(args)}),data=await r.json();if(!r.ok||data.exc_type){let message='当前权限或本人授权已变化，请重新核对。';try{message=JSON.parse(JSON.parse(data._server_messages||'[]')[0]).message||message;}catch(_){}throw Error(message);}return data.message;}
 async action(fn){if(this.busy||this.destroyed)return;this.busy=true;try{await fn();}catch(e){if(!this.destroyed)this.host.prepend(el('p',e.message,'rc-error'));}finally{this.busy=false;}}
 async destroy(){this.destroyed=true;this.seq++;this.document?.destroy();this.host.replaceChildren();}
 async show(kind='signatures'){const seq=++this.seq;this.kind=kind;this.document?.destroy();this.document=null;this.host.replaceChildren(el('h2',kind==='withdrawals'?'撤回本人知情同意或评估签署文书':'本人知情同意与评估签署'));const data=await this.api(kind==='withdrawals'?'get_owned_handles':'get_cases',kind==='withdrawals'?{page_number:this.page}:{access_name:this.access.name,page_number:this.page});if(seq!==this.seq||this.destroyed)return;
  if(kind==='withdrawals')this.host.append(el('p','即使原资料访问授权失效，仍可撤回本人尚未关闭的文书。此处仅展示本人文书编号；原始诊疗、采集及流转记录保留。','rc-note'));
  for(const row of data.rows){const box=el('section','','rc-card');if(kind==='withdrawals'){const reason=field('本人撤回说明','textarea');box.append(el('p','本人文书编号：'+row.name),reason.wrap,button('撤回本文书',()=>this.action(async()=>{await this.api('withdraw',{name:row.name,reason:reason.input.value});await this.show(kind);})));}else box.append(el('h3',row.title),el('p','文书编号：'+row.name),el('p',label(row.status)+' · '+row.issued_at),button('阅读全文与本人签署',()=>this.action(async()=>{this.host.replaceChildren(button('返回本人文书列表',()=>this.action(()=>this.show(kind))));const detail=el('div');this.host.append(detail);this.document=new window.RehabConsentDocument(detail,(m,a)=>this.api(m,a));await this.document.open(row.name);})));this.host.append(box);}
  if(!data.rows.length)this.host.append(el('p','当前没有可显示的本人文书。','rc-muted'));const bar=el('div','','rc-bar');if(this.page>1)bar.append(button('上一页',()=>this.action(async()=>{this.page--;await this.show(kind);})));if(data.has_more)bar.append(button('下一页',()=>this.action(async()=>{this.page++;await this.show(kind);})));this.host.append(bar);
 }
}
window.RehabConsentPatient=ConsentPatient;
})();
