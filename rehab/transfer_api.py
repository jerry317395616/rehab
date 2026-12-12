"""Personal pending handoffs. Request/rejection never silently move responsibility."""
from rehab.function_access import business_whitelist, business_functions
import json
from contextlib import contextmanager
import frappe
from frappe.utils import get_datetime,now_datetime,get_system_timezone
from rehab import scheduling_api as scheduling
from rehab.assessment_api import _visible_link
from rehab.protocol_permissions import fields_allowed
from rehab.knowledge_permissions import staff
from rehab.protocol_api import request_key
from rehab.screening_api import atomic
from rehab.scheduling_writes import controlled_write
from rehab.transfer_writes import receipt_write
from rehab.interruption_rules import required_text
from rehab.transfer_rules import REQUEST,DECISION,TASK_FIELDS,ORDER_FIELDS,task_snapshot,frozen,validate_scope,source_matches,source_scope,request_digest,decision_digest,operation,canonical,digest,range_kind,source_orders
from rehab import transfer_scope_api as ranges

MAX=2000
READ_TASK=set(TASK_FIELDS)-{'execution_schema','native_appointment','native_appointment_unit'}
READ_ORDER=set(ORDER_FIELDS)-{'order_digest','content_schema'}

def deny():frappe.throw('当前账号无权读取或处理该患者的转派交接。',frappe.PermissionError)
def checked(fn,*args,**kwargs):
    try:return fn(*args,**kwargs)
    except (ValueError,TypeError) as error:frappe.throw(str(error))
def text(value,label,maximum=4000):return checked(required_text,value,label,maximum)
def person(user):return frappe.db.get_value('User',user,'full_name') or '未维护姓名'
def can_initiate(task):return bool(scheduling._planner() or task.assigned_to==frappe.session.user and 'Rehab Therapist' in business_functions())
def can_withdraw(r,task):return bool((frappe.session.user==r.actor and {'Rehab Physician','Rehab Therapist'}.intersection(business_functions())) or scheduling._planner() and scheduling.task_permission(task,'read'))
def receiver_ok(task,user):
    return bool(staff(user) and 'Rehab Therapist' in business_functions(user) and
        all(_visible_link(dt,task.get(key),user) for dt,key in (('Patient','patient'),('Company','company'),('Medical Department','department'),('Therapy Type','therapy_type'))) and
        fields_allowed(scheduling.TASK,READ_TASK,user) and fields_allowed('Rehab Order',READ_ORDER,user))

@business_whitelist(methods=['POST'])
def get_options(name):
    task=scheduling._read(name)
    if not basic(task) or not can_initiate(task):deny()
    _unstarted(task)
    order=scheduling._order(task.rehab_order)
    from rehab.treatment_workstation_api import linked_episodes
    from rehab.treatment_hold_rules import order_encounter
    data=scheduling.get_transfer_options(name)
    data['therapists']=[row for row in data['therapists'] if receiver_ok(task,row.name)]
    return dict(**data,task={k:task.get(k) for k in ('name','patient','patient_name','company','rehab_order','therapy_type','department','assigned_to','starts_at','ends_at','modified','status')},
        responsible_name=person(task.assigned_to),episodes=[row for row in linked_episodes(order.name,task.patient,order_encounter(order)) if row['status']=='Active'],encounter_key=order_encounter(order),timezone=get_system_timezone())
def basic(task,user=None):
    user=user or frappe.session.user
    return bool(staff(user) and readable_sources(task,user))

def readable_sources(task,user):
    return bool(all(_visible_link(dt,task.get(key),user) for dt,key in (('Patient','patient'),('Company','company'),('Medical Department','department'),('Therapy Type','therapy_type'))) and fields_allowed('Patient',{'patient_name'},user) and
        fields_allowed(scheduling.TASK,READ_TASK,user) and fields_allowed('Rehab Order',READ_ORDER,user))
def persisted(doc,kind):
    content=request_digest(doc) if kind==REQUEST else decision_digest(doc)
    doc.content_digest=content
    with operation(content):doc.insert(ignore_permissions=True)
    return doc
def snapshot(request):
    try:value=json.loads(request.source_json)
    except (ValueError,TypeError):frappe.throw('转派原始范围无效，请联系管理员核对。')
    if canonical(value)!=request.source_json or digest(value)!=request.source_digest or request.content_digest!=request_digest(request):
        frappe.throw('转派原始范围摘要不一致，不能继续。')
    if (value['patient'],value['company'],value['order']['name'],value['episode']['name'],value['encounter'],value['receiver'],value['mode'])!=(request.patient,request.company,request.rehab_order,request.episode,request.encounter_key,request.receiver,request.mode):
        frappe.throw('转派原始标识不一致，请核对患者、就诊和疗程。')
    orders=checked(source_orders,value)
    checked(validate_scope,value['tasks'],next(t for t in value['tasks'] if t['name']==request.source_task),request.mode,value['effective_from'],value['effective_to'],orders)
    if set(t['rehab_order'] for t in value['tasks'])!={o['name'] for o in orders}:frappe.throw('转派医嘱清单与任务来源不一致。')
    return value
def decision(request,current=True):
    rows=frappe.db.sql(f'select * from `tab{DECISION}` where transfer_request=%s limit 2'+(' lock in share mode' if current else ''),(request.name,),as_dict=True)
    if len(rows)>1:frappe.throw('同一转派存在多份终结记录，请联系管理员核对。')
    if not rows:return None
    d=frappe.get_doc(dict(doctype=DECISION,**rows[0]))
    if d.source_digest!=request.source_digest or d.content_digest!=decision_digest(d):frappe.throw('转派处理记录与原申请不一致。')
    return d
def read(name,lock=False):
    if not staff():deny()
    name=text(name,'转派申请',140);r=frappe.get_doc(REQUEST,name,for_update=lock);s=snapshot(r)
    task=read_task(r.source_task,current=lock)
    if (task.patient,task.company,task.rehab_order)!=(r.patient,r.company,r.rehab_order) or not basic(task):deny()
    from rehab.handoff_routing import lead_scope
    if not (frappe.session.user in (r.actor,r.from_therapist,r.receiver) or (scheduling._planner() or 'Rehab Auditor' in business_functions()) and scheduling.task_permission(task,'read') or lead_scope(s,frappe.session.user)):deny()
    for original in s['tasks']:
        current=read_task(original['name'],current=lock)
        if (current.patient,current.company,current.rehab_order)!=(r.patient,r.company,original['rehab_order']) or not basic(current):deny()
    with source_scope(frappe.session.user,r.patient,r.company,r.rehab_order,[t['name'] for t in s['tasks']],[o['name'] for o in source_orders(s)]):
        if any(not _visible_link('Rehab Order',o['name']) for o in source_orders(s)):deny()
    return r,s,task
def read_task(name,current=False):
    rows=frappe.db.sql(f'select * from `tab{scheduling.TASK}` where name=%s'+(' lock in share mode' if current else ''),(name,),as_dict=True)
    if len(rows)!=1:frappe.throw('原任务来源缺失，请联系管理员核对。')
    return frappe.get_doc(dict(doctype=scheduling.TASK,**rows[0]))
def scope_names(order,therapist,start,end=None,write_lock=True):
    sql=f"select name from `tab{scheduling.TASK}` where rehab_order=%s and assigned_to=%s and status in ('Scheduled','Accepted') and starts_at>=%s"
    args=[order,therapist,start]
    if end:sql+=' and ends_at<=%s';args.append(end)
    return [r.name for r in frappe.db.sql(sql+' order by name limit 101'+(' for update' if write_lock else ' lock in share mode'),tuple(args),as_dict=True)]
@contextmanager
def authorized_sources(r,s):
    # No Patient/Company/native field authorization is gained by this scope.
    # It permits only the exact clinical sources of this already-readable job.
    if not basic(frappe.get_doc(scheduling.TASK,r.source_task)):deny()
    with source_scope(frappe.session.user,r.patient,r.company,r.rehab_order,[t['name'] for t in s['tasks']],[o['name'] for o in source_orders(s)]):yield
def episode_context(task,episode,lock=False):
    from rehab.onsite_api import _scope
    t,order,parent,_=_scope(task.name,episode,lock=lock,expected_modified=str(task.modified) if lock else None)
    if parent.status in ('Ended','Closed'):frappe.throw('已结束疗程不能发起新的转派。')
    from rehab.treatment_hold_rules import order_encounter
    return order,parent,order_encounter(order)
def _unstarted(task):
    from rehab.prescription_policy import assert_unrecorded
    from rehab.care_api import assert_task_change_allowed
    assert_unrecorded(task);assert_task_change_allowed(task,'transfer')
def prepare(name,expected_modified,assigned_to,episode,mode='single',therapy_team=None,effective_from=None,effective_to=None,expected_assignment_token=None,range_scope='order',diagnostics=False):
    task=scheduling._read(name)
    if not basic(task) or not can_initiate(task):deny()
    if mode!='single' and not scheduling._planner():deny()
    if therapy_team is not None and not scheduling._planner():deny()
    if not receiver_ok(task,assigned_to) or assigned_to==task.assigned_to:frappe.throw('接收人须为另一位具有当前患者、科室及项目授权的治疗师。')
    kind=checked(range_kind,range_scope,mode)
    start=get_datetime(effective_from or task.starts_at);end=get_datetime(effective_to) if effective_to else None
    orders=ranges.lock_orders(task,episode,kind,start,end);scheduling._lock_people(task.patient,[task.assigned_to,assigned_to])
    task=frappe.get_doc(scheduling.TASK,task.name,for_update=True)
    if not expected_modified or get_datetime(task.modified)!=get_datetime(expected_modified):frappe.throw('原任务已变化，请重新读取后预览。',frappe.TimestampMismatchError)
    order,parent,encounter=episode_context(task,text(episode,'康复疗程',140),True)
    start=get_datetime(effective_from or task.starts_at);end=get_datetime(effective_to) if effective_to else None
    if start.second or start.microsecond or end and (end.second or end.microsecond):frappe.throw('转派范围使用院内时间，精确到分钟。')
    if start>get_datetime(task.starts_at) or end and (end<=start or end<get_datetime(task.ends_at)):frappe.throw('请从范围内的原任务发起，结束范围须包含该任务。')
    if mode=='single':start=get_datetime(task.starts_at);end=get_datetime(task.ends_at)
    if mode=='permanent' and effective_to:frappe.throw('有明确结束时间的转派只调整范围内已有任务，不能写入无结束时间的永久派工规则。')
    if kind=='episode-project':
        members=ranges.members(task,episode,start,end)
        if {m.rehab_order for m in members}!=set(orders):frappe.throw('同疗程项目的医嘱范围已变化，请重新预览。',frappe.TimestampMismatchError)
        names=[row.name for row in members]
    else:names=[task.name] if mode=='single' else scope_names(order.name,task.assigned_to,start,end)
    docs=[frappe.get_doc(scheduling.TASK,n,for_update=True) for n in sorted(names)]
    order_values=[frozen(o,ORDER_FIELDS) for o in orders.values()]
    checked(validate_scope,[d.as_dict() for d in docs],task.as_dict(),mode,start,end,order_values,operational=not diagnostics)
    if any(not basic(d) or not scheduling.task_permission(d,'read') for d in docs):deny()
    if not diagnostics and any(not receiver_ok(d,assigned_to) for d in docs):deny()
    for o in orders.values():scheduling._order(o.name,planning=not diagnostics)
    associations=ranges.links(parent,orders,encounter,True)
    from rehab.assignment_api import context
    assignment=context(order)
    if mode=='permanent':
        from rehab.assignment_api import check_token,history
        check_token(history(order),expected_assignment_token)
    if not diagnostics:validate_tasks(docs,orders,assigned_to,therapy_team)
    value=dict(patient=task.patient,company=task.company,encounter=encounter,episode=frozen(parent,('name','modified','patient','company','encounter_key','status')),
        order=frozen(order,ORDER_FIELDS),tasks=[task_snapshot(d) for d in docs],receiver=assigned_to,mode=mode,
        therapy_team=therapy_team,team_mode='Keep' if therapy_team is None else 'Fixed',effective_from=str(start),effective_to=str(end) if end else None,assignment_token=assignment['token'])
    if kind=='episode-project':value.update(scope_kind=kind,orders=order_values,episode_links=associations,assignment_tokens={n:context(o)['token'] for n,o in orders.items()})
    return task,docs,order,value
def validate_tasks(docs,orders,receiver,team):
    if not isinstance(orders,dict) or orders.get('doctype'):orders={orders.name:orders}
    names=[d.name for d in docs]
    for d in docs:
        order=orders[d.rehab_order]
        _unstarted(d)
        from rehab.treatment_hold_api import assert_allowed
        assert_allowed(order,d.assigned_to,d.name)
        scheduling._slot(order,receiver,d.starts_at,d.ends_at,d.room,d.equipment,exclude=names,dose_exclude=d.name,therapy_team=d.get('therapy_team') if team is None else team or None,collaborators=[r.therapist for r in d.get('rehab_collaborators') or []],equipment_list=[r.equipment for r in d.get('rehab_equipments') or []] if d.get('rehab_resource_plan') else None,booking_mode=d.get('rehab_booking_mode'))
def pending_conflicts(order,names):
    rows=frappe.db.sql(f'select r.name from `tab{REQUEST}` r left join `tab{DECISION}` d on d.transfer_request=r.name where r.patient=%s and r.company=%s and d.name is null order by r.name limit 2001 for update',(order.patient,order.company),as_dict=True)
    if len(rows)>2000:frappe.throw('该患者待处理交接过多，请先核对既有申请。')
    for row in rows:
        r=frappe.get_doc(REQUEST,row.name);s=snapshot(r)
        if set(names)&{t['name'] for t in s['tasks']}:frappe.throw('范围内已有待接收转派，请先处理原申请。')
def preview_result(task,docs,order,value):
    return dict(preview_token=digest(value),source=dict(task=task.name,patient=task.patient,patient_name=task.patient_name,company=task.company,rehab_order=order.name,therapy_type=task.therapy_type,from_therapist=task.assigned_to,from_name=person(task.assigned_to),receiver=value['receiver'],receiver_name=person(value['receiver']),episode=value['episode']['name'],encounter=value['encounter']),
        tasks=[dict(name=d.name,rehab_order=d.rehab_order,starts_at=str(d.starts_at),ends_at=str(d.ends_at),status=d.status,room=d.room) for d in docs],scope_kind=value.get('scope_kind','order'),order_count=len(source_orders(value)),mode=value['mode'],effective_from=value['effective_from'],effective_to=value['effective_to'],timezone=get_system_timezone(),clinical_execution_authorized=False,billing_authorized=False)
@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def preview(name,expected_modified,assigned_to,episode,mode='single',therapy_team=None,effective_from=None,effective_to=None,expected_assignment_token=None,range_scope='order'):
    task,docs,order,value=prepare(name,expected_modified,assigned_to,episode,mode,therapy_team,effective_from,effective_to,expected_assignment_token,range_scope)
    pending_conflicts(order,[d.name for d in docs])
    return preview_result(task,docs,order,value)

@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def preview_scope(name,expected_modified,assigned_to,episode,mode='remaining',therapy_team=None,effective_from=None,effective_to=None,expected_assignment_token=None,range_scope='episode-project'):
    if mode not in ('remaining','permanent'):frappe.throw('逐条范围预览用于长期转派，请明确未来任务范围。')
    task,docs,order,value=prepare(name,expected_modified,assigned_to,episode,mode,therapy_team,effective_from,effective_to,expected_assignment_token,range_scope,diagnostics=True)
    from rehab.transfer_diagnostics import report
    orders=ranges.current_orders(value,True)
    if not ranges.matches_orders(value,orders):frappe.throw('医嘱来源已变化，请重新预览。',frappe.TimestampMismatchError)
    results=report(docs,orders,assigned_to,therapy_team)
    response=preview_result(task,docs,order,value)
    response.update(diagnostics=results,can_request=results['ready'],preview_token=digest(value) if results['ready'] else None)
    return response
@business_whitelist(methods=['POST'])
@atomic
@receipt_write
def request(name,expected_modified,assigned_to,episode,preview_token,reason,handoff,request_id,mode='single',therapy_team=None,effective_from=None,effective_to=None,expected_assignment_token=None,range_scope='order'):
    if not staff():deny()
    reason=text(reason,'转派原因',2000);handoff=text(handoff,'交接内容')
    key=request_key('transfer-request',request_id)
    payload=dict(name=name,expected_modified=str(get_datetime(expected_modified)),assigned_to=assigned_to,episode=episode,preview_token=preview_token,reason=reason,handoff=handoff,mode=mode,therapy_team=therapy_team,effective_from=str(get_datetime(effective_from)) if effective_from else None,effective_to=str(get_datetime(effective_to)) if effective_to else None,expected_assignment_token=expected_assignment_token)
    if range_scope!='order':payload['range_scope']=range_scope
    prior=frappe.db.get_value(REQUEST,{'request_key':key},['name','request_digest'],as_dict=True)
    if prior:
        if prior.request_digest!=digest(payload):frappe.throw('该请求编号已用于不同转派内容，请继续查询原结果。')
        r,s,_=read(prior.name);frappe.get_doc('Rehab Order',r.rehab_order,for_update=True)
        return receipt(r,decision(r),True)
    original=scheduling._read(name)
    if not basic(original) or not can_initiate(original):deny()
    ranges.lock_orders(original,episode,checked(range_kind,range_scope,mode),get_datetime(effective_from or original.starts_at),get_datetime(effective_to) if effective_to else None)
    # Re-read after the order lock: a concurrent identical request may have
    # committed while this request waited. A snapshot read would miss it.
    rows=frappe.db.sql(f'select name,request_digest from `tab{REQUEST}` where request_key=%s lock in share mode',(key,),as_dict=True)
    if rows:
        if rows[0].request_digest!=digest(payload):frappe.throw('该请求编号已用于不同转派内容，请查询原结果。')
        r,s,_=read(rows[0].name);return receipt(r,decision(r),True)
    task,docs,order,value=prepare(name,expected_modified,assigned_to,episode,mode,therapy_team,effective_from,effective_to,expected_assignment_token,range_scope)
    if preview_token!=digest(value):frappe.throw('任务、疗程或派工范围已变化，请重新预览，原申请尚未发送。',frappe.TimestampMismatchError)
    pending_conflicts(order,[d.name for d in docs])
    r=persisted(frappe.get_doc(dict(doctype=REQUEST,source_task=name,patient=task.patient,company=task.company,rehab_order=order.name,episode=episode,encounter_key=value['encounter'],actor=frappe.session.user,from_therapist=task.assigned_to,receiver=assigned_to,mode=mode,effective_from=value['effective_from'],effective_to=value['effective_to'],reason=reason,handoff=handoff,therapy_team=therapy_team or None,team_mode=value['team_mode'],source_json=canonical(value),source_digest=digest(value),request_key=key,request_digest=digest(payload))),REQUEST)
    notify(r);return receipt(r,None,False)
def receipt(r,d,recovered=False):
    return dict(request=r.name,status=d.decision if d else 'Pending',decision=d.name if d else None,source_task=r.source_task,recovered=recovered,responsibility_changed=bool(d and d.decision=='Accepted'),clinical_execution_authorized=False,billing_authorized=False)
def prepare_accept(name,expected_digest):
    r,s,original=read(name)
    orders=ranges.current_orders(s,True)
    if orders is None:frappe.throw('原医嘱来源缺失，请重新核对。')
    order=orders[r.rehab_order];scheduling._lock_people(r.patient,[r.from_therapist,r.receiver])
    r,s,original=read(name,True)
    if r.source_digest!=expected_digest:frappe.throw('交接版本不一致，请重新读取。')
    if decision(r):frappe.throw('该转派已经处理，请查询原责任记录。')
    if frappe.session.user!=r.receiver or not receiver_ok(original,r.receiver):deny()
    account=frappe.db.sql('select enabled,user_type from tabUser where name=%s for update',(r.receiver,),as_dict=True)
    if not account or not account[0].enabled or account[0].user_type!='System User':deny()
    docs=[frappe.get_doc(scheduling.TASK,t['name'],for_update=True) for t in s['tasks']]
    if any(not receiver_ok(d,r.receiver) for d in docs):deny()
    if not source_matches(s,[d.as_dict() for d in docs]) or not ranges.matches_orders(s,orders):frappe.throw('任务或医嘱已开始、关闭或变更，不能接收旧交接。',frappe.TimestampMismatchError)
    with authorized_sources(r,s):
        _,parent,encounter=episode_context(original,r.episode,True)
        if frozen(parent,('name','modified','patient','company','encounter_key','status'))!=s['episode'] or encounter!=r.encounter_key:frappe.throw('本次就诊或康复疗程已变化，请重新核对。')
        checked(validate_scope,[d.as_dict() for d in docs],original.as_dict(),r.mode,s['effective_from'],s['effective_to'],source_orders(s))
        associations=ranges.links(parent,orders,encounter,True)
        if s.get('episode_links') is not None and associations!=s['episode_links']:frappe.throw('疗程医嘱关联已变化，请重新预览申请。',frappe.TimestampMismatchError)
        if r.mode!='single':
            names=([m.name for m in ranges.members(original,r.episode,s['effective_from'],s['effective_to'])] if s.get('scope_kind')=='episode-project' else scope_names(r.rehab_order,r.from_therapist,s['effective_from'],s['effective_to']))
            if set(names)!={d.name for d in docs}:frappe.throw('未来任务范围已变化，请由转出人重新预览申请。')
        from rehab.assignment_api import check_token,history
        for n,o in orders.items():check_token(history(o),s.get('assignment_tokens',{r.rehab_order:s['assignment_token']})[n])
        validate_tasks(docs,orders,r.receiver,s['therapy_team'])
        from rehab.planning_masters import booking_labels
        for d in docs:
            d._rehab_transfer_request=r.name
            d._rehab_transfer_digest=r.source_digest
            d.update(booking_labels(orders[d.rehab_order],r.receiver,d.room,d.get('therapy_team') if s['therapy_team'] is None else s['therapy_team'] or None,d.starts_at,d.ends_at))
            d.update(dict(assigned_to=r.receiver,status='Scheduled',accepted_at=None,accepted_by=None))
    return r,s,order,docs
def previous_decision(r,key,payload):
    d=decision(r)
    if d:
        if d.actor==frappe.session.user and d.request_key==key and d.request_digest==digest(payload):return receipt(r,d,True)
        frappe.throw('该转派已有处理结果，请查询原责任记录。')
    return None
@business_whitelist(methods=['POST'])
@atomic
@receipt_write
def accept(name,expected_digest,acknowledged,request_id):
    r,s,_=read(name);ranges.current_orders(s,True)
    if frappe.session.user!=r.receiver or acknowledged not in (1,True,'1'):deny()
    key=request_key('transfer-accept',request_id);payload=[name,expected_digest,'Accepted',True]
    found=previous_decision(r,key,payload)
    if found:return found
    r,s,order,docs=prepare_accept(name,expected_digest)
    with authorized_sources(r,s):
        from rehab.insurance_action_gate import batch
        before={t['name']:{k:str(t.get(k) or '') for k in ('assigned_to','starts_at','ends_at','room','equipment','status','therapy_session','therapy_team')} for t in s['tasks']}
        with batch(docs):
            for d in docs:
                scheduling._save(d,'transfer',before[d.name],'交接 '+r.name+' 接收人本人确认：'+r.reason)
                from rehab.nursing_api import reset_after_replanning
                reset_after_replanning(d,'治疗任务转派已由本人接收，须重新核对：'+r.name)
        if r.mode=='permanent':
            from rehab.assignment_api import append
            for item in source_orders(s):
                current=order if item['name']==order.name else frappe.get_doc('Rehab Order',item['name'])
                source_task=next(t['name'] for t in s['tasks'] if t['rehab_order']==current.name)
                append(current,'Set',s['effective_from'],s.get('assignment_tokens',{r.rehab_order:s['assignment_token']})[current.name],'交接 '+r.name+' 接收人本人确认：'+r.reason,r.receiver,r.team_mode,r.therapy_team or None,source_task)
        d=persisted(frappe.get_doc(dict(doctype=DECISION,transfer_request=r.name,actor=frappe.session.user,decision='Accepted',reason='本人已逐项阅读原交接内容，重新核对任务范围与接收条件。',source_digest=r.source_digest,result_json=canonical(dict(tasks=[d.name for d in docs],assignment_changed=r.mode=='permanent')),request_key=key,request_digest=digest(payload))),DECISION)
    notify(r);return receipt(r,d)
@business_whitelist(methods=['POST'])
@atomic
@receipt_write
def reject(name,expected_digest,reason_category,reason,request_id,suggested_at=None):
    r,s,_=read(name);frappe.get_doc('Rehab Order',r.rehab_order,for_update=True)
    if frappe.session.user!=r.receiver or 'Rehab Therapist' not in business_functions():deny()
    category=text(reason_category,'拒绝原因类别',140);reason=text(reason,'拒绝原因及冲突说明',2000)
    when=str(get_datetime(suggested_at)) if suggested_at else None
    if r.source_digest!=expected_digest:frappe.throw('交接版本不一致，请重新读取。')
    key=request_key('transfer-reject',request_id);payload=[name,expected_digest,category,reason,when]
    found=previous_decision(r,key,payload)
    if found:return found
    if when and get_datetime(when)<=now_datetime():frappe.throw('建议可用时间须晚于当前院内时间。')
    d=persisted(frappe.get_doc(dict(doctype=DECISION,transfer_request=r.name,actor=frappe.session.user,decision='Rejected',reason_category=category,reason=reason,suggested_at=when,source_digest=r.source_digest,result_json=canonical(dict(tasks_changed=False)),request_key=key,request_digest=digest(payload))),DECISION)
    notify(r);return receipt(r,d)
@business_whitelist(methods=['POST'])
@atomic
@receipt_write
def withdraw(name,expected_digest,reason,request_id):
    r,s,task=read(name);frappe.get_doc('Rehab Order',r.rehab_order,for_update=True)
    if not can_withdraw(r,task):deny()
    reason=text(reason,'撤回原因',2000);key=request_key('transfer-withdraw',request_id);payload=[name,expected_digest,reason]
    if r.source_digest!=expected_digest:frappe.throw('交接版本不一致，请重新读取。')
    found=previous_decision(r,key,payload)
    if found:return found
    d=persisted(frappe.get_doc(dict(doctype=DECISION,transfer_request=r.name,actor=frappe.session.user,decision='Withdrawn',reason=reason,source_digest=r.source_digest,result_json=canonical(dict(tasks_changed=False)),request_key=key,request_digest=digest(payload))),DECISION)
    notify(r);return receipt(r,d)
def notify(r):
    from rehab.handoff_routing import capture
    capture(r,decision(r))
@business_whitelist(methods=['POST'])
def get_state(name):
    r,s,task=read(name)
    orders=ranges.current_orders(s)
    current=[read_task(t['name'],current=True) for t in s['tasks']];d=decision(r)
    if any((t.patient,t.company,t.rehab_order)!=(r.patient,r.company,original['rehab_order']) for t,original in zip(current,s['tasks'])):frappe.throw('范围内任务来源不一致，请联系管理员核对。')
    parent=frappe.db.sql('select * from `tabRehab Patient Episode` where name=%s lock in share mode',(r.episode,),as_dict=True)
    changed=(not source_matches(s,[t.as_dict() for t in current]) or not ranges.matches_orders(s,orders) or not ranges.links_unchanged(s) or
        len(parent)!=1 or frozen(parent[0],('name','modified','patient','company','encounter_key','status'))!=s['episode'] or
        any(frappe.db.exists('Rehab Treatment Execution',{'treatment_task':t.name}) for t in current))
    if not d and r.mode!='single':
        names=([m.name for m in ranges.members(task,r.episode,s['effective_from'],s['effective_to'])] if s.get('scope_kind')=='episode-project' else scope_names(r.rehab_order,r.from_therapist,s['effective_from'],s['effective_to'],False))
        changed=changed or set(names)!={t['name'] for t in s['tasks']}
    value={k:r.get(k) for k in ('name','source_task','patient','company','rehab_order','episode','encounter_key','actor','from_therapist','receiver','mode','effective_from','effective_to','reason','handoff','source_digest','creation')}
    value.update(patient_name=task.patient_name,therapy_type=task.therapy_type,actor_name=person(r.actor),from_name=person(r.from_therapist),receiver_name=person(r.receiver))
    value.update(scope_kind=s.get('scope_kind','order'),order_count=len(source_orders(s)),orders=[o['name'] for o in source_orders(s)])
    value['team_mode']=r.team_mode
    value['team_label']=('个人派工' if not r.therapy_team else frappe.db.get_value('Rehab Therapy Team',r.therapy_team,'team_name') if _visible_link('Rehab Therapy Team',r.therapy_team) and fields_allowed('Rehab Therapy Team',{'team_name'}) else '当前治疗组名称不可读取') if r.team_mode=='Fixed' else '保留原治疗组'
    from rehab.handoff_routing import summary,lead_scope
    return dict(request=value,status=d.decision if d else 'Pending',notifications=summary(r,s),viewer_is_lead=lead_scope(s,frappe.session.user),decision=dict(**{k:d.get(k) for k in ('name','decision','actor','creation','reason_category','reason','suggested_at')},actor_name=person(d.actor)) if d else None,tasks=[dict(name=t['name'],rehab_order=t['rehab_order'],starts_at=t['starts_at'],ends_at=t['ends_at'],status=t['status']) for t in s['tasks']],current=[dict(name=t.name,status=t.status,assigned_to=t.assigned_to,assigned_name=person(t.assigned_to)) for t in current],source_changed=changed,can_view_task=scheduling.task_permission(task,'read'),
        can_receive=bool(not d and frappe.session.user==r.receiver and receiver_ok(task,r.receiver)),can_withdraw=bool(not d and can_withdraw(r,task)),timezone=get_system_timezone(),clinical_execution_authorized=False,billing_authorized=False)
@business_whitelist(methods=['POST'])
def get_queue(patient=None,status='Pending',page=1):
    if not staff():deny()
    if status not in ('Pending','Accepted','Rejected','Withdrawn','all'):frappe.throw('转派查询状态无效。')
    page=int(page)
    if page<1:frappe.throw('页码无效。')
    filters={'patient':patient} if patient else {}
    if patient and not _visible_link('Patient',patient):deny()
    # No generic permissions exist on private tables; every row is reauthorized.
    from rehab.handoff_routing import candidate_sql,routing_day
    actor=frappe.session.user;where=''
    if not (scheduling._planner() or 'Rehab Auditor' in business_functions()):where=' and (r.actor=%(actor)s or r.from_therapist=%(actor)s or r.receiver=%(actor)s or '+candidate_sql()+')'
    if patient:where+=' and r.patient=%(patient)s'
    if status!='all':where+=(' and d.name is null' if status=='Pending' else ' and d.decision=%(status)s')
    names=frappe.db.sql(f'select r.name from `tab{REQUEST}` r left join `tab{DECISION}` d on d.transfer_request=r.name where 1=1'+where+f' order by r.creation desc,r.name limit {MAX+1}',dict(actor=actor,patient=patient,status=status,asof=routing_day()),as_dict=True)
    if len(names)>MAX:frappe.throw('交接查询范围过大，请先按患者缩小范围。')
    rows=[]
    for row in names:
        try:value=get_state(row.name)
        except frappe.PermissionError:continue
        if status!='all' and value['status']!=status:continue
        rows.append(dict(**value['request'],status=value['status'],task_count=len(value['tasks']),source_changed=value['source_changed'],can_receive=value['can_receive']))
    total=len(rows);start=(page-1)*20
    from rehab.permissions import is_manager
    return dict(rows=rows[start:start+20],total=total,page=page,has_more=total>start+20,can_manage_routing=is_manager(),external_notifications_sent=False)

@business_whitelist(methods=['POST'])
def get_notice_history(name,page=1):
    r,s,_=read(name)
    from rehab.handoff_routing import summary
    return summary(r,s,page)
@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def preview_accept(name,expected_digest,request_id,confirmed=False):
    if confirmed not in (1,True,'1'):deny()
    prior,s,_=read(name);done=decision(prior)
    if done and done.decision=='Accepted' and done.actor==frappe.session.user:
        return dict(active=False,already_applied=True,groups=[])
    r,s,order,docs=prepare_accept(name,expected_digest)
    with authorized_sources(r,s):
        from rehab.insurance_action_api import _preview_batch
        return _preview_batch(docs,request_key('transfer-insurance-preview',request_id),digest([name,expected_digest]))
def insurance_proposal(intent):
    r,s,order,docs=prepare_accept(intent['transfer_request'],intent['transfer_digest'])
    from rehab.insurance_action_sources import _identity
    found=next((d for d in docs if d.name==intent['native_name']),None)
    if not found:deny()
    actual=_identity(found);old={k:v for k,v in intent.items() if k!='batch'}
    if actual!=old:frappe.throw('医保预核验内容已不属于本次待接收交接。')
    return found

def read_insurance_receipt(d,value,recompute):
    intents=value['intent'].get('batch') or [value['intent']]
    binding=intents[0]
    r,s,_=read(binding['transfer_request'])
    if any((i.get('transfer_request'),i.get('transfer_digest'))!=(r.name,r.source_digest) for i in intents):deny()
    current=False
    if not decision(r) and recompute:
        try:
            r,s,order,docs=prepare_accept(r.name,r.source_digest)
            with authorized_sources(r,s):
                from rehab.insurance_action_sources import collect_batch
                results=collect_batch(docs);current=any(result['fingerprint']==d.fingerprint for result in results.values())
        except frappe.PermissionError:raise
        except frappe.ValidationError:pass
    return d,value,current if recompute else None

@business_whitelist(methods=['POST'])
def recover_request(request_id):
    if not staff():deny()
    key=request_key('transfer-request',request_id)
    name=frappe.db.get_value(REQUEST,{'request_key':key},'name')
    if not name:return dict(found=False)
    r,s,_=read(name)
    return dict(found=True,**receipt(r,decision(r),True))

@business_whitelist(methods=['POST'])
def recover_decision(name,action,request_id):
    if action not in ('accept','reject','withdraw'):frappe.throw('处理操作无效。')
    r,s,_=read(name)
    key=request_key('transfer-'+action,request_id);d=decision(r)
    if not d:return dict(found=False)
    if d.actor!=frappe.session.user or d.request_key!=key:return dict(found=False,terminal=True,**receipt(r,d,False))
    return dict(found=True,**receipt(r,d,True))

def recorded_result(action,args):
    """Read-only recovery after rollback; never replay a clinical mutation."""
    if not staff():deny()
    if action=='request':
        key=request_key('transfer-request',args['request_id'])
        name=frappe.db.get_value(REQUEST,{'request_key':key},'name')
        if not name:return None
        payload=dict(name=args['name'],expected_modified=str(get_datetime(args['expected_modified'])),assigned_to=args['assigned_to'],episode=args['episode'],preview_token=args['preview_token'],reason=text(args['reason'],'转派原因',2000),handoff=text(args['handoff'],'交接内容'),mode=args['mode'],therapy_team=args['therapy_team'],effective_from=str(get_datetime(args['effective_from'])) if args['effective_from'] else None,effective_to=str(get_datetime(args['effective_to'])) if args['effective_to'] else None,expected_assignment_token=args['expected_assignment_token'])
        if args.get('range_scope','order')!='order':payload['range_scope']=args['range_scope']
        r,s,_=read(name)
        if r.request_digest!=digest(payload):frappe.throw('原请求编号已有不同内容，请查询原交接，不能覆盖。')
        return receipt(r,decision(r),True)
    r,s,_=read(args['name']);d=decision(r)
    if not d:return None
    key=request_key('transfer-'+action,args['request_id'])
    if action=='accept':payload=[args['name'],args['expected_digest'],'Accepted',args['acknowledged'] in (1,True,'1')]
    elif action=='reject':payload=[args['name'],args['expected_digest'],text(args['reason_category'],'拒绝原因类别',140),text(args['reason'],'拒绝原因及冲突说明',2000),str(get_datetime(args['suggested_at'])) if args['suggested_at'] else None]
    elif action=='withdraw':payload=[args['name'],args['expected_digest'],text(args['reason'],'撤回原因',2000)]
    else:return None
    if d.actor!=frappe.session.user or d.request_key!=key:return None
    if d.request_digest!=digest(payload):frappe.throw('原请求编号已有不同处理内容，请查询原结果。')
    return receipt(r,d,True)

def inbox():
    try:
        if not staff():deny()
        from rehab.handoff_routing import candidate_sql,routing_day
        actor=frappe.session.user
        names=frappe.db.sql(f'select r.name from `tab{REQUEST}` r left join `tab{DECISION}` d on d.transfer_request=r.name where ((r.receiver=%(actor)s and d.name is null) or ((r.actor=%(actor)s or r.from_therapist=%(actor)s or '+candidate_sql()+f') and (d.name is null or d.decision=\'Rejected\'))) and not exists (select 1 from `tab{REQUEST}` n where n.source_task=r.source_task and (n.creation>r.creation or (n.creation=r.creation and n.name>r.name))) order by r.creation desc,r.name limit {MAX+1}',dict(actor=actor,asof=routing_day()),as_dict=True)
        if len(names)>MAX:frappe.throw('待接收交接查询范围过大。')
        values=[]
        for row in names:
            try:value=get_state(row.name)
            except frappe.PermissionError:continue
            values.append(dict(**value['request'],handoff_status=value['status'],inbox_role='TeamLead' if value['viewer_is_lead'] and actor not in (value['request']['actor'],value['request']['from_therapist'],value['request']['receiver']) else 'Participant'))
        return dict(applicable=True,available=True,count=len(values),today_count=None,completed_today=None,rows=values[:12],has_more=len(values)>12)
    except (frappe.PermissionError,frappe.ValidationError):
        return dict(applicable=True,available=False,count=None,rows=[],reason='当前账号不能完整读取待接收交接，请到交接与异常核对。')
