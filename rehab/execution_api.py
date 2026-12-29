"""Guarded actual treatment lifecycle. A saved end is neither a signature nor a charge."""
from rehab.function_access import business_whitelist, business_functions
from datetime import timedelta
import frappe
from frappe.utils import now_datetime,get_datetime
from rehab import scheduling_api as scheduling,onsite_api as onsite,treatment_workstation_api as workstation
from rehab.execution_rules import RUN,OBSERVATION,SCHEMA,UNITS,operation,start_window,end_values,interval_matches,join_clinical_notices
from rehab.onsite_rules import canonical,digest,fresh
from rehab.protocol_api import request_key
from rehab.screening_api import atomic
from rehab.scheduling_writes import controlled_write

FIELDS=('name','treatment_task','patient','company','rehab_order','episode','encounter_key','actor','mentor','mentor_name','status',
 'actual_location','actual_start','recorded_at','actual_end','ended_recorded_at','end_time_source','end_entry_reason','amount','unit','result','reaction','clinical_notice','modified')

def by_task(task,lock=False):
    rows=frappe.db.sql(f'select name from `tab{RUN}` where treatment_task=%s limit 1'+(' for update' if lock else ''),(task.name,),as_dict=True)
    return frappe.get_doc(RUN,rows[0].name,for_update=lock) if rows else None

def public(run):
    if not run:return None
    value={k:run.get(k) for k in FIELDS};value['actor_name']=workstation.staff_name(run.actor)
    value['duration_minutes']=(get_datetime(run.actual_end)-get_datetime(run.actual_start)).total_seconds()/60 if run.actual_end else None
    if run.get('medical_template_snapshot'):
        from rehab.execution_draft_rules import template_snapshot
        from rehab.protocol_api import checked
        value['medical_template_snapshot']=checked(template_snapshot,run.medical_template_snapshot)
    return value

def _read(name,lock=False):
    workstation.access();original=scheduling._read(name)
    if lock:task,order=scheduling._locked_task(name,str(original.modified))
    else:task,order=original,workstation.care_order(original)
    if not order:frappe.throw('当前医嘱来源不可读取。',frappe.PermissionError)
    run=by_task(task,lock)
    if run and any(run.get(k)!=task.get(k) for k in ('patient','company','rehab_order')):
        frappe.throw('原执行与任务来源不一致，请核对。',frappe.PermissionError)
    return task,order,run

def _own(task,run):
    if not run or run.actor!=frappe.session.user or task.assigned_to!=frappe.session.user or 'Rehab Therapist' not in business_functions():
        frappe.throw('仅本次原执行人可保存观察、结束或中断事实。',frappe.PermissionError)

def _version(run,expected):
    if not expected or str(get_datetime(expected))!=str(get_datetime(run.modified)):
        frappe.throw('本次执行状态已变化，请先核对已保存结果。',frappe.TimestampMismatchError)

def ready(task,order,parent,snapshot,identity_check='',risk_check=''):
    onsite._own(task,parent);onsite._clinical(task,order)
    identity=onsite._identity(task,parent,snapshot,identity_check,True)
    risk=onsite._risk(task,order);check=onsite._latest(task,parent.name,frappe.session.user,['Risk'],True)
    if not check or (risk_check and check.name!=risk_check) or check.parent_check!=identity.name or not fresh(check,dict(snapshot,risk=risk),frappe.session.user,now_datetime(),'Risk'):
        frappe.throw('本次风险核验缺失或已失效，请重新核验。')
    return identity,check,risk

def assert_unstarted(task):
    if by_task(task,True):frappe.throw('任务已有实际执行事实，不能改期、转派、取消或登记未执行；请保留执行并按中断及交接流程处理。')

def required(task):return bool(task.get('execution_schema')==SCHEMA or by_task(task,True))

def require_run(task,ended=False,start=None,end=None,writer=False,*,lock=True):
    run=by_task(task,lock or writer)
    if not run and task.get('execution_schema')!=SCHEMA:return None
    if not run or run.actor!=task.assigned_to or run.patient!=task.patient or run.company!=task.company or run.rehab_order!=task.rehab_order:
        frappe.throw('请先在治疗工作站完成现场核验并保存实际开始。')
    if run.status=='Interrupted':frappe.throw('该执行已中断，不能作为完整治疗提交或完成；请进入异常与交接处理。')
    if writer and (run.actor!=frappe.session.user or 'Rehab Therapist' not in business_functions()):
        frappe.throw('本次临床治疗记录须由原责任治疗师本人填写。',frappe.PermissionError)
    if ended and run.status!='Ended':frappe.throw('请先明确登记实际结束、完成量和患者反应。')
    if start is not None and abs(get_datetime(run.actual_start)-get_datetime(start))>timedelta(microseconds=1):
        frappe.throw('实际开始须与本次执行流水一致，不能重新补写为其他时间。')
    if end is not None and not interval_matches(run,get_datetime(start),get_datetime(end)):
        frappe.throw('临床记录的实际起止须与已保存的本次结束流水一致。')
    return run

@business_whitelist(methods=['POST'])
def get_execution(name):
    task,order,run=_read(name)
    rows=frappe.get_all(OBSERVATION,filters={'execution':run.name},fields=['name','content','observed_at','actor'],
        order_by='creation desc,name desc',limit_page_length=100) if run else []
    for row in rows:row['actor_name']=workstation.staff_name(row.actor)
    own=bool(run and run.actor==frappe.session.user and task.assigned_to==frappe.session.user and 'Rehab Therapist' in business_functions())
    from rehab.execution_draft_api import latest,public as draft_public
    from frappe.utils import get_system_timezone
    return dict(execution=public(run),observations=rows,can_record=bool(own and run.status=='Running'),can_complete=bool(own and run.status=='Ended'),can_query_request=own,units=UNITS,
        draft=draft_public(latest(run),run) if own else None,can_save_draft=bool(own and run.status=='Running'),time_zone=get_system_timezone(),
        server_now=str(now_datetime()),note='实际执行、临床提交、签名与费用分别核对。')

@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def start(name,episode,expected_modified,identity_check,risk_check,actual_location,location_confirmed,request_id):
    workstation.access();task=scheduling._read(name)
    identity_check=workstation.text(identity_check,'本次身份核验');risk_check=workstation.text(risk_check,'本次风险核验')
    if not identity_check or not risk_check:frappe.throw('请明确本次已保存的身份及风险核验记录，不能自动沿用其他核验。')
    location=workstation.text(actual_location,'实际执行地点',140)
    if not location or location_confirmed not in (1,'1',True):frappe.throw('请核实并确认本次实际执行地点。')
    key=request_key('execution-start',request_id);payload=digest([name,episode,identity_check,risk_check,location])
    # Task-unique recovery is read-only; an expired precheck must never turn
    # an acknowledged duplicate into a second start.
    existing=by_task(task)
    if existing:
        if existing.actor!=frappe.session.user or existing.request_digest!=payload:frappe.throw('本任务已有不同的实际执行，请先核对原执行。')
        return dict(execution=public(existing),recovered=True,billing_created=False)
    task,order,parent,snapshot=onsite._scope(name,episode,expected_modified,True)
    from rehab.therapy_bookings import assert_arrived
    assert_arrived(task)
    existing=by_task(task,True)
    if existing:
        if existing.actor!=frappe.session.user or existing.request_digest!=payload:frappe.throw('本任务已有不同的实际执行，请核对。')
        return dict(execution=public(existing),recovered=True,billing_created=False)
    now=now_datetime()
    try:start_window(task,now)
    except ValueError as error:frappe.throw(str(error))
    identity,risk_check_doc,risk=ready(task,order,parent,snapshot,identity_check,risk_check)
    # Actual overruns remain running after the planned slot ends. Serialize
    # against them under the same patient/user locks as scheduling.
    from rehab.execution_history import assert_live_people
    from rehab.therapy_resources import assert_participation, assert_task
    assert_participation(task, starting=True)
    from rehab.execution_rules import projected_finish
    from rehab.prescription_policy import rules as prescription
    try:
        until = projected_finish(task, prescription(order), now)
    except ValueError as error:
        frappe.throw(str(error))
    assert_task(task, now, until, True)
    assert_live_people(task)
    from rehab.insurance_reservation import assert_task as assert_financial_reservation
    assert_financial_reservation(task)
    from rehab.execution_history import assert_live_resources
    assert_live_resources(task)
    from rehab.care_catalog import requires_tcm_record
    if requires_tcm_record(task.company,task.therapy_type):
        from rehab.course_api import assert_task_gate
        assert_task_gate(task,actual_start=now)
    if frappe.db.sql('select name from `tabTherapy Session` where rehab_treatment_task=%s and docstatus!=2 limit 1 for update',(name,)) or frappe.db.sql("select name from `tabRehab Clinical Record` where treatment_task=%s and status in ('Draft','Submitted') limit 1 for update",(name,)):
        frappe.throw('本任务已有实际临床记录，不能补造现场开始；请核对既有执行来源。')
    from rehab.prescription_policy import assert_task
    if until > get_datetime(task.ends_at):
        # Reserve the whole dose only if it fits the live calendar and the signed order.
        scheduling._slot(order, task.assigned_to, now, until, task.room, task.equipment,
                         exclude=task.name, lock=True, therapy_team=task.get('therapy_team'),
                         execution_task=task)
    else:
        assert_task(task,start=now,end=until,lock=True)
    from rehab.admin_qualification import assert_current as assert_credential
    assert_credential(task.assigned_to,task.company,task.department,task.therapy_type,now,until,True)
    from rehab.roster_absence import assert_available as assert_staff_available
    from rehab.therapy_resources import frozen
    staff_busy = frozen(task)["requires_therapist"]
    if staff_busy:assert_staff_available(task.company, task.assigned_to, now, until, True)
    if staff_busy and not frappe.db.sql("select name from `tabRehab Staff Shift` where therapist=%s and company=%s and department=%s and therapy_type=%s and enabled=1 and coalesce(credential_reference,'')!='' and coalesce(verified_by,'')!='' and starts_at<=%s and ends_at>=%s limit 1 for update nowait",
        (task.assigned_to,task.company,task.department,task.therapy_type,now,until)):
        frappe.throw('当前至排定结束缺少覆盖本机构、科室及项目的已核验资质班次。')
    from rehab.team_mentoring import execution_snapshot
    mentor = execution_snapshot(task, now)
    doc=frappe.get_doc(dict(doctype=RUN,treatment_task=task.name,patient=task.patient,company=task.company,rehab_order=task.rehab_order,
        episode=parent.name,encounter_key=snapshot['encounter'],actor=frappe.session.user,schema_version=SCHEMA,status='Running',
        identity_check=identity.name,risk_check=risk_check_doc.name,context_digest=digest(snapshot),
        snapshot_json=canonical(dict(context=snapshot,risk=risk,projected_end=str(until))),
        actual_location=location,actual_start=now,recorded_at=now,request_key=key,request_digest=payload,**mentor))
    with operation('start'):doc.insert(ignore_permissions=True)
    return dict(execution=public(doc),recovered=False,billing_created=False)

@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def observe(name,expected_modified,content,request_id):
    task,order,run=_read(name,True);_own(task,run)
    content=workstation.text(content,'过程观察',4000)
    if not content:frappe.throw('请填写本次观察内容。')
    key=request_key('execution-observe',request_id);payload=digest([run.name,content])
    previous=frappe.db.sql(f'select name,request_digest,execution from `tab{OBSERVATION}` where request_key=%s limit 1 for update',(key,),as_dict=True)
    prior=previous[0] if previous else None
    if prior:
        if prior.request_digest!=payload or prior.execution!=run.name:frappe.throw('请求编号已用于其他观察。')
        return dict(observation=prior.name,recovered=True,billing_created=False)
    _version(run,expected_modified)
    if run.status!='Running':frappe.throw('本次执行已结束或中断，不能追加进行中观察。')
    doc=frappe.get_doc(dict(doctype=OBSERVATION,treatment_task=task.name,patient=run.patient,company=run.company,rehab_order=run.rehab_order,
        episode=run.episode,encounter_key=run.encounter_key,actor=frappe.session.user,execution=run.name,observed_at=now_datetime(),content=content,
        request_key=key,request_digest=payload))
    with operation('observe'):doc.insert(ignore_permissions=True)
    return dict(observation=doc.name,recovered=False,billing_created=False)

@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def finish(name,expected_modified,amount,unit,result,reaction,request_id,interrupted=0,time_mode='Now',actual_end='',entry_reason='',draft_revision='',medical_template=''):
    if interrupted not in (0,1,'0','1'):frappe.throw('结束方式无效。')
    interrupted=interrupted in (1,'1')
    task,order,run=_read(name,True);_own(task,run)
    try:amount,unit,result,reaction=end_values(amount,unit,result,reaction,interrupted)
    except ValueError as error:frappe.throw(str(error))
    from rehab.execution_draft_rules import end_time,submission_digest,template_result
    from rehab.execution_draft_api import assert_prepared,consume,resolved_template
    from rehab.protocol_api import checked
    now=now_datetime()
    try:
        end,reason=end_time(get_datetime(run.actual_start),now,time_mode,actual_end,entry_reason)
        payload=submission_digest(run.name,amount,unit,result,reaction,interrupted,time_mode,actual_end,entry_reason,medical_template)
    except ValueError as error:frappe.throw(str(error))
    key=request_key('execution-finish',request_id)
    if run.end_request_key:
        if run.end_request_key!=key or run.end_request_digest!=payload:frappe.throw('本次执行已结束或中断，请核对原保存结果，不能覆盖。')
        return dict(execution=public(run),recovered=True,billing_created=False)
    _version(run,expected_modified)
    if run.status!='Running':frappe.throw('本次执行已经结束或中断。')
    prepared=assert_prepared(run,draft_revision,request_id,payload)
    frozen=resolved_template(task,run,medical_template,prepared)
    checked(template_result,result,frozen)
    if prepared and time_mode=='Now':
        # The first server-confirmed submission fixes the proposed physical
        # stop. Retrying after a lost response must not lengthen the dose.
        try:end,_=end_time(get_datetime(run.actual_start),now,'Recorded',str(prepared.recorded_at),'原现场确认时间')
        except ValueError as error:frappe.throw(str(error))
    notices=[];messages=list(getattr(frappe.local,'message_log',[]) or [])
    try:onsite._clinical(task,order)
    except (frappe.ValidationError,frappe.PermissionError) as error:notices.append(str(error))
    finally:frappe.local.message_log=messages
    if end>get_datetime(task.ends_at):notices.append('实际结束超出排定时段，须复核执行偏差；原始时间保留。')
    if time_mode=='Recorded':notices.append('本人补录实际结束时间；实际发生与录入时间分别保留，须按院内规则复核。')
    from rehab.prescription_policy import rules
    from rehab.prescription_rules import interval_error
    try:
        value=rules(order)
        error=interval_error(value,get_datetime(run.actual_start),end,bool(task.equipment)) if value else '缺少冻结的结构化治疗规则。'
        if error:notices.append(error)
    except (frappe.ValidationError,ValueError) as error:notices.append(str(error))
    run.update(dict(status='Interrupted' if interrupted else 'Ended',actual_end=end,ended_recorded_at=now,end_time_source=time_mode,end_entry_reason=reason,amount=amount,unit=unit,result=result,reaction=reaction,
        clinical_notice=join_clinical_notices(notices)[:4000],end_request_key=key,end_request_digest=payload))
    if frozen:run.medical_template_snapshot=canonical(frozen)
    with operation('interrupt' if interrupted else 'end'):run.save(ignore_permissions=True)
    consume(run,prepared,request_id)
    return dict(execution=public(run),recovered=False,billing_created=False)
