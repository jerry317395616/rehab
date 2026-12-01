"""Reviewed, company-scoped versions of manually specified source-based ratios."""
from rehab.function_access import business_whitelist
import hashlib,json,urllib.error
import frappe
from frappe.utils import now_datetime
from rehab.assessment_rules import digest
from rehab.knowledge_api import fresh_authority
from rehab.knowledge_permissions import reviewer
from rehab.knowledge_rules import confirmation
from rehab.permissions import is_manager
from rehab.protocol_api import actor_lock,checked,request_key,version
from rehab.protocol_permissions import fields_allowed
from rehab.quality_discovery_api import read_candidate,fetch,check_company
from rehab.quality_discovery_rules import REVIEW
from rehab.quality_permissions import reader,writer
from rehab.quality_version_permissions import permission
from rehab.quality_version_rules import CATALOG,EVENT,normalize_definition,period_allowed
from rehab.screening_api import atomic
from rehab.screening_rules import canonical,screening_operation,text

FIELDS={'company','candidate','version','valid_from','valid_to','status','definition_json','definition_digest','created_by','reviewed_by','reviewed_at','review_note'}
EVENT_FIELDS={'catalog','actor','event_time','action','reason','definition_digest'}

def require(dt,fields):
    if not fields_allowed(dt,fields):frappe.throw('指标版本或审核字段权限不足。',frappe.PermissionError)

def read(name,lock=False):
    if not reader():frappe.throw('无权访问指标版本。',frappe.PermissionError)
    require(CATALOG,FIELDS)
    doc=frappe.get_doc(CATALOG,checked(text,name,'指标版本编号'),for_update=lock);doc.check_permission('read')
    if not permission(doc,'read'):frappe.throw('无权访问此机构的指标版本。',frappe.PermissionError)
    if digest(json.loads(doc.definition_json))!=doc.definition_digest:frappe.throw('指标定义摘要不一致。')
    return doc

def save(doc):
    with screening_operation('quality_version'):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc

def event(doc,action,reason):
    save(frappe.get_doc(dict(doctype=EVENT,catalog=doc.name,actor=frappe.session.user,event_time=now_datetime(),action=action,reason=reason,definition_digest=doc.definition_digest)))

def source_relevant(candidate, lock=False):
    require(REVIEW,{'candidate','actor','reviewed_at','verdict','note','manual_verified'})
    rows=frappe.db.sql(f'select verdict,manual_verified from `tab{REVIEW}` where candidate=%s order by creation desc, name desc limit 1' + (' for update' if lock else ''), (candidate.name,), as_dict=True)
    if not rows or rows[0].verdict!='Relevant':frappe.throw('来源候选的最新独立复核须确认与康复质控相关。')
    if (candidate.capture_method or 'Fetched')=='Provided Copy' and not rows[0].manual_verified:frappe.throw('用户提供的副本须经独立人工来源核对。')

def current_state(name):
    doc=read(name)
    if doc.status!='Approved':return doc.status
    source=read_candidate(doc.candidate)
    require(REVIEW,{'candidate','actor','reviewed_at','verdict','note','manual_verified'})
    rows=frappe.db.sql(f'select verdict,manual_verified from `tab{REVIEW}` where candidate=%s order by creation desc, name desc limit 1',(source.name,),as_dict=True)
    return 'Approved' if rows and rows[0].verdict=='Relevant' and ((source.capture_method or 'Fetched')!='Provided Copy' or rows[0].manual_verified) else 'Source Review Needed'

def usable(name,company,start,end,lock=False):
    doc=read(name,lock)
    if doc.company!=company or doc.status!='Approved' or not period_allowed(json.loads(doc.definition_json),start,end):
        frappe.throw('指标版本未审核、已撤回或不适用于所选机构和统计期间。')
    source_relevant(read_candidate(doc.candidate,lock),lock)
    return doc

@business_whitelist()
def get_catalog(name):
    doc=read(name);require(EVENT,EVENT_FIELDS)
    return dict(catalog={k:doc.get(k) for k in ('name','company','candidate','version','valid_from','valid_to','status','definition_digest','created_by','reviewed_by','reviewed_at','review_note','modified')},
                definition=json.loads(doc.definition_json),
                events=frappe.get_list(EVENT,filters={'catalog':doc.name},fields=['actor','event_time','action','reason'],order_by='creation desc',limit_page_length=100),
                can_review=bool(doc.status=='Pending Review' and writer() and reviewer() and doc.created_by!=frappe.session.user),
                can_withdraw=bool(doc.status=='Approved' and writer() and (is_manager() or doc.reviewed_by==frappe.session.user)))

@business_whitelist()
def list_catalogs(company,approved_only=False):
    check_company(company);require(CATALOG,FIELDS-{'definition_json'})
    filters={'company':company}
    if approved_only in (True,1,'1','true'):filters['status']='Approved'
    return frappe.get_list(CATALOG,filters=filters,fields=['name','version','valid_from','valid_to','status','created_by','reviewed_by','definition_digest'],order_by='creation desc',limit_page_length=200)

@business_whitelist(methods=['POST'])
@atomic
def create_catalog(company,candidate,definition,request_id):
    check_company(company,True);require(CATALOG,FIELDS);require(EVENT,EVENT_FIELDS)
    actor_lock();source=read_candidate(candidate,True)
    if source.company!=company:frappe.throw('来源与机构不一致。')
    if source.source_type and source.source_type!='Indicator Standard':frappe.throw('只有声明为指标标准的来源才能编制指标版本；年度目标和其他材料须另行查阅。')
    source_relevant(source,True)
    raw=json.loads(source.extraction_json)
    value=checked(normalize_definition,definition,dict(name=source.name,sha256=source.sha256,source_url=source.source_url,total_pages=raw['total_pages']))
    key=request_key('quality-catalog',request_id);payload=digest([company,candidate,value]);prior=frappe.db.get_value(CATALOG,{'request_key':key},['name','request_digest'],as_dict=True)
    if prior:
        if prior.request_digest!=payload:frappe.throw('此请求编号已用于其他版本。')
        return get_catalog(prior.name)
    doc=save(frappe.get_doc(dict(doctype=CATALOG,company=company,candidate=candidate,version=value['version'],valid_from=value['valid_from'],valid_to=value['valid_to'],
        status='Pending Review',definition_json=canonical(value),definition_digest=digest(value),created_by=frappe.session.user,request_key=key,request_digest=payload)))
    event(doc,'Created','提交版本定义，须由独立临床人员逐项核对原文与公式。');return get_catalog(doc.name)

@business_whitelist(methods=['POST'])
@atomic
def review_catalog(name,expected_modified,action,reason,source_confirmed=False,formula_confirmed=False,period_confirmed=False):
    if action not in ('approve','reject','withdraw'):frappe.throw('版本操作无效。')
    # Check current source bytes before approval, without holding a row lock over the network.
    doc=read(name);version(doc,expected_modified)
    if action=='approve':
        if not writer() or not reviewer() or doc.created_by==frappe.session.user or doc.status!='Pending Review':frappe.throw('须由独立临床审核人审核。',frappe.PermissionError)
        source=read_candidate(doc.candidate);source_relevant(source)
        if not all(checked(confirmation,x,'原文与公式确认') for x in (source_confirmed,formula_confirmed,period_confirmed)):frappe.throw('须确认来源、逐项公式及适用期间。')
        try:actual=hashlib.sha256(fetch(source.source_url)).hexdigest()
        except (urllib.error.URLError,TimeoutError,OSError,ValueError):frappe.throw('无法重新核对官方原文；版本未通过审核。')
        if actual!=source.sha256:frappe.throw('官方原文已变化，请重新提取来源并核对。')
        with fresh_authority():
            current=read(name);version(current,expected_modified);source_relevant(read_candidate(current.candidate))
            if not writer() or not reviewer() or current.created_by==frappe.session.user:frappe.throw('审核权限已变化。',frappe.PermissionError)
    actor_lock();doc=read(name,True);version(doc,expected_modified);require(EVENT,EVENT_FIELDS);reason=checked(text,reason,'审核说明',2000)
    if action in ('approve','reject'):
        if not writer() or not reviewer() or doc.created_by==frappe.session.user or doc.status!='Pending Review':frappe.throw('须由独立临床审核人审核。',frappe.PermissionError)
        if action=='approve':
            source_relevant(read_candidate(doc.candidate,True),True)
            frappe.db.sql('select name from tabCompany where name=%s for update nowait',(doc.company,))
            key=digest([doc.company,doc.version])
            if frappe.db.sql(f'select name from `tab{CATALOG}` where active_key=%s for update',(key,)):frappe.throw('此机构已审核过相同版本编号。')
            doc.active_key=key;doc.status='Approved'
        else:doc.status='Rejected'
        doc.reviewed_by=frappe.session.user;doc.reviewed_at=now_datetime();doc.review_note=reason
    elif action=='withdraw':
        if doc.status!='Approved' or not writer() or not (is_manager() or doc.reviewed_by==frappe.session.user):frappe.throw('当前账号不能撤回版本。',frappe.PermissionError)
        doc.status='Withdrawn';doc.review_note=reason
    save(doc);event(doc,action,reason);return get_catalog(doc.name)
