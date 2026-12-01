"""Reviewed, immutable hospital diagnosis mappings and admission-scoped application."""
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
from rehab.quality_permissions import reader,writer,scope
from rehab.quality_diagnosis_rules import MAP,EVENT,GROUPS,normalize,snapshot
from rehab.quality_diagnosis_permissions import FIELDS,EVENT_FIELDS,permission
from rehab.screening_api import atomic
from rehab.screening_rules import canonical,screening_operation

PUBLIC=['name','company','version','valid_from','valid_to','status','created_by','reviewed_by','reviewed_at','review_note','definition_digest','modified']

def access(company=None,write=False):
    if not reader() or write and not writer() or company and not _visible_link('Company',company):frappe.throw('无权访问或维护本机构病种映射。',frappe.PermissionError)
    if not fields_allowed(MAP,FIELDS) or not fields_allowed('Diagnosis',{'diagnosis'}):frappe.throw('缺少映射或原生诊断字段的当前读取权限。',frappe.PermissionError)

def read(name,lock=False):
    access();name=checked(text,name,'映射版本编号',140);doc=frappe.get_doc(MAP,name,for_update=lock);doc.check_permission('read')
    if not permission(doc,'read') or digest(checked(normalize,doc.definition_json))!=doc.definition_digest:frappe.throw('无权读取映射来源或版本摘要无效。',frappe.PermissionError)
    return doc

def source_names(doc,lock=False):
    rows=json.loads(doc.definition_json)['rows'];by={row['diagnosis']:row['diagnosis_text'] for row in rows}
    for name,label in sorted(by.items()):
        if not _visible_link('Diagnosis',name):frappe.throw('原生诊断超出当前读取权限。',frappe.PermissionError)
        if lock:frappe.db.sql('select name from tabDiagnosis where name=%s for update nowait',(name,))
        if frappe.get_doc('Diagnosis',name,for_update=lock).diagnosis!=label:return False
    return True

def bound(admission,name,lock=False):
    doc=read(name,lock)
    if not source_names(doc,lock):frappe.throw('原生诊断名称已变化，须重新编制和审核映射。')
    return checked(snapshot,doc,admission)

def save(doc):
    with screening_operation('quality-diagnosis'):doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc

def event(doc,action,reason):
    if not fields_allowed(EVENT,EVENT_FIELDS):frappe.throw('缺少映射审核事件字段权限。',frappe.PermissionError)
    save(frappe.get_doc(dict(doctype=EVENT,mapping=doc.name,actor=frappe.session.user,event_time=now_datetime(),action=action,reason=reason,definition_digest=doc.definition_digest)))

@business_whitelist()
def options():
    access();return dict(groups=GROUPS,can_create=writer())

@business_whitelist()
def get_map(name):
    doc=read(name)
    if not fields_allowed(EVENT,EVENT_FIELDS):frappe.throw('缺少审核历史字段权限。',frappe.PermissionError)
    return dict(mapping={k:doc.get(k) for k in PUBLIC},definition=json.loads(doc.definition_json),source_stale=not source_names(doc),
        events=frappe.get_list(EVENT,filters={'mapping':doc.name},fields=['actor','event_time','action','reason'],order_by='creation desc',limit_page_length=100),
        can_review=doc.status=='Pending Review' and writer() and reviewer() and doc.created_by!=frappe.session.user,
        can_withdraw=writer() and doc.status in ('Pending Review','Approved') and (is_manager() or doc.created_by==frappe.session.user or doc.reviewed_by==frappe.session.user))

@business_whitelist()
def list_maps(company,page=1):
    access(company);page=checked(int,page)
    if not 1<=page<=10000:frappe.throw('页码无效。')
    rows=frappe.get_list(MAP,filters={'company':company},fields=PUBLIC,order_by='creation desc',limit_start=(page-1)*20,limit_page_length=21)
    return dict(mappings=rows[:20],page=page,has_more=len(rows)>20)

@business_whitelist(methods=['POST'])
@atomic
def create_map(company,definition,request_id):
    access(company,True);actor_lock();value=checked(normalize,definition)
    for name in sorted({r['diagnosis'] for r in value['rows']}):
        if not _visible_link('Diagnosis',name):frappe.throw('无权读取所选原生诊断。',frappe.PermissionError)
        frappe.db.sql('select name from tabDiagnosis where name=%s for update nowait',(name,));label=frappe.get_doc('Diagnosis',name,for_update=True).diagnosis
        for row in value['rows']:
            if row['diagnosis']==name:row['diagnosis_text']=label
    value=checked(normalize,value);key=request_key('quality-diagnosis',request_id);payload=digest([company,value]);prior=frappe.db.get_value(MAP,{'request_key':key},['name','request_digest'],as_dict=True)
    if prior:
        if prior.request_digest!=payload:frappe.throw('请求编号已用于其他映射内容。')
        return get_map(prior.name)
    doc=save(frappe.get_doc(dict(doctype=MAP,company=company,version=value['version'],valid_from=value['valid_from'],valid_to=value['valid_to'],status='Pending Review',
        definition_json=canonical(value),definition_digest=digest(value),created_by=frappe.session.user,request_key=key,request_digest=payload)))
    event(doc,'Created','提交诊断精确匹配版本，须独立临床审核。');return get_map(doc.name)

@business_whitelist(methods=['POST'])
@atomic
def change_map(name,expected_modified,action,reason,confirmed=False):
    actor_lock();doc=read(name,True);version(doc,expected_modified);reason=checked(text,reason,'映射审核说明',2000);caps=get_map(name)
    if action in ('approve','reject') and caps['can_review']:
        if action=='approve':
            if not checked(confirmation,confirmed,'逐项诊断、病种和适用期间') or not source_names(doc,True):frappe.throw('须核对每项诊断映射、临床依据和适用入院日期，原生名称须保持一致。')
            frappe.db.sql('select name from tabCompany where name=%s for update nowait',(doc.company,));key=digest([doc.company,doc.version])
            if frappe.db.exists(MAP,{'active_key':key}):frappe.throw('本机构已审核过同编号版本，请使用新版本。')
            doc.active_key=key;doc.status='Approved'
        else:doc.status='Rejected'
        doc.reviewed_by=frappe.session.user;doc.reviewed_at=now_datetime();doc.review_note=reason
    elif action=='withdraw' and caps['can_withdraw']:doc.status='Withdrawn';doc.review_note=reason
    else:frappe.throw('当前状态或权限不允许此映射操作。',frappe.PermissionError)
    save(doc);event(doc,action,reason);return get_map(doc.name)

@business_whitelist(methods=['POST'])
def preview(inpatient_record,name):
    from rehab.quality_case_sources import episode
    access();admission=episode(inpatient_record)
    if not scope(admission['company'],admission['department']):frappe.throw('无权读取此住院的质控范围。',frappe.PermissionError)
    value=bound(admission,name)
    return dict(source=value,admission=admission,note='只按已登记诊断精确匹配；未匹配不表示排除病种。应用到病例草稿后仍须独立临床审核。')
