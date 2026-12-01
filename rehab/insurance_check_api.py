"""Immutable configured-policy preflights and explicit human risk annotations.

No endpoint here changes clinical, scheduling, billing or benefit authority.
"""
from rehab.function_access import business_whitelist
import json
import frappe
from frappe.utils import now_datetime
from rehab.screening_api import atomic
from rehab.screening_rules import screening_operation
from rehab.protocol_api import actor_lock,checked,request_key
from rehab.patient_portal_rules import text,canonical,digest,page,consent
from rehab.insurance_sources import own_fields,deny
from rehab.funding_api import access,authority
from rehab.insurance_history_api import read as read_history
from rehab.insurance_check_sources import collect_check
from rehab.permissions import is_manager

CHECK='Rehab Insurance Check';ACK='Rehab Insurance Check Ack'
CHECK_FIELDS={'name','company','patient','history_record','source_kind','source_name','stage','status','checked_by','checked_at','payload_json','payload_digest','evidence_json','evidence_digest','fingerprint','request_key','request_digest'}
ACK_FIELDS={'name','company','patient','insurance_check','confirmed_by','confirmed_at','reason','fingerprint','identity_key','request_key','request_digest'}


def authorize(write=False):
    access(write)
    if not own_fields(CHECK,CHECK_FIELDS) or not own_fields(ACK,ACK_FIELDS):deny()


def current(d):
    try:return collect_check(d.source_kind,d.source_name)['fingerprint']==d.fingerprint
    except frappe.PermissionError:raise
    except frappe.ValidationError:return False


def read(name,recompute=True):
    authorize();d=frappe.get_doc(CHECK,checked(text,name,'医保规则核验回执'));v=json.loads(d.payload_json);e=json.loads(d.evidence_json)
    if digest(v)!=d.payload_digest or canonical(v)!=d.payload_json or digest(e)!=d.evidence_digest or canonical(e)!=d.evidence_json:frappe.throw('规则核验回执的原始内容或来源摘要不一致。')
    h,_,history_current=read_history(d.history_record)
    if (h.company,h.patient,h.source_kind,h.source_name)!=(d.company,d.patient,d.source_kind,d.source_name) or h.evidence_digest!=digest(e['history']):deny('规则回执与原历史封存范围不一致。')
    authority(e['administrative'])
    from rehab.insurance_api import read as read_configuration
    read_configuration('Rehab Insurance Policy',v['policy']['name'])
    for actor in e['actors']:
        for credential in actor['credentials']:read_configuration('Rehab Insurance Credential',credential['record']['name'])
    return d,v,bool(history_current and (current(d) if recompute else True))


def project(d,v,is_current):
    acknowledged=frappe.get_all(ACK,filters={'insurance_check':d.name},fields=['name','confirmed_by','confirmed_at','reason'],order_by='creation,name',limit_page_length=21)
    # All annotations are independently paginated below. No silent truncation.
    outcome={**v['result'],'findings':v['result']['findings'][:20]}
    return dict(document={k:d.get(k) for k in ('name','company','patient','history_record','source_kind','source_name','stage','status','checked_by','checked_at')},policy=dict(name=v['policy']['name'],title=v['policy_content']['title'],jurisdiction=v['policy_content']['jurisdiction']),result=outcome,finding_count=len(v['result']['findings']),scope=v['scope'],source_current=is_current,resolved_exclusion_count=len(v['resolved_exclusions']),unresolved_issue_count=len(v['unresolved_issues']),acknowledgements=acknowledged[:20],acknowledgements_has_more=len(acknowledged)>20,can_acknowledge=is_current and d.status=='Risk' and not frappe.db.exists(ACK,{'insurance_check':d.name,'confirmed_by':frappe.session.user}) and is_manager(),clinical_execution_authorized=False,billing_authorized=False)


@business_whitelist(methods=['POST'])
@atomic
def run(history_record,request_id,confirmed=False):
    authorize();checked(consent,confirmed);actor_lock();history_record=checked(text,history_record,'完整历史封存');key=request_key('insurance-check',request_id);signature=digest([history_record])
    found=frappe.db.get_value(CHECK,{'request_key':key},['name','request_digest'],as_dict=True)
    if found:
        if found.request_digest!=signature:frappe.throw('同一规则核验请求不能改换历史来源。')
        d,v,is_current=read(found.name);return dict(**project(d,v,is_current),reused=True)
    h,_,is_current=read_history(history_record)
    if not is_current:frappe.throw('完整历史封存已过时，须重新采集原始来源再核验。')
    result=collect_check(h.source_kind,h.source_name,h.evidence_digest);v=result['value'];e=result['evidence']
    payload=canonical(v);evidence=canonical(e)
    if len(payload.encode())+len(evidence.encode())>16*1024*1024:frappe.throw('完整核验回执超出在线封存大小，不能截断后保存。')
    d=frappe.get_doc(dict(doctype=CHECK,company=h.company,patient=h.patient,history_record=h.name,source_kind=h.source_kind,source_name=h.source_name,stage=v['stage'],status=v['result']['status'],checked_by=frappe.session.user,checked_at=now_datetime(),payload_json=payload,payload_digest=digest(v),evidence_json=evidence,evidence_digest=digest(e),fingerprint=result['fingerprint'],request_key=key,request_digest=signature))
    with screening_operation('insurance-check'):d.insert(ignore_permissions=True)
    return dict(**project(d,v,True),reused=False)


@business_whitelist(methods=['POST'])
def get_record(name):return project(*read(name))


@business_whitelist(methods=['POST'])
def get_findings(name,page_number=1):
    d,v,is_current=read(name);p=checked(page,page_number);rows=v['result']['findings'];start=(p-1)*20
    return dict(rows=rows[start:start+20],page=p,total=len(rows),has_more=len(rows)>start+20,source_current=is_current,clinical_execution_authorized=False)


@business_whitelist(methods=['POST'])
def get_records(history_record,page_number=1):
    authorize();h,_,_=read_history(checked(text,history_record,'完整历史封存'));p=checked(page,page_number)
    rows=frappe.get_all(CHECK,filters={'history_record':h.name,'company':h.company,'patient':h.patient},fields=['name','checked_by','checked_at','stage','status'],order_by='creation desc,name desc',limit_start=(p-1)*20,limit_page_length=21)
    for row in rows[:20]:read(row.name,recompute=False)
    return dict(records=rows[:20],page=p,has_more=len(rows)>20,clinical_execution_authorized=False)


@business_whitelist(methods=['POST'])
@atomic
def acknowledge(name,reason,request_id,confirmed=False):
    authorize(True);checked(consent,confirmed);actor_lock();d,v,is_current=read(name)
    if d.status!='Risk' or not is_current:frappe.throw('仅可确认仍与当前来源一致的提示级风险；阻断、未知和过时结论不能确认放行。')
    reason=checked(text,reason,'已阅读风险的实际说明',2000);key=request_key('insurance-check-ack',request_id);signature=digest([d.name,d.fingerprint,reason]);identity=digest([d.name,frappe.session.user])
    found=frappe.db.get_value(ACK,{'request_key':key},['name','request_digest'],as_dict=True)
    if found:
        if found.request_digest!=signature:frappe.throw('同一风险确认请求不能改换回执或说明。')
        return dict(name=found.name,reused=True,clinical_execution_authorized=False,billing_authorized=False)
    if frappe.db.exists(ACK,{'identity_key':identity}):frappe.throw('已保存您对本次回执的确认，请保留原始确认记录。')
    ack=frappe.get_doc(dict(doctype=ACK,company=d.company,patient=d.patient,insurance_check=d.name,confirmed_by=frappe.session.user,confirmed_at=now_datetime(),reason=reason,fingerprint=d.fingerprint,identity_key=identity,request_key=key,request_digest=signature))
    with screening_operation('insurance-check'):ack.insert(ignore_permissions=True)
    return dict(name=ack.name,reused=False,clinical_execution_authorized=False,billing_authorized=False)


@business_whitelist(methods=['POST'])
def get_acknowledgements(name,page_number=1):
    d,_,is_current=read(name);p=checked(page,page_number)
    rows=frappe.get_all(ACK,filters={'insurance_check':d.name},fields=['name','confirmed_by','confirmed_at','reason'],order_by='creation,name',limit_start=(p-1)*20,limit_page_length=21)
    return dict(rows=rows[:20],page=p,has_more=len(rows)>20,source_current=is_current,clinical_execution_authorized=False,billing_authorized=False)
