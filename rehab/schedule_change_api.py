"""Explicit impact confirmation. No execution, signature, charge or external delivery."""
from rehab.function_access import business_whitelist, business_functions
import json
from datetime import timedelta
from functools import wraps
import frappe
from frappe.utils import now_datetime,get_datetime,get_system_timezone
from frappe.exceptions import QueryDeadlockError,QueryTimeoutError
from rehab import scheduling_api as S,transfer_api as T,treatment_bookings as B
from rehab.schedule_change_rules import BOOKING,CHANGE,NOTICE,SOURCE,freeze,canonical,digest,mutation,change_action
from rehab.screening_api import atomic
from rehab.scheduling_writes import controlled_write
from rehab.protocol_api import request_key
PUBLIC_TASK=tuple(k for k in SOURCE if k not in ('native_appointment','native_appointment_unit','execution_schema','therapy_session'))

def schema():
 if any(not frappe.db.table_exists(dt) for dt in (BOOKING,CHANGE,NOTICE)):frappe.throw('预约影响确认结构尚未完成迁移。')

def booking_operator():
 from rehab import booking_console, charge_access, schedule_workbench_api
 from rehab.role_catalog import BOOKING as registration
 if registration not in charge_access.roles() or not booking_console.can_book():return False
 schedule_workbench_api.access()
 return True

def can_read(task):
 return T.basic(task) or (booking_operator() and T.readable_sources(task,frappe.session.user))

def can_manage():
 from rehab.medical_staff import lead_calendar_only
 return S._planner() and not lead_calendar_only()

def source(name):
 schema();t=S._read(name)
 if not can_read(t):S._deny('当前账号无权读取预约变更所需的患者、任务或医嘱来源。')
 o=S._order(t.rehab_order)
 if (t.patient,t.company,t.therapy_type)!=(o.patient,o.company,o.therapy_type):T.deny()
 return t,o

def booking_view(doc,following=None):
 value=json.loads(doc.source_json)
 return dict(name=doc.name,previous_booking=doc.previous_booking,action=doc.action,state=following.action if following else doc.action,recorded_at=str(doc.recorded_at),actor_name=T.person(doc.actor),plan={**{k:value.get(k) for k in ('starts_at','ends_at','room','equipment','therapy_team')},'assigned_name':T.person(value.get('assigned_to'))})

@business_whitelist(methods=['POST'])
def get_options(name):
 t,o=source(name)
 from rehab.treatment_workstation_api import linked_episodes
 from rehab.treatment_hold_rules import order_encounter
 episodes=linked_episodes(o.name,t.patient,order_encounter(o),booking_task=t if not T.staff() else None)
 manage=can_manage()
 values=S.get_planning_options(o.name) if manage and t.status in ('Scheduled','Accepted','Cancelled') and o.status in ('Pending Review','Awaiting Signature','Authorized') else None
 bookings=B.history(t)
 return dict(task={**freeze(t,PUBLIC_TASK),'patient_name':t.patient_name,'assigned_name':T.person(t.assigned_to)},episodes=episodes,encounter=order_encounter(o),planning=values,
  can_manage=manage,bookings=[booking_view(d,bookings[i+1] if i+1<len(bookings) else None) for i,d in enumerate(bookings)],timezone=get_system_timezone(),external_delivery='NotConfigured')

def targets(task,order):
 result=[];seen=set()
 for user,role in [(task.assigned_to,'负责治疗师'),(task.scheduled_by,'排程登记人'),(order.requested_by,'主管医师'),(order.clinical_reviewer,'临床复核医师'),*[(r.therapist,'协作治疗师') for r in task.get('rehab_collaborators') or []]]:
  if not user or user in seen:continue
  seen.add(user)
  if T.basic(task,user) and S.task_permission(task,'read',user=user):result.append(dict(user=user,name=T.person(user),role=role))
 return result

def credentials(task,lock=False):
 from rehab.patient_service_rules import CODE,CHECKIN
 from rehab.kiosk_rules import PASS
 result={}
 for dt,field,status in ((CODE,'treatment_task','Issued'),(PASS,'treatment_task','Issued'),(CHECKIN,'treatment_task','Confirmed')):
  rows=frappe.db.sql(f'select name,modified,status from `tab{dt}` where {field}=%s and patient=%s and company=%s and status=%s order by name limit 1001'+(' for update' if lock else ' lock in share mode'),(task.name,task.patient,task.company,status),as_dict=True)
  if len(rows)>1000:frappe.throw('预约有效凭据过多，不能截断后继续处理。')
  result[dt]=[dict(name=r.name,modified=str(r.modified),status=r.status) for r in rows]
 if task.get('rehab_group_session'):
  bookings=B.history(task,lock)
  current=bookings[-1].name if bookings else '__none__'
  result['Rehab Group Arrival']=[dict(name=r.name,modified=str(r.modified),booking=r.booking,arrived_at=str(r.arrived_at)) for r in frappe.db.sql('select name,modified,booking,arrived_at from `tabRehab Group Arrival` where treatment_task=%s and group_session=%s and booking=%s order by name'+(' for update' if lock else ' lock in share mode'),(task.name,task.rehab_group_session,current),as_dict=True)]
 return result

def invalidate(task,reason):
 from rehab.kiosk_actions import stop_pending
 from rehab.patient_service_rules import CHECKIN
 from rehab.patient_service_api import save,event
 stop_pending(task.patient,task.company,task.name,reason=reason)
 rows=credentials(task,True)[CHECKIN]
 for row in rows:
  doc=frappe.get_doc(CHECKIN,row['name'],for_update=True)
  doc.update(dict(status='Voided',service_key=None,voided_by=frappe.session.user,voided_at=now_datetime(),void_reason=reason))
  save(doc);event(doc,'Arrival invalidated after booking change',reason)

def values(action,name,expected_modified,episode,starts_at=None,ends_at=None,room=None,equipment=None,therapy_team=None,next_step=None,followup_of=None,assigned_to=None,collaborators=None,equipment_list=None,booking_mode=None):
 action=T.checked(change_action,action,next_step)
 result=dict(action=action,name=T.text(name,'原治疗任务',140),expected_modified=str(get_datetime(expected_modified)),episode=T.text(episode,'康复疗程',140),
  starts_at=str(get_datetime(starts_at)) if starts_at else None,ends_at=str(get_datetime(ends_at)) if ends_at else None,room=room or None,equipment=equipment or None,therapy_team=therapy_team or None,next_step=next_step or None,followup_of=followup_of or None)
 from rehab.therapy_resources import checked
 from rehab.therapy_resource_rules import identifiers
 if collaborators is not None:result['collaborators']=checked(identifiers,collaborators,'协作治疗师')
 if equipment_list is not None:result['equipment_list']=checked(identifiers,equipment_list,'治疗设备')
 if booking_mode is not None:result['booking_mode']=booking_mode
 if assigned_to is not None:result['assigned_to']=T.text(assigned_to,'拟执行人',140)
 return result

def _reschedule_changed(task, order, proposal, team):
 # Compare what scheduling_api.reschedule actually persists, before resetting acceptance.
 if any(get_datetime(proposal[k]) != get_datetime(task.get(k)) for k in ('starts_at','ends_at')):
  return True
 if any((proposal[k] or None) != (task.get(k) or None) for k in ('room','equipment')):
  return True
 if (team or None) != (task.get('therapy_team') or None):
  return True
 # Historical single-device tasks do not write a resource plan on reschedule.
 if not task.get('rehab_resource_snapshot'):
  return False
 from rehab.therapy_resources import checked, devices, slot_selection
 from rehab.therapy_resource_rules import identifiers
 _,staff,names,mode=slot_selection(order,task.assigned_to,proposal['equipment'],exclude=task.name,
  collaborators=proposal.get('collaborators'),equipment_list=proposal.get('equipment_list'),
  booking_mode=proposal.get('booking_mode'))
 previous=checked(identifiers,[row.therapist for row in task.get('rehab_collaborators') or []],'协作治疗师')
 return (staff,names,mode) != (previous,devices(task),task.get('rehab_booking_mode') or 'Advance')

def prepare(v):
 t,o=source(v['name'])
 if not can_manage():S._deny()
 if v['action']!='Replan' and v.get('assigned_to') and v['assigned_to']!=t.assigned_to:frappe.throw('原任务更换执行人须走本人接收的转派流程。')
 if v['action']=='Replan' and v.get('assigned_to') and v['assigned_to']!=t.assigned_to:
  S._order(o.name,lock=True);S._lock_people(t.patient,[t.assigned_to,v['assigned_to']])
 t,o=S._locked_task(t.name,v['expected_modified'])
 from rehab.onsite_api import _scope
 t,o,parent,scope=_scope(t.name,v['episode'],expected_modified=v['expected_modified'],lock=True,booking_task=t if not T.staff() else None)
 follow=None
 if v['action']=='Replan':
  if not v['followup_of']:frappe.throw('重新排程须明确原取消记录。')
  follow=B.checked(frappe.get_doc(CHANGE,v['followup_of'],for_update=True))
  if (follow.action,follow.next_step,follow.treatment_task,follow.episode,follow.patient,follow.company)!=( 'Cancel','Replan',t.name,parent.name,t.patient,t.company) or t.status!='Cancelled':frappe.throw('原取消记录或后续去向不支持重新排程。')
  if frappe.db.exists(CHANGE,{'followup_of':follow.name}):frappe.throw('该取消记录已有后续新预约，请查看原结果。')
 elif v['followup_of']:frappe.throw('本次处理不能混入其他取消记录。')
 from rehab.prescription_policy import assert_unrecorded
 from rehab.care_api import assert_task_change_allowed
 assert_unrecorded(t);assert_task_change_allowed(t,'cancel' if v['action'] in ('Cancel','Replan') else 'reschedule')
 if t.get('native_appointment'):frappe.throw('该任务关联原生预约，须协调原预约与服务单元；不能仅改变康复侧安排。')
 if v['action']!='Replan':S._rule(S.transition,t.status,'cancel' if v['action']=='Cancel' else 'reschedule',manager=True)
 rows=B.history(t,True);notices=targets(t,o)
 value=dict(actor=frappe.session.user,task=freeze(t,SOURCE),order=freeze(o,T.ORDER_FIELDS),episode=freeze(parent,('name','modified','patient','company','encounter_key','status')),
  episode_scope=json.loads(json.dumps(scope,default=str)),booking=rows[-1].name if rows else None,credentials=credentials(t,True),targets=notices,proposal=v)
 if v['action']!='Cancel':
  assigned=v.get('assigned_to') or t.assigned_to
  if v['action']=='Replan':
   from rehab.treatment_hold_api import assert_allowed
   assert_allowed(o,assigned,t.name)
  S._order(o.name,planning=True)
  if parent.status in ('Ended','Closed'):frappe.throw('已结束疗程不能创建新的预约安排。')
  S._planning_payload(o.name,assigned,v['starts_at'],v['ends_at'],v['room'],v['equipment'],'',1)
  team=v['therapy_team']
  if v['action']=='Reschedule':
   if team is None:team=t.get('therapy_team')
   if not _reschedule_changed(t,o,v,team):frappe.throw('新安排与原预约相同，请先调整时间或资源。')
  S._slot(o,assigned,v['starts_at'],v['ends_at'],v['room'],v['equipment'],exclude=t.name if v['action']=='Reschedule' else None,therapy_team=team,collaborators=v.get('collaborators'),equipment_list=v.get('equipment_list'),booking_mode=v.get('booking_mode'))
 return t,o,parent,value

@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def preview(action,name,expected_modified,episode,starts_at=None,ends_at=None,room=None,equipment=None,therapy_team=None,next_step=None,followup_of=None,assigned_to=None,collaborators=None,equipment_list=None,booking_mode=None):
 v=values(action,name,expected_modified,episode,starts_at,ends_at,room,equipment,therapy_team,next_step,followup_of,assigned_to,collaborators,equipment_list,booking_mode);t,o,p,s=prepare(v)
 return dict(preview_token=digest(s),source_task=t.name,patient=t.patient,episode=p.name,encounter=p.encounter_key,targets=s['targets'],
  impacts=[dict(object='原预约',current=s['booking'] or '既有任务计划',handling='保留旧版本及原执行责任'),dict(object='签到与到诊凭据',current='仅核对本任务范围',handling='旧凭据留痕终止，历史保留；新安排重新签到'),dict(object='其他预约与原医嘱',current='范围外',handling='继续保留，未停止医嘱或登记实际未完成'),dict(object='治疗与收费',current='本次无执行事实',handling='本操作不生成实际执行、签章或收费')],
  external_notifications_sent=False,clinical_execution_authorized=False,billing_created=False)

def read_change(name):
 staff=T.staff()
 if not (staff or booking_operator()):T.deny()
 schema();d=B.checked(frappe.get_doc(CHANGE,T.text(name,'预约变更',140)));t,o=source(d.treatment_task)
 if not staff and d.actor!=frappe.session.user:T.deny()
 if (d.patient,d.company,d.rehab_order)!=(t.patient,t.company,t.rehab_order):T.deny()
 if d.result_task!=t.name:
  result,other=source(d.result_task)
  if (result.patient,result.company,result.rehab_order)!=(t.patient,t.company,t.rehab_order):T.deny()
 if not (S.task_permission(t,'read') and (S._planner() or 'Rehab Auditor' in business_functions() or d.actor==frappe.session.user or frappe.db.exists(NOTICE,{'schedule_change':d.name,'recipient':frappe.session.user}))):T.deny()
 return d,t,o

@business_whitelist(methods=['POST'])
def get_state(name):
 d,t,o=read_change(name);out=json.loads(d.outcome_json)
 for key in ('before','after'):out[key]={**{k:v for k,v in out[key].items() if k in PUBLIC_TASK},'assigned_name':T.person(out[key].get('assigned_to'))}
 notices=frappe.get_all(NOTICE,filters={'schedule_change':d.name},fields=['recipient','role_label','queued_at'],order_by='creation,name',limit_page_length=101)
 if len(notices)>100:frappe.throw('通知记录超出完整展示范围。')
 follow=frappe.db.get_value(CHANGE,{'followup_of':d.name},'name');has_followup=bool(follow)
 if follow:
  messages=list(frappe.local.message_log or [])
  try:read_change(follow)
  except frappe.PermissionError:follow=None
  finally:frappe.local.message_log=messages
 return dict(name=d.name,action=d.action,reason=d.reason,next_step=d.next_step,notice_text=d.notice_text,patient=t.patient,patient_name=t.patient_name,episode=d.episode,encounter=d.encounter_key,
  actor_name=T.person(d.actor),recorded_at=str(d.creation),task=d.treatment_task,result_task=d.result_task,before_booking=d.before_booking,after_booking=d.after_booking,
  outcome=out,notices=[dict(name=T.person(n.recipient),role=n.role_label,queued_at=str(n.queued_at)) for n in notices],followup=follow,
  followup_restricted=has_followup and not follow,can_replan=S._planner() and d.action=='Cancel' and d.next_step=='Replan' and not has_followup,external_notifications_sent=False,billing_created=False)

def request_payload(v,preview_token,reason,notice_text,acknowledged,targets_confirmed):
 if acknowledged not in (1,'1',True) or targets_confirmed not in (1,'1',True):frappe.throw('请先核对实际影响范围及本次通知对象。')
 return dict(values=v,preview_token=T.text(preview_token,'影响预览摘要',140),reason=T.text(reason,'实际变更原因',2000),notice_text=T.text(notice_text or '','通知说明',2000) if notice_text else '')

def recover_payload(key,payload):
 rows=frappe.db.sql(f'select name,request_digest from `tab{CHANGE}` where request_key=%s',(key,),as_dict=True)
 if not rows:return None
 if rows[0].request_digest!=digest(payload):frappe.throw('请求编号已用于不同变更内容，请核对原结果。')
 d,t,o=read_change(rows[0].name)
 if d.actor!=frappe.session.user:T.deny()
 return dict(change=d.name,task=d.result_task,action=d.action,recovered=True,billing_created=False)

def safe_receipt(fn):
 @wraps(fn)
 def wrapper(*a,**kw):
  from inspect import signature
  own=not frappe.db.transaction_writes
  try:return fn(*a,**kw)
  except (QueryDeadlockError,QueryTimeoutError,frappe.TimestampMismatchError) as error:
   if not own and isinstance(error,frappe.TimestampMismatchError):raise
   frappe.db.rollback()
   if own:
    bound=signature(fn).bind(*a,**kw);bound.apply_defaults();args=bound.arguments
    # Rebuild the full request, including explicit empty resource lists, for digest matching.
    v=values(**{key:args[key] for key in signature(values).parameters})
    p=request_payload(v,args['preview_token'],args['reason'],args['notice_text'],args['acknowledged'],args['targets_confirmed'])
    r=recover_payload(request_key('schedule-change',args['request_id']),p)
    if r:return r
   if isinstance(error,frappe.TimestampMismatchError):raise
   frappe.local.response['rehab_keep_request']=True;frappe.throw('预约来源正在更新，本次整笔回滚。请查询原结果或使用同一请求编号重试。')
 return wrapper

@business_whitelist(methods=['POST'])
@atomic
@safe_receipt
def confirm(action,name,expected_modified,episode,preview_token,reason,request_id,notice_text='',acknowledged=0,targets_confirmed=0,starts_at=None,ends_at=None,room=None,equipment=None,therapy_team=None,next_step=None,followup_of=None,assigned_to=None,collaborators=None,equipment_list=None,booking_mode=None):
 if not (T.staff() or booking_operator()):T.deny()
 v=values(action,name,expected_modified,episode,starts_at,ends_at,room,equipment,therapy_team,next_step,followup_of,assigned_to,collaborators,equipment_list,booking_mode);payload=request_payload(v,preview_token,reason,notice_text,acknowledged,targets_confirmed);key=request_key('schedule-change',request_id)
 old=recover_payload(key,payload)
 if old:return old
 t,o,parent,s=prepare(v)
 old=recover_payload(key,payload)
 if old:return old
 if digest(s)!=preview_token:frappe.throw('原预约、签到凭据、通知对象或影响范围已变化，请重新核对。',frappe.TimestampMismatchError)
 before=B.history(t,True)
 if not before:before=[B.append(t,'Adopted')]
 before_booking=before[-1].name
 if action=='Cancel':
  with mutation(frappe.session.user,t.name,'cancel'):result=S.change_task(t.name,'cancel',str(t.modified),payload['reason'])
 elif action=='Reschedule':
  with mutation(frappe.session.user,t.name,'reschedule'):result=S.reschedule(t.name,str(t.modified),v['starts_at'],v['ends_at'],v['room'],v['equipment'],payload['reason'],1,v['therapy_team'],collaborators=v.get('collaborators'),equipment_list=v.get('equipment_list'),booking_mode=v.get('booking_mode'))
 else:
  result=S.schedule(o.name,v.get('assigned_to') or t.assigned_to,v['starts_at'],v['ends_at'],v['room'],v['equipment'],notes='原取消预约 '+v['followup_of']+'：'+payload['reason'],request_id=request_id,risk_acknowledged=1,therapy_team=v['therapy_team'],collaborators=v.get('collaborators'),equipment_list=v.get('equipment_list'),booking_mode=v.get('booking_mode'))
 new=frappe.get_doc(S.TASK,result['task']['name']);after=B.history(new,True)
 if not after:frappe.throw('未生成本次预约版本，不能提交不完整结果。')
 outcome=dict(before=freeze(t,SOURCE),after=freeze(new,SOURCE),external_delivery='NotConfigured',queue='OldCredentialsInvalidated' if action!='Replan' else 'NewBookingRequiresArrival',order_stopped=False,execution_created=False,billing_created=False)
 d=B.save(frappe.get_doc(dict(doctype=CHANGE,treatment_task=t.name,result_task=new.name,patient=t.patient,company=t.company,rehab_order=o.name,episode=parent.name,encounter_key=parent.encounter_key,actor=frappe.session.user,action=action,reason=payload['reason'],next_step=v['next_step'],notice_text=payload['notice_text'],before_booking=before_booking,after_booking=after[-1].name,followup_of=v['followup_of'],source_json=canonical(s),source_digest=digest(s),outcome_json=canonical(outcome),request_key=key,request_digest=digest(payload))))
 for target in s['targets']:B.save(frappe.get_doc(dict(doctype=NOTICE,schedule_change=d.name,recipient=target['user'],actor=frappe.session.user,role_label=target['role'],queued_at=now_datetime(),notice_key=digest([d.name,target['user']]))))
 return dict(change=d.name,task=new.name,action=action,recovered=False,billing_created=False)

@business_whitelist(methods=['POST'])
def recover(request_id):
 if not (T.staff() or booking_operator()):T.deny()
 schema();key=request_key('schedule-change',request_id);row=frappe.db.get_value(CHANGE,{'request_key':key},'name')
 if not row:return dict(found=False)
 d,_,_=read_change(row)
 if d.actor!=frappe.session.user:T.deny()
 return dict(found=True,change=d.name,task=d.result_task,action=d.action)

@business_whitelist(methods=['POST'])
def get_queue(page=1,patient=None):
 if not T.staff():T.deny()
 schema();page=S._rule(S.integer,page,'页码')
 if page<1:frappe.throw('页码无效。')
 from rehab.assessment_api import _query_for
 query=f'treatment_task in ({_query_for(S.TASK,frappe.session.user)})';args=[]
 if patient:
  if not T._visible_link('Patient',patient):T.deny()
  query+=' and patient=%s';args.append(patient)
 rows=frappe.db.sql(f'select name from `tab{CHANGE}` where {query} order by creation desc,name desc limit 2001',tuple(args),as_dict=True)
 if len(rows)>2000:frappe.throw('预约变更范围过大，请按患者或日期缩小后核对。')
 result=[]
 for row in rows:
  messages=list(frappe.local.message_log or [])
  try:
   d,t,o=read_change(row.name);follow=frappe.db.get_value(CHANGE,{'followup_of':d.name},'name')
   result.append(dict(name=d.name,task=t.name,patient_name=t.patient_name,action=d.action,actor_name=T.person(d.actor),recorded_at=str(d.creation),next_step=d.next_step,pending_replan=d.action=='Cancel' and d.next_step=='Replan' and not follow))
  except frappe.PermissionError:continue
  finally:frappe.local.message_log=messages
 return dict(rows=result[(page-1)*20:page*20],page=page,total=len(result),has_more=len(result)>page*20)

def inbox():
 if not T.staff():return dict(applicable=False,available=True,rows=[],count=0)
 if not frappe.db.table_exists(NOTICE):return dict(applicable=True,available=False,rows=[],count=0)
 rows=frappe.db.sql(f'select schedule_change from `tab{NOTICE}` where recipient=%s and queued_at>=%s order by creation desc,name desc limit 1001',(frappe.session.user,now_datetime()-timedelta(days=7)),as_dict=True)
 if len(rows)>1000:return dict(applicable=True,available=False,rows=[],count=0,reason='预约通知较多，请到交接与异常核对。')
 result=[]
 for row in rows:
  messages=list(frappe.local.message_log or [])
  try:
   d,t,o=read_change(row.schedule_change);result.append(dict(name=d.name,patient_name=t.patient_name,therapy_type=t.therapy_type,action=d.action,starts_at=str(d.creation),status='Recorded'))
  except frappe.PermissionError:continue
  finally:frappe.local.message_log=messages
 return dict(applicable=True,available=True,rows=result[:12],count=len(result),has_more=len(result)>12,reason='近7天已建立的站内预约变更记录；不表示外部消息送达。')

@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def insurance_context(action,name,expected_modified,episode,preview_token,reason,request_id,starts_at=None,ends_at=None,room=None,equipment=None,therapy_team=None,next_step=None,followup_of=None,assigned_to=None,collaborators=None,equipment_list=None,booking_mode=None):
 v=values(action,name,expected_modified,episode,starts_at,ends_at,room,equipment,therapy_team,next_step,followup_of,assigned_to,collaborators,equipment_list,booking_mode);t,o,p,s=prepare(v)
 if digest(s)!=preview_token:frappe.throw('影响范围已变化，请先重新预览。')
 reason=T.text(reason,'实际变更原因',2000)
 if action=='Cancel':return dict(active=False)
 proposal=dict(assigned_to=v.get('assigned_to') or t.assigned_to,starts_at=v['starts_at'],ends_at=v['ends_at'],room=v['room'],equipment=v['equipment'],therapy_team=v['therapy_team'],risk_acknowledged=1)
 if action=='Reschedule':proposal.update(expected_modified=str(t.modified),reason=reason)
 else:proposal.update(rehab_order=o.name,notes='原取消预约 '+v['followup_of']+'：'+reason,request_id=request_id)
 return dict(active=True,context=dict(doctype=S.TASK,name=t.name if action=='Reschedule' else None,action='reschedule' if action=='Reschedule' else 'schedule',values=proposal))
