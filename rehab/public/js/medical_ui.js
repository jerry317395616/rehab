/* Shared v3 content primitives. No changes to Frappe or other app UI. */
(()=>{
 if(window.RehabMedicalUI)return;
 const C=window.rehab_clinical,E=C.el;
 const button=(text,fn,primary=false)=>{const b=E('button','rv-button'+(primary?' rv-button-primary':''),text);b.type='button';b.addEventListener('click',fn);return b;};
 const field=(label,{type='text',value='',options=null,readonly=false}={})=>{const root=E('label','rv-field'),caption=E('span','',label),input=E(options?'select':type==='textarea'?'textarea':'input');if(!options&&type!=='textarea')input.type=type;input.setAttribute('aria-label',label);if(options)for(const x of options){const o=E('option','',x.label);o.value=x.value;input.append(o);}input.value=value;input.readOnly=readonly;root.append(caption,input);return{root,input};};
 const link=(label,doctype,value='')=>{const f=C.linkField(label,doctype,value);f.wrap.classList.add('rv-field');return{root:f.wrap,control:f.control,get:f.get};};
 const card=title=>{const root=E('section','rv-card'),head=E('div','rv-card-head'),body=E('div','rv-card-body');head.append(E('h3','',title));root.append(head,body);return{root,head,body};};
 const notice=(text,error=false)=>{const e=E('div','rv-notice'+(error?' rv-notice-error':''),text);e.setAttribute('role',error?'alert':'status');return e;};
 const pairs=values=>{const dl=E('dl');for(const [k,v] of values){const row=E('div','rv-meta-pair');row.append(E('dt','',k),E('dd','',v==null||v===''?'—':v));dl.append(row);}return dl;};
 const badge=(text,tone='')=>E('span','rv-badge'+(tone?' rv-badge-'+tone:''),text);
 function dialog(title,{drawer=true}={}){
  const root=E('dialog','rv-dialog'+(drawer?' rv-drawer':'')),layout=E('div','rv-dialog-layout'),head=E('div','rv-dialog-head'),body=E('div','rv-dialog-body'),foot=E('div','rv-dialog-foot'),actions=E('div','rv-actions'),close=E('button','rv-dialog-close','×');close.type='button';close.setAttribute('aria-label','关闭窗口');
  const heading=E('h2','',title);heading.id='rv-dialog-'+crypto.randomUUID();root.setAttribute('aria-labelledby',heading.id);head.append(heading,close);foot.append(E('span','rv-caption','关闭窗口返回原页面'),actions);layout.append(head,body,foot);root.append(layout);document.body.append(root);
  let original='',capture=()=>'',busy=false,warning=null;
  const finish=()=>{root.close();root.remove();};
  const requestClose=()=>{if(busy)return;if(capture()===original){finish();return;}if(warning)return;warning=E('div','rv-confirm-leave');warning.append(E('p','','当前修改尚未应用，是否放弃并返回？'));const buttons=E('div','rv-actions');buttons.append(button('继续编辑',()=>{warning.remove();warning=null;}),button('放弃修改并返回',finish));warning.append(buttons);body.prepend(warning);warning.querySelector('button').focus();};
  close.addEventListener('click',requestClose);root.addEventListener('cancel',e=>{e.preventDefault();requestClose();});root.showModal();
  return{root,body,actions,finish,requestClose,track(fn){capture=fn;original=fn();},setBusy(value){busy=value;for(const b of actions.querySelectorAll('button'))b.disabled=value;close.disabled=value;}};
 }
 window.RehabMedicalUI={E,button,field,link,card,notice,pairs,badge,dialog};
})();
