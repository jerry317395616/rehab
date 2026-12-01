"""Explicit project groups, independent clinical review and retained versions."""
from rehab.function_access import business_whitelist, business_functions
import json,uuid
import frappe
from frappe.utils import now_datetime,today
from rehab.cross_order_rules import POLICY,EVENT,normalize
from rehab.cross_order_policies import SEAL_FIELDS,seal,validate_record,fields_allowed,lock_sources
from rehab.patient_portal_rules import canonical,digest,text,page
from rehab.protocol_api import checked,actor_lock,request_key,version
from rehab.assessment_api import _visible_link
from rehab.alert_sources import eligible
from rehab.permissions import is_manager
from rehab.screening_api import atomic
from rehab.screening_rules import screening_operation
from rehab.scheduling_writes import controlled_write

ROLES={'Rehab Manager','Rehab Physician','Rehab Clinical Reviewer','Rehab Auditor'}


def deny(message='没有跨医嘱规则的当前操作权限。'):frappe.throw(message,frappe.PermissionError)


def access(write=False):
    from rehab.knowledge_api import fresh_authority
    with fresh_authority():
        if not eligible(frappe.session.user) or not ROLES.intersection(business_functions()):deny()
        if write and not (is_manager() or 'Rehab Physician' in business_functions()):deny('仅康复管理者或医师可制定规则。')


def clinical(user,company):
    from rehab.knowledge_api import fresh_authority
    with fresh_authority():
        return bool(eligible(user) and {'Rehab Physician','Rehab Clinical Reviewer'}.intersection(business_functions(user)) and _visible_link('Company',company,user))


def sources(value,user=None):
    from rehab.knowledge_api import fresh_authority
    with fresh_authority():
        actor=user or frappe.session.user
        if not eligible(actor):deny()
        if not _visible_link('Company',value['company'],actor):deny('没有规则机构的当前读取权限。')
        if any(not _visible_link('Therapy Type',name,actor) for name in value['therapy_types']):deny('没有全部组内治疗项目的当前读取权限。')
        return dict(company=value['company'],therapy_types=value['therapy_types'])


def save(d):
    if d.doctype==POLICY:d.state_digest=seal(d)
    with screening_operation('scheduling_limit'):d.insert(ignore_permissions=True) if d.is_new() else d.save(ignore_permissions=True)
    return d


def event(d,action,reason):
    save(frappe.get_doc(dict(doctype=EVENT,policy=d.name,company=d.company,actor=frappe.session.user,event_time=now_datetime(),action=action,reason=reason,content_digest=d.content_digest,state_digest=d.state_digest)))


def read(name,lock=False):
    access();name=checked(text,name,'规则版本编号');d=frappe.get_doc(POLICY,name,for_update=lock)
    if not _visible_link('Company',d.company) or not fields_allowed(POLICY,set(SEAL_FIELDS)|{'name','content_json','source_json','state_digest','modified'}):deny()
    validate_record(d);sources(json.loads(d.content_json));return d


def locked(name):
    d=read(name);actor_lock();frappe.db.sql('select name from tabCompany where name=%s for update nowait',(d.company,));return read(name,True)


def latest(d):
    rows=frappe.db.sql('select name,version from `tabRehab Scheduling Limit` where company=%s and family=%s and published_at is not null order by version desc limit 1 lock in share mode',(d.company,d.family),as_dict=True)
    return rows[0] if rows else None


def project(d):
    value=validate_record(d);current=latest(d);actor=frappe.session.user
    fields=('name','company','family','version','status','title','created_by','last_edited_by','reviewer','submitted_at','reviewed_by','reviewed_at','published_at','withdrawn_by','withdrawn_at','review_note','withdraw_reason','modified')
    return dict(rule={k:d.get(k) for k in fields},value=value,is_current=bool(current and current.name==d.name),
        can_edit=d.status=='Draft' and (is_manager() or 'Rehab Physician' in business_functions()) and (d.created_by==actor or is_manager()),
        can_review=d.status=='Pending Review' and d.reviewer==actor and clinical(actor,d.company),
        can_withdraw=d.status=='Published' and bool(current and current.name==d.name) and clinical(actor,d.company),
        clinical_authorization_granted=False)


@business_whitelist(methods=['POST'])
def get_options():
    access();return dict(can_create=is_manager() or 'Rehab Physician' in business_functions(),history_scope='LocalOnly',notice='规则仅核对本系统已登记的排程和实际记录。须由院方填写并独立审核，不替代医嘱、CA签章、医保或外部HIS核验。')


@business_whitelist(methods=['POST'])
def get_rules(company=None,page_number=1):
    access();p=checked(page,page_number);extra='';params=[]
    if company:
        company=checked(text,company,'机构')
        if not _visible_link('Company',company):deny()
        extra=' and company=%s';params.append(company)
    from rehab.assessment_api import _query_for
    rows=frappe.db.sql('select name,company from `tabRehab Scheduling Limit` where company in ('+_query_for('Company',frappe.session.user)+')'+extra+' order by creation desc,name limit 21 offset '+str((p-1)*20),params,as_dict=True)
    values=[]
    for row in rows[:20]:
        if _visible_link('Company',row.company):
            item=project(read(row.name));values.append(dict(**item['rule'],is_current=item['is_current']))
    return dict(rules=values,page=p,has_more=len(rows)>20)


@business_whitelist(methods=['POST'])
def get_rule(name):return project(read(name))


@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def create(value,request_id,base=None):
    access(True);actor_lock();v=checked(normalize,value);sources(v);frappe.db.sql('select name from tabCompany where name=%s for update nowait',(v['company'],));lock_sources(v)
    old=read(base) if base else None
    if old and old.company!=v['company']:frappe.throw('新版本不能改换原机构。')
    key=request_key('cross-order-limit',request_id);fingerprint=digest([v,base or '']);existing=frappe.db.get_value(POLICY,{'request_key':key},['name','request_digest'],as_dict=True)
    if existing:
        if existing.request_digest!=fingerprint:frappe.throw('同一规则请求不能改换内容或原版本。')
        return dict(**project(read(existing.name)),reused=True)
    family=old.family if old else digest(['cross-order-limit',v['company'],uuid.uuid4().hex]);number=1
    if old:number=int(frappe.db.sql('select max(version) from `tabRehab Scheduling Limit` where family=%s',(family,))[0][0] or 0)+1
    frozen=sources(v);d=save(frappe.get_doc(dict(doctype=POLICY,company=v['company'],title=v['title'],family=family,version=number,version_key=digest([family,number]),base_policy=old.name if old else None,
        status='Draft',content_json=canonical(v),content_digest=digest(v),source_json=canonical(frozen),source_digest=digest(frozen),created_by=frappe.session.user,last_edited_by=frappe.session.user,
        valid_from=v['valid_from'],valid_to=v['valid_to'],review_due_on=v['review_due_on'],request_key=key,request_digest=fingerprint)))
    event(d,'Created','创建院内规则草稿；未启用任何临床剂量。');return dict(**project(d),reused=False)


@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def save_draft(name,expected_modified,value):
    access(True);d=locked(name);version(d,expected_modified)
    if d.status!='Draft' or (d.created_by!=frappe.session.user and not is_manager()):deny()
    v=checked(normalize,value)
    if v['company']!=d.company:frappe.throw('规则版本不能改换机构。')
    lock_sources(v);frozen=sources(v);d.update(dict(title=v['title'],valid_from=v['valid_from'],valid_to=v['valid_to'],review_due_on=v['review_due_on'],content_json=canonical(v),content_digest=digest(v),source_json=canonical(frozen),source_digest=digest(frozen),last_edited_by=frappe.session.user));save(d)
    event(d,'DraftUpdated','修改尚未提交的组内项目、期间或限制。');return project(d)


@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def submit(name,expected_modified,reviewer):
    access(True);d=locked(name);version(d,expected_modified);reviewer=checked(text,reviewer,'独立临床审核人')
    if d.status!='Draft' or (d.created_by!=frappe.session.user and not is_manager()):deny()
    if reviewer in (d.created_by,d.last_edited_by) or not clinical(reviewer,d.company):deny('须指定未参与制定且具备本机构权限的临床审核人。')
    sources(json.loads(d.content_json),reviewer);d.update(dict(status='Pending Review',reviewer=reviewer,submitted_at=now_datetime()));save(d);event(d,'Submitted','提交另一名临床人员独立审核。');return project(d)


@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def review(name,expected_modified,decision,reason):
    access();d=locked(name);version(d,expected_modified);reason=checked(text,reason,'临床审核结论',4000)
    if decision not in ('publish','reject'):frappe.throw('须明确选择通过或退回。')
    approved=decision=='publish'
    if d.status!='Pending Review' or d.reviewer!=frappe.session.user or frappe.session.user in (d.created_by,d.last_edited_by) or not clinical(frappe.session.user,d.company):deny()
    v=validate_record(d);sources(v);current=latest(d)
    if approved:
        if not v['valid_from']<=today()<=min(v['valid_to'],v['review_due_on']):frappe.throw('只能在本版有效且未到复审期限的期间发布；不预先生效或补造过去批准。')
        if current and current.version>=d.version:frappe.throw('已有同系列更新的发布版本，请重新建立版本核对。')
    at=now_datetime();d.update(dict(status='Published' if approved else 'Rejected',reviewed_by=frappe.session.user,reviewed_at=at,review_note=reason,published_at=at if approved else None));save(d)
    event(d,d.status,reason);return project(d)


@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def withdraw(name,expected_modified,reason):
    access();d=locked(name);version(d,expected_modified);reason=checked(text,reason,'停止依据',4000);current=latest(d)
    if d.status!='Published' or not current or current.name!=d.name or not clinical(frappe.session.user,d.company):deny()
    d.update(dict(status='Withdrawn',withdrawn_by=frappe.session.user,withdrawn_at=now_datetime(),withdraw_reason=reason));save(d);event(d,'Withdrawn',reason);return project(d)


@business_whitelist(methods=['POST'])
def get_events(name,page_number=1):
    d=read(name);p=checked(page,page_number);fields=['action','actor','event_time','reason']
    if not fields_allowed(EVENT,set(fields)|{'policy','company'}):deny()
    rows=frappe.get_all(EVENT,filters={'policy':d.name},fields=fields,order_by='creation asc,name asc',limit_start=(p-1)*30,limit_page_length=31)
    return dict(events=rows[:30],page=p,has_more=len(rows)>30)
