"""Retained approved configuration, independent of clinical authorization."""
import json
import frappe
from rehab.cross_order_rules import POLICY,EVENT,MAX_POLICIES,normalize,segments
from rehab.patient_portal_rules import canonical,digest

SEAL_FIELDS=('company','family','version','version_key','base_policy','status','title','valid_from','valid_to','review_due_on','created_by','last_edited_by','reviewer','submitted_at','reviewed_by','reviewed_at','published_at','review_note','withdrawn_by','withdrawn_at','withdraw_reason','content_digest','source_digest','request_key','request_digest')


def fields_allowed(doctype,fields):
    # These private tables deliberately have no generic read grant. Project
    # only explicitly checked fields through this controller, while retaining
    # native field-level restrictions imposed by the hospital.
    meta=frappe.get_meta(doctype)
    # Inherit the clinical workbench's read levels, as other private policy
    # controllers do; the private table itself has no generic read grants.
    levels=set(frappe.get_meta('Rehab Order').get_permlevel_access(permission_type='read',user=frappe.session.user))
    standard={'name','modified','creation','owner','modified_by'}
    return all((0 in levels if name in standard else bool(meta.get_field(name) and meta.get_field(name).permlevel in levels)) for name in fields)


def seal(doc):return digest({k:str(doc.get(k) or '') for k in SEAL_FIELDS})


def available():return frappe.db.table_exists(POLICY) and frappe.db.table_exists(EVENT)


def validate_record(d):
    value=normalize(d.content_json);source=json.loads(d.source_json)
    if canonical(value)!=d.content_json or digest(value)!=d.content_digest or canonical(source)!=d.source_json or digest(source)!=d.source_digest or d.state_digest!=seal(d):frappe.throw('跨医嘱规则的版本、内容或来源摘要不一致。')
    if source!=dict(company=value['company'],therapy_types=value['therapy_types']):frappe.throw('规则项目组与冻结原生来源不一致。')
    if any(str(d.get(k) or '')!=str(value[k]) for k in ('company','title','valid_from','valid_to','review_due_on')) or d.version_key!=digest([d.family,d.version]):frappe.throw('规则版本身份与定义不一致。')
    return value


def records(company):
    if not available():return []
    # Readers share the company key; configuration mutation takes its exclusive
    # lock. A newly published family cannot appear between validation and save.
    frappe.db.sql('select name from tabCompany where name=%s lock in share mode',(company,))
    rows=frappe.db.sql('select * from `tabRehab Scheduling Limit` where company=%s and (published_at is not null or status in (\'Published\',\'Withdrawn\')) order by family,version limit '+str(MAX_POLICIES+1)+' lock in share mode',(company,),as_dict=True)
    if len(rows)>MAX_POLICIES:frappe.throw('本机构跨医嘱规则历史范围过大，须核对后继续，不能截断版本。')
    if rows and not fields_allowed(POLICY,set(SEAL_FIELDS)|{'content_json','source_json','state_digest'}):frappe.throw('当前规则字段权限不足，不能核对跨医嘱限额。',frappe.PermissionError)
    result=[]
    for d in rows:
        value=validate_record(d)
        if not d.published_at or d.status not in ('Published','Withdrawn'):frappe.throw('规则发布历史与当前状态不一致。')
        if d.status=='Withdrawn' and not d.withdrawn_at:frappe.throw('规则停止时间缺失。')
        result.append(dict(name=d.name,family=d.family,version=d.version,value=value,published_at=d.published_at,withdrawn_at=d.withdrawn_at,
            state_digest=d.state_digest,content_digest=d.content_digest))
    return result


def current_segments(company):
    try:return segments(records(company))
    except (ValueError,TypeError,KeyError):frappe.throw('跨医嘱规则发布期间不一致，须先核对版本。')


def references(company,therapy_type):
    rows=records(company);families={r['family'] for r in rows if therapy_type in r['value']['therapy_types']}
    return [dict(name=r['name'],family=r['family'],version=r['version'],state_digest=r['state_digest']) for r in rows if r['family'] in families]


def protect_type(doc,*args,**kwargs):
    if not available():return
    frappe.db.sql('select name from `tabTherapy Type` where name=%s for update nowait',(doc.name,))
    if frappe.db.sql("select name from `tabRehab Scheduling Limit` where JSON_CONTAINS(content_json,JSON_QUOTE(%s),'$.therapy_types') limit 1 lock in share mode",(doc.name,)):
        frappe.throw('此治疗项目被跨医嘱规则版本引用，须保留原编号，不能删除或改名。',frappe.PermissionError)


def lock_sources(value):
    names=value['therapy_types']
    rows=frappe.db.sql('select name from `tabTherapy Type` where name in ('+','.join(['%s']*len(names))+') order by name for update nowait',names)
    if {r[0] for r in rows}!=set(names):frappe.throw('治疗项目来源已变动，请重新选择当前原生项目。')
