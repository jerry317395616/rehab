"""Financial reviewers' current native preflight; never client-supplied facts."""
import json
import frappe
from frappe.utils import today
from rehab.insurance_current import current_sources,read_doc,read_all
from rehab.insurance_sources import FIELDS,native,own_fields,deny,credential_sources
from rehab.insurance_history_sources import collect
from rehab.insurance_case_sources import resolve_case
from rehab.insurance_rules import CREDENTIAL,normalize_policy,normalize_credential,evaluate,day
from rehab.insurance_encounter_sources import assemble_facts
from rehab.patient_portal_rules import digest,canonical
from rehab.protocol_api import checked


def current_services(c):
    h=c['history'];a=c['anchor']
    if a['kind']=='task':return [s for s in h['plans'] if s['source_name']==a['name']]
    if a['kind']=='session':return [s for s in h['services'] if s['source_name']==a['name']]
    names={r['session'] for r in h['charges'] if r['invoice']==a['name']}
    return [s for s in h['services'] if s['source_name'] in names]


def qualification(company,service,role,evidence):
    from rehab.protocol_permissions import fields_allowed
    if role=='therapist':
        name=service.get('practitioner')
        if name:person=native('Healthcare Practitioner',name)
        else:
            account=service.get('assigned_to')
            if not account:return dict(active=False,complete=False,qualification_codes=[])
            if not fields_allowed('Healthcare Practitioner',FIELDS['Healthcare Practitioner']):deny()
            matches=read_all('Healthcare Practitioner',filters={'user_id':account,'status':'Active'},pluck='name',limit_page_length=2)
            if len(matches)!=1:return dict(active=False,complete=False,qualification_codes=[])
            person=native('Healthcare Practitioner',matches[0])
    else:
        order=read_doc('Rehab Order',service['rehab_order']);account=order.get('requested_by' if role=='requester' else 'reviewed_by')
        if not account:return dict(active=False,complete=False,qualification_codes=[])
        if not fields_allowed('Healthcare Practitioner',FIELDS['Healthcare Practitioner']):deny()
        matches=read_all('Healthcare Practitioner',filters={'user_id':account,'status':'Active'},pluck='name',limit_page_length=2)
        if len(matches)!=1:return dict(active=False,complete=False,qualification_codes=[])
        person=native('Healthcare Practitioner',matches[0])
    if not person['user_id']:return dict(active=False,complete=False,qualification_codes=[])
    # Native User eligibility is an internal predicate only, as in credential
    # review. Never impersonate the user or return their profile to the client.
    rows=frappe.db.sql('select name,enabled,user_type from tabUser where name=%s lock in share mode',(person['user_id'],),as_dict=True)
    account={k:str(v) if v is not None else None for k,v in rows[0].items()} if len(rows)==1 else None
    links=read_all('Healthcare Practitioner',filters={'user_id':person['user_id'],'status':'Active'},pluck='name',limit_page_length=2)
    active=bool(account and account['enabled']=='1' and account['user_type']=='System User' and person['status']=='Active' and links==[person['name']])
    required={'name','company','practitioner','qualification_code','status','valid_from','valid_to','content_json','content_digest','source_json','source_digest'}
    if not own_fields(CREDENTIAL,required):deny()
    records=read_all(CREDENTIAL,filters={'company':company,'practitioner':person['name']},fields=sorted(required),order_by='name',limit_page_length=1001)
    if len(records)>1000:frappe.throw('当前资质核验集合超过完整在线范围。')
    codes=[];complete=True;proof=[];on=day(service['starts_at'][:10])
    for r in records:
        # Also recheck authority over every frozen original practitioner link.
        v=checked(normalize_credential,r.content_json);s=credential_sources(v,active=False)
        if (v['company'],v['practitioner'])!=(company,person['name']) or digest(v)!=r.content_digest:frappe.throw('原生资质核验范围或冻结内容矛盾。')
        proof.append(dict(record=dict(r),source=s))
        if r.status!='Verified' or not day(v['valid_from'])<=on<=day(v['valid_to']):continue
        if digest(s)!=r.source_digest:complete=False;continue
        codes.append(v['qualification_code'])
    evidence.append(dict(role=role,practitioner=person,user_predicate=account,unique_active_identity=links==[person['name']],credentials=proof))
    return dict(active=active,complete=complete,qualification_codes=sorted(set(codes)))


def collect_check(kind,name,expected_history_digest=None):
    from rehab.funding_guard import check as funding_check
    from rehab.funding_sources import order as read_order
    with current_sources() as proof:
        c=collect(kind,name)
        if expected_history_digest and digest(c['evidence'])!=expected_history_digest:frappe.throw('封存后的原生历史已变化，请重新采集完整历史后再核验。')
        services=current_services(c)
        if not services:frappe.throw('当前来源没有有效排程或已提交的实际治疗，不能推测政策适用关系。')
        policies={};bindings=[]
        for s in services:
            order=read_order(s['rehab_order']);on=s['starts_at'][:10];route=funding_check(order,on)
            if not route or route['mode']!='Insured':frappe.throw('此核验须先有经独立审核的实际医保就诊及医嘱支付关联；自费来源不出具医保通过结论。')
            ep=route['episode'];case,policy=resolve_case(order.company,order.patient,ep['episode_type'],ep['episode'],on)
            if case.name!=route['insurance_case'] or not policy:frappe.throw('当前实际支付归属与适用医保目录不一致。')
            policies[policy.name]=policy;bindings.append(dict(order=order.name,service_on=on,route=route,case=case.name,policy=policy.name))
        if len(policies)!=1:frappe.throw('当前来源跨越多个适用医保版本，须按实际服务分别核验，不能合并成一个通过结论。')
        policy=next(iter(policies.values()));p=checked(normalize_policy,policy.content_json)
        if p['schema']!='rehab-insurance-policy-v2':frappe.throw('当前适用规则仍为一版。请先按明确统计口径建立并独立审核二版替代规则。')
        stage={'task':'Schedule','session':'Execution','invoice':'Billing'}[kind]
        roles=sorted({role for r in p['rules'] if r.get('enabled',True) and r['kind']=='qualification' and stage in r['stages'] for role in r['params']['roles']})
        actor_facts={};actor_evidence=[]
        for s in services:
            occurrence=('task:' if kind=='task' else 'session:')+s['source_name'];actor_facts[occurrence]={role:qualification(p['company'],s,role,actor_evidence) for role in roles}
        built=checked(assemble_facts,p,c,actor_facts);result=checked(evaluate,p,built['facts'])
        value=dict(schema='rehab-insurance-check-v1',anchor=c['anchor'],stage=stage,policy=dict(name=policy.name,content_digest=policy.content_digest,source_digest=policy.source_digest,status=policy.status),policy_content=p,bindings=bindings,facts=built['facts'],result=result,resolved_exclusions=built['resolved_exclusions'],unresolved_issues=built['unresolved_issues'],scope='本系统同患者同机构全部来源；统计范围由本版项目及明确口径确定，尚不含未接入HIS的历史。')
        evidence=json.loads(json.dumps(dict(history=c['evidence'],administrative=proof,actors=actor_evidence),default=str))
        # No continuously changing clock in this identity. The recomputed
        # result and hospital date still invalidate time-sensitive conclusions.
        identity=dict(evidence=evidence,policy=value['policy'],current=built['facts']['current'],result=result,day=str(day(built['facts']['clock'][:10])),stage=stage)
        return dict(value=value,evidence=evidence,fingerprint=digest(identity))
