"""Scoped preview, manual adjustment and atomic application of whole plans."""
import copy,json,re
from datetime import datetime,timedelta
import frappe
from frappe.utils import get_datetime,getdate,now_datetime
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest,integer,validate_note
from rehab.care_catalog import require_access,rule,check_version
from rehab.optimization_rules import requests as normalize_requests,policy as normalize_policy,decode
from rehab import optimization_profile_rules
from rehab.optimization_input import InputBuilder,risk_digest
from rehab.optimization_models import optimization_operation,run_digest
from rehab.optimization_permissions import RUN,permission
from rehab.optimizer_runtime import run_solver
from rehab.permissions import is_manager
from rehab.scheduling_api import _planner,_order,_slot,_lock_people,schedule
from rehab.scheduling_writes import controlled_write,atomic_task_action
from rehab.planning_masters import booking_labels


def planner():
    require_access()
    if not _planner():frappe.throw('当前角色只能查看排程方案。',frappe.PermissionError)


def read_run(name,lock=False):
    require_access()
    if not isinstance(name,str) or not name or len(name)>140:frappe.throw('排程方案编号无效。')
    doc=frappe.get_doc(RUN,name,for_update=lock);doc.check_permission('read')
    if not permission(doc,'read'):frappe.throw('没有本方案全部医嘱及患者的读取权限。',frappe.PermissionError)
    if run_digest(doc)!=doc.content_digest:frappe.throw('排程方案原始数据摘要不一致。')
    return doc


def save(doc,action):
    doc.content_digest=run_digest(doc)
    with optimization_operation(action):
        if doc.is_new():doc.insert(ignore_permissions=True)
        else:doc.save(ignore_permissions=True)


@frappe.whitelist()
def get_order_options(rehab_order):
    planner();doc=_order(rehab_order,planning=True)
    from rehab.scheduling_api import get_planning_options
    options=get_planning_options(rehab_order)
    teams=frappe.get_list('Rehab Therapy Team',filters={'company':doc.company,'department':doc.clinical_department,'enabled':1},fields=['name','team_name'],order_by='team_name',limit_page_length=500)
    remaining=doc.sessions_planned-frappe.db.count('Rehab Treatment Task',{'rehab_order':doc.name,'status':['in',['Scheduled','Accepted','Completed']]})
    from rehab.prescription_policy import rules
    prescription=rules(doc)
    return {**options,'risk_digest':risk_digest(doc),'remaining':max(0,remaining),'teams':teams,
        'prescription':prescription,
        'default_duration':(prescription['duration_min'] if prescription['duration_min']==prescription['duration_max'] else None) if prescription else frappe.db.get_value('Therapy Type',doc.therapy_type,'default_duration'),
        'warnings':(['此医嘱尚未完成真实 CA 授权；可以预排，不能接单、治疗或计费。'] if doc.status!='Authorized' else [])+
            ['医嘱频次：'+str(doc.frequency or '未填写')+'。本次运营申请不能放宽已签署的结构化规则。' if prescription else '历史医嘱不自动推定结构化剂量；新增治疗和收费前须重新开立结构化医嘱并完成临床确认和签章。']}


def public(doc):
    data=json.loads(doc.result_json);policy=json.loads(doc.policy_json)
    solver=data.get('solver',{})
    snapshot=json.loads(doc.input_snapshot).get('rule') if doc.get('optimization_rule') else None
    profile={key:snapshot[key] for key in ('name','rule_title','revision')} if snapshot else None
    suggestion=data.get('suggestion')
    if suggestion:
        suggestion={**suggestion,'assignments':public_assignments(suggestion['assignments'])}
    return {'run':{key:doc.get(key) for key in ('name','company','operator','status','plan_kind','starts_on','ends_on','created_at','modified','applied_by','applied_at','close_reason')},
        'policy':policy,'rule':profile,'assignments':public_assignments(data.get('assignments',[])),
        'diagnostics':public_diagnostics(data.get('diagnostics',[])),'solver':solver,'suggestion':suggestion,
        'current_plan_optimal':doc.plan_kind=='Optimized' and bool(solver.get('optimal')),
        'tasks':json.loads(doc.task_names or '[]'),'history':public_history(data.get('manual_history',[])),
        'can_edit':_planner() and doc.status=='Ready' and (is_manager() or doc.operator==frappe.session.user),
        'timezone':frappe.utils.get_system_timezone(),
        'basis':'方案仅覆盖本次申请、日期、候选资源和已登记约束。保存前不占用资源，实际接单与执行仍须通过医嘱、临床及 CA 校验。'}


def public_assignments(rows):
    people={name:frappe.db.get_value('User',name,'full_name') or '姓名未登记' for name in {r['assigned_to'] for r in rows}}
    assignments=[]
    for row in rows:
        order=_order(row['rehab_order'])
        person=frappe.get_doc('Patient',order.patient);person.check_permission('read');person.apply_fieldlevel_read_permissions()
        value={key:row.get(key) for key in ('job','rehab_order','patient','assigned_to','room','equipment','therapy_team','starts_at','ends_at','area','area_label','team_label','team_member_alias')}
        if row.get('native_appointment'):
            value['native_appointment_bound']=True
            if visible_appointment(row['native_appointment']):value['native_appointment']=row['native_appointment']
        value['patient_name']=person.get('patient_name') or order.patient
        value['therapy_type']=order.therapy_type
        value['assigned_to_label']=people[row['assigned_to']]
        value['room_label']=frappe.db.get_value('Rehab Resource',row['room'],'resource_name')
        value['equipment_label']=frappe.db.get_value('Rehab Resource',row['equipment'],'resource_name') if row.get('equipment') else None
        assignments.append(value)
    return assignments


def public_diagnostics(rows):
    labels={}
    for row in rows:
        kind=row.get('kind')
        name=row.get('object_name')
        key=(kind,name)
        if key in labels:continue
        if kind=='Staff':
            labels[key]=frappe.db.get_value('User',name,'full_name') if name else '候选治疗师'
        elif kind in ('Room','Equipment') and name and _visible_link('Rehab Resource',name):
            labels[key]=frappe.db.get_value('Rehab Resource',name,'resource_name')
        elif kind=='Patient':
            labels[key]=frappe.db.get_value('Patient',name,'patient_name') if _visible_link('Patient',name) else '本次患者'
        else:
            labels[key]=name
    return [{**row,'object_label':labels[row.get('kind'),row.get('object_name')] or '未登记'}
            for row in rows]


def visible_appointment(name):
    from rehab.appointment_link import can_choose
    return bool(name and can_choose() and _visible_link('Patient Appointment',name))


def public_history(history):
    result=copy.deepcopy(history)
    for entry in result:
        for change in entry.get('changes',[]):
            for side in ('before','after'):
                value=change.get(side) or {};name=value.get('native_appointment')
                if name and not visible_appointment(name):value.pop('native_appointment',None);value['native_appointment_bound']=True
    return result


def decode_assignments(result,payload,mapping,deferred=()):
    if result['status'] not in ('OPTIMAL','FEASIBLE'):return []
    expected={job['id']:job for job in payload['jobs'] if job['order'] not in deferred};seen=set();answer=[];anchor=get_datetime(mapping['anchor'])
    for value in result['assignments']:
        key=value.get('job');vid=value.get('variant');start=value.get('start');end=value.get('end')
        if key not in expected or key in seen or isinstance(start,bool) or not isinstance(start,int) or not isinstance(end,int):
            frappe.throw('排程服务返回的任务标识或时间无效。')
        seen.add(key);job=expected[key];variant=next((v for v in job['variants'] if v['id']==vid),None)
        if not variant or start%payload['grid'] or end!=start+job['duration'] or not any(a<=start<=b for a,b in variant['starts']):
            frappe.throw('排程服务返回了候选范围以外的安排。')
        source=mapping['variants'][vid];parent=mapping['jobs'][key]
        item={'job':key,'rehab_order':parent['rehab_order'],'patient':parent['patient'],'ordinal':parent['ordinal'],
            'assigned_to':source['therapist'],'room':source['room'],'equipment':source.get('equipment'),'therapy_team':source.get('therapy_team'),
            'starts_at':str(anchor+timedelta(minutes=start)),'ends_at':str(anchor+timedelta(minutes=end))}
        if source.get('native_appointment'):item['native_appointment']=source['native_appointment']
        answer.append(item)
    if set(expected)!=seen:frappe.throw('排程服务未返回完整方案。')
    return answer


def validate_plan(assignments,requests,policy,orders,lock=False,profile=None):
    by_order={};previous=[];unit_proposals={};selected=set();required={name for r in requests for name in r.get('native_appointments',[])}
    for row in assignments:
        if row['rehab_order'] not in orders:frappe.throw('方案包含原申请之外的医嘱。')
        order=orders[row['rehab_order']]
        if row['patient']!=order.patient:frappe.throw('方案患者与医嘱不一致。')
        source=next(r for r in requests if r['rehab_order']==order.name)
        if profile:
            rule(optimization_profile_rules.assert_assignment,row,profile['configuration'])
        appointment=row.get('native_appointment')
        if appointment:
            if appointment not in source.get('native_appointments',[]) or appointment in selected:frappe.throw('方案包含重复或未由本医嘱明确选择的原生预约。')
            selected.add(appointment)
        start,end=_slot(order,row['assigned_to'],row['starts_at'],row['ends_at'],row['room'],row.get('equipment'),lock=lock,therapy_team=row.get('therapy_team'),native_appointment=appointment)
        if (end-start).total_seconds()!=source['duration']*60:frappe.throw('方案时长不能改变原排程申请。')
        if getdate(start)<getdate(policy['starts_on']) or getdate(end)>getdate(policy['ends_on']) or start.weekday() not in policy['weekdays']:
            frappe.throw('手动调整须位于本方案日期及星期范围内；更换规则请重新计算。')
        from rehab.optimization_rules import minute
        if start.second or start.microsecond or end.second or end.microsecond:
            frappe.throw('排程时间须精确到分钟。')
        if start<datetime.combine(start.date(),minute(policy['daily_start'])) or end>datetime.combine(start.date(),minute(policy['daily_end'])):
            frappe.throw('手动调整须位于本方案每日时间窗口内。')
        for old in previous:
            other_start,other_end=get_datetime(old['starts_at']),get_datetime(old['ends_at'])
            if start<other_end and end>other_start and any(row.get(key) and row.get(key)==old.get(key) for key in ('patient','assigned_to','room','equipment')):
                frappe.throw('方案内部存在患者、人员、场地或设备重叠，请调整。')
        room=frappe.get_doc('Rehab Resource',row['room'],for_update=lock)
        if room.get('native_service_unit'):
            key=(room.native_service_unit,order.company)
            item=unit_proposals.setdefault(key,{'periods':[],'appointments':[]});item['periods'].append((start,end))
            if appointment:item['appointments'].append(appointment)
        previous.append(row);by_order.setdefault(order.name,[]).append(row)
        row.update(booking_labels(order,row['assigned_to'],row['room'],row.get('therapy_team'),start,end,lock))
    from rehab.service_unit_capacity import assert_capacity
    if selected!=required:frappe.throw('方案必须完整使用每个明确选择的原生预约。')
    for (name,company),proposed in sorted(unit_proposals.items()):
        assert_capacity(name,company,proposed['periods'],lock=lock,exclude_appointment=proposed['appointments'])
    if set(by_order)!={r['rehab_order'] for r in requests}:frappe.throw('方案没有完整覆盖原申请。')
    for source in requests:
        rows=sorted(by_order[source['rehab_order']],key=lambda r:r['ordinal'])
        from rehab.prescription_policy import assert_plan
        assert_plan(orders[source['rehab_order']],rows,lock)
        if len(rows)!=source['count'] or len({r['job'] for r in rows})!=len(rows):frappe.throw('方案次数与原申请不一致。')
        days={}
        for row in rows:
            day=getdate(row['starts_at']);days[day]=days.get(day,0)+1
        if any(n>source['daily_limit'] for n in days.values()):frappe.throw('方案超过本次申请的每日次数上限。')
        for a,b in zip(rows,rows[1:]):
            if get_datetime(b['starts_at'])<get_datetime(a['ends_at'])+timedelta(minutes=source['gap_minutes']) or (getdate(b['starts_at'])-getdate(a['starts_at'])).days<source['gap_days']:
                frappe.throw('同一医嘱的顺序或间隔不符合本次申请。')
    from rehab.cross_order_runtime import assert_batch
    assert_batch(orders,assignments,lock)


@frappe.whitelist(methods=['POST'])
@controlled_write
def preview(requests,policy,request_id,rule_name=None,rule_version=None,suggest=False):
    planner();rows=rule(normalize_requests,requests);p=rule(normalize_policy,policy,getdate(now_datetime()))
    if not isinstance(request_id,str) or not re.fullmatch('[A-Za-z0-9_-]{8,128}',request_id):frappe.throw('排程请求编号无效。')
    key=digest({'actor':frappe.session.user,'request_id':request_id});basis={'requests':rows,'policy':p}
    if rule_name or rule_version:
        from rehab.optimization_rules import identifier
        basis.update(rule_name=rule(identifier,rule_name,'排程规则'),rule_version=rule(identifier,rule_version,'排程规则版本'))
    if suggest not in (False,True,0,1,'0','1'):frappe.throw('排程建议参数无效。')
    suggest=suggest in (True,1,'1')
    if suggest:basis['suggest']=True
    fingerprint=digest(basis)
    old=frappe.db.get_value(RUN,{'request_key':key},'name')
    if old:
        doc=read_run(old)
        if doc.request_payload_digest!=fingerprint:frappe.throw('请求编号已用于其他内容，请重新计算。')
        return {**public(doc),'reused':True}
    profile=None
    if rule_name:
        from rehab.optimization_profile_api import resolve
        profile=resolve(rule_name,rule_version,rows)
        rows,p=rule(optimization_profile_rules.narrow,rows,p,profile['configuration'])
    builder=InputBuilder(rows,p,profile['configuration'] if profile else None)
    payload,mapping=builder.build()
    if suggest:payload['suggest']=True
    result=run_solver(payload)
    assignments=decode_assignments(result,payload,mapping)
    if assignments:validate_plan(assignments,rows,p,builder.orders,profile=profile)
    recommendation,conflicts=decode_suggestion(result,payload,mapping,builder,rows,p,profile)
    snapshot={'schema':'rehab-planning-input-v1','requests':rows,'model':payload,'mapping':mapping}
    if profile:snapshot['rule']=profile
    output={'solver':result,'assignments':assignments,'original_assignments':copy.deepcopy(assignments),
            'diagnostics':mapping['diagnostics']+conflicts,'suggestion':recommendation,'manual_history':[]}
    status='Ready' if assignments else ('Infeasible' if result['status']=='INFEASIBLE' else 'Unsolved')
    doc=frappe.get_doc(dict(doctype=RUN,company=builder.company,operator=frappe.session.user,status=status,plan_kind='Optimized',requests=builder.versions,
        starts_on=p['starts_on'],ends_on=p['ends_on'],optimization_rule=rule_name,policy_json=json.dumps(p,ensure_ascii=False,sort_keys=True),request_payload_digest=fingerprint,request_key=key,
        input_snapshot=json.dumps(snapshot,ensure_ascii=False,sort_keys=True),result_json=json.dumps(output,ensure_ascii=False,sort_keys=True),created_at=now_datetime(),task_names='[]'))
    try:save(doc,'preview')
    except frappe.DuplicateEntryError:
        frappe.db.rollback();name=frappe.db.get_value(RUN,{'request_key':key},'name')
        if not name:raise
        doc=read_run(name)
        if doc.request_payload_digest!=fingerprint:frappe.throw('并发排程请求内容不同，请刷新后重新计算。')
        return {**public(doc),'reused':True}
    return {**public(doc),'reused':False}


def decode_suggestion(result,payload,mapping,builder,requests,policy,profile):
    from rehab.optimization_conflicts import deferred_conflicts

    raw=result.get('suggestion')
    if raw is None:return None,[]
    aliases={value:key for key,value in builder.order_alias.items()}
    if result['status']!='INFEASIBLE' or not payload.get('suggest') or not isinstance(raw,dict):
        frappe.throw('排程服务返回了意外的调整建议。')
    deferred=raw.get('deferred')
    rows=raw.get('assignments')
    frequency=raw.get('frequency')
    if (not isinstance(deferred,dict) or not deferred or not isinstance(rows,list)
            or not isinstance(frequency,list) or any(not isinstance(value,str) or deferred.get(value)!='Conflict' for value in frequency)
            or set(deferred)-set(aliases)
            or any(value not in ('NoCandidates','Conflict','Unresolved') for value in deferred.values())
            or (raw.get('status') not in ('OPTIMAL','FEASIBLE') if rows else raw.get('status') is not None)):
        frappe.throw('排程调整建议格式无效。')
    active=[request for request in requests if builder.order_alias[request['rehab_order']] not in deferred]
    if bool(active)!=bool(rows):frappe.throw('排程调整建议缺少完整医嘱。')
    assignments=decode_assignments(raw,payload,mapping,deferred) if rows else []
    if assignments:
        validate_plan(assignments,active,policy,builder.orders,profile=profile)
    conflicts=deferred_conflicts(payload,mapping,deferred,rows,frequency)
    priority={request['rehab_order']:request['priority'] for request in requests}
    return dict(assignments=assignments, status=raw['status'], deferred=[
        dict(rehab_order=aliases[key], status=value, priority=priority[aliases[key]]) for key,value in deferred.items()
    ]),conflicts


@frappe.whitelist()
def get_run(name):return public(read_run(name))


@frappe.whitelist()
def get_runs(page=1,status=None):
    require_access();page=rule(integer,page,'页码')
    if page<1 or (status and status not in ('Ready','Infeasible','Unsolved','Applied','Cancelled')):frappe.throw('方案查询条件无效。')
    rows=frappe.get_list(RUN,filters={'status':status} if status else {},fields=['name','company','operator','status','plan_kind','starts_on','ends_on','created_at'],
        order_by='creation desc,name',limit_start=(page-1)*20,limit_page_length=21)
    return {'runs':rows[:20],'has_more':len(rows)>20,'page':page,'can_plan':_planner(),'today':str(getdate(now_datetime())),'timezone':frappe.utils.get_system_timezone()}


def writable(doc):
    planner()
    if doc.status!='Ready' or (not is_manager() and doc.operator!=frappe.session.user):frappe.throw('当前方案不能继续修改或保存。',frappe.PermissionError)


def original_orders(doc,lock=False):
    result={}
    for row in sorted(doc.requests,key=lambda r:r.rehab_order):
        order=_order(row.rehab_order,lock=lock)
        if risk_digest(order)!=row.risk_digest or str(get_datetime(order.modified))!=str(get_datetime(row.order_modified)):
            frappe.throw('方案依据的医嘱已变化，请保留原方案并重新计算。')
        if order.status not in ('Pending Review','Awaiting Signature','Authorized'):frappe.throw('方案中的医嘱已关闭，不能保存排程。')
        result[order.name]=order
    return result


@frappe.whitelist(methods=['POST'])
@controlled_write
def adjust_run(name,expected_modified,changes,reason):
    doc=read_run(name,True);writable(doc);check_version(doc,expected_modified);orders=original_orders(doc)
    changes=rule(decode,changes,list)
    if not 1<=len(changes)<=100:frappe.throw('每次可调整 1 至 100 项安排。')
    reason=rule(validate_note,reason,'人工调整原因',required=True,maximum=2000)
    output=json.loads(doc.result_json);values={row['job']:row for row in output['assignments']};seen=set();history=[]
    for change in changes:
        if not isinstance(change,dict) or set(change)-{'job','assigned_to','room','equipment','therapy_team','starts_at','ends_at'}:frappe.throw('调整字段无效。')
        key=change.get('job')
        if key not in values or key in seen:frappe.throw('调整任务无效或重复。')
        seen.add(key);old=copy.deepcopy(values[key]);values[key].update({k:v for k,v in change.items() if k!='job'})
        history.append({'job':key,'before':old,'after':copy.deepcopy(values[key])})
    snapshot=json.loads(doc.input_snapshot);validate_plan(list(values.values()),snapshot['requests'],json.loads(doc.policy_json),orders,profile=snapshot.get('rule'))
    output['assignments']=list(values.values());output['manual_history'].append({'actor':frappe.session.user,'at':str(now_datetime()),'reason':reason,'changes':history})
    doc.plan_kind='Manual adjusted';doc.close_reason=reason;doc.result_json=json.dumps(output,ensure_ascii=False,sort_keys=True);save(doc,'adjust')
    return public(doc)


@frappe.whitelist(methods=['POST'])
@atomic_task_action
@controlled_write
def apply_run(name,expected_modified,risk_acknowledged=0,accept_feasible=0):
    doc,assignments=_prepare_apply(name,expected_modified,risk_acknowledged,accept_feasible)
    if assignments is None:return {**public(doc),'reused':True}
    names=_write_plan(doc,assignments)
    doc.status='Applied';doc.applied_by=frappe.session.user;doc.applied_at=now_datetime();doc.task_names=json.dumps(names)
    save(doc,'apply');return {**public(doc),'reused':False}


def _write_plan(doc,assignments):
    from rehab.insurance_action_gate import batch
    proposals=_action_proposals(doc,assignments);names=[]
    with batch(proposals):
        for row in assignments:
            result=schedule(row['rehab_order'],row['assigned_to'],row['starts_at'],row['ends_at'],row['room'],row.get('equipment'),
                notes='来自排程方案 '+doc.name,risk_acknowledged=1,request_id='plan_'+doc.name+'_'+row['job'],therapy_team=row.get('therapy_team'),native_appointment=row.get('native_appointment'))
            names.append(result['task']['name'])
    return names


def _prepare_apply(name,expected_modified,risk_acknowledged=0,accept_feasible=0):
    planner();original=read_run(name)
    # Global order/people/resource locking precedes the run row, matching the
    # existing scheduler; no task is committed until the entire batch passes.
    orders={row.rehab_order:_order(row.rehab_order,lock=True) for row in sorted(original.requests,key=lambda r:r.rehab_order)}
    doc=read_run(name,True)
    if doc.status=='Applied':return doc,None
    writable(doc);check_version(doc,expected_modified)
    if risk_acknowledged not in (1,True,'1'):frappe.throw('保存前须再次确认全部医嘱注意事项、人员、时段和资源。')
    orders=original_orders(doc,True);snapshot=json.loads(doc.input_snapshot);output=json.loads(doc.result_json)
    if doc.plan_kind=='Optimized' and output['solver']['status']=='FEASIBLE' and accept_feasible not in (1,True,'1'):
        frappe.throw('本方案可行但尚未证明最优，请明确确认接受后再保存。')
    assignments=output['assignments']
    _lock_plan(assignments,orders)
    validate_plan(assignments,snapshot['requests'],json.loads(doc.policy_json),orders,True,profile=snapshot.get('rule'))
    return doc,assignments


def _lock_plan(assignments,orders):
    for patient in sorted({o.patient for o in orders.values()}):
        frappe.db.sql('select name from tabPatient where name=%s for update',(patient,))
    for user in sorted({r['assigned_to'] for r in assignments}):
        frappe.db.sql('select name from tabUser where name=%s for update',(user,))
    for resource in sorted({r[key] for r in assignments for key in ('room','equipment') if r.get(key)}):
        frappe.db.sql('select name from `tabRehab Resource` where name=%s for update',(resource,))


def decide_suggestion(name, expected, decision, reason):
    """Internal V9 decision, called inside the audited operation transaction."""
    planner()
    original=read_run(name)
    if decision=='Confirm':
        for row in sorted(original.requests,key=lambda row:row.rehab_order):
            _order(row.rehab_order,lock=True)
    doc=read_run(name,True)
    check_version(doc,expected)
    if doc.status!='Infeasible' or (not is_manager() and doc.operator!=frappe.session.user):
        frappe.throw('此排程建议已处理或当前账号无权处理。',frappe.PermissionError)
    output=json.loads(doc.result_json)
    suggestion=output.get('suggestion')
    if not suggestion or not suggestion['assignments']:frappe.throw('本批没有可确认或驳回的调整建议。')
    doc.close_reason=reason
    if decision=='Reject':
        doc.status='Cancelled'
        save(doc,'cancel')
        return []
    if decision!='Confirm':frappe.throw('排程建议操作无效。')
    orders=original_orders(doc,True)
    snapshot=json.loads(doc.input_snapshot)
    assignments=suggestion['assignments']
    selected={row['rehab_order'] for row in assignments}
    requests=[row for row in snapshot['requests'] if row['rehab_order'] in selected]
    _lock_plan(assignments,orders)
    validate_plan(assignments,requests,json.loads(doc.policy_json),orders,True,profile=snapshot.get('rule'))
    names=_write_plan(doc,assignments)
    doc.status='Applied';doc.applied_by=frappe.session.user;doc.applied_at=now_datetime();doc.task_names=json.dumps(names)
    save(doc,'apply')
    return names


def _action_proposals(doc,assignments):
    from rehab.insurance_action_api import proposal
    return [proposal('Rehab Treatment Task',None,'schedule',dict(rehab_order=row['rehab_order'],assigned_to=row['assigned_to'],starts_at=row['starts_at'],ends_at=row['ends_at'],room=row['room'],equipment=row.get('equipment'),notes='来自排程方案 '+doc.name,risk_acknowledged=1,request_id='plan_'+doc.name+'_'+row['job'],therapy_team=row.get('therapy_team'),native_appointment=row.get('native_appointment'))) for row in assignments]


@frappe.whitelist(methods=['POST'])
@controlled_write
def cancel_run(name,expected_modified,reason):
    doc=read_run(name,True);planner();check_version(doc,expected_modified)
    if doc.status in ('Applied','Cancelled') or (not is_manager() and doc.operator!=frappe.session.user):frappe.throw('此方案不能取消。',frappe.PermissionError)
    doc.status='Cancelled';doc.close_reason=rule(validate_note,reason,'取消方案原因',required=True,maximum=2000);save(doc,'cancel');return public(doc)
