"""TCM task/record views with source permissions and unchanged clinical write gates."""
from rehab.function_access import business_whitelist, business_functions
import json
from collections import Counter
from datetime import timedelta
import frappe
from frappe.utils import get_datetime,nowdate,now_datetime,get_system_timezone
from rehab import care_api as C,schedule_workbench_api as W,scheduling_api as S,care_catalog as catalog
from rehab.inpatient_context import readable_document
from rehab.assessment_rules import digest
from rehab.care_view_rules import record_state,field_sections,actual_minutes
from rehab.screening_api import atomic

TEMPLATE='Rehab Clinical Template';CATEGORY='Rehab TCM Category'
META={'treatment_task','kind','status','recorded_by','actual_start','actual_end','submitted_at','modified','template','docstatus','patient','company','therapy_type','rehab_order'}
BODY=set(C.FIELDS)|{'schema_snapshot','template_digest','answers_json','point_snapshots','content_digest','docstatus'}
TMETA={'company','therapy_type','kind','category','status','template_title','revision'}
TBODY=TMETA|{'schema_json','schema_digest','clinical_reference','reviewed_by','reviewed_at'}


def access():
    W.access()
    if not W.allowed(C.RECORD,META) or not W.allowed(TEMPLATE,TMETA):S._deny('未获授权读取中医任务及记录所需字段。')


def source_order(task):
    order=W.read_order(task.rehab_order)
    if not order:S._deny('当前权限不能完整核对医嘱内容与执行条件。')
    return order


def source_record(name):
    if not W.allowed(C.RECORD,BODY):S._deny('临床记录内容或表单快照字段不可读取。')
    doc=C.read_record(name)
    if doc.kind!='TCM':return doc
    schema=json.loads(doc.schema_snapshot)
    if digest(schema)!=doc.template_digest:frappe.throw('记录表单快照校验失败，须核对原始记录。')
    if doc.status=='Submitted' and C.record_digest(doc)!=doc.content_digest:frappe.throw('归档记录摘要不一致，须核对原始记录。')
    return doc


def templates(company=None):
    filters={'kind':'TCM','status':['in',['Published','Superseded','Withdrawn']]}
    if company:filters['company']=company
    rows=frappe.get_list(TEMPLATE,filters=filters,fields=['name',*sorted(TMETA)],limit_page_length=2001)
    if len(rows)>2000:frappe.throw('表单版本超过2000项，请限定机构或科室。')
    return rows


def category_names():
    if not W.allowed(CATEGORY,{'category_name','enabled','company'}):return {}
    rows=frappe.get_list(CATEGORY,fields=['name','category_name','enabled','company'],limit_page_length=501)
    if len(rows)>500:frappe.throw('中医分类过多，请限定机构权限。')
    return {r.name:r for r in rows}


def records_for(names,maximum=10000):
    if not names:return [],{}
    rows=frappe.get_list(C.RECORD,filters={'treatment_task':['in',names],'kind':'TCM'},fields=['name',*sorted(META)],order_by='creation desc,name desc',limit_page_length=maximum+1)
    if len(rows)>maximum:frappe.throw('当前范围临床记录过多，请缩小日期或患者范围。')
    # Internal counts detect incomplete visibility without exposing hidden IDs/counts.
    raw=frappe.db.sql('select treatment_task,count(*) n from `tabRehab Clinical Record` where kind=%s and treatment_task in ('+','.join(['%s']*len(names))+') group by treatment_task',['TCM',*names],as_dict=True)
    visible=Counter(r.treatment_task for r in rows);complete={n:visible[n]==next((r.n for r in raw if r.treatment_task==n),0) for n in names}
    return rows,complete


@business_whitelist()
def get_options():
    access();cats=category_names()
    return dict(date=nowdate(),now=str(now_datetime()),timezone=get_system_timezone(),can_configure=S.is_manager(),categories=[dict(name=k,label=v.category_name) for k,v in cats.items() if v.enabled])


@business_whitelist()
def get_queue(date=None,scope='mine',view='',search='',company='',department='',category='',page=1):
    access();day=W.day_value(date or nowdate());page=S._rule(S.integer,page,'页码')
    if page<1 or page>10000 or scope not in ('mine','visible') or view not in ('','empty','draft','archived','blocked','unknown'):frappe.throw('任务查询条件无效。')
    f=W.common(company,department);f.update(starts_at=['<',str(get_datetime(day)+timedelta(days=1))],ends_at=['>',day+' 00:00:00'])
    if scope=='mine':f['assigned_to']=frappe.session.user
    rows=W.search_query(S.TASK,['name',*sorted(W.TASK_FIELDS)],f,W.text(search,'检索词',100),order_by='starts_at asc,name asc',limit_page_length=2001)
    if len(rows)>2000:frappe.throw('当天任务超过2000项，请限定机构、科室或患者。')
    forms=templates(company);classified={(r.company,r.therapy_type) for r in forms};current={}
    for r in forms:
        if r.status=='Published':current.setdefault((r.company,r.therapy_type),[]).append(r)
    meta,complete=records_for([r.name for r in rows]);by_task={}
    for r in meta:by_task.setdefault(r.treatment_task,[]).append(r)
    cats=category_names()
    from rehab.tcm_board import classifications
    classifications_by_project=classifications(rows)
    if category and (category not in cats or not W._visible_link(CATEGORY,category)):S._deny('无权读取所选中医分类。')
    result=[];orders={};people={}
    for task in rows:
        found=by_task.get(task.name,[]);key=(task.company,task.therapy_type)
        label=classifications_by_project.get(key,{})
        if key not in classified and not found and not label.get('category'):continue
        active=current.get(key,[]);form=active[0] if len(active)==1 else None
        if category and label.get('category')!=category:continue
        if task.rehab_order not in orders:orders[task.rehab_order]=W.read_order(task.rehab_order)
        if task.patient not in people:
            p=readable_document('Patient',task.patient);people[task.patient]=p.patient_name if p else '患者身份不可读取'
        task['patient_name']=people[task.patient];task['execution']=W.execution(orders[task.rehab_order],task.status)
        task['record_state']=record_state(found,complete.get(task.name,False));task['record_count_known']=complete.get(task.name,False)
        task['category_name']=label.get('category_name') or '分类待核对'
        task['category']=label.get('category')
        task['blocked']=not task.execution['order_ready'] or task.status!='Accepted' or not form or task.record_state=='unknown'
        task['record']=next((r.name for r in found if r.status in ('Draft','Submitted')),None)
        result.append(task)
    counts=Counter(r.record_state for r in result);blocked=sum(r.blocked for r in result)
    selected=[r for r in result if not view or (r.blocked if view=='blocked' else r.record_state==view)]
    return dict(tasks=selected[(page-1)*20:page*20],total=len(result),matched=len(selected),page=page,has_more=page*20<len(selected),counts=dict(counts),blocked=blocked,date=day,timezone=get_system_timezone(),now=str(now_datetime()),basis='按计划治疗日期和当前授权范围统计；记录状态与执行条件分别显示。')


def template_source(task,record=None):
    if not W.allowed(TEMPLATE,TBODY):S._deny('不能完整读取临床表单来源。')
    if record:
        source=readable_document(TEMPLATE,record.template)
        if not source:S._deny('原记录表单不在读取范围内。')
        return source
    source=catalog.effective_template(task.company,task.therapy_type,'TCM')
    if source and not W._visible_link(TEMPLATE,source.name):S._deny('表单不在当前读取范围内。')
    return source


def gate(task,order,record,form):
    if record and record.status!='Draft':return dict(ready=False,reason='记录已归档或取消，内容仅供查阅。')
    if not form:return dict(ready=False,reason='该项目尚无可用的已发布表单，请联系管理者核对。')
    if form.status not in ('Published','Superseded'):return dict(ready=False,reason='原表单已撤回，请联系临床审核人员处理。')
    messages=list(frappe.local.message_log or [])
    try:
        C._execution_access(task,None,order)
        if not W.allowed('Rehab Nursing Task',{'treatment_task','status','requires_execution'}):return dict(ready=False,reason='护理前置条件的来源字段不可完整核对。')
        from rehab.equipment_availability import assert_task_equipment
        from rehab.course_api import assert_task_gate
        if record is None or record.get('record_schema'):
            if not W.allowed('Rehab Care Course',{'rehab_order','nodes','policy_snapshot','policy_digest','order_digest','status','current_task','session_count'}) or not W.allowed('Rehab Course Evaluation',{'care_course','node_key','status','submitted_at','content_digest'}):return dict(ready=False,reason='疗程与节点来源字段不可完整核对。')
        # These guards perform no mutation when reserve=False. The authoritative
        # write path repeats them with its normal locks and clinical chronology.
        assert_task_equipment(task)
        assert_task_gate(task,actual_start=record.actual_start if record else None,record=record)
        return dict(ready=True,reason='当前通过填写前置检查；保存及归档时重新核验。')
    except (frappe.ValidationError,frappe.PermissionError) as e:return dict(ready=False,reason=str(e))
    finally:frappe.local.message_log=messages


@business_whitelist()
def get_workspace(treatment_task,record=None):
    access();task=S._read(treatment_task)
    explicit=source_record(record) if record else None
    if explicit and explicit.treatment_task!=task.name:S._deny('记录与当前治疗任务不一致。')
    if explicit and explicit.kind=='Nursing':return dict(redirect=['rehab-nursing',task.name,explicit.name])
    order=source_order(task);meta,complete=records_for([task.name],100)
    chosen=explicit or next((source_record(r.name) for r in meta if r.status in ('Draft','Submitted')),None)
    if not complete[task.name]:S._deny('任务的记录来源范围不完整，须由有权限人员核对。')
    state=record_state(meta)
    if state=='unknown' and not explicit:frappe.throw('同一治疗任务存在多份有效记录，请先核对记录关联。')
    form_issue=''
    try:form=template_source(task,chosen)
    except frappe.ValidationError as e:form=None;form_issue=str(e);frappe.clear_messages()
    if not chosen and not form and not catalog.requires_tcm_record(task.company,task.therapy_type):frappe.throw('此任务未纳入中医专项记录管理。')
    data=C.result(chosen) if chosen else dict(record=None,schema=json.loads(form.schema_json) if form else None,answers={},points={})
    if form and not chosen and digest(data['schema'])!=form.schema_digest:frappe.throw('已发布表单版本校验失败。')
    ready=gate(task,order,chosen,form)
    if form_issue:ready=dict(ready=False,reason=form_issue)
    own='Rehab Therapist' in business_functions() and task.assigned_to==frappe.session.user
    data['capabilities']=dict(can_create=bool(own and not any(r.status in ('Draft','Submitted') for r in meta) and ready['ready']),can_edit=bool(chosen and chosen.status=='Draft' and chosen.recorded_by==frappe.session.user and ready['ready']),can_cancel=bool(chosen and chosen.status=='Draft' and (chosen.recorded_by==frappe.session.user or S.is_manager())))
    detail=W.get_context(task.name);detail['task'].pop('prescription',None)
    if not chosen:data['tcm']=detail['task'].get('tcm')
    native=None;can_read_session_link=W.allowed(S.TASK,{'therapy_session'})
    native_state='未关联' if can_read_session_link else '来源待核验'
    if can_read_session_link and task.therapy_session:
        session=readable_document('Therapy Session',task.therapy_session) if W.allowed('Therapy Session',{'docstatus'}) else None
        native=session.name if session else None;native_state={0:'草稿',1:'已提交',2:'已撤销'}.get(session.docstatus,'待核验') if session else '来源待核验'
    data.update(task=detail['task'],identity=detail['identity'],records=meta,gate=ready,template=dict(name=form.name,title=form.template_title,revision=form.revision,status=form.status) if form else None,
        sections=field_sections(data['schema']['fields']) if data['schema'] else {},timezone=get_system_timezone(),now=str(now_datetime()),actual_minutes=actual_minutes(chosen.actual_start,chosen.actual_end) if chosen else None,
        closure=dict(special_record=chosen.status if chosen else None,native_session=native,native_state=native_state,task_status=task.status),preview=not bool(chosen))
    return data


@business_whitelist(methods=['POST'])
@atomic
def create_record(treatment_task):
    before=get_workspace(treatment_task)
    if not before['capabilities']['can_create']:
        if before.get('record'):return before
        frappe.throw(before['gate']['reason'])
    value=C.create_record(treatment_task);return get_workspace(treatment_task,value['record']['name'])


@atomic
def write_record(method,name,**values):
    access();doc=source_record(name)
    if doc.kind!='TCM':S._deny('护理执行记录请从护理工作台办理。')
    source_order(S._read(doc.treatment_task));template_source(S._read(doc.treatment_task),doc)
    getattr(C,method)(name=name,**values)
    return get_workspace(doc.treatment_task,name)


@business_whitelist(methods=['POST'])
def save_record(name,expected_modified,answers,outcome='',adverse_event=None,adverse_notes='',actual_start=None,actual_end=None):
    return write_record('save_record',name,expected_modified=expected_modified,answers=answers,outcome=outcome,adverse_event=adverse_event,adverse_notes=adverse_notes,actual_start=actual_start,actual_end=actual_end)


@business_whitelist(methods=['POST'])
def submit_record(name,expected_modified,answers,outcome,adverse_event,adverse_notes='',actual_start=None,actual_end=None):
    return write_record('submit_record',name,expected_modified=expected_modified,answers=answers,outcome=outcome,adverse_event=adverse_event,adverse_notes=adverse_notes,actual_start=actual_start,actual_end=actual_end)


@business_whitelist(methods=['POST'])
def cancel_record(name,expected_modified,reason):
    return write_record('cancel_record',name,expected_modified=expected_modified,reason=reason)


@business_whitelist()
def get_clock():
    access();return dict(date=nowdate(),now=str(now_datetime()),timezone=get_system_timezone())


@business_whitelist()
def search_points(treatment_task,search='',entry_kind='Body',page=1):
    access();task=S._read(treatment_task);source_order(task)
    return dictionary_points(task,search,entry_kind,page)


def dictionary_points(task,search,entry_kind,page,names=None):
    fields={'company','entry_name','standard_code','entry_kind','meridian','source_reference','source_version','reviewed_by','reviewed_at','enabled','pinyin','aliases'}
    if not W.allowed('Rehab Acupoint',fields):S._deny('穴位字典来源字段不可完整读取。')
    if entry_kind not in ('Body','Ear'):frappe.throw('请选择体穴或耳穴。')
    data=catalog.dictionary_entries(task.company,search,entry_kind,page=page,names=names)
    for point in data['entries']:
        source=readable_document('Rehab Acupoint',point.name)
        if not source or not source.reviewed_by or not source.reviewed_at:S._deny('字典词条尚未完成来源核验。')
        point.update({k:source.get(k) for k in ('source_reference','source_version','reviewed_by','reviewed_at')})
    return data


def history_identity(order):return (order.get('inpatient_record') or '',order.get('patient_encounter') or '')


def history_rows(treatment_task,scope):
    access();task=S._read(treatment_task);order=source_order(task)
    if scope not in ('episode','patient'):frappe.throw('历史参考范围无效。')
    rows=frappe.get_list(C.RECORD,filters={'patient':task.patient,'company':task.company,'therapy_type':task.therapy_type,'kind':'TCM','status':'Submitted','docstatus':1},fields=['name',*sorted(META)],order_by='actual_start desc,creation desc',limit_page_length=501)
    if len(rows)>500:frappe.throw('同项目历史超过500份，请在患者中心限定日期查阅。')
    result=[]
    for row in rows:
        source=W.read_order(row.rehab_order)
        if not source:continue
        if scope=='episode' and history_identity(source)!=history_identity(order):continue
        row['episode']=source.get('inpatient_record') or source.get('patient_encounter') or None;result.append(row)
    return result,('本机构全部就诊的同项目归档记录' if scope=='patient' else '本次就诊的同项目归档记录' if any(history_identity(order)) else '未关联就诊的同项目归档记录')


@business_whitelist()
def get_history(treatment_task,scope='episode',page=1):
    page=S._rule(S.integer,page,'页码')
    if not 1<=page<=10000:frappe.throw('历史页码无效。')
    rows,label=history_rows(treatment_task,scope)
    return dict(records=rows[(page-1)*10:page*10],total=len(rows),has_more=page*10<len(rows),page=page,scope_label=label)


@business_whitelist()
def get_history_record(treatment_task,name,scope='episode'):
    rows,label=history_rows(treatment_task,scope)
    if name not in {r.name for r in rows}:S._deny('历史记录不在当前患者、项目或就诊范围。')
    doc=source_record(name);data=C.result(doc);data['capabilities']={'can_edit':False,'can_cancel':False};data['scope_label']=label
    return data
