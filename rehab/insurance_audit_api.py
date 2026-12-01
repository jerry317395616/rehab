"""Audited POST-only navigation of frozen evidence across actual actors."""
from rehab.function_access import business_whitelist, business_functions
import json
import frappe
from frappe.utils import now_datetime
from rehab.insurance_sources import deny,own_fields
from rehab.insurance_current import current_sources,read_doc,read_all
from rehab.insurance_action_rules import TYPES
from rehab.insurance_audit_rules import ACCESS,SECTIONS,section_rows,audit_consent
from rehab.insurance_audit_sources import Authority
from rehab.knowledge_permissions import staff
from rehab.protocol_api import checked,actor_lock,request_key
from rehab.patient_portal_rules import text,page,digest
from rehab.screening_api import atomic
from rehab.screening_rules import screening_operation

HEADER=('name','company','patient','actor','event_time','source_type','source_name','stage','status')
DISCLAIMER=dict(source_current=None,current_recheck_performed=False,clinical_execution_authorized=False,billing_authorized=False,scope='只读冻结证据；按查看人的当前原始记录及字段权限核对，未重新执行规则，不构成当前合规或执行许可。')


def access():
    if not staff() or not (frappe.session.user=='Administrator' or 'Rehab Auditor' in business_functions()):deny('完整医保审计证据须由具有原始来源权限的独立审计岗位查看。')
    if not own_fields(TYPES['check'],{'name','company','patient','actor','payload_json','payload_digest','fingerprint'}) or not own_fields(ACCESS,{'name','company','patient','actor','purpose','response_digest'}):deny()


def read(name):
    access();d=read_doc(TYPES['check'],checked(text,name,'原实时核验回执'));v=json.loads(d.payload_json);a=Authority(d.company,d.patient);checked(a.check,d,v)
    return d,v,a


def receipt(company,patient,check,operation,section,number,purpose,request_id,data):
    data=json.loads(json.dumps(data,default=str))
    purpose=checked(text,purpose,'本次实际审计用途',2000);key=request_key('insurance-audit-access',request_id);signature=digest([company,patient,check.name if check else None,operation,section,number,purpose]);response=digest(data)
    found=frappe.db.get_value(ACCESS,{'request_key':key},['name','request_digest','response_digest'],as_dict=True)
    if found:
        if (found.request_digest,found.response_digest)!=(signature,response):frappe.throw('同一审计请求不能改换用途、证据、分页或已查看内容，请重新读取。')
        return dict(**data,audit_access=found.name)
    d=frappe.get_doc(dict(doctype=ACCESS,company=company,patient=patient,actor=frappe.session.user,event_time=now_datetime(),purpose=purpose,insurance_check=check.name if check else None,check_payload_digest=check.payload_digest if check else None,operation=operation,section=section,page_number=number,response_digest=response,request_key=key,request_digest=signature))
    with screening_operation('insurance-audit'):d.insert(ignore_permissions=True)
    return dict(**data,audit_access=d.name)


@business_whitelist(methods=['POST'])
def get_options():access();return dict(sections=SECTIONS,**DISCLAIMER)


@business_whitelist(methods=['POST'])
@atomic
def get_records(company,patient,purpose,request_id,page_number=1,confirmed=False):
    access();checked(audit_consent,confirmed);actor_lock();company=checked(text,company,'审计机构');patient=checked(text,patient,'审计患者');p=checked(page,page_number)
    with current_sources():
        a=Authority(company,patient);a.native('Company',company,{'name'});a.native('Patient',patient,{'name','customer'})
        rows=read_all(TYPES['check'],filters={'company':company,'patient':patient},fields=['name'],order_by='creation desc,name desc',limit_start=(p-1)*20,limit_page_length=21)
        records=[]
        for row in rows:
            d,_,_=read(row.name);records.append({k:d.get(k) for k in HEADER})
        data=dict(records=records[:20],page=p,has_more=len(records)>20,**DISCLAIMER)
        return receipt(company,patient,None,'Index','index',p,purpose,request_id,data)


def related(d,a,kind,p):
    if kind=='reads':
        rows=read_all(ACCESS,filters={'insurance_check':d.name,'company':d.company,'patient':d.patient},fields=['name','actor','event_time','purpose','operation','section','page_number','response_digest'],order_by='creation,name',limit_start=(p-1)*20,limit_page_length=21)
        if not own_fields(ACCESS,set(rows[0]) if rows else {'name'}):deny()
        for row in rows:a.native('User',row.actor,{'name'})
        return rows
    dt=TYPES['ack' if kind=='acknowledgements' else 'use'];fields=['name','company','patient','actor','event_time','fingerprint','insurance_check']+(['reason','identity_key'] if kind=='acknowledgements' else ['source_type','source_name','acknowledgement'])
    if not own_fields(dt,set(fields)):deny()
    rows=read_all(dt,filters={'insurance_check':d.name},fields=fields,order_by='creation,name',limit_start=(p-1)*20,limit_page_length=21)
    for r in rows:
        if (r.company,r.patient,r.actor,r.fingerprint)!=(d.company,d.patient,d.actor,d.fingerprint):frappe.throw('关联确认或使用回执的原始身份不一致。')
        a.native('User',r.actor,{'name'})
        if kind=='acknowledgements':
            if r.identity_key!=digest([d.name,r.actor]) or d.status!='Risk':frappe.throw('原本人确认身份不一致。')
        else:
            source=a.native(r.source_type,r.source_name,{'name','patient','company'}) or read_doc(r.source_type,r.source_name)
            if (source.company,source.patient)!=(d.company,d.patient):deny()
        for key in ('company','patient','fingerprint','identity_key'):r.pop(key,None)
    return rows


@business_whitelist(methods=['POST'])
@atomic
def get_section(name,section,purpose,request_id,page_number=1,confirmed=False):
    access();checked(audit_consent,confirmed);actor_lock();p=checked(page,page_number)
    if section not in SECTIONS:frappe.throw('请选择受保护的审计证据分区。')
    with current_sources():
        d,v,a=read(name)
        if section=='overview':rows=[dict(document={k:d.get(k) for k in HEADER},payload_digest=d.payload_digest,fingerprint=d.fingerprint,result={k:x for k,x in v['result'].items() if k!='findings'},history_scope=v['history_scope'],clock=v['clock'])];more=False
        elif section in ('acknowledgements','uses','reads'):rows=related(d,a,section,p);more=len(rows)>20;rows=rows[:20]
        else:
            all_rows=checked(section_rows,v,section);rows=all_rows[(p-1)*20:p*20];more=len(all_rows)>p*20
        data=dict(document={k:d.get(k) for k in HEADER},section=section,rows=rows,page=p,has_more=more,**DISCLAIMER)
        return receipt(d.company,d.patient,d,'Section',section,p,purpose,request_id,data)
