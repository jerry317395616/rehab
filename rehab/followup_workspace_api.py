"""Native follow-up workspace. Existing clinical APIs remain authoritative."""
from rehab.function_access import business_whitelist, business_functions
import inspect
import json
import re

import frappe
from rehab import followup_api as F
from rehab import followup_bank_api as B
from rehab.assessment_rules import digest
from rehab.assessment_api import _query_for
from rehab.followup_rules import followup_operation, parsed
from rehab.protocol_api import actor_lock
from rehab.screening_api import atomic

COMMAND='Rehab Followup Command'
ACTIONS={
    'create_plan':('plan',F.PLAN),'update_plan':('plan',F.PLAN),
    'activate_plan':('plan',F.PLAN),'close_plan':('plan',F.PLAN),
    'change_task':('task',F.TASK),'save_record':('record',F.RECORD),
    'resolve_revisit': ('record', F.RECORD),
    'submit_record':('record',F.RECORD),'discard_record':('record',F.RECORD),
    'create_template':('template',F.TEMPLATE),'update_template':('template',F.TEMPLATE),
    'change_template':('template',F.TEMPLATE),
}
BANK_ACTIONS={
    'create_question':('question',B.QUESTION),'update_question':('question',B.QUESTION),
    'change_question':('question',B.QUESTION),'delete_question':('event',B.EVENT),
    'create_questionnaire':('questionnaire',B.QUESTIONNAIRE),'update_questionnaire':('questionnaire',B.QUESTIONNAIRE),
    'change_questionnaire':('questionnaire',B.QUESTIONNAIRE),'delete_questionnaire':('event',B.EVENT),
}
ACTIONS.update(BANK_ACTIONS)
READERS={F.PLAN:F.get_plan,F.TASK:F.get_task,F.RECORD:F.get_record,F.TEMPLATE:F.get_template,
         B.QUESTION:B.get_question,B.QUESTIONNAIRE:B.get_questionnaire,B.EVENT:B.get_event}
PEOPLE={'assigned_to','created_by','recorded_by','reviewed_by','retired_by',
        'activated_by','closed_by','discarded_by','actor','changed_by','published_by'}


def decorate(value):
    users={frappe.session.user}
    def collect(node):
        if isinstance(node,dict):
            for k,v in node.items():
                if k in PEOPLE and isinstance(v,str) and v:users.add(v)
                elif isinstance(v,(list,dict)):collect(v)
                elif k in ('before_snapshot','after_snapshot','policy_json') and isinstance(v,str):
                    try:collect(json.loads(v))
                    except ValueError:frappe.throw('随访原版本内容无效，请核对原始记录。')
        elif isinstance(node,list):
            for row in node:collect(row)
    collect(value)
    if len(users)>500:frappe.throw('当前页涉及人员过多，请缩小业务范围。')
    names=frappe.get_all('User',filters={'name':['in',sorted(users)]},fields=['name','full_name'],limit_page_length=501)
    return dict(value,people={r.name:r.full_name or r.name for r in names})


def target(doctype,name):
    if doctype not in READERS:F.deny()
    value=READERS[doctype](name)
    if doctype in (F.PLAN,F.TASK,F.RECORD):
        row=value[{F.PLAN:'plan',F.TASK:'task',F.RECORD:'record'}[doctype]]
        patient=frappe.get_doc('Patient',row['patient']);patient.check_permission('read');patient.apply_fieldlevel_read_permissions()
        value['current_patient_name']=patient.get('patient_name') or patient.name
    if doctype == F.RECORD and value['values'].get('revisit_on'):
        events = frappe.get_list(F.EVENT, filters={'record': name, 'action': F.REVISIT_EVENT},
                                 fields=['event_time', 'actor', 'reason', 'before_snapshot'], limit_page_length=1)
        if events:
            events[0]['visit_checked'] = bool(json.loads(events[0].pop('before_snapshot', None) or '{}').get('checked_encounter'))
        value['revisit_review'] = events[0] if events else None
    if doctype==F.TASK:value['inpatient_record']=F.read(F.PLAN,value['task']['followup_plan']).inpatient_record
    if doctype==F.TEMPLATE:
        doc=F.read(doctype,name)
        change=F.can_plan() and (F.is_manager() or doc.created_by==frappe.session.user or 'Rehab Clinical Reviewer' in business_functions())
        value['can_change']=change and doc.status in ('Draft','Published')
        value['can_publish']=change and doc.status=='Draft' and (frappe.session.user=='Administrator' or bool(set(F.CLINICAL_ROLES).intersection(business_functions())))
    return value


def request_key(request_id):
    if not isinstance(request_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,128}',request_id):frappe.throw('请提供有效的原操作请求号。')
    return digest([frappe.session.user,request_id])


def result(doc):
    # Always recheck current native and assignment scope before returning data.
    doctype,name=doc.target_doctype,doc.target_name
    original=None
    if doctype in B.PARENTS and not frappe.db.exists(doctype,name):
        original=dict(doctype=doctype,name=name)
        name=B.deletion_proof(doctype,name);doctype=B.EVENT
    current=target(doctype,name)
    return decorate(dict(request_id=doc.request_id,action=doc.action,applied_version=doc.applied_version,
                         accepted=True,target_doctype=doctype,target_name=name,original_target=original,result=current))


@business_whitelist(methods=['POST'])
@atomic
def command(action,request_id,data):
    F.catalog_access();actor_lock()
    if action not in ACTIONS:frappe.throw('不支持的随访操作。')
    data=F.rule(parsed,data)
    if not isinstance(data,dict) or 'request_id' in data:frappe.throw('随访操作参数无效。')
    identity=request_key(request_id);fingerprint=digest(dict(action=action,data=data))
    previous=frappe.db.sql(f'select name,request_digest from `tab{COMMAND}` where name=%s for update',(identity,),as_dict=True)
    if previous:
        if previous[0].request_digest!=fingerprint:frappe.throw('同一请求号不能用于不同的随访内容。')
        return result(frappe.get_doc(COMMAND,identity))
    function=getattr(B if action in BANK_ACTIONS else F,action);arguments=dict(data)
    signature=inspect.signature(function)
    if 'request_id' in signature.parameters:arguments['request_id']=request_id
    try:signature.bind(**arguments)
    except TypeError:frappe.throw('随访操作字段不完整或包含未知字段。')
    saved=function(**arguments)
    field,doctype=ACTIONS[action];row=saved[field]
    with followup_operation('command_create'):
        doc=frappe.get_doc(dict(doctype=COMMAND,name=identity,identity_key=identity,actor=frappe.session.user,request_id=request_id,
            action=action,request_digest=fingerprint,target_doctype=doctype,target_name=row['name'],applied_version=str(row['modified']))).insert(ignore_permissions=True)
    return result(doc)


@business_whitelist(methods=['POST'])
def receipt(request_id):
    F.catalog_access();identity=request_key(request_id)
    if not frappe.db.exists(COMMAND,identity):return dict(found=False,request_id=request_id)
    doc=frappe.get_doc(COMMAND,identity)
    if doc.actor!=frappe.session.user:F.deny()
    return dict(found=True,**result(doc))


@business_whitelist()
def options(inpatient_record=None):
    return decorate(dict(F.get_options(inpatient_record),actor=frappe.session.user))


@business_whitelist()
def detail(doctype,name):
    if doctype in B.PARENTS and not frappe.db.exists(doctype,name):
        return decorate(B.get_event(B.deletion_proof(doctype,name)))
    return decorate(target(doctype,name))


@business_whitelist()
def history(name,kind='events',page=1):
    return decorate(F.get_history(name,kind,page))


@business_whitelist()
def bank_queue(view='questions',values=None,page=1):
    return decorate(B.queue(view,values,page))


@business_whitelist()
def bank_options(company=None,department=None,entity=None,search='',diagnosis=None):
    return decorate(B.options(company,department,entity,search,diagnosis))


@business_whitelist()
def bank_history(doctype,name,page=1):
    return decorate(B.history(doctype,name,page))


@business_whitelist()
def queue(view='plans',values=None,page=1):
    F.catalog_access() if view in ('templates','commands') else F.access()
    values=F.rule(parsed,values or {})
    allowed={'search','company','status','followup_type','plan','admitted_from','admitted_to','discharged_from','discharged_to'}
    if not isinstance(values,dict) or set(values)-allowed:frappe.throw('随访查询条件无效。')
    values={k:v for k,v in values.items() if v not in (None,'')}
    company=values.get('company')
    if company and not F._visible_link('Company',company):F.deny()
    if view=='commands':
        page=F.rule(F.number,page,'页码',1,10000);clauses=[]
        for dt in READERS:
            try:scope=_query_for(dt,frappe.session.user)
            except frappe.PermissionError:continue
            company_scope=(' and target_name in (select name from `tab'+dt+'` where company='+frappe.db.escape(company)+')') if company else ''
            visible='(target_name in ('+scope+')'+company_scope+')'
            if dt in B.PARENTS:
                event_scope=_query_for(B.EVENT,frappe.session.user)
                event_company=(' and company='+frappe.db.escape(company)) if company else ''
                visible+=' or target_name in (select target_name from `tab'+B.EVENT+'` where action=\'Deleted\' and target_doctype='+frappe.db.escape(dt)+' and name in ('+event_scope+')'+event_company+')'
            clauses.append('(target_doctype='+frappe.db.escape(dt)+' and ('+visible+'))')
        if not clauses:return dict(rows=[],total=0,page=page,page_size=F.PAGE_SIZE,people={})
        where='actor=%s and ('+' or '.join(clauses)+')';params=[frappe.session.user]
        if values.get('search'):where+=' and request_id like %s';params.append(F.literal(values['search']))
        rows=frappe.db.sql(f'select request_id,action,target_doctype,target_name,applied_version,creation from `tab{COMMAND}` where '+where+' order by creation desc,name limit %s offset %s',[*params,F.PAGE_SIZE,(page-1)*F.PAGE_SIZE],as_dict=True)
        for row in rows:
            row['company']=frappe.db.get_value(row.target_doctype,row.target_name,'company')
            if not row['company'] and row.target_doctype in B.PARENTS:
                row['company']=B.read(B.EVENT,B.deletion_proof(row.target_doctype,row.target_name)).company
        total=frappe.db.sql(f'select count(*) from `tab{COMMAND}` where '+where,params)[0][0]
        return dict(rows=rows,total=total,page=page,page_size=F.PAGE_SIZE,people={})
    if view=='admissions':
        return decorate(F.get_admissions(page=page,**{k:v for k,v in values.items() if k in {'search','company','admitted_from','admitted_to','discharged_from','discharged_to'}}))
    if view=='plans':return decorate(F.get_board(page=page,**{k:v for k,v in values.items() if k in {'search','company','status','followup_type'}}))
    if view=='templates':
        # Existing native template scope also includes current draft ownership.
        dt=F.TEMPLATE;fields=['name','title','company','followup_type','status','version','modified']
        statuses=('Draft','Published','Retired')
    elif view=='tasks':dt=F.TASK;fields=list(F.TASK_FIELDS);statuses=('Pending','Completed','Not Completed','Cancelled','Superseded')
    elif view=='records':
        dt=F.RECORD;fields=['name','followup_plan','followup_task','patient','company','status','performed_at','outcome','recorded_by','submitted_at','modified'];statuses=('Draft','Submitted','Discarded')
    else:frappe.throw('未知随访列表。')
    page=F.rule(F.number,page,'页码',1,10000);filters={}
    if company:filters['company']=company
    if values.get('status'):
        if values['status'] not in statuses:frappe.throw('随访查询状态无效。')
        filters['status']=values['status']
    if values.get('plan'):
        if dt==F.TEMPLATE:frappe.throw('模板不能按患者计划查询。')
        F.read(F.PLAN,values['plan']);filters['followup_plan']=values['plan']
    table=frappe.qb.DocType(dt)
    def query(selected,start=0,length=0):
        q=frappe.get_list(dt,fields=selected,filters=filters,order_by='modified desc,name',start=start,limit_page_length=length,run=False)
        if values.get('search'):
            pattern=F.literal(values['search'])
            condition=table.name.like(pattern)
            if dt==F.TEMPLATE:condition=condition|table.title.like(pattern)|table.followup_type.like(pattern)
            else:
                condition=condition|table.patient.isin(F.visible_patient_query(values['search']))|table.followup_plan.like(pattern)
                if dt==F.RECORD:condition=condition|table.followup_task.like(pattern)
            q=q.where(condition)
        return q.run(as_dict=True)
    rows=query(fields,(page-1)*F.PAGE_SIZE,F.PAGE_SIZE)
    if dt!=F.TEMPLATE:
        for row in rows:
            patient=frappe.get_doc('Patient',row.patient);patient.check_permission('read');patient.apply_fieldlevel_read_permissions()
            row['patient_name']=patient.get('patient_name') or patient.name
    total=query([{'COUNT':'name','as':'total'}])[0].total
    return decorate(dict(rows=rows,total=int(total),page=page,page_size=F.PAGE_SIZE))


@business_whitelist()
def inbox(bucket='all', page=1, summary=0):
    """Personal work only. A reminder is not a booking or a patient notification."""
    from rehab.protocol_permissions import fields_allowed

    F.access()
    page = F.rule(F.number, page, '页码', 1, 10000)
    from datetime import timedelta
    today = str(F.getdate())
    horizon = str(F.getdate(today) + timedelta(days=7))
    scopes = {'all': '1=1', 'due': 'due_on <= %s', 'future': 'due_on > %s',
              'today': 'due_on = %s', 'overdue': 'due_on < %s',
              'week': 'due_on > %s and due_on <= %s',
              'revisit': "kind = 'revisit'", 'contact': "kind = 'contact'"}
    if bucket not in scopes:
        frappe.throw('随访待办筛选条件无效。')
    actor = frappe.session.user
    result = dict(today=today, all=0, total=0, due=0, overdue=0, revisits=0, upcoming=0, rows=[],
                  page=page, page_size=F.PAGE_SIZE)
    roles = sorted(set(F.ROLES).intersection(business_functions()))
    if not roles:
        return result
    for dt, fields in (
        (F.PLAN, {'status', 'contact_allowed', 'contact_withdrawn_at', 'patient', 'company', 'inpatient_record'}),
        (F.TASK, {'followup_plan', 'node_label', 'due_on', 'assigned_to', 'assigned_role', 'patient',
                  'company', 'inpatient_record', 'status', 'completed_record'}),
        (F.RECORD, {'record_json', 'recorded_by', 'followup_task', 'followup_plan', 'status', 'outcome'}),
    ):
        if not fields_allowed(dt, fields):
            F.deny()
    # Use permission-scoped task and record subqueries before counting or paging.
    # A completed contact can retain an outstanding review after normal plan closure.
    tasks = _query_for(F.TASK, actor)
    records = _query_for(F.RECORD, actor)
    sql = f"""
        select t.name, t.patient, t.company, t.followup_plan, t.node_label,
               if(t.status='Pending','contact','revisit') kind, r.name record_name,
               if(t.status='Pending', cast(t.due_on as char),
                  json_value(r.record_json,'$.revisit_on')) due_on
        from `tab{F.TASK}` t
        join `tab{F.PLAN}` p on p.name=t.followup_plan and t.patient=p.patient
           and t.company=p.company and t.inpatient_record=p.inpatient_record
        left join `tab{F.RECORD}` r on r.name=t.completed_record and r.followup_task=t.name
           and r.followup_plan=p.name and r.recorded_by=t.assigned_to and r.patient=t.patient and r.company=t.company
        where t.name in ({tasks}) and t.assigned_to=%s and t.assigned_role in %s
          and t.docstatus=0 and p.docstatus=0 and p.contact_allowed=1 and p.contact_withdrawn_at is null
          and ((t.status='Pending' and p.status='Active') or
               (t.status='Completed' and p.status in ('Active','Closed') and r.status='Submitted'
                and r.outcome='Completed' and r.name in ({records})
                and json_value(r.record_json,'$.revisit_on') is not null and not exists
                (select 1 from `tab{F.EVENT}` e where e.record=r.name and e.action=%s)))
    """
    params = [actor, tuple(roles), F.REVISIT_EVENT]
    condition = scopes[bucket]
    selection = [today, horizon] if bucket == 'week' else ([today] if '%s' in condition else [])
    counts = frappe.db.sql(
        f"""select count(*), sum(due_on<=%s), sum(due_on<%s), sum(kind='revisit'),
                   sum(due_on > %s and due_on <= %s), sum({condition})
            from ({sql}) personal""", [today, today, today, horizon, *selection, *params])[0]
    result.update(zip(('all', 'due', 'overdue', 'revisits', 'upcoming', 'total'), (int(n or 0) for n in counts)))
    if str(summary) == '1' or not result['total']:
        return result
    rows = frappe.db.sql(f"""select * from ({sql}) personal where {condition}
                          order by due_on, name limit %s offset %s""",
                         [*params, *selection, F.PAGE_SIZE, (page-1)*F.PAGE_SIZE], as_dict=True)
    for row in rows:
        patient = frappe.get_doc('Patient', row.patient)
        patient.check_permission('read')
        patient.apply_fieldlevel_read_permissions()
        row['patient_name'] = patient.get('patient_name') or patient.name
    return dict(result, rows=rows)
