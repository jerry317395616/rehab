"""Audited episode abstractions and patient-deduplicated native cohort analysis."""
from rehab.function_access import business_whitelist
from datetime import date,timedelta
import json,uuid
import frappe
from frappe.utils import now_datetime,get_system_timezone
from rehab.assessment_api import _visible_link,_query_for
from rehab.assessment_rules import digest
from rehab.knowledge_permissions import reviewer
from rehab.knowledge_rules import confirmation
from rehab.permissions import is_manager
from rehab.quality_permissions import reader,writer,scope
from rehab.quality_case_rules import CASE,EVENT,CLASSIFICATIONS,FACTS,TIMES,ASSESSMENTS,PURPOSES,normalize,result,preview_summary
from rehab.quality_case_sources import episode,capture,allowed
from rehab.quality_catalog import VARIABLES
from rehab.quality_case_permissions import permission
from rehab.protocol_api import actor_lock,request_key,checked,version
from rehab.protocol_permissions import fields_allowed
from rehab.screening_api import atomic
from rehab.screening_rules import canonical,screening_operation,text

FIELDS=['name','inpatient_record','patient','company','department','status','created_by','last_edited_by','reviewer','review_requested_at','reviewed_by','reviewed_at','review_note','correction_of','content_digest','source_digest','modified']

def access():
    if not reader():frappe.throw('仅授权质控人员可读取病例证据。',frappe.PermissionError)

def read(name,lock=False):
    access();name=checked(text,name,'病例证据编号',140)
    doc=frappe.get_doc(CASE,name,for_update=lock);doc.check_permission('read')
    if not permission(doc,'read') or not fields_allowed(CASE,set(FIELDS)|{'content_json','source_json','result_json'}):frappe.throw('当前账号不能读取本病例或其完整来源。',frappe.PermissionError)
    return doc

def save(doc):
    with screening_operation('quality-case'):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc

def event(doc,action,reason):save(frappe.get_doc(dict(doctype=EVENT,quality_case=doc.name,actor=frappe.session.user,action=action,reason=reason,event_time=now_datetime(),content_digest=doc.content_digest,source_digest=doc.source_digest)))

def assign(doc,content):
    c=checked(normalize,content);source,refs=capture(doc.inpatient_record,c);computed=checked(result,c,source['assessments'])
    doc.department=source['admission']['department'];doc.content_json=canonical(c);doc.content_digest=digest(c);doc.source_json=canonical(source);doc.source_digest=digest(source);doc.refs_json=canonical(refs);doc.result_json=canonical(computed)

def current(doc,lock=False):
    try:
        source,_=capture(doc.inpatient_record,json.loads(doc.content_json),lock=lock);return digest(source)==doc.source_digest
    except frappe.PermissionError:raise
    except frappe.ValidationError:return False

def public(doc):
    stale=not current(doc)
    return dict(case={k:doc.get(k) for k in FIELDS},content=json.loads(doc.content_json),source=json.loads(doc.source_json),values=json.loads(doc.result_json),source_stale=stale,
        can_edit=doc.status=='Draft' and writer() and (doc.created_by==frappe.session.user or is_manager()),
        can_review=doc.status=='In Review' and doc.reviewer==frappe.session.user and reviewer() and frappe.session.user not in (doc.created_by,doc.last_edited_by) and not stale,
        can_recall=doc.status=='In Review' and writer() and (doc.created_by==frappe.session.user or is_manager()),
        can_withdraw=doc.status=='Verified' and writer() and (frappe.session.user in (doc.created_by,doc.reviewed_by) or is_manager()),
        can_copy=writer() and doc.status in ('Verified','Superseded','Withdrawn'))

@business_whitelist()
def get_options(inpatient_record=None):
    access();value=dict(companies=frappe.get_list('Company',fields=['name'],limit_page_length=500),variables=VARIABLES,classifications=CLASSIFICATIONS,facts=FACTS,times=TIMES,assessments=ASSESSMENTS,purposes=PURPOSES,timezone=get_system_timezone(),can_create=writer(),reviewers=[])
    if inpatient_record:
        source=episode(inpatient_record);value['admission']=source
        if writer():
            for row in frappe.get_all('User',filters={'enabled':1,'user_type':'System User'},fields=['name','full_name'],limit_page_length=5000):
                if reviewer(row.name) and _visible_link('Inpatient Record',inpatient_record,row.name) and scope(source['company'],source['department'],row.name):value['reviewers'].append(row)
    return value

@business_whitelist()
def get_case(name):return public(read(name))


@business_whitelist(methods=['POST'])
def get_clinical_events(inpatient_record):
    access()
    from rehab.quality_event_sources import candidates
    return candidates(checked(text,inpatient_record,'住院记录编号',140))

@business_whitelist()
def get_cases(company=None,inpatient_record=None,page=1):
    access();page=checked(int,page)
    if not 1<=page<=10000:frappe.throw('页码无效。')
    fs={k:v for k,v in (('company',company),('inpatient_record',inpatient_record)) if v}
    rows=frappe.get_list(CASE,filters=fs,fields=FIELDS,order_by='creation desc',limit_start=(page-1)*20,limit_page_length=21)
    return dict(cases=rows[:20],page=page,has_more=len(rows)>20)

@business_whitelist(methods=['POST'])
@atomic
def create_case(inpatient_record,content,request_id,correction_of=None):
    access();source=episode(inpatient_record)
    if not writer() or not scope(source['company'],source['department']):frappe.throw('无权在本次住院范围建立病例证据。',frappe.PermissionError)
    actor_lock();frappe.db.sql('select name from `tabInpatient Record` where name=%s for update nowait',(inpatient_record,))
    source=episode(inpatient_record,lock=True)
    if not scope(source['company'],source['department']):frappe.throw('住院机构或科室权限已变化。',frappe.PermissionError)
    c=checked(normalize,content);key=request_key('quality-case',request_id);payload=digest([inpatient_record,c,correction_of])
    prior=frappe.db.get_value(CASE,dict(request_key=key),['name','request_digest'],as_dict=True)
    if prior:
        if prior.request_digest!=payload:frappe.throw('请求编号已用于其他病例内容。')
        return get_case(prior.name)
    if correction_of:
        original=read(correction_of)
        if original.inpatient_record!=inpatient_record or original.patient!=source['patient'] or original.company!=source['company'] or original.status not in ('Verified','Superseded','Withdrawn'):frappe.throw('只能修订同一患者及机构的已归档住院病例。')
    doc=frappe.get_doc(dict(doctype=CASE,inpatient_record=inpatient_record,patient=source['patient'],company=source['company'],department=source['department'],
        status='Draft',created_by=frappe.session.user,last_edited_by=frappe.session.user,correction_of=correction_of,request_key=key,request_digest=payload))
    assign(doc,c);save(doc);event(doc,'Created','建立病例抽取草稿；不执行治疗、签章或收费。');return get_case(doc.name)

@business_whitelist(methods=['POST'])
@atomic
def update_case(name,expected_modified,content):
    actor_lock();doc=read(name,True);version(doc,expected_modified)
    if doc.status!='Draft' or not writer() or not (doc.created_by==frappe.session.user or is_manager()):frappe.throw('仅作者或管理者可修改病例草稿。',frappe.PermissionError)
    assign(doc,content);doc.last_edited_by=frappe.session.user;save(doc);event(doc,'Edited','刷新草稿及当前实际来源。');return get_case(doc.name)

@business_whitelist(methods=['POST'])
@atomic
def change_case(name,expected_modified,action,reason,assigned_reviewer=None,confirmed=False):
    actor_lock();doc=read(name,True);version(doc,expected_modified);reason=checked(text,reason,'临床核对说明',2000);caps=public(doc)
    if action=='submit' and caps['can_edit']:
        if caps['source_stale']:frappe.throw('住院或评估依据已变化，须先刷新草稿。')
        if assigned_reviewer in (doc.created_by,doc.last_edited_by) or not reviewer(assigned_reviewer) or not _visible_link(CASE,name,assigned_reviewer):frappe.throw('须指定独立且可读取全部来源的临床审核人。')
        doc.status='In Review';doc.reviewer=assigned_reviewer;doc.review_requested_at=now_datetime();doc.review_cycle=uuid.uuid4().hex
    elif action in ('verify','return') and doc.status=='In Review' and doc.reviewer==frappe.session.user and reviewer() and frappe.session.user not in (doc.created_by,doc.last_edited_by):
        if action=='verify':
            if caps['source_stale'] or not checked(confirmation,confirmed,'病例来源及实际时间核对'):frappe.throw('须明确核对当前病例依据、实际发生时间及全院首次诊疗；未知项不得替代为否。')
            frappe.db.sql('select name from `tabInpatient Record` where name=%s for update nowait',(doc.inpatient_record,))
            intervention=json.loads(doc.source_json).get('intervention')
            if intervention:
                for dt,key in (('Rehab Order',intervention['order']['name']),('Therapy Session',intervention['session']['name'])):
                    frappe.db.sql(f'select name from `tab{dt}` where name=%s for update nowait',(key,))
            assessment=json.loads(doc.source_json).get('assessment_intervention')
            if assessment:frappe.db.sql('select name from `tabRehab Assessment Task` where name=%s for update nowait',(assessment['name'],))
            if not current(doc,lock=True):frappe.throw('锁定住院及诊疗来源后依据已变化，不能核验过期病例。')
            active=frappe.db.sql(f'select name from `tab{CASE}` where active_key=%s for update',(digest([doc.company,doc.inpatient_record]),),as_dict=True)
            if active:
                if active[0].name!=doc.correction_of:frappe.throw('本次住院已有有效病例，须通过原版建立修订。')
                old=read(active[0].name,True);old.status='Superseded';old.active_key=None;save(old);event(old,'Superseded','已发布经独立审核的修订。')
            doc.status='Verified';doc.active_key=digest([doc.company,doc.inpatient_record]);doc.reviewed_by=frappe.session.user;doc.reviewed_at=now_datetime()
        else:doc.status='Draft';doc.reviewer=None
    elif action=='recall' and caps['can_recall']:doc.status='Draft';doc.reviewer=None
    elif action=='withdraw' and caps['can_withdraw']:doc.status='Withdrawn';doc.active_key=None
    else:frappe.throw('当前状态或权限不允许此病例操作。',frappe.PermissionError)
    doc.review_note=reason;save(doc);event(doc,action,reason);return get_case(doc.name)

@business_whitelist()
def get_history(name):
    read(name);return frappe.get_list(EVENT,filters={'quality_case':name},fields=['actor','action','reason','event_time','content_digest','source_digest'],order_by='creation desc',limit_page_length=100)

@business_whitelist()
def preview_cohort(company,start,end,mode,department=None):
    access()
    if not allowed() or not scope(company,department):frappe.throw('缺少当前机构、科室或住院原始字段权限。',frappe.PermissionError)
    first=checked(date.fromisoformat,start);last=checked(date.fromisoformat,end)
    if first>last or (last-first).days>=366 or str(first)!=start or str(last)!=end:frappe.throw('统计期间须为有效且不超过366天的日期范围。')
    if mode not in ('Admissions','Discharges'):frappe.throw('须明确按实际入院或实际出院建立队列。')
    clock='admitted_datetime' if mode=='Admissions' else 'discharge_datetime'
    q=f"select ip.name,ip.patient from `tabInpatient Record` ip where ip.docstatus!=2 and ip.status in ('Admitted','Discharge Scheduled','Discharged') and ip.admitted_datetime is not null and ip.{clock}>=%s and ip.{clock}<%s and ip.{clock}<=%s and ip.company=%s"
    params=[str(first),str(last+timedelta(days=1)),str(now_datetime()),company]
    if department:q+=' and ip.medical_department=%s';params.append(department)
    q+=f" and ip.name in ({_query_for('Inpatient Record',frappe.session.user)}) and ip.patient in ({_query_for('Patient',frappe.session.user)}) and (coalesce(ip.medical_department,'')='' or ip.medical_department in ({_query_for('Medical Department',frappe.session.user)})) order by ip.name limit 5001"
    rows=frappe.db.sql(q,params,as_dict=True)
    if len(rows)>5000:frappe.throw('交互队列超过5000次住院，请按日期及科室拆分；完整后台数据集尚未启用。')
    cases=frappe.get_list(CASE,filters={'inpatient_record':['in',[r.name for r in rows]],'status':'Verified'},fields=['name','inpatient_record'],limit_page_length=5001) if rows else []
    usable={};stale=[]
    for item in cases:
        doc=read(item.name)
        if current(doc):usable[item.inpatient_record]=doc
        else:stale.append(item.inpatient_record)
    ledger=[dict(admission=r.name,patient=r.patient,quality_case=usable[r.name].name if r.name in usable else None,values=json.loads(usable[r.name].result_json) if r.name in usable else {},source_stale=r.name in stale) for r in rows]
    return dict(summary=preview_summary(ledger),rows=ledger,mode=mode,start=start,end=end,department=department,company=company,as_of=str(now_datetime()),
        note='按当前权限内的实际入院或出院日期、住院记录当前科室建立队列，患者在各指标内去重；未知保留为缺失。不是历史病区停留统计，尚未证明HIS全院导入覆盖，未自动生成监管报表。')
