"""Persist, independently review and export hospital-authored inventory revisions."""
from rehab.function_access import business_whitelist
import json
import frappe
from frappe.utils import now_datetime
from rehab import quality_api as qa
from rehab.assessment_rules import digest
from rehab.knowledge_permissions import reviewer
from rehab.knowledge_rules import confirmation
from rehab.permissions import is_manager
from rehab.protocol_api import actor_lock,checked,request_key,version
from rehab.protocol_permissions import fields_allowed
from rehab.quality_discovery_api import check_company
from rehab.quality_exchange_permissions import sources_readable
from rehab.quality_inventory_permissions import permission
from rehab.quality_inventory_rules import INVENTORY,EVENT,normalize,validate
from rehab.quality_permissions import reader,writer
from rehab.quality_review_pack import selected_names
from rehab.quality_rules import REPORT
from rehab.screening_api import atomic
from rehab.screening_rules import canonical,screening_operation,text

FIELDS={'company','source_reports','content_digest','status','created_by','reviewed_by','reviewed_at','review_note','request_key','request_digest'}
EVENT_FIELDS={'inventory','actor','event_time','action','reason','content_digest'}

def require(dt,fields):
    if not fields_allowed(dt,fields):frappe.throw('缺少评审清单或审核事件所需字段权限。',frappe.PermissionError)

def save(doc):
    with screening_operation('quality_inventory'):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc

def event(doc,action,reason):
    require(EVENT,EVENT_FIELDS)
    save(frappe.get_doc(dict(doctype=EVENT,inventory=doc.name,actor=frappe.session.user,event_time=now_datetime(),action=action,reason=reason,content_digest=doc.content_digest)))

def read(name,lock=False):
    if not reader() or not sources_readable(frappe.session.user):frappe.throw('无权访问评审清单或完整来源。',frappe.PermissionError)
    require(INVENTORY,FIELDS)
    doc=frappe.get_doc(INVENTORY,checked(text,name,'清单编号',140),for_update=lock);doc.check_permission('read')
    if not permission(doc,'read'):frappe.throw('无权访问清单的全部原始报表。',frappe.PermissionError)
    try:value=json.loads(doc.content_json)
    except (TypeError,ValueError):frappe.throw('评审清单快照无效。')
    value=checked(validate,value,doc.company)
    rows=[dict(name=r.report,content_digest=r.content_digest,definition_digest=r.definition_digest) for r in doc.source_reports]
    if rows!=value['reports'] or canonical(value)!=doc.content_json or digest(value)!=doc.content_digest:frappe.throw('评审清单快照或来源摘要不一致。')
    return doc,value

def current_sources(value,lock=False):
    for source in value['reports']:
        report=qa.read(REPORT,source['name'],lock);qa.export_report(report.name)
        if report.company!=value['company'] or report.content_digest!=source['content_digest'] or report.definition_digest!=source['definition_digest']:
            frappe.throw('评审清单的来源报表已变化，请重新编制。')

@business_whitelist()
def list_inventories(company):
    check_company(company);require(INVENTORY,FIELDS-{'request_key','request_digest'})
    if not sources_readable(frappe.session.user):frappe.throw('缺少来源字段权限。',frappe.PermissionError)
    return frappe.get_list(INVENTORY,filters={'company':company},fields=['name','status','created_by','reviewed_by','reviewed_at','content_digest','modified'],order_by='creation desc,name desc',limit_page_length=200)

@business_whitelist()
def get_inventory(name):
    doc,value=read(name);require(EVENT,EVENT_FIELDS)
    return dict(inventory={k:doc.get(k) for k in ('name','company','status','created_by','reviewed_by','reviewed_at','review_note','content_digest','modified')},
        content=value,events=frappe.get_list(EVENT,filters={'inventory':doc.name},fields=['actor','event_time','action','reason'],order_by='creation desc',limit_page_length=100),
        can_review=bool(doc.status=='Pending Review' and writer() and reviewer() and doc.created_by!=frappe.session.user),
        can_withdraw=bool(doc.status=='Approved' and writer() and (is_manager() or doc.reviewed_by==frappe.session.user)),
        note='清单审核仅确认编制内容及来源；不代表条款达标或评审通过。')

@business_whitelist(methods=['POST'])
@atomic
def create_inventory(company,reports,criteria,request_id):
    if not writer():frappe.throw('当前账号不能编制评审清单。',frappe.PermissionError)
    check_company(company);require(INVENTORY,FIELDS);require(EVENT,EVENT_FIELDS);actor_lock()
    names=checked(selected_names,reports);rows=[]
    for name in names:
        report=qa.read(REPORT,name,True);qa.export_report(name)
        if report.company!=company:frappe.throw('所选报表必须属于同一机构。',frappe.PermissionError)
        rows.append(dict(name=name,content_digest=report.content_digest,definition_digest=report.definition_digest))
    value=checked(normalize,company,rows,criteria);key=request_key('quality-review-inventory',request_id);payload=digest(value)
    prior=frappe.db.get_value(INVENTORY,{'request_key':key},['name','request_digest'],as_dict=True)
    if prior:
        if prior.request_digest!=payload:frappe.throw('请求编号已用于其他评审清单。')
        return get_inventory(prior.name)
    doc=frappe.get_doc(dict(doctype=INVENTORY,company=company,content_json=canonical(value),content_digest=payload,status='Pending Review',created_by=frappe.session.user,request_key=key,request_digest=payload))
    for row in rows:doc.append('source_reports',dict(report=row['name'],content_digest=row['content_digest'],definition_digest=row['definition_digest']))
    save(doc);event(doc,'Created','待独立审核条款、适用依据和关联来源。');return get_inventory(doc.name)

@business_whitelist(methods=['POST'])
@atomic
def review_inventory(name,expected_modified,action,reason,source_confirmed=False,criteria_confirmed=False,scope_confirmed=False):
    if action not in ('approve','reject','withdraw'):frappe.throw('评审清单操作无效。')
    actor_lock();doc,value=read(name,True);version(doc,expected_modified);reason=checked(text,reason,'审核说明',500)
    if action in ('approve','reject'):
        if not writer() or not reviewer() or doc.created_by==frappe.session.user or doc.status!='Pending Review':frappe.throw('须由独立审核人员审核清单。',frappe.PermissionError)
        if action=='approve':
            if not all(checked(confirmation,x,'评审清单审核确认') for x in (source_confirmed,criteria_confirmed,scope_confirmed)):frappe.throw('须确认来源、条款和适用范围。')
            current_sources(value,True);doc.status='Approved'
        else:doc.status='Rejected'
        doc.reviewed_by=frappe.session.user;doc.reviewed_at=now_datetime();doc.review_note=reason
    else:
        if doc.status!='Approved' or not writer() or not (is_manager() or doc.reviewed_by==frappe.session.user):frappe.throw('当前账号不能撤回评审清单。',frappe.PermissionError)
        doc.status='Withdrawn';doc.review_note=reason
    save(doc);event(doc,action,reason[:500]);return get_inventory(doc.name)

@business_whitelist(methods=['POST'])
@atomic
def export_inventory(name,purpose,confirmed=False):
    actor_lock();doc,value=read(name,True)
    if doc.status!='Approved':frappe.throw('仅可使用当前审核版评审清单。')
    current_sources(value,True)
    from rehab.quality_review_export import export
    result=export(doc.company,[r['name'] for r in value['reports']],purpose,confirmed,inventory_name=doc.name)
    return result
