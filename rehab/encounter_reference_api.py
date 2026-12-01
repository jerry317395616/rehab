"""Independent manual verification of hospital-provided encounter references."""
from rehab.function_access import business_whitelist, business_functions
import json
import frappe
from frappe.utils import now_datetime
from rehab.assessment_api import _query_for,_visible_link
from rehab.assessment_rules import digest
from rehab.encounter_reference_rules import identifier,lookup,unique,source_identity,reference_operation
from rehab.followup_api import access,can_plan,clinical,episode,request_key,rule
from rehab.followup_permissions import source_fields_allowed
from rehab.followup_rules import canonical,text,CLINICAL_ROLES
from rehab.permissions import is_manager
from rehab.screening_api import atomic
from rehab.scheduling_writes import controlled_write

DOCTYPE='Rehab Encounter Reference'
PUBLIC=('name','inpatient_record','patient','company','reference_system','reference_value','source_note','status','created_by','verified_by','verified_at','verification_note','withdrawn_by','withdrawn_at','withdrawal_note','modified')

def read(name,lock=False):
    access();name=rule(text,name,'就诊号关联',140)
    doc=frappe.get_doc(DOCTYPE,name,for_update=lock)
    if not source_fields_allowed() or not all(_visible_link(dt,doc.get(k)) for dt,k in (('Inpatient Record','inpatient_record'),('Patient','patient'),('Company','company'))):
        frappe.throw('当前账号没有该关联的住院、患者或机构权限。',frappe.PermissionError)
    try:
        frozen=source_identity(json.loads(doc.source_json))
        if canonical(frozen)!=doc.source_json or digest(frozen)!=doc.source_digest or any(str(doc.get(k) or '')!=frozen[k] for k in ('inpatient_record','patient','company')):raise ValueError()
    except (ValueError,TypeError,KeyError):frappe.throw('关联的原始住院身份快照无效，请核对。')
    ip=frappe.get_doc('Inpatient Record',doc.inpatient_record)
    if not all(_visible_link(dt,ip.get(field)) for dt,field in (('Patient','patient'),('Company','company'))):
        frappe.throw('当前账号没有现住院患者或机构权限。',frappe.PermissionError)
    if any(d and not _visible_link('Medical Department',d) for d in (ip.medical_department,frozen['department'])):frappe.throw('当前账号没有当前或原始住院科室权限。',frappe.PermissionError)
    return doc

def snapshot(source):return source_identity(source)
def current(doc,source):return doc.source_digest==digest(snapshot(source)) and doc.source_json==canonical(snapshot(source))
def verified_current(doc,source):
    try:
        return bool(doc.status=='Verified' and doc.verified_by and doc.verified_by!=doc.created_by and doc.verified_at and doc.verification_note and
                    doc.lookup_digest==lookup(doc.reference_value) and doc.active_key==unique(doc.company,doc.reference_system,doc.reference_value) and current(doc,source))
    except (ValueError,TypeError,KeyError):return False
def public(doc,source):
    return dict(reference={k:doc.get(k) for k in PUBLIC},source_current=bool(source and (verified_current(doc,source) if doc.status=='Verified' else current(doc,source))),
        can_verify=bool(source and doc.status=='Draft' and doc.created_by!=frappe.session.user and (frappe.session.user=='Administrator' or set(CLINICAL_ROLES).intersection(business_functions()))),
        can_withdraw=bool(doc.status in ('Draft','Verified') and (is_manager() or doc.created_by==frappe.session.user or doc.verified_by==frappe.session.user)))

def history_source(name):
    """Authorize the current native source even when it is no longer discharged."""
    name=rule(text,name,'原生住院记录',140)
    if not source_fields_allowed() or not _visible_link('Inpatient Record',name):
        frappe.throw('没有原生住院记录或入出院时间字段的读取权限。',frappe.PermissionError)
    ip=frappe.get_doc('Inpatient Record',name)
    if not all(_visible_link(dt,ip.get(field)) for dt,field in (('Patient','patient'),('Company','company'))):
        frappe.throw('没有当前住院患者或机构权限。',frappe.PermissionError)
    if ip.medical_department and not _visible_link('Medical Department',ip.medical_department):
        frappe.throw('没有当前住院科室权限。',frappe.PermissionError)
    saved=list(getattr(frappe.local,'message_log',[]) or [])
    try:
        return episode(name)
    except frappe.ValidationError:
        # Incomplete, cancelled, future or reversed discharge: history is still
        # reviewable, but never treated as a valid source for new work.
        frappe.local.message_log=saved
        return None

@business_whitelist(methods=['POST'])
def list_references(inpatient_record):
    access();source=history_source(inpatient_record)
    user=frappe.session.user;patients=_query_for('Patient',user);companies=_query_for('Company',user);departments=_query_for('Medical Department',user)
    old_department="coalesce(json_unquote(json_extract(r.source_json,'$.department')),'')"
    rows=frappe.db.sql(f"""select r.name from `tab{DOCTYPE}` r where r.inpatient_record=%s
      and r.patient in ({patients}) and r.company in ({companies})
      and ({old_department}='' or {old_department} in ({departments}))
      order by r.creation desc,r.name desc limit 101""",(inpatient_record,),as_dict=True)
    if len(rows)>100:frappe.throw('本次住院的关联历史超过100条，请联系管理员核对。')
    return dict(references=[public(read(row.name),source) for row in rows],can_create=bool(source and can_plan()),source_valid=bool(source))

@business_whitelist(methods=['POST'])
@controlled_write
@atomic
def create_reference(inpatient_record,reference_system,reference_value,source_note,request_id):
    access()
    if not can_plan():frappe.throw('当前角色不能登记院端就诊号。',frappe.PermissionError)
    system=rule(identifier,reference_system,'来源系统',100);value=rule(identifier,reference_value,'就诊号',100);note=rule(text,source_note,'实际来源及身份核对依据',2000)
    source=episode(inpatient_record,lock=True);frozen=snapshot(source)
    key=request_key('encounter_reference',request_id);payload=digest([frozen,system,value,note])
    existing=frappe.db.get_value(DOCTYPE,{'request_key':key},['name','request_digest'],as_dict=True)
    if existing:
        if existing.request_digest!=payload:frappe.throw('请求编号已经用于不同的关联内容。')
        return dict(**public(read(existing.name),source),reused=True)
    doc=frappe.get_doc(dict(doctype=DOCTYPE,inpatient_record=inpatient_record,patient=source['patient'],company=source['company'],reference_system=system,reference_value=value,source_note=note,source_json=canonical(frozen),source_digest=digest(frozen),lookup_digest=lookup(value),status='Draft',created_by=frappe.session.user,request_key=key,request_digest=payload))
    with reference_operation('create'):doc.insert(ignore_permissions=True)
    return dict(**public(doc,source),reused=False)

@business_whitelist(methods=['POST'])
@controlled_write
@atomic
def change_reference(name,expected_modified,action,reason,confirmed=False):
    original=read(name);source=episode(original.inpatient_record,lock=True) if action=='verify' else None
    doc=read(name,lock=True)
    from rehab.care_catalog import check_version
    try:check_version(doc,expected_modified)
    except (ValueError,TypeError,OverflowError):frappe.throw('关联已改变，请刷新后重试。')
    reason=rule(text,reason,'审核依据或停用原因',2000)
    if action=='verify':
        clinical()
        if not can_plan() or doc.status!='Draft' or doc.created_by==frappe.session.user or not current(doc,source):frappe.throw('须由另一名临床人员对仍一致的住院来源进行核对。')
        if confirmed is not True and str(confirmed) not in ('1','true','True'):frappe.throw('请明确确认实际原系统编号、患者和住院记录。')
        frappe.db.sql('select name from tabCompany where name=%s for update',(doc.company,))
        key=unique(doc.company,doc.reference_system,doc.reference_value)
        if frappe.db.exists(DOCTYPE,{'active_key':key}):frappe.throw('该机构及来源系统下的此就诊号已有有效关联，请先核对。')
        doc.update(dict(status='Verified',verified_by=frappe.session.user,verified_at=now_datetime(),verification_note=reason,active_key=key))
    elif action=='withdraw':
        if doc.status not in ('Draft','Verified') or not (is_manager() or doc.created_by==frappe.session.user or doc.verified_by==frappe.session.user):frappe.throw('无权停用该关联。',frappe.PermissionError)
        doc.update(dict(status='Withdrawn',withdrawn_by=frappe.session.user,withdrawn_at=now_datetime(),withdrawal_note=reason,active_key=None))
    else:frappe.throw('不支持该关联操作。')
    with reference_operation(action):doc.save(ignore_permissions=True)
    # A stale source can still be withdrawn by an authorized user; do not
    # manufacture an up-to-date snapshot in the response.
    if source is None:
        try:source=episode(doc.inpatient_record)
        except (frappe.ValidationError,frappe.PermissionError):source=None
    return dict(reference={k:doc.get(k) for k in PUBLIC},source_current=bool(source and current(doc,source)))

def matched_admissions(value,company=''):
    """Exact match over currently visible, explicitly verified native sources."""
    access()
    try:token=lookup(value)
    except ValueError:return []
    user=frappe.session.user
    ip=_query_for('Inpatient Record',user);patients=_query_for('Patient',user);companies=_query_for('Company',user);departments=_query_for('Medical Department',user)
    rows=frappe.db.sql(f"""select r.name from `tab{DOCTYPE}` r
      inner join `tabInpatient Record` ip on ip.name=r.inpatient_record and ip.patient=r.patient and ip.company=r.company
      where r.status='Verified' and r.lookup_digest=%s and r.inpatient_record in ({ip}) and r.patient in ({patients}) and r.company in ({companies})
      and (%s='' or r.company=%s) and (coalesce(ip.medical_department,'')='' or ip.medical_department in ({departments}))
      and (coalesce(json_unquote(json_extract(r.source_json,'$.department')),'')='' or json_unquote(json_extract(r.source_json,'$.department')) in ({departments}))
      order by r.name limit 1001""",(token,company,company),as_dict=True)
    if len(rows)>1000:frappe.throw('就诊号匹配超过完整查询范围，请按机构缩小范围。')
    result=[]
    for row in rows:
        saved=list(getattr(frappe.local,'message_log',[]) or [])
        try:
            doc=read(row.name)
            if doc.reference_value!=value:continue
            source=episode(doc.inpatient_record)
        except (frappe.PermissionError,frappe.ValidationError):continue
        finally:frappe.local.message_log=saved
        if verified_current(doc,source):result.append(doc.inpatient_record)
    return sorted(set(result))
