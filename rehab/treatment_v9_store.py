"""Source-scoped private workflow versions, history, and request receipts."""
import frappe
from rehab import clinical_v8_store as V8
from rehab import scheduling_api as scheduling
from rehab import patient_v7_api as V
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.patient_portal_rules import canonical
from rehab.protocol_api import version
from rehab.treatment_v9_models import controlled
from rehab.treatment_v9_rules import object_value,text,EDITABLE

RECORD='Rehab Treatment Workspace'
EVENT='Rehab Treatment Workspace Event'
OP='Rehab Treatment Workspace Operation'
PUBLIC=V8.PUBLIC
plain=V8.plain
rule=V8.rule
deny=V8.deny
context=V8.context
roles=V8.roles
doctor=V8.doctor
clinical=V8.clinical
manager=V8.manager
can_write=V8.can_write
staff=V8.staff
def access():V8.access();scheduling._access()

def order_header(doc):
    if not doc:return {}
    return plain({'name':doc.name,**{field:doc.get(field) for field in ('status','modified','therapy_type','order_digest') if V.P.allowed('Rehab Order',{field})}})

def task_encounter(task, order, lock=False):
    from rehab.protocol_permissions import fields_allowed
    from rehab.treatment_hold_rules import order_encounter

    key = order_encounter(order)
    if not key:
        frappe.throw('任务缺少明确的本次就诊，请先核对原医嘱。')
    if (task.patient, task.company) != (order.patient, order.company):
        deny('治疗任务与医嘱的患者或机构不一致。')
    if (key.startswith('pe:') and not task.get('rehab_group_session')
            and task.assigned_to == frappe.session.user and 'Rehab Therapist' in roles()
            and fields_allowed(order.doctype, {'patient', 'company', 'care_setting', 'patient_encounter'})):
        # Verify the exact linked visit for the responsible therapist's task.
        # This projection grants no access to the encounter form.
        visit = frappe.db.get_value('Patient Encounter', key[3:], ['patient', 'company', 'docstatus'],
                                    as_dict=True, for_update=lock)
        if not visit or (visit.patient, visit.company) != (task.patient, task.company) or visit.docstatus == 2:
            deny('关联的门诊接诊已作废或与本次任务不一致。')
    else:
        if key.startswith("ip:"):
            from rehab.clinical_job_scope import verify_task_admission
            if verify_task_admission(task, order, lock=lock):
                return key
        try:
            context(task.patient, key)
        except frappe.PermissionError:
            if key.startswith('ip:') and task.assigned_to == frappe.session.user:
                deny('无法核对本次住院来源。请联系医院管理员核对患者、机构及本次住院记录（Inpatient Record）的读取权限和科室范围。')
            raise
    return key


def task_context(doctype, source_name, patient, company, encounter, episode, for_arrival=False):
    task, _, key = source(doctype, source_name, for_arrival=for_arrival)
    if (task.patient, task.company, key) != (patient, company, encounter):deny()
    if episode:
        from rehab.patient_episode_api import selected_sources
        if task.rehab_order not in selected_sources(episode, patient, key)['sources']['orders']:
            deny('本次治疗任务的医嘱与疗程关联不一致。')
    return task, key


def source(doctype,name,for_arrival=False):
    access();name=V.ident(name)
    if doctype=='Rehab Treatment Task':
        from rehab.treatment_workstation_api import get_task
        if not for_arrival:get_task(name)
        doc=scheduling._read(name);order=scheduling._order(doc.rehab_order)
        return doc,order,task_encounter(doc,order)
    elif doctype=='Rehab Nursing Task':
        from rehab.nursing_workbench_api import nursing_source,sources
        doc=nursing_source(name);_,order=sources(doc)
    elif doctype=='Rehab Treatment Execution':
        from rehab.execution_api import _read
        original=frappe.get_doc(doctype,name)
        _,order,doc=_read(original.treatment_task)
        if not doc or doc.name!=name:deny()
    elif doctype=='Rehab Clinical Record':
        from rehab.care_api import read_record
        doc=read_record(name);order=scheduling._order(doc.rehab_order)
    elif doctype=='Rehab Order':doc=order=scheduling._order(name)
    else:deny('治疗来源类型无效。')
    from rehab.treatment_hold_rules import order_encounter
    key=order_encounter(order)
    if not key:frappe.throw('原业务缺少明确的本次就诊关联。')
    context(doc.patient,key)
    return doc,order,key

def read(name,lock=False,kind=None):
    access();doc=frappe.get_doc(RECORD,V.ident(name),for_update=lock)
    if kind and doc.kind!=kind:frappe.throw('记录类别不一致。')
    value=object_value(doc.content_json)
    arrival = doc.kind == 'Arrival' and not doc.patient_episode
    task_bound = (arrival or doc.kind == 'FeeIntent') and doc.source_doctype == scheduling.TASK
    if doc.kind=='SchedulePreference':
        if doc.author!=frappe.session.user:deny()
    elif doc.patient and not task_bound:context(doc.patient,doc.encounter_key,doc.patient_episode)
    elif not doc.company or not _visible_link('Company',doc.company):deny()
    if doc.source_doctype:
        if task_bound:
            original,key=task_context(doc.source_doctype,doc.source_name,doc.patient,doc.company,doc.encounter_key,
                                      doc.patient_episode,for_arrival=arrival)
        elif doc.kind=='Output' and value.get('mode')=='nursing_sheet_print':
            from rehab.nursing_sheet import read_output
            original,_,key=read_output(doc)
        elif doc.kind=='NursingHandoff' and doc.source_doctype=='Rehab Nursing Task':
            from rehab.treatment_v9_nursing import read_handoff_source
            original,_,key=read_handoff_source(doc)
        elif doc.kind in ('LateEntry','RecordAmendment'):
            from rehab.treatment_v9_records import source_record
            original,_,key=source_record(doc)
        else:original,_,key=source(doc.source_doctype,doc.source_name)
        if (original.patient,original.company,key)!=(doc.patient,doc.company,doc.encounter_key):deny()
    for ref in value.get('native_refs',[]):
        if not (task_bound and (ref['doctype'],ref['name'])==(doc.source_doctype,doc.source_name)):
            source(ref['doctype'],ref['name'])
    if doc.kind=='Output' and doc.author!=frappe.session.user:deny('仅本次导出申请人可读取输出。')
    if doc.kind=='InterruptDraft' and doc.author!=frappe.session.user:deny('仅原执行人可读取本人未提交的中断草稿。')
    if doc.kind=='NursingHandoff':
        if frappe.session.user not in (doc.author,doc.responsible,doc.reviewer) and not manager():deny('仅本次交接责任人可调阅交接内容。')
    if doc.kind in ('LateEntry','RecordAmendment') and doc.source_doctype!='Rehab Treatment Task':deny()
    if digest(value)!=doc.content_digest:frappe.throw('治疗内容摘要不一致，请核对原始记录。')
    return doc

def public(doc,detail=True):
    result=plain({k:doc.get(k) for k in PUBLIC})
    if doc.patient:result['patient_name']=V.P.patient_doc(doc.patient).patient_name
    for key in ('author','responsible','reviewer'):
        if doc.get(key):result[key+'_name']=frappe.db.get_value('User',doc.get(key),'full_name') or '姓名未登记'
    if detail:result['content']=object_value(doc.content_json)
    return result

def log(doc,action,note='',before=None):
    with controlled():
        event=frappe.get_doc(dict(doctype=EVENT,record=doc.name,actor=frappe.session.user,action=action,
            before_digest=before,after_digest=doc.content_digest,snapshot_json=canonical(public(doc)),note=note)).insert(ignore_permissions=True)
    return event.name

def save(doc,action,note=''):
    before=frappe.db.get_value(RECORD,doc.name,'content_digest') if not doc.is_new() else None
    with controlled():doc.save(ignore_permissions=True)
    read(doc.name);log(doc,action,note,before)
    return public(doc)

def create(kind,title,value,company='',patient='',encounter='',episode='',source_doctype='',source_name='',responsible='',reviewer='',previous=None,status='Draft'):
    access()
    if not can_write():deny()
    value=rule(object_value,value)
    arrival = kind == 'Arrival' and not episode
    if (arrival or kind == 'FeeIntent') and source_doctype == scheduling.TASK:
        task_context(source_doctype, source_name, patient, company, encounter, episode, for_arrival=arrival)
    elif patient:
        visit=context(patient,encounter,episode)
        if visit.company!=company:deny()
    if company and not _visible_link('Company',company):deny()
    if not patient and kind!='SchedulePreference' and not company:deny()
    prior=read(previous,True,kind) if previous else None
    if prior and (prior.company or '',prior.patient or '',prior.encounter_key or '',prior.patient_episode or '',prior.source_doctype or '',prior.source_name or '')!=(company or '',patient or '',encounter or '',episode or '',source_doctype or '',source_name or ''):deny('新版不能更换患者、就诊、疗程或原来源。')
    name=frappe.generate_hash(length=12)
    revision=1
    if prior:
        revision=int(frappe.db.sql('select coalesce(max(revision),0) from `tabRehab Treatment Workspace` where root_record=%s',(prior.root_record,))[0][0])+1
    with controlled():
        # Explicitly blank links prevent a user's default Patient from being
        # injected into cross-patient output or personal preference records.
        doc=frappe.get_doc(dict(doctype=RECORD,name=name,kind=kind,title=rule(text,title,'名称',True,160),company=company or '',
            patient=patient or '',encounter_key=encounter or '',patient_episode=episode or '',
            source_doctype=source_doctype or '',source_name=source_name or '',root_record=prior.root_record if prior else name,
            previous_record=prior.name if prior else None,revision=revision,status=status,author=frappe.session.user,
            responsible=responsible or None,reviewer=reviewer or None,content_json=canonical(value),content_digest=digest(value))).insert(ignore_permissions=True,set_name=name)
    read(doc.name);log(doc,'Created')
    return doc

def edit(doc,expected,value,action='Saved'):
    version(doc,expected)
    if not can_write() or doc.status not in EDITABLE and not (doc.kind=='Arrival' and doc.status=='Cancelled'):deny('当前版本已提交或本人没有修改权限。')
    doc.content_json=canonical(rule(object_value,value));doc.content_digest=digest(value)
    return save(doc,action)

def records(kinds,filters=None,page=1,limit=20):
    filters=filters or {};criteria={'kind':['in',kinds]}
    for key in ('patient','company','patient_episode','status','source_doctype','source_name','author','responsible'):
        if filters.get(key):criteria[key]=V.ident(filters[key])
    if filters.get('encounter'):criteria['encounter_key']=V.ident(filters['encounter'])
    names=frappe.get_all(RECORD,filters=criteria,pluck='name',order_by='modified desc,name',limit_page_length=2001)
    if len(names)>2000:frappe.throw('请缩小患者、日期或状态范围后查询。')
    rows=[]
    for name in names:
        doc=V.quietly(lambda:read(name))
        if doc:rows.append(public(doc))
    return dict(rows=rows[(page-1)*limit:page*limit],total=len(rows),page=page,has_more=page*limit<len(rows))

def refs_for(doc):return [dict(kind='record',name=doc.name)]
def verify_refs(refs):
    for ref in refs:
        kind=ref.get('kind')
        if kind=='record':read(ref['name'])
        elif kind in ('task','order','nursing','execution'):
            source({'task':'Rehab Treatment Task','order':'Rehab Order','nursing':'Rehab Nursing Task','execution':'Rehab Treatment Execution'}[kind],ref['name'])
        elif kind=='record_source':source('Rehab Clinical Record',ref['name'])
        elif kind=='visit':context(ref['patient'],ref['name'])
        elif kind=='company':
            if not _visible_link('Company',ref['name']):deny()
        elif kind=='transfer':
            from rehab.transfer_api import read as transfer_read
            transfer_read(ref['name'])
        elif kind=='interruption':
            from rehab.interruption_api import source as interruption_read
            interruption_read(ref['name'])
        else:deny('回执缺少可复核的原始业务。')

def history(doc):
    read(doc.name)
    rows=frappe.get_all(EVENT,filters={'record':doc.name},fields=['name','actor','action','creation','note','before_digest','after_digest'],order_by='creation,name',limit_page_length=501)
    if len(rows)>500:frappe.throw('请按时间段申请完整审计。')
    for row in rows:row['actor_name']=frappe.db.get_value('User',row.actor,'full_name') or '姓名未登记'
    return plain(rows)

def notify(doc,user,title):
    if not user:return dict(status='Unavailable')
    return V.notify_user(user,title,'/rehab/04/'+('05' if doc.kind.startswith('Nursing') else '06')+'?record='+doc.name,RECORD,doc.name)
