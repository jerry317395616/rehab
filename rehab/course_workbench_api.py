"""Source-scoped course queues and views; original clinical workflows own writes."""
from rehab.function_access import business_whitelist, business_functions
import json
from collections import Counter
import frappe
from frappe.utils import get_datetime,now_datetime,nowdate,get_system_timezone
from rehab import course_api as C,schedule_workbench_api as W,scheduling_api as S
from rehab.inpatient_context import readable_document
from rehab.course_rules import NODE_FIELDS,node_definition,evaluation_digest
from rehab.course_view_rules import node_state,close_blockers,nrs_delta
from rehab.assessment_rules import digest

COURSE_FIELDS=set(C.COURSE_FIELDS)|{'nodes','policy_snapshot','policy_digest','order_digest'}
META={'care_course','node_key','status','docstatus','recorded_by','modified','observed_at','submitted_at'}
BODY=set(C.EVALUATION_FIELDS)|META|{'node_snapshot','observations_json','assessment_snapshot','content_digest'}
TASK_FIELDS={'rehab_order','status','patient','company','therapy_session'}
RECORD_FIELDS={'care_course','treatment_task','status','docstatus','kind','actual_end'}
ASSESS_FIELDS={'patient','company','stage','status','docstatus','assessment_template','template_digest','inpatient_record','patient_encounter','assessed_at','submitted_at','submitted_by','total_score','scale_min','scale_max','conclusion','recommendations'}


def children_allowed():
    if frappe.session.user=='Administrator':return True
    from frappe.model import get_permitted_fields
    return set(NODE_FIELDS).issubset(set(get_permitted_fields('Rehab Course Node',parenttype=C.COURSE,permission_type='read')))


def access():
    C.require_access()
    for dt,fields in ((C.COURSE,COURSE_FIELDS),(C.EVALUATION,META),('Patient',{'patient_name'})):
        if not W.allowed(dt,fields):S._deny('当前账号不能完整读取疗程、患者或节点评估来源字段。')
    if not children_allowed():S._deny('当前账号不能完整读取疗程节点设置。')


def order_source(name):
    order=W.read_order(name)
    if not order:S._deny('医嘱内容及签署来源不可完整读取。')
    return order


def course_source(name):
    access();doc=C._read(name)
    if not W._visible_link(C.COURSE,name):S._deny('疗程不在当前读取范围。')
    order=order_source(doc.rehab_order)
    if doc.activated_at or doc.status in ('Active','Completed'):C._check_policy(doc,order)
    return doc


def scoped_rows(dt,fields,filters,maximum=2000):
    if not W.allowed(dt,fields):return [],False
    rows=frappe.get_list(dt,fields=['name',*sorted(fields)],filters=filters,order_by='creation asc,name asc',limit_page_length=maximum+1)
    # Internal comparison discloses neither hidden counts nor record identifiers.
    return rows,len(rows)<=maximum and len(rows)==frappe.db.count(dt,filters)


def source_progress(doc,evals,evaluations_complete):
    tasks,task_complete=scoped_rows(S.TASK,TASK_FIELDS,{'rehab_order':doc.rehab_order})
    records,record_complete=scoped_rows('Rehab Clinical Record',RECORD_FIELDS,{'care_course':doc.name,'kind':'TCM'})
    complete=evaluations_complete and task_complete and record_complete
    if not complete:return dict(completed=None,remaining=None,last_end=None,verified=False)
    result=C.progress(doc);result['verified']=True
    return result


def projection(doc):
    evals,complete=scoped_rows(C.EVALUATION,META,{'care_course':doc.name},500)
    progress=source_progress(doc,evals,complete);nodes=[]
    for source in doc.nodes:
        node=node_definition(source);items=[r for r in evals if r.node_key==node['node_key']]
        state=node_state(doc.status,progress['completed'],node,items,complete_scope=complete)
        own=node['assigned_to']==frappe.session.user and node['assigned_role'] in business_functions()
        active=[r for r in items if r.status in ('Draft','Submitted')]
        state.update(node,assigned_to=node['assigned_to'],mine=own,has_draft=any(r.status=='Draft' for r in items),
            can_create=bool(state['ready'] and own and not active),evaluations=items,record=active[0].name if len(active)==1 else None)
        nodes.append(state)
    verified=bool(progress['verified'] and complete and all(n['state']!='unknown' for n in nodes))
    blockers=close_blockers(doc,progress,nodes,verified)
    if isinstance(blockers,list):blockers=dict(complete=blockers,terminate=blockers)
    return dict(course={k:doc.get(k) for k in C.COURSE_FIELDS},nodes=nodes,progress=progress,verified=verified,
        blockers=blockers,capabilities=dict(can_edit=doc.status=='Draft' and C._can_assign(),can_activate=doc.status=='Draft' and C.can_review('TCM') and verified,
            can_complete=doc.status=='Active' and C.can_review('TCM') and verified and not blockers['complete'],
            can_terminate=doc.status in ('Draft','Active') and C.can_review('TCM') and verified and not blockers['terminate']))


def current_templates():
    dt='Rehab Clinical Template';fields={'company','therapy_type','kind','status'}
    if not W.allowed(dt,fields):S._deny('临床表单来源不可读取，不能判定可建疗程的项目。')
    rows=frappe.get_list(dt,fields=['name',*fields],filters={'kind':'TCM','status':'Published'},limit_page_length=1001)
    if len(rows)>1000:frappe.throw('项目表单超过1000项，请限定机构权限。')
    return {(r.company,r.therapy_type) for r in rows}


def course_names(order):
    rows=frappe.get_list(C.COURSE,filters={'rehab_order':order},fields=['name','status','creation'],order_by='creation desc,name desc',limit_page_length=101)
    if len(rows)>100:frappe.throw('单个医嘱疗程超过100项，请限定范围查看全部疗程记录。')
    if len(rows)!=frappe.db.count(C.COURSE,{'rehab_order':order}):S._deny('当前医嘱的疗程来源范围不完整，须由有权限人员核对。')
    return rows


@business_whitelist()
def get_options():
    access();return dict(date=nowdate(),now=str(now_datetime()),timezone=get_system_timezone(),can_plan=C._can_assign(),default_scope='visible' if C._can_assign() or 'Rehab Auditor' in business_functions() else 'mine')


def order_query(filters,search):
    from rehab.state import CONTENT_FIELDS,PROTECTED_FIELDS
    fields=set(CONTENT_FIELDS)|set(PROTECTED_FIELDS)|{'content_schema','order_digest','patient_name','modified'}
    if not W.allowed('Rehab Order',fields):S._deny('医嘱及执行授权来源字段不可完整读取。')
    q=frappe.get_list('Rehab Order',fields=['name',*sorted(fields)],filters=filters,run=False,order_by='modified desc,name desc',limit_page_length=501)
    if search:
        from rehab.patient_center_api import literal
        p,t,c=frappe.qb.DocType('Patient'),frappe.qb.DocType('Rehab Order'),frappe.qb.DocType(C.COURSE)
        patients=frappe.get_list('Patient',fields=['name'],run=False,limit_page_length=0,order_by=None)
        condition=p.name.like(literal(search))|p.patient_name.like(literal(search))
        if frappe.get_meta('Patient').has_field('rehab_name_search'):condition|=p.rehab_name_search.like(literal(search.lower().replace(' ','')))
        courses=frappe.get_list(C.COURSE,fields=['rehab_order'],run=False,limit_page_length=0,order_by=None).where(c.name.like(literal(search)))
        q=q.where(t.patient.isin(patients.where(condition))|t.name.like(literal(search))|t.therapy_type.like(literal(search))|t.name.isin(courses))
    rows=q.run(as_dict=True)
    if len(rows)>500:frappe.throw('候选医嘱超过500项，请限定患者、机构或科室。')
    return rows


@business_whitelist()
def get_queue(search='',scope='visible',view='all',company='',department='',page=1):
    access();page=S._rule(S.integer,page,'页码')
    if not 1<=page<=10000 or scope not in ('mine','visible') or view not in ('all','pending','review','active','closed','unplanned','unknown'):frappe.throw('疗程查询条件无效。')
    filters=W.common(company,department);filters={('clinical_department' if k=='department' else k):v for k,v in filters.items()}
    orders=order_query(filters,W.text(search,'检索词',100));types=current_templates();rows=[]
    for order in orders:
        names=course_names(order.name)
        if (order.company,order.therapy_type) not in types and not names:continue
        chosen=next((r for r in names if r.status in ('Active','Draft')),names[0] if names else None)
        value=None;issue=''
        if chosen:
            try:value=projection(course_source(chosen.name))
            except frappe.ValidationError as e:issue=str(e);frappe.clear_messages()
        if scope=='mine' and (not value or not any(n['mine'] for n in value['nodes'])):continue
        person=readable_document('Patient',order.patient)
        if not person:continue
        pending=[n for n in value['nodes'] if n['ready'] and n['state']!='archived' and (scope=='visible' or n['mine'])] if value else []
        state=value['course']['status'] if value else chosen.status if chosen else 'Unplanned'
        if issue or value and not value['verified']:state='Unknown'
        next_node=next(iter(pending),next((n for n in value['nodes'] if n['state']!='archived'),None) if value else None)
        rows.append(dict(name=order.name,patient=order.patient,patient_name=person.patient_name,company=order.company,department=order.clinical_department,therapy_type=order.therapy_type,
            course=chosen.name if chosen else None,status=state,progress=value['progress'] if value else None,next_node=dict(label=next_node['node_label'],state=next_node['state'],assigned_to=next_node['assigned_to'],reason=next_node['reason']) if next_node else None,
            pending_nodes=len(pending),execution=W.execution(order),issue=issue,modified=str(order.modified)))
    counts=dict(all=len(rows),pending=sum(bool(r['pending_nodes']) for r in rows),review=sum(r['status']=='Draft' for r in rows),active=sum(r['status']=='Active' for r in rows),closed=sum(r['status'] in ('Completed','Terminated') for r in rows),unplanned=sum(r['status']=='Unplanned' for r in rows),unknown=sum(r['status']=='Unknown' for r in rows))
    selected=[r for r in rows if view=='all' or (bool(r['pending_nodes']) if view=='pending' else r['status'] in {'review':('Draft',),'active':('Active',),'closed':('Completed','Terminated'),'unplanned':('Unplanned',),'unknown':('Unknown',)}[view])]
    selected.sort(key=lambda r:(not bool(r['pending_nodes']),r['status']!='Draft',r['patient_name'],r['name']))
    return dict(orders=selected[(page-1)*20:page*20],counts=counts,matched=len(selected),total=len(rows),page=page,has_more=page*20<len(selected),timezone=get_system_timezone(),basis='统计完整授权查询范围中的医嘱疗程；待评估按已到达节点计算，不推断逾期。')


@business_whitelist()
def get_workspace(rehab_order,care_course=None):
    access();order=order_source(rehab_order)
    names=course_names(order.name)
    if care_course and care_course not in {r.name for r in names}:S._deny('疗程与当前医嘱不一致或超出读取范围。')
    chosen=care_course or next((r.name for r in names if r.status in ('Active','Draft')),names[0].name if names else None)
    value=projection(course_source(chosen)) if chosen else None
    if value and not value['verified']:S._deny('疗程进度或节点来源不完整，不能返回可能误导的临床工作区。')
    tasks,complete=scoped_rows(S.TASK,TASK_FIELDS,{'rehab_order':order.name})
    person=readable_document('Patient',order.patient)
    if not person:S._deny('当前患者身份不可读取。')
    baseline=sum(t.status=='Completed' for t in tasks) if complete else None
    available=(order.company,order.therapy_type) in current_templates()
    return dict(order={k:order.get(k) for k in ('name','patient','company','clinical_department','care_setting','inpatient_record','therapy_type','sessions_planned','status')},
        identity=dict(patient=person.name,patient_name=person.patient_name),execution=W.execution(order),courses=names,value=value,
        can_create=bool(C._can_assign() and complete and available and baseline<order.sessions_planned and order.status in ('Pending Review','Awaiting Signature','Authorized') and not any(r.status in ('Draft','Active') for r in names)),
        baseline_completed=baseline,remaining_sessions=max(0,order.sessions_planned-baseline) if complete else None,is_tcm_project=available,
        timezone=get_system_timezone(),now=str(now_datetime()),vitals=[dict(key=k,label=v[0],unit=v[1]) for k,v in C.VITALS.items()])


@business_whitelist()
def get_plan_options(rehab_order):
    get_workspace(rehab_order)
    if not C._can_assign():S._deny('仅康复医生或管理者可设置疗程。')
    if not W.allowed('Patient Assessment Template',{'name'}):S._deny('量表目录不可读取。')
    return C.get_options(rehab_order)


def evaluation_source(name):
    access()
    if not W.allowed(C.EVALUATION,BODY):S._deny('节点评估正文或冻结来源字段不可读取。')
    doc=C._evaluation(name);course=course_source(doc.care_course)
    if not W._visible_link(C.EVALUATION,name):S._deny('节点评估不在当前读取范围。')
    node=C._node(course,doc.node_key)
    if json.loads(doc.node_snapshot)!=node_definition(node):frappe.throw('节点评估节点快照不一致，须核对原始记录。')
    if doc.status=='Submitted' and (doc.docstatus!=1 or evaluation_digest(doc)!=doc.content_digest):frappe.throw('归档节点评估摘要校验失败。')
    if doc.assessment_task:
        if not W.allowed('Rehab Assessment Task',ASSESS_FIELDS) or not readable_document('Rehab Assessment Task',doc.assessment_task):S._deny('关联量表来源不可完整读取。')
    return doc


@business_whitelist()
def get_evaluation(name):
    doc=evaluation_source(name);value=get_workspace(C._read(doc.care_course).rehab_order,doc.care_course)['value'];node=next(n for n in value['nodes'] if n['node_key']==doc.node_key)
    data=C._evaluation_result(doc);data['can_edit']=bool(data['can_edit'] and node['ready'] and node['mine']);data['can_cancel']=bool(doc.status=='Draft' and (doc.recorded_by==frappe.session.user or C._can_assign()))
    data.update(reason=node['reason'],timezone=get_system_timezone(),now=str(now_datetime()),earliest=str(value['progress']['last_end'] or value['course']['activated_at'] or ''))
    return data


@business_whitelist()
def get_assessments(care_course,node_key,page=1):
    access();page=S._rule(S.integer,page,'页码')
    if not 1<=page<=10000:frappe.throw('量表页码无效。')
    course=course_source(care_course);value=projection(course);node=next((n for n in value['nodes'] if n['node_key']==node_key),None)
    if not node:frappe.throw('节点不属于当前疗程。')
    if not node['ready']:return dict(tasks=[],has_more=False,page=page,reason=node['reason'])
    if not W.allowed('Rehab Assessment Task',ASSESS_FIELDS):S._deny('量表结果、就诊或实际时间来源不可完整读取。')
    order=order_source(course.rehab_order);earliest=get_datetime(value['progress']['last_end'] or course.activated_at)
    filters=dict(patient=course.patient,company=course.company,stage=node['stage'],status='Completed',docstatus=1,submitted_at=['>=',earliest],assessed_at=['>=',earliest])
    filters.update(inpatient_record=order.inpatient_record if order.inpatient_record else ['is','not set'])
    if not order.inpatient_record:filters['patient_encounter']=['is','not set']
    if node['assessment_template']:filters['assessment_template']=node['assessment_template']
    rows=frappe.get_list('Rehab Assessment Task',fields=['name',*sorted(ASSESS_FIELDS)],filters=filters,order_by='submitted_at desc,name desc',start=(page-1)*20,limit_page_length=21)
    return dict(tasks=rows[:20],has_more=len(rows)>20,page=page,reason='仅列同患者、同机构、同阶段、相同住院关联且实际评估及归档时间均不早于本节点的结果。' if order.inpatient_record else '医嘱未绑定就诊；仅列未绑定住院的患者级结果，须核对适用范围。')


def assessment_binding(doc,assessment):
    if not assessment:return
    if not W.allowed('Rehab Assessment Task',ASSESS_FIELDS):S._deny('不能读取关联量表完整来源。')
    source=readable_document('Rehab Assessment Task',assessment)
    if not source:S._deny('关联量表超出读取范围。')
    order=order_source(C._read(doc.care_course).rehab_order)
    if (source.inpatient_record or '')!=(order.inpatient_record or ''):frappe.throw('节点量表与疗程医嘱的住院关联不一致，不能混用未绑定或其他住院记录。')
    if not order.inpatient_record and source.patient_encounter:frappe.throw('疗程医嘱未绑定该门诊就诊，不能混用就诊范围。')
    if not source.assessed_at:frappe.throw('节点量表须明确记录实际评估时间。')


@business_whitelist(methods=['POST'])
def create_evaluation(care_course,node_key):
    course=course_source(care_course);get_workspace(course.rehab_order,course.name)
    result=C.create_evaluation(care_course,node_key);return get_evaluation(result['evaluation']['name'])


@business_whitelist(methods=['POST'])
def save_evaluation(name,expected_modified,observations,observed_at=None,clinical_summary='',adverse_event=None,adverse_notes='',assessment_task=None,submit=0):
    doc=evaluation_source(name);get_workspace(C._read(doc.care_course).rehab_order,doc.care_course);assessment_binding(doc,assessment_task)
    C.save_evaluation(name,expected_modified,observations,observed_at,clinical_summary,adverse_event,adverse_notes,assessment_task,submit)
    return get_evaluation(name)


@business_whitelist(methods=['POST'])
def cancel_evaluation(name,expected_modified,reason):
    evaluation_source(name);C.cancel_evaluation(name,expected_modified,reason);return get_evaluation(name)


@business_whitelist(methods=['POST'])
def create_course(rehab_order,nodes,clinical_reference='',continuation_reason='',request_id=None):
    get_workspace(rehab_order);result=C.create_course(rehab_order,nodes,clinical_reference,continuation_reason,request_id)
    return get_workspace(rehab_order,result['course']['name'])


@business_whitelist(methods=['POST'])
def save_course(name,expected_modified,nodes,clinical_reference='',continuation_reason=''):
    doc=course_source(name);get_workspace(doc.rehab_order,name);C.save_course(name,expected_modified,nodes,clinical_reference,continuation_reason)
    return get_workspace(doc.rehab_order,name)


@business_whitelist(methods=['POST'])
def activate_course(name,expected_modified,review_note):
    doc=course_source(name);get_workspace(doc.rehab_order,name);C.activate_course(name,expected_modified,review_note)
    return get_workspace(doc.rehab_order,name)


@business_whitelist(methods=['POST'])
def close_course(name,expected_modified,action,reason=''):
    doc=course_source(name);get_workspace(doc.rehab_order,name);C.close_course(name,expected_modified,action,reason)
    return get_workspace(doc.rehab_order,name)


@business_whitelist()
def get_comparison(care_course):
    doc=course_source(care_course);value=get_workspace(doc.rehab_order,doc.name)['value'];points=[];previous=None
    for node in value['nodes']:
        if node['state']!='archived':continue
        record=get_evaluation(node['record']);pain=record['observations']['pain']
        points.append(dict(node=node['node_label'],evaluation=record['evaluation'],observations=record['observations'],assessment=record['assessment'],nrs_delta=nrs_delta(pain,previous)))
        previous=pain
    return dict(points=points,basis='仅比较同一疗程已归档的原始记录；NRS 差值仅用于同方法且明确为同一部位的相邻节点，不自动判定疗效。')


@business_whitelist()
def get_events(care_course):
    course_source(care_course)
    fields={'care_course','action','actor','event_time','reason','evaluation'}
    rows,complete=scoped_rows(C.EVENT,fields,{'care_course':care_course},2000)
    if not complete:S._deny('流程留痕来源范围不完整或超过2000项，请限定范围查看。')
    return dict(events=rows)


@business_whitelist()
def get_clock():
    access();return dict(now=str(now_datetime()),date=nowdate(),timezone=get_system_timezone())
