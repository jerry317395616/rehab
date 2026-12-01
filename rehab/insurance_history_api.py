"""Immutable source captures; none of these endpoints authorizes a clinical action."""
from rehab.function_access import business_whitelist
import json
import frappe
from frappe.utils import now_datetime
from rehab.screening_api import atomic
from rehab.screening_rules import screening_operation
from rehab.protocol_api import actor_lock,checked,request_key
from rehab.patient_portal_rules import text,canonical,digest,page,consent
from rehab.insurance_sources import own_fields,deny
from rehab.funding_api import access
from rehab.insurance_history_rules import SNAPSHOT,source_kind as normalize_source_kind
from rehab.insurance_history_sources import collect
from rehab.billing_v11_readcache import cached

FIELDS={'name','company','patient','source_kind','source_name','captured_by','captured_at','source_complete','counts_json','history_json','history_digest','evidence_json','evidence_digest','request_key','request_digest'}


def authorize():
    access()
    if not own_fields(SNAPSHOT,FIELDS):deny()


def read(name):
    authorize();name=checked(text,name,'历史来源采集记录')
    d=frappe.get_doc(SNAPSHOT,name)
    h=json.loads(d.history_json);e=json.loads(d.evidence_json)
    if canonical(h)!=d.history_json or digest(h)!=d.history_digest or canonical(e)!=d.evidence_json or digest(e)!=d.evidence_digest or canonical(h['counts'])!=d.counts_json:frappe.throw('原始历史封存摘要不一致。')
    # Financial read projections may compare several immutable snapshots of
    # one source. Reuse only its current collection within that actor/call;
    # every frozen snapshot below retains independent integrity/field checks.
    actual=cached('insurance_history_collection',(d.source_kind,d.source_name),lambda:collect(d.source_kind,d.source_name))
    if (actual['anchor']['company'],actual['anchor']['patient'])!=(d.company,d.patient):deny('原始来源的患者或机构已改变，不能投影旧历史。')
    # Recollection enforces current row and field authority over the complete
    # dataset. Also recheck any old frozen row no longer in its former scope.
    from rehab.insurance_history_sources import require_fields
    from rehab.insurance_current import current_sources,source_visible
    with current_sources():
        from rehab.insurance_execution_sources import authorize_frozen
        authorize_frozen(e,d.patient,d.company,frappe.session.user)
        for dt,rows in e['records'].items():
            fields=set().union(*(set(r) for r in rows)) if rows else set()
            require_fields(dt,fields,frappe.session.user)
            if dt=='Sales Invoice Item':
                names=[r['name'] for r in rows];parents=[]
                for start in range(0,len(names),500):parents+=frappe.db.sql('select name,parent from `tabSales Invoice Item` where name in %s lock in share mode',(tuple(names[start:start+500]),),as_dict=True)
                if len(parents)!=len(names) or any(not source_visible('Sales Invoice',r.parent) for r in parents):deny('已封存收费明细的当前父单据权限不足。')
                continue
            if any(not source_visible(dt,r['name']) for r in rows):deny('已封存历史的当前原始记录权限不足。')
    return d,h,digest(actual['evidence'])==d.evidence_digest


def project(d,h,current):
    totals=h['financial_totals']
    return dict(document={k:d.get(k) for k in ('name','company','patient','source_kind','source_name','captured_by','captured_at','source_complete')},counts=h['counts'],source_current=current,scope=h['scope'],time_zone=h.get('time_zone'),timezone_configured=h.get('timezone_configured',False),financial_totals=totals[:20] if totals is not None else None,financial_totals_count=len(totals) if totals is not None else None,financial_totals_has_more=totals is not None and len(totals)>20,medical_policy_authorized=False,clinical_execution_authorized=False,insurance_rule_check_performed=False)


@business_whitelist(methods=['POST'])
@atomic
def capture(source_kind,source_name,request_id,confirmed=False):
    authorize();checked(consent,confirmed);actor_lock();k=checked(normalize_source_kind,source_kind);name=checked(text,source_name,'实际历史来源');key=request_key('insurance-history',request_id);signature=digest([k,name])
    found=frappe.db.get_value(SNAPSHOT,{'request_key':key},['name','request_digest'],as_dict=True)
    if found:
        if found.request_digest!=signature:frappe.throw('同一历史采集请求标识不能更换原始来源。')
        d,h,current=read(found.name);return dict(**project(d,h,current),reused=True)
    value=collect(k,name);h=value['history'];e=value['evidence'];a=value['anchor']
    d=frappe.get_doc(dict(doctype=SNAPSHOT,company=a['company'],patient=a['patient'],source_kind=k,source_name=name,captured_by=frappe.session.user,captured_at=now_datetime(),source_complete=int(h['source_complete']),counts_json=canonical(h['counts']),history_json=canonical(h),history_digest=digest(h),evidence_json=canonical(e),evidence_digest=digest(e),request_key=key,request_digest=signature))
    with screening_operation('insurance-history'):d.insert(ignore_permissions=True)
    return dict(**project(d,h,True),reused=False)


@business_whitelist(methods=['POST'])
def get_record(name):
    d,h,current=read(name);return project(d,h,current)


@business_whitelist(methods=['POST'])
def get_rows(name,section,page_number=1):
    if section not in ('services','plans','charges','clinical_documents','clinical_records','execution_records','financial_totals','issues'):frappe.throw('请选择实际服务、现场执行、有效排程、收费流水、临床表单、财务汇总或来源问题。')
    d,h,current=read(name);p=checked(page,page_number);rows=h.get(section) or [];start=(p-1)*20
    return dict(rows=rows[start:start+20],page=p,has_more=len(rows)>start+20,total=len(rows),unavailable=h.get(section) is None,not_captured=section not in h,source_current=current,medical_policy_authorized=False,clinical_execution_authorized=False)


@business_whitelist(methods=['POST'])
def get_records(source_kind,source_name,page_number=1):
    authorize();k=checked(normalize_source_kind,source_kind);name=checked(text,source_name,'实际历史来源');p=checked(page,page_number);value=collect(k,name);a=value['anchor']
    rows=frappe.get_all(SNAPSHOT,filters={'source_kind':k,'source_name':name,'company':a['company'],'patient':a['patient']},fields=['name','captured_by','captured_at','source_complete'],order_by='creation desc,name desc',limit_start=(p-1)*20,limit_page_length=21)
    return dict(records=rows[:20],page=p,has_more=len(rows)>20,clinical_execution_authorized=False)
