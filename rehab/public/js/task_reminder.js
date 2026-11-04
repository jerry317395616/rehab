/* Own-task and alert inbox. Realtime messages contain no patient or case data. */
(()=>{'use strict';
 if(window.RehabTaskReminder)return;window.RehabTaskReminder=true;
 let dock,panel,body,summary,timer,sequence=0,busy=false,queued=false,visible=false;
 const labels={Initial:'初期',Interim:'中期',Final:'末期',Assigned:'待评估','In Progress':'评估中',Scheduled:'待接单',Accepted:'已接单',Verified:'已核对',Mismatch:'核对不符','Pending Review':'待临床确认',Pending:'待随访'};
 const alertLabels={PreDischarge:'预出院',OrderReviewOverdue:'医嘱待确认超时',OrderSignatureOverdue:'医嘱待签章',ScreeningReviewOverdue:'早期筛查待复核',QualityCaseSourceStale:'质控病例来源需核对',QualityCaseReviewOverdue:'质控病例待审核',QualityReportReviewOverdue:'质控报表待审核',QualityResourceReviewOverdue:'质控资源待审核',QualityDatasetReviewOverdue:'质控数据集待审核',AssessmentOverdue:'评估逾期',TreatmentOverdue:'治疗逾期',NursingOverdue:'护理逾期',FollowupOverdue:'随访逾期',ClinicalDraftOverdue:'记录草稿超时',ClinicalAdverse:'治疗或护理不良事件',EvaluationAdverse:'疗程评估不良事件',FollowupAction:'随访需处置',Open:'待确认',Acknowledged:'已确认待处理',Urgent:'紧急',Normal:'普通'};
 const el=(tag,text='',cls='')=>{const n=document.createElement(tag);n.textContent=text;n.className=cls;return n;};
 function button(text,fn){const b=el('button',text);b.type='button';b.addEventListener('click',fn);return b;}
 function clear(){sequence++;body.replaceChildren();panel.hidden=true;dock.setAttribute('aria-expanded','false');summary.textContent='';}
 function route(){const r=frappe.get_route()||[],roles=frappe.user_roles||frappe.boot?.user?.roles||[];
  const allowed=frappe.session?.user==='Administrator'||roles.some(x=>/^Rehab (Manager|Physician|Clinical Reviewer|Therapist|Auditor|Nurse)$/.test(x));
  const next=allowed&&(location.pathname.startsWith('/desk/rehab/')||r.some(x=>String(x).startsWith('rehab-')));
  if(!next){visible=false;dock.hidden=true;clear();return;}dock.hidden=false;
  if(!visible){visible=true;refresh();}
 }
 function openTask(kind,row){clear();if(kind==='reviews')frappe.set_route('Form','Rehab Order',row.name);
  else if(kind==='assessments'){frappe.route_options={patient:row.patient,task:row.name};frappe.set_route('rehab-assessments');}
  else if(kind==='nursing')frappe.set_route('rehab-nursing','nursing-task',row.name);
  else if(kind==='schedule_changes')frappe.set_route('rehab-handoffs',row.name,'change-result');
  else if(kind==='transfers')frappe.set_route('rehab-handoffs',row.name,'transfer-receive');
  else if(kind==='followups')frappe.set_route('rehab-followups','task',row.name);
  else frappe.set_route('rehab-schedule',row.name);}
 function render(data,alerts,messages,screening,outpatient){body.replaceChildren();const box=el('section','','rt-section');box.append(el('h3','我的待处理预警 · '+(alerts?alerts.count:'暂不可用')),
   el('p','仅显示当前账号和来源权限范围内的预警。','rt-muted'));
  if(alerts){for(const row of alerts.alerts){const item=el('article','','rt-item');item.append(el('strong',alertLabels[row.kind]||'预警'),
    el('p',`${alertLabels[row.priority]||row.priority} · ${alertLabels[row.status]||row.status} · ${row.detected_at}`,'rt-muted'),
    button('查看预警',()=>{clear();frappe.set_route('rehab-alerts','alert',row.name);}));box.append(item);}
   if(!alerts.alerts.length)box.append(el('p','当前没有待处理预警。','rt-muted'));
   if(alerts.has_more)box.append(el('p','仅显示最近 12 项，请到预警中心查看完整记录。','rt-muted'));
  }else box.append(el('p','暂时无法读取本人预警，请核对网络和权限。','rt-error'));body.append(box);
  {const section=el('section','','rt-section');section.append(el('h3','我的待复核筛查通知 · '+(screening?screening.count:'暂不可用')),el('p','通知建立时规则匹配；当前来源和规则须进入详情重新核对。','rt-muted'));
   if(screening){for(const row of screening.cases){const item=el('article','','rt-item');item.append(el('strong','早期康复筛查'),el('p',`建立时间 ${row.creation}`,'rt-muted'),button('查看筛查',()=>{clear();frappe.set_route('rehab-screening','case',row.name);}));section.append(item);}if(!screening.cases.length)section.append(el('p','当前没有待复核筛查通知。','rt-muted'));if(screening.has_more)section.append(el('p','仅显示最近 12 项，请到筛查收件箱查看完整记录。','rt-muted'));}else section.append(el('p','暂时无法读取本人筛查通知，请核对网络和权限。','rt-error'));body.append(section);}
  {const section=el('section','','rt-section');section.append(el('h3','我的门诊筛查通知 · '+(outpatient?.available?outpatient.count:'暂不可用')),el('p','仅显示有权读取原始门诊资料的待复核通知。','rt-muted'));if(outpatient?.available){for(const row of outpatient.cases){const item=el('article','','rt-item');item.append(el('strong','当日门诊筛查'),el('p',`建立时间 ${row.creation}`,'rt-muted'),button('查看筛查',()=>{clear();frappe.set_route('rehab-screening','outpatient-case',row.name);}));section.append(item);}if(!outpatient.cases.length)section.append(el('p','当前没有待复核门诊筛查。','rt-muted'));if(outpatient.has_more)section.append(el('p','仅显示最近 12 项，请到门诊筛查收件箱查看。','rt-muted'));}else section.append(el('p',outpatient?.reason||'暂时无法读取门诊筛查通知。','rt-error'));body.append(section);}
  if(messages?.applicable!==false){const section=el('section','','rt-section');section.append(el('h3','近24小时本人收到的患者留言 · '+(messages?messages.count:'暂不可用')),el('p','来信数量不是未读数量；请进入完整对话核对。','rt-muted'));
   if(messages){for(const row of messages.messages){const item=el('article','','rt-item');item.append(el('strong',row.patient_name||'患者姓名不可用'),el('p',`${row.company} · ${row.sent_at}`,'rt-muted'),button('查看团队留言',()=>{clear();frappe.route_options={...(frappe.route_options||{}),rehab_patient_company:row.company};frappe.set_route('rehab-patient-services','thread',row.access);}));section.append(item);}if(!messages.messages.length)section.append(el('p','近期没有本人收到的患者留言。','rt-muted'));if(messages.has_more)section.append(el('p','仅显示最近5条，请进入患者服务查看完整记录。','rt-muted'));}else section.append(el('p','暂时无法读取本人患者留言，请核对网络和权限。','rt-error'));body.append(section);}
  if(!data){body.append(el('p','暂时无法读取本人任务，请核对网络和权限。','rt-error'));summary.textContent='部分信息暂不可用';dock.textContent='任务与预警 · 待刷新';return;}
  for(const [kind,title] of [['schedule_changes','近7天预约变更通知'],['transfers','我的转派交接'],['reviews','我的临床确认'],['assessments','我的评估'],['treatments','我的治疗'],['nursing','我的护理'],['followups','我的随访']]){
   const section=el('section','','rt-section'),group=data[kind];if(!group||group.applicable===false)continue;section.append(el('h3',title+' · '+(group.available?group.count:'不可用')));
   if(!group.available)section.append(el('p',group.reason||'当前无法读取此类任务。','rt-muted'));
   for(const row of group.rows){const item=el('article','','rt-item');item.append(el('strong',row.patient_name||'患者姓名不可用'),
     el('p',kind==='schedule_changes'?`${{Reschedule:'已改约',Cancel:'已取消',Replan:'已重新安排'}[row.action]||row.action} · ${row.starts_at} · 站内记录，外部送达待核对`:kind==='transfers'?`${row.inbox_role==='TeamLead'?'组长待跟进 · ':''}${row.handoff_status==='Rejected'?'接收人已拒绝，待跟进':'待本人接收或跟进'} · ${row.from_name} → ${row.receiver_name}`:kind==='reviews'?`${row.therapy_type} · 提交 ${row.submitted_at||'时间不可用'} · 待临床确认`:kind==='followups'?`${row.node_label} · 随访日期 ${row.due_on} · ${row.source_valid?'待随访':'出院来源待核对'}`:kind==='assessments'?`${labels[row.stage]||row.stage} · 到期 ${row.due_date} · ${labels[row.status]||row.status}`:kind==='nursing'?`${row.therapy_type} · ${row.due_at} · ${labels[row.status]||row.status} · ${row.requires_execution?'需实际护理':'仅需核对'}`:`${row.therapy_type} · ${row.starts_at} · ${labels[row.status]||row.status}`,'rt-muted'),
     button('打开任务',()=>openTask(kind,row)));section.append(item);}
   if(group.available&&!group.rows.length)section.append(el('p','当前没有待处理任务。','rt-muted'));
   if(group.has_more)section.append(el('p','仅显示前 12 项，请打开对应工作台查看完整任务。','rt-muted'));
   body.append(section);
  }
  const groups=[data.schedule_changes,data.transfers,data.reviews,data.assessments,data.treatments,data.nursing,data.followups].filter(x=>x&&x.applicable!==false),unknown=groups.some(x=>!x.available),total=groups.reduce((a,x)=>a+(x.count||0),0);
  summary.textContent=`本人任务与近期预约通知 ${total} 项${unknown?'（部分不可用）':''} · ${data.as_of} · ${data.timezone}`;
  dock.textContent=`任务 ${unknown?'—':total} · 预警 ${alerts?alerts.count:'—'} · 筛查 ${screening?screening.count:'—'}${messages?.applicable===false?'':` · 近24小时来信 ${messages?messages.count:'—'}`}`;
 }
 async function refresh(){if(!visible||document.hidden)return;if(busy){queued=true;return;}busy=true;const seq=++sequence;
  try{const [tasks,alerts,messages,screening,outpatient]=await Promise.allSettled(['rehab.task_reminder_api.get_my_tasks','rehab.alert_api.get_my_attention','rehab.patient_portal_api.get_received_summary','rehab.screening_api.get_my_attention','rehab.screening_outpatient_api.get_my_attention'].map(method=>frappe.call({method,type:'POST',args:{},freeze:false})));
   if(seq===sequence&&visible)render(tasks.status==='fulfilled'?tasks.value.message:null,alerts.status==='fulfilled'?alerts.value.message:null,messages.status==='fulfilled'?messages.value.message:null,screening.status==='fulfilled'?screening.value.message:null,outpatient.status==='fulfilled'?outpatient.value.message:null);
  }catch(_){if(seq===sequence&&visible){body.replaceChildren(el('p','暂时无法读取本人信息，请检查网络和权限后刷新。','rt-error'));summary.textContent='任务与预警暂不可用';dock.textContent='任务与预警 · 待刷新';}}
  finally{busy=false;if(queued){queued=false;refresh();}}
 }
 function start(){dock=button('任务与预警',()=>{panel.hidden=!panel.hidden;dock.setAttribute('aria-expanded',String(!panel.hidden));if(!panel.hidden)refresh();});
  dock.className='rt-dock';dock.hidden=true;dock.setAttribute('aria-expanded','false');dock.setAttribute('aria-label','打开或收起我的康复任务与预警');
  panel=el('aside','','rt-panel');panel.hidden=true;panel.setAttribute('aria-label','我的康复任务与预警');const head=el('header','','rt-head');
  head.append(el('strong','我的康复任务与预警'),button('刷新',refresh),button('关闭',()=>{panel.hidden=true;dock.setAttribute('aria-expanded','false');}));
  summary=el('p','','rt-muted');summary.setAttribute('aria-live','polite');body=el('div','','rt-body');panel.append(head,summary,body);document.body.append(dock,panel);
  panel.addEventListener('keydown',e=>{if(e.key==='Escape'){panel.hidden=true;dock.setAttribute('aria-expanded','false');dock.focus();}});
  frappe.require('/assets/rehab/css/task_reminder.css');frappe.router.on('change',route);frappe.realtime?.on('rehab_tasks_changed',()=>refresh());frappe.realtime?.on('rehab_outpatient_screening_changed',()=>refresh());frappe.realtime?.on('rehab_order_changed',()=>refresh());frappe.realtime?.on('rehab_alert_inbox_changed',()=>refresh());frappe.realtime?.on('rehab_patient_message_changed',()=>refresh());
  document.addEventListener('visibilitychange',()=>{if(!document.hidden&&visible)refresh();});
  const startTimer=()=>{if(!timer)timer=setInterval(()=>{if(visible&&!document.hidden)refresh();},60000);};
  window.addEventListener('pagehide',()=>{clearInterval(timer);timer=null;visible=false;clear();});
  window.addEventListener('pageshow',()=>{startTimer();route();});startTimer();route();
 }
 let tries=0;function wait(){if(window.frappe?.router&&frappe.session)start();else if(tries++<40)setTimeout(wait,250);}
 if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',wait,{once:true});else wait();
})();
