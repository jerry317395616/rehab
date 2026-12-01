"""Reviewed, immutable hospital scale mappings and admission-scoped application."""
from rehab.function_access import business_whitelist
import json
import frappe
from frappe.utils import now_datetime
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest,build_snapshot
from rehab.knowledge_permissions import reviewer
from rehab.knowledge_rules import confirmation,text
from rehab.permissions import is_manager
from rehab.protocol_api import actor_lock,checked,request_key,version
from rehab.protocol_permissions import fields_allowed
from rehab.quality_permissions import reader,writer,scope
from rehab.quality_scale_rules import MAP,EVENT,TEMPLATE,PURPOSES,normalize,snapshot,check_binding
from rehab.quality_scale_permissions import FIELDS,EVENT_FIELDS,permission,template_allowed
from rehab.screening_api import atomic
from rehab.screening_rules import canonical,screening_operation

PUBLIC=['name','company','template','version','valid_from','valid_to','status','created_by','reviewed_by','reviewed_at','review_note','definition_digest','modified']

def access(company=None,write=False):
    if not reader() or write and not writer() or company and not _visible_link('Company',company):frappe.throw('无权访问或维护本机构量表映射。',frappe.PermissionError)
    if not fields_allowed(MAP,FIELDS) or not template_allowed():frappe.throw('缺少映射或原生量表字段的当前读取权限。',frappe.PermissionError)

def read(name,lock=False):
    access();name=checked(text,name,'映射版本编号',140);doc=frappe.get_doc(MAP,name,for_update=lock);doc.check_permission('read')
    if not permission(doc,'read') or digest(checked(normalize,doc.definition_json))!=doc.definition_digest:frappe.throw('无权读取映射来源或版本摘要无效。',frappe.PermissionError)
    if not _visible_link(TEMPLATE,doc.template):frappe.throw('无权读取映射关联的原生量表。',frappe.PermissionError)
    return doc

def template_snapshot(name,lock=False):
    if not template_allowed() or not _visible_link(TEMPLATE,name):frappe.throw('缺少原生量表或参数字段的当前读取权限。',frappe.PermissionError)
    if lock:
        frappe.db.sql('select name from `tabPatient Assessment Template` where name=%s for update nowait',(name,))
        child=frappe.get_meta(TEMPLATE).get_field('parameters').options
        frappe.db.sql(f"select name from `tab{child}` where parent=%s and parenttype=%s and parentfield='parameters' for update nowait",(name,TEMPLATE))
    from rehab.assessment_profile_sources import source,resolved_snapshot
    return checked(resolved_snapshot,source(name,lock=lock))

def template_current(doc,lock=False):
    try:return digest(template_snapshot(doc.template,lock))==json.loads(doc.definition_json)['template_digest']
    except frappe.PermissionError:raise
    except frappe.ValidationError:return False

def bound(admission,name,assessment,purpose,adl,lock=False):
    doc=read(name,lock);source=checked(snapshot,doc)
    if source['company']!=admission['company'] or assessment.get('inpatient_record')!=admission['name'] or assessment.get('patient_encounter'):frappe.throw('量表映射与病例机构不一致。')
    checked(check_binding,source,assessment,purpose,adl)
    return source

def save(doc):
    with screening_operation('quality-scale'):doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc

def event(doc,action,reason):
    if not fields_allowed(EVENT,EVENT_FIELDS):frappe.throw('缺少映射审核事件字段权限。',frappe.PermissionError)
    save(frappe.get_doc(dict(doctype=EVENT,mapping=doc.name,actor=frappe.session.user,event_time=now_datetime(),action=action,reason=reason,definition_digest=doc.definition_digest)))

@business_whitelist()
def options():
    access();return dict(purposes=PURPOSES,can_create=writer())

@business_whitelist(methods=['POST'])
def get_template_version(name):
    access();value=template_snapshot(name);return dict(snapshot=value,digest=digest(value))

@business_whitelist()
def get_map(name):
    doc=read(name)
    if not fields_allowed(EVENT,EVENT_FIELDS):frappe.throw('缺少审核历史字段权限。',frappe.PermissionError)
    return dict(mapping={k:doc.get(k) for k in PUBLIC},definition=json.loads(doc.definition_json),template_changed=not template_current(doc),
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
    frozen=template_snapshot(value['template'],True);value.update(template_snapshot=frozen,template_digest=digest(frozen))
    value=checked(normalize,value);key=request_key('quality-scale',request_id);payload=digest([company,value]);prior=frappe.db.get_value(MAP,{'request_key':key},['name','request_digest'],as_dict=True)
    if prior:
        if prior.request_digest!=payload:frappe.throw('请求编号已用于其他映射内容。')
        return get_map(prior.name)
    doc=save(frappe.get_doc(dict(doctype=MAP,company=company,template=value['template'],version=value['version'],valid_from=value['valid_from'],valid_to=value['valid_to'],status='Pending Review',
        definition_json=canonical(value),definition_digest=digest(value),created_by=frappe.session.user,request_key=key,request_digest=payload)))
    event(doc,'Created','提交量表精确匹配版本，须独立临床审核。');return get_map(doc.name)

@business_whitelist(methods=['POST'])
@atomic
def change_map(name,expected_modified,action,reason,confirmed=False):
    actor_lock();doc=read(name,True);version(doc,expected_modified);reason=checked(text,reason,'映射审核说明',2000);caps=get_map(name)
    if action in ('approve','reject') and caps['can_review']:
        if action=='approve':
            if not checked(confirmation,confirmed,'量表版本、质控用途和评估日期') or not template_current(doc,True):frappe.throw('须核对量表版本、质控用途、临床依据及适用评估日期；审核前模板版本须保持一致。')
            frappe.db.sql('select name from tabCompany where name=%s for update nowait',(doc.company,));key=digest([doc.company,doc.version])
            if frappe.db.exists(MAP,{'active_key':key}):frappe.throw('本机构已审核过同编号版本，请使用新版本。')
            doc.active_key=key;doc.status='Approved'
        else:doc.status='Rejected'
        doc.reviewed_by=frappe.session.user;doc.reviewed_at=now_datetime();doc.review_note=reason
    elif action=='withdraw' and caps['can_withdraw']:doc.status='Withdrawn';doc.review_note=reason
    else:frappe.throw('当前状态或权限不允许此映射操作。',frappe.PermissionError)
    save(doc);event(doc,action,reason);return get_map(doc.name)

@business_whitelist(methods=['POST'])
def candidates(inpatient_record,name):
    from frappe.utils import get_datetime
    from rehab.quality_case_sources import episode,assessment_allowed
    from rehab.quality_event_rules import metric_assessment_snapshot,assessment_matches
    access();admission=episode(inpatient_record);doc=read(name);source=checked(snapshot,doc)
    if source['company']!=admission['company'] or not scope(admission['company'],admission['department']):frappe.throw('无权读取此机构的量表来源。',frappe.PermissionError)
    if not assessment_allowed():frappe.throw('缺少归档评估及完整评分的当前读取权限。',frappe.PermissionError)
    now=now_datetime();start=get_datetime(admission['admitted_at']);end=get_datetime(admission['discharged_at']) if admission['discharged_at'] else now
    if start>now or end<start or end>now:frappe.throw('实际住院时间无效，须先核对来源。')
    rows=frappe.get_list('Rehab Assessment Task',filters={'patient':admission['patient'],'company':admission['company'],'inpatient_record':inpatient_record,
        'docstatus':1,'status':'Completed','template_digest':source['definition']['template_digest']},fields=['name'],order_by='assessed_at asc,name asc',limit_page_length=501)
    if len(rows)>500:frappe.throw('本次住院匹配版本的归档评估超过500份，请联系医院核对完整范围。')
    found=[];issues=[]
    for row in rows:
        if not _visible_link('Rehab Assessment Task',row.name):continue
        task=frappe.get_doc('Rehab Assessment Task',row.name)
        if task.department and not _visible_link('Medical Department',task.department):continue
        try:
            if not assessment_matches(task,admission):raise ValueError('评估与本次住院关联无效。')
            value=metric_assessment_snapshot(task);at=get_datetime(value.get('assessed_at')) if value.get('assessed_at') else None
            if not at or not start<=at<=end or at>get_datetime(value['submitted_at']) or get_datetime(value['submitted_at'])>now:raise ValueError('实际评估时间或归档时间无效。')
            check_binding(source,value,source['definition']['purposes'][0]['purpose'])
        except (ValueError,TypeError,KeyError,OverflowError):
            issues.append(dict(name=row.name,note='住院关联、实际时间、归档评分或映射适用日期须核对。'));continue
        found.append(dict(name=row.name,stage=value['stage'],observed_at=value['assessed_at'],score=value['score']))
    return dict(source=source,rows=found,issues=issues,note='只列当前有权读取、明确关联本次住院且量表版本完全匹配的归档评估。未列出不表示未评估；采用后仍须保存、重新核验并独立临床审核。')
