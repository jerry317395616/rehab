/* Own-task inbox. Realtime messages contain no patient or task data. */
(()=>{'use strict';
 if(window.RehabTaskReminder)return;window.RehabTaskReminder=true;
 let dock,panel,body,summary,timer,sequence=0,busy=false,queued=false,visible=false;
 const labels={Initial:'初期',Interim:'中期',Final:'末期',Assigned:'待评估','In Progress':'评估中',Scheduled:'待接单',Accepted:'已接单'};
 const el=(tag,text='',cls='')=>{const n=document.createElement(tag);n.textContent=text;n.className=cls;return n;};
 function button(text,fn){const b=el('button',text);b.type='button';b.addEventListener('click',fn);return b;}
 function clear(){sequence++;body.replaceChildren();panel.hidden=true;dock.setAttribute('aria-expanded','false');summary.textContent='';}
 function route(){const r=frappe.get_route()||[],roles=frappe.user_roles||frappe.boot?.user?.roles||[];
  const allowed=frappe.session?.user==='Administrator'||roles.some(x=>/^Rehab (Manager|Physician|Clinical Reviewer|Therapist|Auditor|Nurse)$/.test(x));
  const next=allowed&&(location.pathname.startsWith('/desk/rehab/')||r.some(x=>String(x).startsWith('rehab-')));
  if(!next){visible=false;dock.hidden=true;clear();return;}dock.hidden=false;
  if(!visible){visible=true;refresh();}
 }
 function openTask(kind,row){clear();if(kind==='assessments'){frappe.route_options={patient:row.patient,task:row.name};frappe.set_route('rehab-assessments');}
  else frappe.set_route('rehab-schedule',row.name);}
 function render(data){body.replaceChildren();for(const [kind,title] of [['assessments','我的评估'],['treatments','我的治疗']]){
   const section=el('section','','rt-section'),group=data[kind];section.append(el('h3',title+' · '+(group.available?group.count:'未获授权')));
   if(!group.available)section.append(el('p','当前权限不足，无法读取此类任务。','rt-muted'));
   for(const row of group.rows){const item=el('article','','rt-item');item.append(el('strong',row.patient_name||'患者姓名不可用'),
     el('p',kind==='assessments'?`${labels[row.stage]||row.stage} · 到期 ${row.due_date} · ${labels[row.status]||row.status}`:`${row.therapy_type} · ${row.starts_at} · ${labels[row.status]||row.status}`,'rt-muted'),
     button('打开任务',()=>openTask(kind,row)));section.append(item);}
   if(group.available&&!group.rows.length)section.append(el('p','当前没有待处理任务。','rt-muted'));
   if(group.has_more)section.append(el('p','仅显示前 12 项，请打开对应工作台查看完整任务。','rt-muted'));
   body.append(section);
  }
  const unknown=[data.assessments,data.treatments].some(x=>!x.available),total=[data.assessments,data.treatments].reduce((a,x)=>a+(x.count||0),0);
  summary.textContent=`本人待处理 ${total} 项${unknown?'（部分未授权）':''} · ${data.as_of} · ${data.timezone}`;
  dock.textContent=unknown?'任务 · 部分未授权':`我的任务 ${total}`;
 }
 async function refresh(){if(!visible||document.hidden)return;if(busy){queued=true;return;}busy=true;const seq=++sequence;
  try{const r=await frappe.call({method:'rehab.task_reminder_api.get_my_tasks',type:'POST',args:{},freeze:false});
   if(seq===sequence&&visible&&r.message)render(r.message);
  }catch(_){if(seq===sequence&&visible){body.replaceChildren(el('p','暂时无法读取本人任务，请检查网络和权限后刷新。','rt-error'));summary.textContent='任务暂不可用';dock.textContent='我的任务 · 待刷新';}}
  finally{busy=false;if(queued){queued=false;refresh();}}
 }
 function start(){dock=button('我的任务',()=>{panel.hidden=!panel.hidden;dock.setAttribute('aria-expanded',String(!panel.hidden));if(!panel.hidden)refresh();});
  dock.className='rt-dock';dock.hidden=true;dock.setAttribute('aria-expanded','false');dock.setAttribute('aria-label','打开或收起我的康复任务');
  panel=el('aside','','rt-panel');panel.hidden=true;panel.setAttribute('aria-label','我的康复任务');const head=el('header','','rt-head');
  head.append(el('strong','我的康复任务'),button('刷新',refresh),button('关闭',()=>{panel.hidden=true;dock.setAttribute('aria-expanded','false');}));
  summary=el('p','','rt-muted');summary.setAttribute('aria-live','polite');body=el('div','','rt-body');panel.append(head,summary,body);document.body.append(dock,panel);
  panel.addEventListener('keydown',e=>{if(e.key==='Escape'){panel.hidden=true;dock.setAttribute('aria-expanded','false');dock.focus();}});
  frappe.require('/assets/rehab/css/task_reminder.css');frappe.router.on('change',route);frappe.realtime?.on('rehab_tasks_changed',()=>refresh());
  document.addEventListener('visibilitychange',()=>{if(!document.hidden&&visible)refresh();});
  const startTimer=()=>{if(!timer)timer=setInterval(()=>{if(visible&&!document.hidden)refresh();},60000);};
  window.addEventListener('pagehide',()=>{clearInterval(timer);timer=null;visible=false;clear();});
  window.addEventListener('pageshow',()=>{startTimer();route();});startTimer();route();
 }
 let tries=0;function wait(){if(window.frappe?.router&&frappe.session)start();else if(tries++<40)setTimeout(wait,250);}
 if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',wait,{once:true});else wait();
})();
