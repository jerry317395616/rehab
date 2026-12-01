"""Reviewed applicability and episode funding; clinical hooks remain unconnected."""
from rehab.function_access import business_whitelist
import json
import frappe
from frappe.utils import now_datetime,today
from rehab.screening_api import atomic
from rehab.screening_rules import screening_operation
from rehab.protocol_api import actor_lock,checked,request_key,version
from rehab.assessment_api import _visible_link,_query_for
from rehab.patient_portal_rules import text,page,consent,canonical,digest
from rehab.permissions import is_manager
from rehab.insurance_sources import own_fields,native,require_staff,review_user,deny
from rehab.insurance_api import COMMON,log
from rehab.insurance_case_rules import SCOPE,CASE,EPISODES,normalize_scope,normalize_case,episode_key,select_version
from rehab.insurance_case_sources import FIELDS,read_native,scope_sources,case_sources,resolve_case
from rehab.protocol_permissions import fields_allowed

HEADERS={SCOPE:{'name','company','title','family','version','status','valid_from','valid_to','review_due_on','modified'},CASE:{'name','company','patient','episode_type','episode','mode','jurisdiction','scope','insurance_policy','contract','reference','family','version','status','valid_from','valid_to','modified'}}
NORMAL={SCOPE:normalize_scope,CASE:normalize_case}


def manager():
    require_staff()
    if not is_manager():deny('仅机构管理岗位可登记或修改医保适用分类草稿。')


def save(doc):
    with screening_operation('insurance-applicability'):doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc


def fetch(dt,name,lock=False):
    name=checked(text,name,'适用分类编号')
    if lock:frappe.db.sql(f'select name from `tab{dt}` where name=%s for update nowait',(name,))
    return frappe.get_doc(dt,name,for_update=lock)


def source(value,dt,user=None,active=False):return scope_sources(value,user,active) if dt==SCOPE else case_sources(value,user,active)


def read(dt,name,lock=False):
    require_staff();d=fetch(dt,name,lock)
    if not own_fields(dt,COMMON|HEADERS[dt]):deny()
    value=checked(NORMAL[dt],d.content_json);source(value,dt)
    return d


def result(d):
    value=checked(NORMAL[d.doctype],d.content_json);current=source(value,d.doctype)
    return dict(document={k:d.get(k) for k in sorted((COMMON|HEADERS[d.doctype])-{'content_json','source_json'})},content=value,source_current=digest(current)==d.source_digest,clinical_checks_active=False,
        can_edit=is_manager() and d.status=='Draft',can_submit=is_manager() and d.status=='Draft',can_review=d.status=='Pending Review' and d.reviewer==frappe.session.user and frappe.session.user not in (d.created_by,d.last_edited_by) and review_user(),can_withdraw=is_manager() and d.status in ('Pending Review','Published','Verified'))


@business_whitelist(methods=['POST'])
def get_scope(name):return result(read(SCOPE,name))


@business_whitelist(methods=['POST'])
def get_case(name):return result(read(CASE,name))


@business_whitelist(methods=['POST'])
def search_patients(company,search='',page_number=1):
    require_staff();company=checked(text,company,'机构');p=checked(page,page_number);native('Company',company)
    if not fields_allowed('Patient',{'name','patient_name'}):deny()
    filters=[]
    if search:
        term='%'+checked(text,search,'患者检索',100)+'%';filters=[['name','like',term],['patient_name','like',term]]
    rows=frappe.get_list('Patient',fields=['name','patient_name'],or_filters=filters,order_by='name asc',limit_start=(p-1)*20,limit_page_length=21)
    for row in rows[:20]:read_native('Patient',row.name)
    return dict(patients=rows[:20],page=p,has_more=len(rows)>20)


@business_whitelist(methods=['POST'])
def get_episode_source(company,patient,episode_type,episode):
    require_staff();company=checked(text,company,'机构');patient=checked(text,patient,'患者');episode_type=checked(text,episode_type,'原生就诊类型')
    native('Company',company);read_native('Patient',patient)
    if episode_type not in EPISODES:frappe.throw('不支持此原生就诊类型。')
    d=read_native(episode_type,episode)
    if (d['company'],d['patient'])!=(company,patient):deny('原生就诊来源不属于本次机构及患者。')
    if d['insurance_policy']:read_native('Patient Insurance Policy',d['insurance_policy'])
    if d['insurance_payor']:native('Insurance Payor',d['insurance_payor'])
    start=d['admitted_datetime'] if episode_type=='Inpatient Record' else d['appointment_date' if episode_type=='Patient Appointment' else 'encounter_date']
    return dict(name=d['name'],episode_type=episode_type,company=company,patient=patient,status=d['status'],started_on=str(start or '')[:10],insurance_policy=d['insurance_policy'],insurance_payor=d['insurance_payor'])


@business_whitelist(methods=['POST'])
def preview_applicability(company,patient,episode_type,episode,service_on):
    require_staff();company=checked(text,company,'机构');patient=checked(text,patient,'患者');episode_type=checked(text,episode_type,'原生就诊类型');episode=checked(text,episode,'原生就诊记录')
    d,policy=resolve_case(company,patient,episode_type,episode,service_on)
    if policy and not own_fields(policy.doctype,{'name','version','title','valid_from','valid_to'}):deny()
    return dict(service_on=service_on,case_name=d.name,case_version=d.version,mode=d.mode,scope=d.scope,policy_name=policy.name if policy else None,policy_version=policy.version if policy else None,
        clinical_execution_authorized=False,insurance_rule_check_performed=False,scope_of_preview='Current hospital funding classification and applicable directory version only')


@business_whitelist(methods=['POST'])
def get_scopes(company,page_number=1):
    require_staff();company=checked(text,company,'机构');p=checked(page,page_number);native('Company',company)
    if not own_fields(SCOPE,HEADERS[SCOPE]):deny()
    rows=frappe.get_all(SCOPE,filters={'company':company},fields=sorted(HEADERS[SCOPE]),order_by='creation desc,name desc',limit_start=(p-1)*20,limit_page_length=21)
    return dict(scopes=rows[:20],page=p,has_more=len(rows)>20,can_create=is_manager(),clinical_checks_active=False)


@business_whitelist(methods=['POST'])
def get_cases(company,patient,page_number=1):
    require_staff();company=checked(text,company,'机构');patient=checked(text,patient,'患者');p=checked(page,page_number)
    native('Company',company);read_native('Patient',patient)
    header=HEADERS[CASE]-{'reference','insurance_policy','contract'}
    if not own_fields(CASE,header):deny()
    scopes=[];params=[company,patient]
    for dt in EPISODES:
        if not fields_allowed(dt,FIELDS[dt]):continue
        try:q=_query_for(dt,frappe.session.user)
        except frappe.PermissionError:continue
        scopes.append(f'(episode_type=%s and episode in ({q}))');params.append(dt)
    if not scopes:return dict(cases=[],page=p,has_more=False,can_create=is_manager())
    columns=','.join('`'+k+'`' for k in sorted(header))
    rows=frappe.db.sql(f'select {columns} from `tab{CASE}` where company=%s and patient=%s and ('+' or '.join(scopes)+') order by creation desc,name desc limit 21 offset '+str((p-1)*20),params,as_dict=True)
    for r in rows[:20]:
        e=read_native(r.episode_type,r.episode)
        if (e['company'],e['patient'])!=(company,patient):deny()
    return dict(cases=rows[:20],page=p,has_more=len(rows)>20,can_create=is_manager())


@business_whitelist(methods=['POST'])
def search_sources(company,patient,kind,search='',page_number=1):
    require_staff();company=checked(text,company,'机构');patient=checked(text,patient,'患者');kind=checked(text,kind,'原生来源类型');p=checked(page,page_number)
    native('Company',company);read_native('Patient',patient)
    if kind not in (*EPISODES,'Patient Insurance Policy','Insurance Payor Contract'):frappe.throw('不支持此资费分类来源类型。')
    if not fields_allowed(kind,FIELDS[kind]):deny()
    filters={'company':company} if kind=='Insurance Payor Contract' else {'patient':patient,**({'company':company} if kind in EPISODES else {})}
    if search:filters['name']=['like','%'+checked(text,search,'来源检索',100)+'%']
    rows=frappe.get_list(kind,fields=['name'],filters=filters,order_by='name asc',limit_start=(p-1)*20,limit_page_length=21)
    for row in rows[:20]:read_native(kind,row.name)
    return dict(sources=rows[:20],page=p,has_more=len(rows)>20)


def create(dt,content,request_id):
    actor_lock();manager();value=checked(NORMAL[dt],content)
    if not own_fields(dt,COMMON|HEADERS[dt]):deny()
    snapshot=source(value,dt);key=request_key('insurance-applicability-create-'+dt,request_id);payload=digest(value)
    old=frappe.db.get_value(dt,{'request_key':key},['name','request_digest'],as_dict=True)
    if old:
        if old.request_digest!=payload:frappe.throw('同一请求编号已经用于不同资费配置。')
        return result(read(dt,old.name))
    # Company serialization keeps both scope and episode series monotone. It
    # does not grant access to native patient, episode or insurance records.
    frappe.db.sql('select name from tabCompany where name=%s for update nowait',(value['company'],))
    family=digest([value['company']]) if dt==SCOPE else episode_key(value)
    number=int(frappe.db.sql(f'select coalesce(max(version),0) from `tab{dt}` where family=%s',(family,))[0][0])+1
    fields={k:value[k] for k in HEADERS[dt] if k in value}
    d=save(frappe.get_doc(dict(doctype=dt,**fields,family=family,version=number,version_key=digest([family,number]),status='Draft',created_by=frappe.session.user,last_edited_by=frappe.session.user,
        content_json=canonical(value),content_digest=digest(value),source_json=canonical(snapshot),source_digest=digest(snapshot),request_key=key,request_digest=payload)))
    log(d,'Applicability drafted','登记待独立核对的机构适用范围或本次资费分类；不启用治疗或收费。');return result(d)


@business_whitelist(methods=['POST'])
@atomic
def create_scope(content,request_id):return create(SCOPE,content,request_id)


@business_whitelist(methods=['POST'])
@atomic
def create_case(content,request_id):return create(CASE,content,request_id)


def update(dt,name,expected_modified,content):
    actor_lock();manager();d=read(dt,name,True);version(d,expected_modified)
    if d.status!='Draft':frappe.throw('仅未提交草稿可修改；已审核分类须建立新版本。')
    value=checked(NORMAL[dt],content)
    if value['company']!=d.company or dt==CASE and episode_key(value)!=d.family:frappe.throw('不能改变原始患者、机构或就诊系列。')
    snapshot=source(value,dt);d.update({k:value[k] for k in HEADERS[dt] if k in value});d.update(dict(last_edited_by=frappe.session.user,content_json=canonical(value),content_digest=digest(value),source_json=canonical(snapshot),source_digest=digest(snapshot)))
    save(d);log(d,'Applicability draft updated','修改未提交的适用范围或资费分类草稿。');return result(d)


@business_whitelist(methods=['POST'])
@atomic
def update_scope(name,expected_modified,content):return update(SCOPE,name,expected_modified,content)


@business_whitelist(methods=['POST'])
@atomic
def update_case(name,expected_modified,content):return update(CASE,name,expected_modified,content)


def submit(dt,name,expected_modified,reviewer,confirmed):
    actor_lock();manager();d=read(dt,name,True);version(d,expected_modified);checked(consent,confirmed);reviewer=checked(text,reviewer,'指定独立审核人')
    if d.status!='Draft' or reviewer in (d.created_by,d.last_edited_by) or not review_user(reviewer):frappe.throw('须从草稿指定另一名具备来源权限的独立审核人。')
    if not own_fields(dt,COMMON|HEADERS[dt],reviewer):deny()
    value=checked(NORMAL[dt],d.content_json);current=source(value,dt,active=True);other=source(value,dt,reviewer,True)
    if digest(current)!=d.source_digest or digest(other)!=d.source_digest:frappe.throw('原生资费来源已变化，请重新核对并保存草稿后提交。')
    d.update(dict(status='Pending Review',reviewer=reviewer,submitted_at=now_datetime()));save(d);log(d,'Applicability review requested','申请指定岗位独立核对实际期间、原生保单合同或自费分类依据。');return result(d)


@business_whitelist(methods=['POST'])
@atomic
def submit_scope(name,expected_modified,reviewer,confirmed=False):return submit(SCOPE,name,expected_modified,reviewer,confirmed)


@business_whitelist(methods=['POST'])
@atomic
def submit_case(name,expected_modified,reviewer,confirmed=False):return submit(CASE,name,expected_modified,reviewer,confirmed)


def review(dt,name,expected_modified,decision,reason,confirmed):
    actor_lock();d=read(dt,name,True);version(d,expected_modified);checked(consent,confirmed)
    if not review_user() or d.status!='Pending Review' or d.reviewer!=frappe.session.user or frappe.session.user in (d.created_by,d.last_edited_by):deny('须由指定的独立审核人处理本次资费分类。')
    if decision not in ('approve','reject'):frappe.throw('审核决定无效。')
    reason=checked(text,reason,'本次实际核对依据',2000)
    if decision=='approve':
        value=checked(NORMAL[dt],d.content_json);current=source(value,dt,active=True)
        if digest(current)!=d.source_digest:frappe.throw('原生来源已经变化，不能批准旧摘要。')
        if dt==SCOPE and str(d.review_due_on)<today():frappe.throw('机构适用配置已超过院方复核日期。')
        frappe.db.sql('select name from tabCompany where name=%s for update nowait',(d.company,))
        others=frappe.get_all(dt,filters={'family':d.family,'status':['in',['Published' if dt==SCOPE else 'Verified','Withdrawn']]},fields=['version','valid_from','status','reviewed_at'],limit_page_length=0)
        if any((r.status!='Withdrawn' or r.reviewed_at) and (int(r.version)>=d.version or str(r.valid_from)>str(d.valid_from)) for r in others):frappe.throw('已有更新审核版本或适用起始日倒置，须核对版本衔接。')
    d.update(dict(status=('Published' if dt==SCOPE else 'Verified') if decision=='approve' else 'Rejected',reviewed_by=frappe.session.user,reviewed_at=now_datetime(),review_note=reason))
    save(d);log(d,'Applicability review '+decision,reason);return result(d)


@business_whitelist(methods=['POST'])
@atomic
def review_scope(name,expected_modified,decision,reason,confirmed=False):return review(SCOPE,name,expected_modified,decision,reason,confirmed)


@business_whitelist(methods=['POST'])
@atomic
def review_case(name,expected_modified,decision,reason,confirmed=False):return review(CASE,name,expected_modified,decision,reason,confirmed)


def withdraw(dt,name,expected_modified,reason):
    actor_lock();manager();d=fetch(dt,name,True)
    if not _visible_link('Company',d.company) or dt==CASE and not _visible_link('Patient',d.patient) or not own_fields(dt,{'name','company','patient' if dt==CASE else 'title','status','modified','withdraw_reason'}):deny()
    version(d,expected_modified)
    if d.status not in ('Pending Review','Published','Verified'):frappe.throw('仅待审核或已审核记录可以停止后续使用。')
    d.status='Withdrawn';d.withdraw_reason=checked(text,reason,'实际停止依据',2000);save(d);log(d,'Applicability withdrawn',d.withdraw_reason);return dict(name=d.name,status=d.status,modified=d.modified)


@business_whitelist(methods=['POST'])
@atomic
def withdraw_scope(name,expected_modified,reason):return withdraw(SCOPE,name,expected_modified,reason)


@business_whitelist(methods=['POST'])
@atomic
def withdraw_case(name,expected_modified,reason):return withdraw(CASE,name,expected_modified,reason)


def history(dt,name,page_number):
    from rehab.insurance_rules import EVENT
    d=read(dt,name);p=checked(page,page_number);fields=['actor','event_time','action','detail','content_digest']
    if not own_fields(EVENT,set(fields)|{'reference_doctype','reference_name','company'}):deny()
    rows=frappe.get_all(EVENT,filters={'reference_doctype':dt,'reference_name':d.name},fields=fields,order_by='creation desc,name desc',limit_start=(p-1)*20,limit_page_length=21)
    return dict(events=rows[:20],page=p,has_more=len(rows)>20)


@business_whitelist(methods=['POST'])
def get_scope_history(name,page_number=1):return history(SCOPE,name,page_number)


@business_whitelist(methods=['POST'])
def get_case_history(name,page_number=1):return history(CASE,name,page_number)
