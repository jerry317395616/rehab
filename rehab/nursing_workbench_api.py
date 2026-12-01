"""Source-scoped nursing views; established clinical APIs remain authoritative."""
from rehab.function_access import business_whitelist, business_functions
import json
from collections import Counter
from datetime import timedelta
import frappe
from frappe.utils import get_datetime,now_datetime,nowdate,get_system_timezone
from rehab import nursing_api as N,care_api as C,care_catalog as catalog,care_workbench_api as CW,scheduling_api as S,schedule_workbench_api as W
from rehab.inpatient_context import readable_document,current_admission
from rehab.assessment_rules import digest
from rehab.care_view_rules import field_sections,actual_minutes
from rehab.nursing_view_rules import task_state
from rehab.screening_api import atomic

META=set(CW.META)|{'nursing_task','recorded_by','actual_end'}
PARENT=set(W.TASK_FIELDS)|{'name','therapy_session'}

def access():
    catalog.require_access()
    if not W.allowed(N.TASK,set(N.PUBLIC)) or not W.allowed(C.RECORD,META) or not W.allowed('Patient',{'patient_name'}):S._deny('护理任务、患者或执行记录来源字段不可完整读取。')

def nursing_source(name):
    access();doc=N.read_task(name)
    if not W._visible_link(N.TASK,name):S._deny('护理任务超出当前读取范围。')
    return doc

def sources(doc):
    if not W.allowed(S.TASK,PARENT):S._deny('关联治疗任务的来源字段不可完整读取。')
    parent=S._read(doc.treatment_task);order=W.read_order(doc.rehab_order)
    if not order:S._deny('医嘱内容及签署来源不可完整读取。')
    if parent.rehab_order!=doc.rehab_order or any(parent.get(k)!=doc.get(k) or order.get(k)!=doc.get(k) for k in ('patient','company','therapy_type')):frappe.throw('护理任务的患者、机构、项目或医嘱关联不一致，须核对来源。')
    return parent,order

def record_rows(names,maximum=10000):
    if not names:return [],{}
    filters={'nursing_task':['in',names],'kind':'Nursing'}
    rows=frappe.get_list(C.RECORD,filters=filters,fields=['name',*sorted(META)],order_by='creation desc,name desc',limit_page_length=maximum+1)
    if len(rows)>maximum:frappe.throw('护理记录过多，请缩小日期或患者范围。')
    raw=frappe.db.sql('select nursing_task,count(*) n from `tabRehab Clinical Record` where kind=%s and nursing_task in ('+','.join(['%s']*len(names))+') group by nursing_task',['Nursing',*names],as_dict=True)
    counts={r.nursing_task:r.n for r in raw};visible=Counter(r.nursing_task for r in rows)
    return rows,{name:visible[name]==counts.get(name,0) for name in names}

@business_whitelist()
def get_options():
    access();return dict(date=nowdate(),now=str(now_datetime()),timezone=get_system_timezone(),default_scope='mine' if 'Rehab Nurse' in business_functions() and not S.is_manager() else 'visible',can_assign=N.can_assign(),can_configure=S.is_manager())

@business_whitelist()
def get_queue(date=None,end_date=None,scope='mine',view='all',search='',company='',department='',assigned_to='',patient='',therapy_type='',care_setting='',page=1,treatment_status=''):
    return _queue(date,end_date,scope,view,search,company,department,assigned_to,patient,therapy_type,care_setting,page,treatment_status=treatment_status)


def _queue(date=None,end_date=None,scope='mine',view='all',search='',company='',department='',assigned_to='',patient='',therapy_type='',care_setting='',page=1,all_rows=False,treatment_status=''):
    access();day=W.day_value(date or nowdate());last=W.day_value(end_date or day);page=S._rule(S.integer,page,'页码')
    if last<day or (get_datetime(last)-get_datetime(day)).days>30:frappe.throw('请选择不超过31天的护理计划日期范围。')
    if scope not in ('mine','visible') or view not in ('all','verify','mismatch','execution','draft','completed','checked','closed','unknown') or not 1<=page<=10000:frappe.throw('护理待办查询条件无效。')
    if treatment_status and treatment_status not in (*S.ACTIVE,*S.CLOSED,'Unavailable'):frappe.throw('治疗任务状态无效。')
    filters=W.common(company,department,patient)
    if therapy_type:
        if not W._visible_link('Therapy Type',therapy_type):S._deny('护理项目超出读取范围。')
        filters['therapy_type']=therapy_type
    if care_setting:
        if care_setting not in ('Inpatient','Outpatient','Bedside'):frappe.throw('护理场景无效。')
        filters['care_setting']=care_setting
    # The upper boundary is exclusive, including no task from the next day.
    filters['due_at']=['>=',day+' 00:00:00']
    if scope=='mine':filters['assigned_to']=frappe.session.user
    elif assigned_to:filters['assigned_to']=W.text(assigned_to,'护理人员')
    q=frappe.get_list(N.TASK,filters=filters,fields=['name',*sorted(set(N.PUBLIC))],run=False,order_by='due_at asc,name asc',limit_page_length=2001)
    t=frappe.qb.DocType(N.TASK);q=q.where(t.due_at<str(get_datetime(last)+timedelta(days=1)))
    term=W.text(search,'检索词',100)
    if term:
        from rehab.patient_center_api import literal
        p=frappe.qb.DocType('Patient');pq=frappe.get_list('Patient',fields=['name'],run=False,limit_page_length=0,order_by=None);condition=p.name.like(literal(term))|p.patient_name.like(literal(term))
        if frappe.get_meta('Patient').has_field('rehab_name_search'):condition|=p.rehab_name_search.like(literal(term.lower().replace(' ','')))
        q=q.where(t.patient.isin(pq.where(condition))|t.name.like(literal(term))|t.rehab_order.like(literal(term))|t.treatment_task.like(literal(term))|t.therapy_type.like(literal(term)))
    rows=q.run(as_dict=True)
    if len(rows)>2000:frappe.throw('护理任务超过2000项，请限定日期、患者、机构或科室。')
    parent_fields={'patient','company','therapy_type','rehab_order','starts_at','ends_at','status'}
    if not W.allowed(S.TASK,parent_fields):S._deny('当前账号不能完整读取关联治疗时段与执行状态。')
    parents=frappe.get_list(S.TASK,filters={'name':['in',list({r.treatment_task for r in rows}) or ['__none__']]},fields=['name',*sorted(parent_fields)],limit_page_length=2001)
    parent_index={p.name:p for p in parents}
    records,complete=record_rows([r.name for r in rows]);group={}
    for r in records:group.setdefault(r.nursing_task,[]).append(r)
    people={};executions={}
    for row in rows:
        parent=parent_index.get(row.treatment_task)
        if parent and any(row.get(k)!=parent.get(k) for k in ('patient','company','therapy_type','rehab_order')):frappe.throw('护理任务与原治疗来源关联不一致。')
        row.update(treatment_task_status=parent.status if parent else 'Unavailable',treatment_starts_at=str(parent.starts_at) if parent else None,treatment_ends_at=str(parent.ends_at) if parent else None)
        if row.patient not in people:people[row.patient]=readable_document('Patient',row.patient)
        person=people[row.patient];row['patient_name']=person.patient_name if person else '患者身份不可读取'
        row['view_state']=task_state(row,group.get(row.name,[]),complete[row.name]);row['record']=next((r.name for r in group.get(row.name,[]) if r.status in ('Draft','Submitted')),None) if complete[row.name] else None
        if row.rehab_order not in executions:executions[row.rehab_order]=W.execution(W.read_order(row.rehab_order))
        row['execution']=executions[row.rehab_order]
    counts=Counter(r.view_state for r in rows);counts['all']=len(rows);counts['closed']=counts['cancelled']+counts['not_completed']
    selected=[r for r in rows if (not treatment_status or r.treatment_task_status==treatment_status) and (view=='all' or (r.view_state in ('cancelled','not_completed') if view=='closed' else r.view_state==view))]
    return dict(tasks=selected if all_rows else selected[(page-1)*20:page*20],total=len(rows),matched=len(selected),counts=dict(counts),page=page,has_more=not all_rows and page*20<len(selected),date=day,timezone=get_system_timezone(),basis='按计划护理日期和完整授权查询范围统计；仅核对完成不计实际护理工作量。')

def template_source(parent,record=None):
    if not W.allowed(CW.TEMPLATE,CW.TBODY):S._deny('护理表单及冻结来源字段不可读取。')
    form=readable_document(CW.TEMPLATE,record.template) if record else catalog.effective_template(parent.company,parent.therapy_type,'Nursing')
    if record and not form:S._deny('原护理表单超出读取范围。')
    if form and form.kind!='Nursing':frappe.throw('护理记录与表单类别不一致。')
    return form

def source_record(name,nursing_task):
    if not W.allowed(C.RECORD,CW.BODY):S._deny('护理记录正文或冻结快照字段不可读取。')
    doc=C.read_record(name)
    if doc.kind!='Nursing' or doc.nursing_task!=nursing_task:S._deny('记录与当前护理任务不一致。')
    if digest(json.loads(doc.schema_snapshot))!=doc.template_digest:frappe.throw('护理表单冻结快照校验失败。')
    if doc.status=='Submitted' and (doc.docstatus!=1 or C.record_digest(doc)!=doc.content_digest):frappe.throw('护理归档记录摘要校验失败。')
    return doc

def record_gate(doc,parent,order,record,form):
    if record and record.status!='Draft':return dict(ready=False,reason='护理记录已归档或取消，仅供查阅。')
    if not doc.requires_execution:return dict(ready=False,reason='本任务仅需医嘱核对，不要求实际护理执行记录。')
    if doc.status!='Verified':return dict(ready=False,reason='请先逐项核对一致，再填写实际护理记录。')
    if not form or form.status not in ('Published','Superseded'):return dict(ready=False,reason='当前没有可用的已发布护理表单，须核对表单配置。')
    messages=list(frappe.local.message_log or [])
    try:
        C._execution_access(parent,doc,order)
        if (not record or record.get('record_schema')) and catalog.requires_tcm_record(parent.company,parent.therapy_type):
            from rehab import course_workbench_api as courses
            view=courses.get_workspace(order.name)
            if not view['value']:frappe.throw('该中医项目须先启用疗程并确认必需节点。')
            from rehab.course_api import assert_task_gate
            assert_task_gate(parent,actual_start=record.actual_start if record else None)
        return dict(ready=True,reason='当前通过护理填写前置检查；保存及归档时重新核验。')
    except (frappe.ValidationError,frappe.PermissionError) as e:return dict(ready=False,reason=str(e))
    finally:frappe.local.message_log=messages

@business_whitelist()
def get_workspace(nursing_task):
    doc=nursing_source(nursing_task);parent,order=sources(doc);records,complete=record_rows([doc.name],100)
    if not complete[doc.name]:S._deny('护理执行记录来源范围不完整，须由有权限人员核对。')
    state=task_state(doc,records);own=doc.assigned_to==frappe.session.user and 'Rehab Nurse' in business_functions();active=doc.status in N.ACTIVE;has_record=any(r.status in ('Draft','Submitted') for r in records)
    person=readable_document('Patient',doc.patient)
    if not person:S._deny('当前患者身份不可读取。')
    admission=current_admission(doc.patient,doc.company,order.get('inpatient_record')) if doc.care_setting in ('Inpatient','Bedside') else None
    return dict(nursing={k:doc.get(k) for k in N.PUBLIC},task={k:parent.get(k) for k in PARENT},order={k:order.get(k) for k in ('name','patient','company','therapy_type','frequency','order_term','start_date','end_date','sessions_planned','inpatient_record','status','order_digest','reviewed_at','signed_at')},
        identity=dict(patient=person.name,patient_name=person.patient_name,inpatient_record=order.get('inpatient_record')),admission=admission,execution=W.execution(order),records=records,view_state=state,
        capabilities=dict(can_verify=bool(own and active and parent.status in S.ACTIVE and order.status in ('Pending Review','Awaiting Signature','Authorized') and state!='unknown' and not has_record),can_not_complete=bool(own and active and not has_record),can_cancel=bool(N.can_assign() and active and not has_record)),
        timezone=get_system_timezone(),now=str(now_datetime()),his_connected=False)

@business_whitelist()
def get_record_workspace(nursing_task,record=None):
    context=get_workspace(nursing_task);doc=nursing_source(nursing_task);parent,order=sources(doc);records=context['records']
    chosen=source_record(record,nursing_task) if record else next((source_record(r.name,nursing_task) for r in records if r.status in ('Draft','Submitted')),None)
    form=None;issue=''
    try:form=template_source(parent,chosen)
    except frappe.ValidationError as e:issue=str(e);frappe.clear_messages()
    data=C.result(chosen) if chosen else dict(record=None,schema=json.loads(form.schema_json) if form else None,answers={},points={})
    if not chosen and form and digest(data['schema'])!=form.schema_digest:frappe.throw('护理表单版本校验失败。')
    gate=record_gate(doc,parent,order,chosen,form)
    if issue:gate=dict(ready=False,reason=issue)
    own=doc.assigned_to==frappe.session.user and 'Rehab Nurse' in business_functions();valid=context['view_state']!='unknown'
    data['capabilities']=dict(can_create=bool(own and valid and not any(r.status in ('Draft','Submitted') for r in records) and gate['ready']),can_edit=bool(chosen and own and valid and chosen.status=='Draft' and chosen.recorded_by==frappe.session.user and gate['ready']),can_cancel=bool(chosen and chosen.status=='Draft' and (chosen.recorded_by==frappe.session.user or S.is_manager())))
    task={**context['task'],'execution':context['execution']}
    if W.allowed(S.TASK,{'clinical_notes_snapshot'}):task['clinical_notes_snapshot']=parent.clinical_notes_snapshot
    data.update(task=task,identity=context['identity'],records=records,gate=gate,template=dict(name=form.name,title=form.template_title,revision=form.revision,status=form.status) if form else None,sections=field_sections(data['schema']['fields']) if data['schema'] else {},
        timezone=get_system_timezone(),now=str(now_datetime()),actual_minutes=actual_minutes(chosen.actual_start,chosen.actual_end) if chosen else None,preview=not bool(chosen),context=context,closure=dict(native_state='来源请在治疗任务中核对',native_session=None,task_status=parent.status))
    return data

@business_whitelist(methods=['POST'])
@atomic
def verify(nursing_task,expected_modified,identity_checked,project_checked,frequency_checked,note=''):
    context=get_workspace(nursing_task)
    if not context['capabilities']['can_verify']:frappe.throw('当前任务不能重新核对；请核对指定护士、任务状态及已有执行记录。',frappe.PermissionError)
    N.verify(nursing_task,expected_modified,identity_checked,project_checked,frequency_checked,note);return get_workspace(nursing_task)

@business_whitelist(methods=['POST'])
@atomic
def close_task(nursing_task,expected_modified,action,reason):
    get_workspace(nursing_task);N.close_task(nursing_task,expected_modified,action,reason);return get_workspace(nursing_task)

@business_whitelist(methods=['POST'])
@atomic
def create_record(nursing_task):
    before=get_record_workspace(nursing_task)
    if not before['capabilities']['can_create']:
        if before['record']:return before
        frappe.throw(before['gate']['reason'])
    value=C.create_record(before['task']['name'],nursing_task);return get_record_workspace(nursing_task,value['record']['name'])

def prepare_record(nursing_task,name):
    doc=source_record(name,nursing_task);get_workspace(nursing_task);template_source(S._read(doc.treatment_task),doc)
    return doc

@atomic
def write_record(method,nursing_task,name,**values):
    prepare_record(nursing_task,name);getattr(C,method)(name=name,**values);return get_record_workspace(nursing_task,name)

@business_whitelist(methods=['POST'])
def save_record(nursing_task,name,expected_modified,answers,outcome='',adverse_event=None,adverse_notes='',actual_start=None,actual_end=None):
    return write_record('save_record',nursing_task,name,expected_modified=expected_modified,answers=answers,outcome=outcome,adverse_event=adverse_event,adverse_notes=adverse_notes,actual_start=actual_start,actual_end=actual_end)

@business_whitelist(methods=['POST'])
def submit_record(nursing_task,name,expected_modified,answers,outcome,adverse_event,adverse_notes='',actual_start=None,actual_end=None):
    return write_record('submit_record',nursing_task,name,expected_modified=expected_modified,answers=answers,outcome=outcome,adverse_event=adverse_event,adverse_notes=adverse_notes,actual_start=actual_start,actual_end=actual_end)

@business_whitelist(methods=['POST'])
def cancel_record(nursing_task,name,expected_modified,reason):return write_record('cancel_record',nursing_task,name,expected_modified=expected_modified,reason=reason)

@business_whitelist()
def get_events(nursing_task):
    nursing_source(nursing_task);fields={'nursing_task','action','actor','event_time','from_status','to_status','reason'}
    if not W.allowed(N.EVENT,fields):S._deny('护理流程留痕字段不可完整读取。')
    rows=frappe.get_list(N.EVENT,filters={'nursing_task':nursing_task},fields=['name',*fields],order_by='creation asc,name asc',limit_page_length=2001)
    if len(rows)>2000 or len(rows)!=frappe.db.count(N.EVENT,{'nursing_task':nursing_task}):S._deny('护理流程留痕来源范围不完整或过多，请限定范围核对。')
    return dict(events=rows)

@business_whitelist()
def resolve(treatment_task=None,code=None,record=None):
    access()
    if code:
        from rehab.care_print import resolve_task
        treatment_task=resolve_task(code)['treatment_task']
    if not W.allowed(S.TASK,PARENT):S._deny('治疗任务来源字段不可完整读取。')
    parent=S._read(treatment_task);order=W.read_order(parent.rehab_order)
    if not order:S._deny('关联医嘱来源不可完整读取。')
    rows=frappe.get_list(N.TASK,filters={'treatment_task':parent.name},fields=['name','status'],order_by='creation desc,name desc',limit_page_length=101)
    if len(rows)>100 or len(rows)!=frappe.db.count(N.TASK,{'treatment_task':parent.name}):S._deny('护理派工来源范围不完整或过多，须核对。')
    selected=None
    if record:
        reference=C.read_record(record)
        if reference.kind!='Nursing' or reference.treatment_task!=parent.name or reference.nursing_task not in {r.name for r in rows}:S._deny('护理记录与当前治疗任务不一致。')
        nursing_source(reference.nursing_task);selected=reference.nursing_task
    person=readable_document('Patient',parent.patient)
    if not person:S._deny('患者身份不可读取。')
    return dict(tasks=rows,selected_nursing=selected,treatment_task=parent.name,patient=parent.patient,patient_name=person.patient_name,therapy_type=parent.therapy_type,can_assign=N.can_assign() and parent.status in S.ACTIVE and not any(r.status in ('Assigned','Verified','Mismatch','Completed') for r in rows))

@business_whitelist()
def get_assignment_options(treatment_task):
    context=resolve(treatment_task);return {**N.get_options(treatment_task),'context':context}

@business_whitelist(methods=['POST'])
def assign(treatment_task,assigned_to,requires_execution=1,request_id=None):
    resolve(treatment_task);value=N.assign(treatment_task,assigned_to,requires_execution,request_id);return get_workspace(value['task']['name'])

@business_whitelist()
def search_points(nursing_task,search='',entry_kind='Body',page=1):
    doc=nursing_source(nursing_task);sources(doc);return CW.search_points(doc.treatment_task,search,entry_kind,page)

def history_rows(nursing_task,scope):
    doc=nursing_source(nursing_task);parent,order=sources(doc)
    if scope not in ('episode','patient'):frappe.throw('历史护理范围无效。')
    rows=frappe.get_list(C.RECORD,filters={'patient':doc.patient,'company':doc.company,'therapy_type':doc.therapy_type,'kind':'Nursing','status':'Submitted','docstatus':1},fields=['name',*sorted(META)],order_by='actual_start desc,name desc',limit_page_length=501)
    if len(rows)>500:frappe.throw('历史护理记录超过500项，请限定日期查阅。')
    result=[]
    for row in rows:
        source=W.read_order(row.rehab_order)
        if not source:continue
        if scope=='episode' and CW.history_identity(source)!=CW.history_identity(order):continue
        row['episode']=source.get('inpatient_record') or None;result.append(row)
    return result,'本次就诊的同项目护理归档记录' if scope=='episode' and order.get('inpatient_record') else '未关联就诊的同项目护理归档记录' if scope=='episode' else '本机构全部就诊的同项目护理归档记录'

@business_whitelist()
def get_history(nursing_task,scope='episode',page=1):
    rows,label=history_rows(nursing_task,scope);page=S._rule(S.integer,page,'页码')
    if not 1<=page<=10000:frappe.throw('历史页码无效。')
    return dict(records=rows[(page-1)*10:page*10],page=page,has_more=page*10<len(rows),scope_label=label)

@business_whitelist()
def get_history_record(nursing_task,name,scope='episode'):
    rows,label=history_rows(nursing_task,scope)
    if name not in {r.name for r in rows}:S._deny('历史护理记录不在当前患者、项目或就诊范围。')
    target=next(r for r in rows if r.name==name);doc=source_record(name,target.nursing_task);data=C.result(doc);data.update(capabilities=dict(can_edit=False,can_cancel=False),scope_label=label);return data

@business_whitelist()
def get_clock():
    access();return dict(date=nowdate(),now=str(now_datetime()),timezone=get_system_timezone())

@business_whitelist()
def get_order_options():
    access()
    if not W.allowed('Rehab Order',{'assigned_therapist'}):S._deny('医嘱人员来源字段不可读取。')
    from rehab.nursing_queries import get_options
    return get_options()

@business_whitelist()
def get_orders(patient=None,company=None,department=None,therapy_type=None,assigned_to=None,care_setting=None,status=None,order_term=None,start_date=None,end_date=None,inpatient_record=None,bed=None,search='',page=1):
    values=locals()
    access()
    from rehab.state import CONTENT_FIELDS,PROTECTED_FIELDS
    if not W.allowed('Rehab Order',set(CONTENT_FIELDS)|set(PROTECTED_FIELDS)|{'content_schema','order_digest'}):S._deny('护理医嘱查询来源字段不可完整读取。')
    from rehab.nursing_queries import get_orders as original
    return original(**values)

def report_access(args):
    access();fields={'status','completed_at','completed_by','requires_execution','patient','company','department','therapy_type','care_setting'}
    if not W.allowed(N.TASK,fields):S._deny('护理统计来源字段不可完整读取。')
    start=N.rule(N.date_value,args.get('start_date'),'统计开始日期',required=True);end=N.rule(N.date_value,args.get('end_date'),'统计结束日期',required=True)
    if end<start or (end-start).days>365:frappe.throw('请选择不超过366天的护理统计范围。')
    from rehab.nursing_queries import scoped_filters,date_filters
    filters=scoped_filters(company=args.get('company'),department=args.get('department'),therapy_type=args.get('therapy_type'),care_setting=args.get('care_setting'))+date_filters('completed_at',args.get('start_date'),args.get('end_date'))+[['status','=','Completed']]
    if args.get('staff'):filters.append(['completed_by','=',N.rule(N.validate_note,args['staff'],'实际执行人',required=True,maximum=140)])
    from rehab.activity_metrics import _visible_documents
    rows=_visible_documents(N.TASK,filters,{},limit=20000)
    if rows is None:frappe.throw('实际护理记录过多，请缩小统计时间范围。')
    records,complete=record_rows([r.name for r in rows],20000);group={}
    for row in records:
        doc=frappe.get_doc(C.RECORD,row.name)
        if not frappe.has_permission(C.RECORD,'read',doc=doc):
            complete[row.nursing_task]=False;continue
        group.setdefault(row.nursing_task,[]).append(row)
    for row in rows:
        linked=group.get(row.name,[])
        if (task_state(row,linked,complete[row.name])!='completed' or
            any(any(record.get(key)!=row.get(key) for key in ('patient','company','therapy_type','rehab_order','treatment_task')) for record in linked)):
            S._deny('护理完成量的归档来源或实际结束时间不一致，须核对原始记录。')
    return rows

@business_whitelist()
def get_workload(start_date,end_date,period='day',dimensions=None,company=None,department=None,therapy_type=None,staff=None,care_setting=None):
    return N.get_workload(start_date,end_date,period,dimensions,company,department,therapy_type,staff,care_setting)

@business_whitelist(methods=['POST'])
def export_workload(start_date,end_date,period='day',dimensions=None,company=None,department=None,therapy_type=None,staff=None,care_setting=None):
    return N.export_workload(start_date,end_date,period,dimensions,company,department,therapy_type,staff,care_setting)
