"""Independent review of explicit operand mappings; no automatic clinical inference."""
from rehab.function_access import business_whitelist
import json
import frappe
from frappe.utils import now_datetime
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.knowledge_permissions import reviewer
from rehab.knowledge_rules import confirmation,text
from rehab.permissions import is_manager
from rehab.protocol_api import actor_lock,checked,request_key,version
from rehab.protocol_permissions import fields_allowed
from rehab.screening_api import atomic
from rehab.screening_rules import canonical,screening_operation
from rehab.quality_data_api import read as read_data,data_of,require_ready
from rehab.quality_data_rules import DATASET
from rehab.quality_discovery_api import check_company
from rehab.quality_mapping_permissions import permission,sources_readable
from rehab.quality_mapping_rules import MAPPING,EVENT,normalize_mapping,validate_mapping
from rehab.quality_permissions import reader,writer
from rehab.quality_version_api import read as read_catalog,usable

FIELDS={'company','catalog','reference_dataset','source_definition_digest','mapping_json','mapping_digest','status','created_by','reviewed_by','reviewed_at','review_note','active_key','request_key','request_digest'}
EVENT_FIELDS={'mapping','actor','event_time','action','reason','mapping_digest'}

def require(dt,fields):
    if not fields_allowed(dt,fields):frappe.throw('缺少映射或审核记录所需的字段权限。',frappe.PermissionError)

def save(doc):
    with screening_operation('quality_mapping'):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc

def event(doc,action,reason):
    require(EVENT,EVENT_FIELDS)
    save(frappe.get_doc(dict(doctype=EVENT,mapping=doc.name,actor=frappe.session.user,event_time=now_datetime(),action=action,reason=reason,mapping_digest=doc.mapping_digest)))

def read(name,lock=False):
    if not reader() or not sources_readable(frappe.session.user):frappe.throw('无权访问映射或完整来源字段。',frappe.PermissionError)
    require(MAPPING,FIELDS)
    doc=frappe.get_doc(MAPPING,checked(text,name,'映射编号',140),for_update=lock);doc.check_permission('read')
    if not permission(doc,'read'):frappe.throw('无权访问映射及其来源。',frappe.PermissionError)
    catalog=read_catalog(doc.catalog);source=read_data(DATASET,doc.reference_dataset);data=data_of(source)
    mapping=json.loads(doc.mapping_json);definition=json.loads(catalog.definition_json)
    if digest(mapping)!=doc.mapping_digest or checked(validate_mapping,mapping,doc.company,doc.catalog,definition,data['definition'])!=mapping:
        frappe.throw('映射快照或来源定义摘要不一致。')
    return doc

def _current_sources(doc,lock=False):
    reference=read_data(DATASET,doc.reference_dataset,lock);reference,data=require_ready(reference.name)
    catalog=usable(doc.catalog,doc.company,str(reference.period_start),str(reference.period_end),lock)
    if reference.company!=doc.company:frappe.throw('映射与参考数据集机构不一致。')
    definition=json.loads(catalog.definition_json);mapping=json.loads(doc.mapping_json)
    checked(validate_mapping,mapping,doc.company,doc.catalog,definition,data['definition'])
    return reference,data,catalog,definition,mapping

@business_whitelist()
def list_mappings(company,catalog=None):
    check_company(company);require(MAPPING,FIELDS-{'mapping_json','request_key','request_digest'})
    filters={'company':company}
    if catalog:filters['catalog']=checked(text,catalog,'指标版本',140)
    return frappe.get_list(MAPPING,filters=filters,fields=['name','company','catalog','reference_dataset','status','mapping_digest','created_by','reviewed_by','reviewed_at','modified'],order_by='creation desc,name desc',limit_page_length=200)

@business_whitelist()
def draft_options(reference_dataset,catalog):
    if not writer() or not sources_readable(frappe.session.user):frappe.throw('无权读取完整映射来源。',frappe.PermissionError)
    reference,data=require_ready(reference_dataset)
    version_doc=usable(catalog,reference.company,str(reference.period_start),str(reference.period_end))
    definition=json.loads(version_doc.definition_json)
    return dict(company=reference.company,catalog=version_doc.name,catalog_version=definition['version'],
                target_variables=definition['variables'],source_variables=data['definition']['variables'],
                source_definition_digest=digest(data['definition']),reference_dataset=reference.name)

@business_whitelist()
def get_mapping(name):
    doc=read(name);require(EVENT,EVENT_FIELDS)
    return dict(mapping={k:doc.get(k) for k in ('name','company','catalog','reference_dataset','status','mapping_digest','created_by','reviewed_by','reviewed_at','review_note','modified')},
        definition=json.loads(doc.mapping_json),events=frappe.get_list(EVENT,filters={'mapping':doc.name},fields=['actor','event_time','action','reason'],order_by='creation desc',limit_page_length=100),
        can_review=bool(doc.status=='Pending Review' and writer() and reviewer() and doc.created_by!=frappe.session.user),
        can_withdraw=bool(doc.status=='Approved' and writer() and (is_manager() or doc.reviewed_by==frappe.session.user)))

@business_whitelist(methods=['POST'])
@atomic
def create_mapping(company,catalog,reference_dataset,mapping,request_id):
    check_company(company,True);require(MAPPING,FIELDS);require(EVENT,EVENT_FIELDS)
    if not sources_readable(frappe.session.user):frappe.throw('无权读取完整指标版本和参考数据集。',frappe.PermissionError)
    actor_lock();reference=read_data(DATASET,reference_dataset,True);reference,data=require_ready(reference.name)
    if reference.company!=company:frappe.throw('参考数据集不属于当前机构。',frappe.PermissionError)
    version_doc=usable(catalog,company,str(reference.period_start),str(reference.period_end),True);definition=json.loads(version_doc.definition_json)
    value=checked(normalize_mapping,mapping,company,version_doc.name,definition,data['definition'])
    key=request_key('quality-operand-mapping',request_id);payload=digest([company,version_doc.name,reference.name,value])
    prior=frappe.db.get_value(MAPPING,{'request_key':key},['name','request_digest'],as_dict=True)
    if prior:
        if prior.request_digest!=payload:frappe.throw('该请求编号已用于其他映射。')
        return get_mapping(prior.name)
    doc=save(frappe.get_doc(dict(doctype=MAPPING,company=company,catalog=version_doc.name,reference_dataset=reference.name,
        source_definition_digest=value['source_definition_digest'],mapping_json=canonical(value),mapping_digest=digest(value),status='Pending Review',
        created_by=frappe.session.user,request_key=key,request_digest=payload)))
    event(doc,'Created','提交逐项口径映射，须由独立临床人员审核。');return get_mapping(doc.name)

@business_whitelist(methods=['POST'])
@atomic
def review_mapping(name,expected_modified,action,reason,source_confirmed=False,meaning_confirmed=False,period_confirmed=False):
    if action not in ('approve','reject','withdraw'):frappe.throw('映射操作无效。')
    actor_lock();doc=read(name,True);version(doc,expected_modified);reason=checked(text,reason,'审核说明',2000)
    if action in ('approve','reject'):
        if not writer() or not reviewer() or doc.created_by==frappe.session.user or doc.status!='Pending Review':frappe.throw('须由独立临床审核人审核映射。',frappe.PermissionError)
        if action=='approve':
            if not all(checked(confirmation,x,'映射审核确认') for x in (source_confirmed,meaning_confirmed,period_confirmed)):frappe.throw('须确认来源、逐项口径与适用范围。')
            _,reference_data,_,_,_=_current_sources(doc,True)
            frappe.db.sql('select name from tabCompany where name=%s for update nowait',(doc.company,))
            key=digest([doc.company,doc.catalog,doc.source_definition_digest,reference_data['start'],reference_data['end'],reference_data['mode']])
            if frappe.db.sql(f'select name from `tab{MAPPING}` where active_key=%s for update',(key,)):frappe.throw('该指标版本、来源定义及队列期间已有有效映射，须先撤回原版。')
            doc.status='Approved';doc.active_key=key
        else:doc.status='Rejected'
        doc.reviewed_by=frappe.session.user;doc.reviewed_at=now_datetime();doc.review_note=reason
    else:
        if doc.status!='Approved' or not writer() or not (is_manager() or doc.reviewed_by==frappe.session.user):frappe.throw('当前账号不能撤回映射。',frappe.PermissionError)
        doc.status='Withdrawn';doc.active_key=None;doc.review_note=reason
    save(doc);event(doc,action,reason);return get_mapping(doc.name)

def require_usable(name,company,start,end,data,lock=False):
    doc=read(name,lock)
    if doc.status!='Approved' or doc.company!=company:frappe.throw('映射未审核、已撤回或不属于当前机构。')
    _,reference_data,catalog,definition,mapping=_current_sources(doc,lock)
    if any(data.get(k)!=reference_data.get(k) for k in ('start','end','mode')):
        frappe.throw('映射仅适用于审核时参考数据集的统计期间和入出院队列口径。')
    current=usable(catalog.name,company,start,end,lock)
    if current.definition_digest!=digest(definition):frappe.throw('指标版本已发生变化。')
    checked(validate_mapping,mapping,company,catalog.name,definition,data['definition'])
    return doc,catalog,definition,mapping
