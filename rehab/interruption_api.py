"""Scoped interruption handoff, physician review and separately scheduled makeup.

This app owns every row. No review creates CA proof, billable completion, or an
HIS receipt. Original treatment times, owner and amount are never rewritten.
"""
from rehab.function_access import business_whitelist, business_functions
import json
import frappe
from frappe.utils import now_datetime,get_datetime,get_system_timezone
from rehab import execution_api as execution,scheduling_api as scheduling
from rehab.assessment_api import _visible_link
from rehab.protocol_permissions import fields_allowed
from rehab.knowledge_permissions import staff
from rehab.protocol_api import request_key
from rehab.screening_api import atomic
from rehab.scheduling_writes import controlled_write
from rehab.interruption_rules import HANDOFF,EVENT,DECISIONS,operation,facts_digest,required_text,matches,reviewed
from rehab.onsite_rules import canonical,digest

MAX=2000
SOURCE_FIELDS={'patient','company','rehab_order','assigned_to','scheduled_by','starts_at','ends_at','status','therapy_type','department','patient_name'}
ORDER_FIELDS={'patient','company','patient_encounter','inpatient_record','care_setting','requested_by','clinical_reviewer','therapy_type'}

def deny():frappe.throw('当前账号无权读取或处理该中断交接及其原始临床来源。',frappe.PermissionError)
def checked(fn,*args):
    try:return fn(*args)
    except ValueError as error:frappe.throw(str(error))
def text(value,label,maximum=4000):return checked(required_text,value,label,maximum)
def save(doc):
    with operation(doc.doctype):doc.insert(ignore_permissions=True)
    return doc

def base(task,order,user=None):
    user=user or frappe.session.user
    return bool(staff(user) and order and task.patient==order.patient and task.company==order.company and
        fields_allowed(scheduling.TASK,SOURCE_FIELDS,user) and fields_allowed('Rehab Order',ORDER_FIELDS,user) and
        _visible_link('Patient',task.patient,user) and _visible_link('Company',task.company,user) and
        _visible_link('Rehab Order',order.name,user))

def by_execution(run,lock=False):
    names=frappe.db.sql(f'select name from `tab{HANDOFF}` where execution=%s'+(' for update' if lock else ''),(run.name,),as_dict=True)
    if len(names)>1:frappe.throw('同一执行存在多份中断交接，请核对来源。')
    return frappe.get_doc(HANDOFF,names[0].name,for_update=lock) if names else None

def source(name,lock=False):
    if not staff():deny()
    name=text(name,'治疗任务',140)
    task=frappe.get_doc(scheduling.TASK,name)
    order=frappe.get_doc('Rehab Order',task.rehab_order)
    if not base(task,order):deny()
    if lock:
        order=frappe.get_doc('Rehab Order',order.name,for_update=True)
        scheduling._lock_people(task.patient,[task.assigned_to])
        task=frappe.get_doc(scheduling.TASK,name,for_update=True)
        if task.rehab_order!=order.name or not base(task,order):deny()
    run=execution.by_task(task,lock)
    if not run or run.status not in ('Running','Interrupted') or run.actor!=task.assigned_to or any(run.get(k)!=task.get(k) for k in ('patient','company','rehab_order')):
        frappe.throw('本入口仅处理原任务的进行中或已中断实际执行。')
    from rehab.execution_history import checked as checked_history
    from rehab.execution_history_rules import run_period
    checked_history(run_period,task.as_dict(),run.as_dict(),now_datetime())
    handoff=by_execution(run,lock)
    participant=bool(handoff and handoff.receiver==frappe.session.user)
    doctor=can_review(order)
    if not (scheduling.task_permission(task,'read') or participant or doctor):deny()
    if handoff and not matches(handoff,run):frappe.throw('交接与原中断执行的患者、就诊、疗程或事实摘要不一致，请核对原始记录。')
    from rehab.treatment_hold_rules import order_encounter
    if run.encounter_key!=order_encounter(order):frappe.throw('原中断执行与医嘱就诊不一致，不能跨次就诊处理。')
    return task,order,run,handoff

def can_review(order,user=None):
    user=user or frappe.session.user
    return bool(staff(user) and {'Rehab Physician','Rehab Clinical Reviewer'}.intersection(business_functions(user)) and
        user in (order.requested_by,order.clinical_reviewer))

def events(handoff,lock=False):
    if not handoff:return []
    names=frappe.db.sql(f'select name from `tab{EVENT}` where handoff=%s order by creation,name limit {MAX+1}'+(' for update' if lock else ''),(handoff.name,),as_dict=True)
    if len(names)>MAX:frappe.throw('交接处理历史过多，请联系管理员核对，不能截断后操作。')
    return [frappe.get_doc(EVENT,row.name,for_update=lock) for row in names]

def last_review(rows):return next((row for row in reversed(rows) if row.action=='Review'),None)
def makeup(rows):return next((row for row in rows if row.action=='Makeup'),None)
def receiver_ok(task,order,user):
    return bool(base(task,order,user) and {'Rehab Physician','Rehab Clinical Reviewer','Rehab Nurse'}.intersection(business_functions(user)))


def responsible_receivers(task, order):
    candidates = {order.requested_by, order.clinical_reviewer}
    candidates.update(frappe.get_all(
        'Rehab Nursing Task', filters={'treatment_task': task.name},
        pluck='assigned_to', distinct=True, limit_page_length=101,
    ))
    candidates.discard(None)
    candidates.discard('')
    if len(candidates) > 100:
        frappe.throw('负责医护接收人过多，请先核对任务委派。')
    return candidates


def own(task,run):return bool(run.actor==frappe.session.user and task.assigned_to==frappe.session.user and 'Rehab Therapist' in business_functions())

def public_handoff(handoff):
    if not handoff:return None
    value={key:handoff.get(key) for key in ('name','execution','treatment_task','patient','company','rehab_order','episode','encounter_key','actor','receiver','reason','handling','recorded_at')}
    value.update(actor_name=execution.workstation.staff_name(handoff.actor),receiver_name=execution.workstation.staff_name(handoff.receiver))
    return value

def public_event(row):
    value={key:row.get(key) for key in ('name','action','actor','event_time','decision','content','review_event','related_task')}
    value['actor_name']=execution.workstation.staff_name(row.actor)
    return value

@business_whitelist(methods=['POST'])
def get_state(name):
    return _state(*source(name))


def _state(task, order, run, handoff):
    rows=events(handoff);review=last_review(rows);followup=makeup(rows)
    received=any(row.action=='Received' for row in rows)
    receivers=[]
    if own(task,run) and not handoff:
        receivers=[dict(value=user,label=execution.workstation.staff_name(user))
                   for user in sorted(responsible_receivers(task, order)) if receiver_ok(task,order,user)]
    return dict(task={key:task.get(key) for key in ('name','patient','patient_name','company','therapy_type','status','assigned_to')},
        execution=execution.public(run),handoff=public_handoff(handoff),events=[public_event(row) for row in rows],
        review=public_event(review) if review else None,receivers=receivers,units=execution.UNITS,time_zone=get_system_timezone(),
        can_register=bool(own(task,run) and not handoff),can_receive=bool(handoff and not received and handoff.receiver==frappe.session.user and receiver_ok(task,order,frappe.session.user)),
        can_review=bool(handoff and can_review(order) and not followup),can_manage=bool(handoff and scheduling._planner() and scheduling.task_permission(task,'read')),
        can_makeup=bool(handoff and scheduling._planner() and scheduling.task_permission(task,'read') and reviewed(handoff,run,review) and not followup),
        makeup_task=followup.related_task if followup else None,
        status='MakeupScheduled' if followup else 'Reviewed' if review else 'PendingReview' if handoff else 'NeedsHandoff' if run.status=='Interrupted' else 'Running')

@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def register(name,expected_modified,receiver,reason,handling,request_id,amount=None,unit=None,result=None,reaction=None,time_mode='Now',actual_end='',entry_reason='',end_draft_revision=''):
    task,order,run,handoff=source(name,True)
    if not own(task,run):deny()
    receiver=text(receiver,'负责医护接收人',140);reason=text(reason,'中断原因');handling=text(handling,'现场处理及待交接事项')
    key=request_key('interruption-register',request_id)
    payload=digest(dict(task=name,receiver=receiver,reason=reason,handling=handling,amount=amount,unit=unit,result=result,reaction=reaction,time_mode=time_mode,actual_end=actual_end,entry_reason=entry_reason))
    if handoff:
        if handoff.request_key!=key or handoff.request_digest!=payload:frappe.throw('原中断交接已经保存，请核对原结果，不能覆盖接收人或已发生事实。')
        return dict(handoff=public_handoff(handoff),execution=execution.public(run),recovered=True,billing_created=False)
    if receiver not in responsible_receivers(task, order) or not receiver_ok(task,order,receiver):
        frappe.throw('接收人须为本任务的负责医护，并具备原患者、机构、医嘱及所需字段的当前读取权限。')
    if run.status=='Running':
        revision = ''
        if end_draft_revision:
            # Preserve the previous end draft, but prepare only the explicitly
            # confirmed interruption facts under the same transaction and locks.
            from rehab.execution_draft_api import prepare_finish
            prepared = prepare_finish(name, expected_modified, 'Interrupt', dict(
                amount=str(amount), unit=unit, result=result, reaction=reaction,
                time_mode=time_mode, actual_end=actual_end, entry_reason=entry_reason,
            ), request_id, end_draft_revision)
            if not prepared.get('prepared'):
                frappe.throw(prepared['validation_errors'][0]['message'])
            revision = prepared['draft']['name']
        execution.finish(name,expected_modified,amount,unit,result,reaction,request_id,interrupted=1,time_mode=time_mode,actual_end=actual_end,entry_reason=entry_reason,draft_revision=revision)
        run.reload()
    else:execution._version(run,expected_modified)
    values={key:run.get(key) for key in ('patient','company','rehab_order','episode','encounter_key','treatment_task')}
    handoff=save(frappe.get_doc(dict(doctype=HANDOFF,**values,execution=run.name,actor=frappe.session.user,receiver=receiver,reason=reason,handling=handling,
        recorded_at=now_datetime(),facts_digest=facts_digest(run),request_key=key,request_digest=payload)))
    return dict(handoff=public_handoff(handoff),execution=execution.public(run),recovered=False,billing_created=False)

@business_whitelist(methods=['POST'])
def query_registration(name,request_id):
    task,order,run,handoff=source(name)
    if not own(task,run):deny()
    key=request_key('interruption-register',request_id)
    return dict(status='Saved' if handoff and handoff.request_key==key else 'Conflict' if handoff else 'NotFound',
        handoff=public_handoff(handoff),execution=execution.public(run))

def append(handoff,rows,action,request_id,content,decision='',review_event=None,related_task=None,payload=None):
    key=request_key('interruption-event',request_id)
    fingerprint=digest(dict(handoff=handoff.name,action=action,content=content,decision=decision,review_event=review_event,related_task=related_task,payload=payload))
    prior=next((row for row in rows if row.request_key==key),None)
    if prior:
        if prior.request_digest!=fingerprint:frappe.throw('该请求编号已用于其他处理内容，请核对原结果。')
        return prior,True
    row=save(frappe.get_doc(dict(doctype=EVENT,handoff=handoff.name,actor=frappe.session.user,action=action,event_time=now_datetime(),content=content,
        decision=decision,review_event=review_event,related_task=related_task,payload_json=canonical(payload) if payload else None,
        facts_digest=handoff.facts_digest,request_key=key,request_digest=fingerprint)))
    return row,False

@business_whitelist(methods=['POST'])
@atomic
def receive(name,request_id,acknowledged=0):
    task,order,run,handoff=source(name,True)
    if not handoff or handoff.receiver!=frappe.session.user or not receiver_ok(task,order,frappe.session.user) or acknowledged not in (1,'1',True):deny()
    rows=events(handoff,True);prior=next((row for row in rows if row.action=='Received'),None)
    if prior:return dict(event=public_event(prior),recovered=True)
    row,reused=append(handoff,rows,'Received',request_id,'本人已阅读原中断事实、患者反应及现场处理，接收临床交接待办。')
    return dict(event=public_event(row),recovered=reused)

@business_whitelist(methods=['POST'])
@atomic
def review(name,decision,content,expected_review,request_id,acknowledged=0):
    task,order,run,handoff=source(name,True)
    if not handoff or not can_review(order):deny()
    if decision not in DECISIONS or acknowledged not in (1,'1',True):frappe.throw('请选择明确的复核结论，并核对原实际起止、部分量与交接事实。')
    content=text(content,'医师复核意见及后续安排依据');rows=events(handoff,True)
    old=last_review(rows)
    key=request_key('interruption-event',request_id)
    prior=next((row for row in rows if row.request_key==key),None)
    if prior:
        row,reused=append(handoff,rows,'Review',request_id,content,decision)
        return dict(event=public_event(row),recovered=reused)
    if makeup(rows):frappe.throw('已依据原复核建立补做任务；新的临床限制请通过医嘱或暂停流程处理，既有复核历史持续保留。')
    if (old.name if old else '')!=(expected_review or ''):frappe.throw('已有新的医师复核，请刷新后核对原意见。',frappe.TimestampMismatchError)
    if handoff.receiver==frappe.session.user and not any(row.action=='Received' for row in rows):
        receipt,_=append(handoff,rows,'Received',digest(['received',request_id]),'本人核对中断事实并接收负责医护交接。');rows.append(receipt)
    row,reused=append(handoff,rows,'Review',request_id,content,decision)
    return dict(event=public_event(row),recovered=reused,billing_created=False)

def management(name,review_event,content):
    task,order,run,handoff=source(name,True)
    if not handoff or not scheduling._planner() or not scheduling.task_permission(task,'read'):deny()
    rows=events(handoff,True);current=last_review(rows)
    if not current or current.name!=review_event or current.facts_digest!=handoff.facts_digest:frappe.throw('请引用原中断执行的最新授权医师复核意见。')
    return task,order,run,handoff,rows,current,text(content,'本次后续处理说明',2000)

@business_whitelist(methods=['POST'])
@atomic
def save_handling(name,review_event,content,request_id):
    task,order,run,handoff,rows,current,content=management(name,review_event,content)
    row,reused=append(handoff,rows,'Handling',request_id,content,review_event=current.name)
    return dict(event=public_event(row),recovered=reused,billing_created=False,task_created=False)

def target_order(task,run,name,lock=False):
    order=scheduling._order(name,lock=lock,planning=True)
    from rehab.treatment_hold_rules import order_encounter
    if any(order.get(k)!=task.get(k) for k in ('patient','company','therapy_type')) or order_encounter(order)!=run.encounter_key:
        frappe.throw('补做医嘱须属于原患者、机构、项目及同次就诊。')
    from rehab.patient_episode_api import selected_sources
    if name not in selected_sources(run.episode,run.patient,run.encounter_key)['sources']['orders']:
        frappe.throw('补做医嘱须明确关联原康复疗程，不能混入其他次疗程。')
    return order

@business_whitelist(methods=['POST'])
def get_makeup_options(name,rehab_order=None):
    task,order,run,handoff=source(name)
    if not handoff or not scheduling._planner() or not scheduling.task_permission(task,'read'):deny()
    target=target_order(task,run,rehab_order or order.name)
    options=scheduling.get_planning_options(target.name)
    # Proposals only; current qualification/availability is rechecked at save.
    # Field- or resource-restricted original values must not escape via defaults.
    defaults={}
    if task.assigned_to in {row.name for row in options['therapists']}:defaults['assigned_to']=task.assigned_to
    for field,rows in (('room',options['resources']),('equipment',options['resources']),('therapy_team',options['teams'])):
        if fields_allowed(scheduling.TASK,{field}) and task.get(field) in {row.name for row in rows}:
            defaults[field]=task.get(field)
    options['suggested_defaults']=defaults
    return options

@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def create_makeup(name,review_event,content,rehab_order,assigned_to,starts_at,ends_at,room,request_id,equipment=None,therapy_team=None,risk_acknowledged=0):
    task,order,run,handoff,rows,current,content=management(name,review_event,content)
    if not reviewed(handoff,run,current):frappe.throw('最新医师复核尚未允许另建补做任务，不能继续安排。')
    rehab_order=text(rehab_order,'补做依据医嘱',140)
    payload=dict(rehab_order=rehab_order,assigned_to=assigned_to,starts_at=str(get_datetime(starts_at)),ends_at=str(get_datetime(ends_at)),room=room,
        equipment=equipment or None,therapy_team=therapy_team or None,content=content,review=current.name)
    old=makeup(rows)
    if old:
        if old.request_key!=request_key('interruption-event',request_id) or json.loads(old.payload_json)!=payload:frappe.throw('原中断已经建立关联补做任务，请核对原结果，不能重复创建。')
        scheduling._read(old.related_task)
        return dict(task=old.related_task,recovered=True,billing_created=False)
    target=target_order(task,run,rehab_order,True)
    from rehab.eligibility import assert_authorized_order
    assert_authorized_order(target.name,patient=task.patient,therapy_type=task.therapy_type,company=task.company)
    if get_datetime(starts_at)<=get_datetime(run.actual_end):frappe.throw('新补做任务必须晚于原实际中断时间，不能补写为已发生治疗。')
    result=scheduling.schedule(target.name,assigned_to,starts_at,ends_at,room,equipment,content,risk_acknowledged,
        request_id=digest(['makeup',request_id]),therapy_team=therapy_team)
    new_task=result['task']['name']
    append(handoff,rows,'Makeup',request_id,content,review_event=current.name,related_task=new_task,payload=payload)
    return dict(task=new_task,recovered=False,billing_created=False)

@business_whitelist(methods=['POST'])
def get_queue(page=1,status='',patient=''):
    if not staff():deny()
    from rehab.patient_center_api import _page
    page=_page(page)
    if status not in ('','NeedsHandoff','PendingReview','Reviewed','MakeupScheduled'):frappe.throw('中断队列状态无效。')
    if patient and not _visible_link('Patient',patient):deny()
    # Bound before projecting, then apply the exact current source/field scope.
    # Pending receiving responsibility does not grant generic private-row access.
    filters={'status':'Interrupted'}
    if patient:filters['patient']=patient
    from rehab.assessment_api import _query_for
    visible_orders=_query_for('Rehab Order',frappe.session.user)
    names=frappe.db.sql(f'select r.treatment_task from `tab{execution.RUN}` r where r.status=%s and r.rehab_order in ({visible_orders})'+
        (' and r.patient=%s' if patient else '')+f' order by r.actual_end desc,r.name limit {MAX+1}',('Interrupted',patient) if patient else ('Interrupted',),as_dict=True)
    if len(names)>MAX:frappe.throw('中断记录超过2000条，请先按患者缩小范围，不能截断队列。')
    rows=[]
    for row in names:
        messages=list(getattr(frappe.local,'message_log',[]) or [])
        try:value=get_state(row.treatment_task)
        except (frappe.PermissionError,frappe.DoesNotExistError):continue
        finally:frappe.local.message_log=messages
        if status and value['status']!=status:continue
        t=value['task'];r=value['execution'];h=value['handoff']
        rows.append(dict(name=t['name'],patient=t['patient'],patient_name=t['patient_name'],execution=r['name'],actual_end=r['actual_end'],therapy_type=t['therapy_type'],
            actor_name=r['actor_name'],receiver_name=h['receiver_name'] if h else '待登记',status=value['status']))
    total=len(rows)
    return dict(rows=rows[(page-1)*30:page*30],total=total,page=page,has_more=page*30<total)

def reviewed_sources(runs,lock=False):
    """Trusted scheduling-only attestation. Billing still retains unresolved facts."""
    result={}
    if not runs or not frappe.db.table_exists(HANDOFF):return result
    for run in runs:
        if run.get('status')!='Interrupted':continue
        run=frappe.get_doc(execution.RUN,run.get('name'),for_update=lock)
        handoff=by_execution(run,lock)
        if not handoff:continue
        current=last_review(events(handoff,lock))
        if reviewed(handoff,run,current):result[run.treatment_task]=current.name
    return result
