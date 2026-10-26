"""Private patient-scoped policy evaluation for an authorized native action.

Neither this module nor its reader is whitelisted. The public finance collector
keeps its ordinary complete row/field checks. No user is impersonated, and no
caller can submit a permission flag, a finance total or a history collection.
"""
import copy,json
from datetime import datetime,timedelta
from decimal import Decimal
import frappe
from frappe.utils import now_datetime,today,get_time,getdate,get_datetime
from rehab.insurance_current import current_sources,read_doc,read_all,verify_evidence
from rehab.insurance_history_sources import Reader,FIELDS as HISTORY_FIELDS,_collect_scope
from rehab.insurance_history_rules import assemble,clinical_sources,moment,num
from rehab.insurance_sources import FIELDS as MASTER_FIELDS
from rehab.insurance_rules import normalize_policy,normalize_credential,evaluate,day,decimal
from rehab.insurance_fact_rules import assemble_facts
from rehab.patient_portal_rules import canonical,digest
from rehab.protocol_api import checked
from rehab.funding_rules import TYPES,in_period

STAGES={'Rehab Order':'Order','Rehab Treatment Task':'Schedule','Therapy Session':'Execution','Sales Invoice':'Billing','Rehab Clinical Record':'Execution'}
RECORD_GROUPS={'Rehab Order':'orders','Rehab Treatment Task':'tasks','Therapy Session':'sessions','Sales Invoice':'invoices','Sales Invoice Item':'items','Therapy Type':'therapies','Inpatient Record':'admissions','Medical Department':'departments','Rehab Clinical Record':'clinical_records','Rehab Nursing Task':'nursing_tasks'}
ORDER=('name','patient','company','therapy_type','care_setting','clinical_department','inpatient_record','requested_by','reviewed_by','clinical_reviewer','assigned_therapist','sessions_planned','start_date','end_date','status','prescription_json','order_digest')
CLINICAL=('name','treatment_task','nursing_task','rehab_order','patient','company','department','care_setting','therapy_type','kind','template','template_digest','schema_snapshot','answers_json','point_snapshots','outcome','adverse_event','adverse_notes','actual_start','actual_end','recorded_by','record_schema','care_course','course_session_index','status','content_digest')
NURSING=(*HISTORY_FIELDS['Rehab Nursing Task'],'rehab_order','requires_execution','checked_by','checked_at','identity_checked','project_checked','frequency_checked')
USER_FIELDS={'name','enabled','user_type'}


def plain(v):return json.loads(json.dumps(v,default=str))


class _ClinicalReader(Reader):
    """Reads only the fixed, bounded graph rooted in the actual action scope.

    All raw values remain internal evidence. Clinical projection is handled by
    a separate fixed redactor, never by returning this collector's dictionary.
    """
    def require(self,dt,fields):
        if dt not in HISTORY_FIELDS or not set(fields)<=set(HISTORY_FIELDS[dt]):frappe.throw('内部核验来源结构不受支持。')
    def visible(self,dt,filters,names):return names


def control(company):
    if not frappe.db.table_exists(TYPES['enforcement']):
        if frappe.db.exists('DocType',TYPES['enforcement']):frappe.throw('机构实时医保校验结构缺失，须先修复迁移。')
        return None
    frappe.db.sql('select name from tabCompany where name=%s lock in share mode nowait',(company,))
    from rehab.funding_sources import lookup
    d=lookup('enforcement',{'company':company},today(),optional=True,record=False)
    if d:verify_evidence(json.loads(d.source_json)['evidence'],today())
    return d


def _sealed_sources(frozen):
    result={}
    for dt,rows in frozen.items():
        if dt=='excluded_therapy_predicate':continue
        allowed=USER_FIELDS if dt=='User' else MASTER_FIELDS.get(dt)
        if not allowed or not isinstance(rows,list):frappe.throw('已审核核验来源结构无效。')
        result[dt]=[]
        for row in rows:
            if set(row)!=set(allowed):frappe.throw('已审核来源的固定字段结构发生变化。')
            d=read_doc(dt,row['name']);result[dt].append({k:str(d.get(k)) if d.get(k) is not None else None for k in sorted(row)})
    if 'excluded_therapy_predicate' in frozen:result['excluded_therapy_predicate']=None
    return result


def _policy(order,on):
    from rehab.funding_guard import check
    from rehab.funding_sources import lookup
    route=check(order,on)
    if not route:frappe.throw('机构已启用实时医保校验；须先明确本医嘱实际就诊及经独立审核的医保或自费支付关联。')
    if route['mode']=='Self Pay':return route,None,None
    binding=lookup('binding',{'rehab_order':order.name},on);proof=json.loads(binding.source_json)['evidence']
    selected=[v for v in proof['selections'].values() if v['doctype']=='Rehab Insurance Policy']
    if len(selected)!=1:frappe.throw('原支付关联没有唯一的已审核医保目录依据。')
    d=read_doc('Rehab Insurance Policy',selected[0]['name']);p=checked(normalize_policy,d.content_json)
    if p['schema']!='rehab-insurance-policy-v2' or p['company']!=order.company or digest(p)!=d.content_digest or d.status!='Published':frappe.throw('实时医保校验须使用本机构已审核、明确统计口径的二版规则。')
    frozen=json.loads(d.source_json);actual=_sealed_sources(frozen)
    if 'excluded_therapy_predicate' in frozen:
        matches=read_all('Therapy Type',filters={'item':['in',p['excluded_items']]},fields=['name','item'],order_by='name',limit_page_length=10001) if p['excluded_items'] else []
        if len(matches)>10000:frappe.throw('原生物料分类超出完整在线范围。')
        actual['excluded_therapy_predicate']=digest(matches)
    if digest(actual)!=d.source_digest:frappe.throw('适用医保版本的原生编码、收费或排除来源已变化，须重新审核。')
    return route,d,p


def _qualifications(company,order,service,roles,proof):
    result={}
    for role in roles:
        user=order.get('requested_by') if role=='requester' else order.get('reviewed_by') or order.get('clinical_reviewer') if role=='reviewer' else service.get('assigned_to') or order.get('assigned_therapist')
        practitioner=service.get('practitioner') if role=='therapist' else None
        links=read_all('Healthcare Practitioner',filters={'user_id':user,'status':'Active'},pluck='name',order_by='name',limit_page_length=2) if user else []
        if practitioner:
            person=read_doc('Healthcare Practitioner',practitioner)
            if user and person.user_id!=user:result[role]=dict(active=False,complete=False,qualification_codes=[]);proof.append(dict(role=role,identity_mismatch=True));continue
            user=person.user_id;links=read_all('Healthcare Practitioner',filters={'user_id':user,'status':'Active'},pluck='name',order_by='name',limit_page_length=2) if user else []
        else:person=read_doc('Healthcare Practitioner',links[0]) if len(links)==1 else None
        if not person or not user or len(links)!=1 or links[0]!=person.name:
            result[role]=dict(active=False,complete=False,qualification_codes=[]);proof.append(dict(role=role,identity_complete=False,account=user,unique_links=links));continue
        account=read_doc('User',user);active=bool(account.enabled and account.user_type=='System User' and person.status=='Active');codes=[];complete=True;records=[]
        credentials=read_all('Rehab Insurance Credential',filters={'company':company,'practitioner':person.name},fields=['name','status','content_json','content_digest','source_json','source_digest'],order_by='name',limit_page_length=1001)
        if len(credentials)>1000:frappe.throw('实际人员的资质核验来源超出完整在线范围。')
        on=day(service['starts_at'][:10])
        for r in credentials:
            v=checked(normalize_credential,r.content_json);frozen=json.loads(r.source_json);current=_sealed_sources(frozen)
            if (v['company'],v['practitioner'])!=(company,person.name) or digest(v)!=r.content_digest or digest(frozen)!=r.source_digest:frappe.throw('资质核验的原始身份或冻结内容不一致。')
            records.append(dict(record=dict(r),current=current))
            if r.status=='Verified' and day(v['valid_from'])<=on<=day(v['valid_to']):
                if digest(current)!=r.source_digest:complete=False
                else:codes.append(v['qualification_code'])
        proof.append(plain(dict(role=role,person={k:person.get(k) for k in MASTER_FIELDS['Healthcare Practitioner']},account={k:account.get(k) for k in USER_FIELDS},credentials=records)))
        result[role]=dict(active=active,complete=complete,qualification_codes=sorted(set(codes)))
    return result


def _raw_records(evidence):return {group:copy.deepcopy(evidence['records'].get(dt,[])) for dt,group in RECORD_GROUPS.items()}


def _overlay(rows,row):return [r for r in rows if r['name']!=row['name']]+[row]


def _identity(doc):
    dt=doc.doctype;new=bool(doc.is_new() or not doc.name)
    if dt=='Rehab Treatment Task':name='proposal:'+doc.request_key if new else doc.name
    elif dt=='Therapy Session':name='execution:'+str(doc.get('rehab_treatment_task') or doc.get('name') or '')
    elif dt=='Sales Invoice':name='invoice:'+digest(sorted(str(r.get('reference_dn') or '') for r in doc.items)) if new else doc.name
    else:name=doc.name
    keys=CLINICAL if dt=='Rehab Clinical Record' else NURSING if dt=='Rehab Nursing Task' else ORDER if dt=='Rehab Order' else (*HISTORY_FIELDS[dt],'request_key','room','equipment','therapy_team') if dt=='Rehab Treatment Task' else (*HISTORY_FIELDS[dt],'appointment','service_request') if dt=='Therapy Session' else HISTORY_FIELDS[dt]
    def values(d,fields):
        result={}
        for k in fields:
            value=d.get(k);df=d.meta.get_field(k)
            if value not in (None,'') and df and df.fieldtype=='Time':
                t=get_time(value)
                if t.tzinfo:frappe.throw('实际时间须使用医院本地时间，不包含时区偏移。')
                value=t.isoformat()
            elif value not in (None,'') and df and df.fieldtype=='Date':value=str(getdate(value))
            elif value not in (None,'') and df and df.fieldtype=='Datetime':
                t=get_datetime(value)
                if t.tzinfo:frappe.throw('实际时间须使用医院本地时间，不包含时区偏移。')
                value=str(t)
            if value is not None and (k=='docstatus' or df and df.fieldtype in ('Float','Currency','Percent','Int','Long Int','Check')):
                v=Decimal(str(value));value=num(v)
            result[k]=str(value) if value not in (None,'') else None
        return result
    data=values(doc,keys);data['name']=name;data['docstatus']=str(doc.docstatus or 0)
    if dt=='Sales Invoice':
        # This is a server boundary too, not merely a preflight UI check. A
        # caller cannot steal an existing child row from another native bill.
        for df in doc.meta.get_table_fields():
            for child in doc.get(df.fieldname) or []:
                if not child.name:continue
                parent=frappe.db.sql('select parent,parenttype,parentfield from `tab'+df.options+'` where name=%s lock in share mode',(child.name,))
                if parent and parent[0]!=(doc.name,dt,df.fieldname):frappe.throw('原生收费子表不能从其他原单移入本次业务。')
        rows=[]
        for i,r in enumerate(doc.items):
            value=values(r,HISTORY_FIELDS['Sales Invoice Item']);value.update(name='line:'+digest([name,i,r.get('reference_dn')]),parent=name,parenttype=dt,parentfield='items',docstatus=str(doc.docstatus or 0));rows.append(value)
        data['items']=rows
    # Read from the database, never trust a client-supplied version/flag. After
    # a successful save a new modified value makes this action receipt stale.
    original=frappe.db.sql('select modified from `tab'+dt+'` where name=%s lock in share mode',(doc.name,)) if doc.name and not new else []
    return plain(dict(doctype=dt,name=name,native_name=doc.name if not new else None,original_version=str(original[0][0]) if original else None,data=data))


def fingerprint(value):return digest({k:v for k,v in value.items() if k not in ('clock','facts')}|dict(day=value['clock'][:10],current=value['facts']['current'] if value['facts'] else None))


def collect_action(doc,configuration=None):
    """Called only after native actor/context authorization, never as an API."""
    with current_sources():
        cfg=configuration or control(doc.company)
        if not cfg or cfg.mode!='Required':return None
        if doc.doctype=='Rehab Clinical Record':
            from rehab.insurance_care_sources import collect_clinical
            return collect_clinical(doc,cfg)
        if doc.doctype=='Rehab Treatment Task' and doc.status=='Completed':
            if not doc.therapy_session:frappe.throw('完成任务须有唯一的原生已提交治疗来源。')
            session=read_doc('Therapy Session',doc.therapy_session)
            if session.docstatus!=1 or session.rehab_treatment_task!=doc.name:frappe.throw('实际治疗与待完成任务的唯一关联不一致。')
            result=collect_action(session,cfg)
            if result:
                result['value']['intent']['completion_target']=_identity(doc);result['fingerprint']=fingerprint(result['value'])
            return result
        intent=_identity(doc);dt=doc.doctype;stage=STAGES[dt];reader=_ClinicalReader(frappe.session.user)
        if dt=='Rehab Order':orders=[doc]
        elif dt in ('Rehab Treatment Task','Therapy Session'):orders=[read_doc('Rehab Order',doc.rehab_order)]
        else:
            names=set()
            for r in doc.items:
                if r.get('rehab_order'):names.add(r.rehab_order)
                if r.get('reference_dt')=='Therapy Session' and r.get('reference_dn'):names.add(read_doc('Therapy Session',r.reference_dn).rehab_order)
            if not names:return None
            orders=[read_doc('Rehab Order',n) for n in sorted(names)]
        if any((o.company,o.patient)!=(doc.company,doc.patient) for o in orders):frappe.throw('实际医嘱、患者及机构范围不一致。')
        routes=[];policies={};services={}
        for order in orders:
            on=str(max(day(str(order.start_date)),day(today()))) if stage=='Order' else str(doc.starts_at)[:10] if stage=='Schedule' else str(doc.start_date) if stage=='Execution' else str(doc.posting_date)
            if stage=='Billing':
                dates={str(read_doc('Therapy Session',r.reference_dn).start_date) for r in doc.items if r.get('reference_dt')=='Therapy Session' and r.get('reference_dn') and read_doc('Therapy Session',r.reference_dn).rehab_order==order.name}
                if len(dates)!=1:frappe.throw('当前收费的每一医嘱须有明确的单一实际服务日；跨日费用请按实际来源分别核验。')
                on=next(iter(dates))
            checked(in_period,json.loads(cfg.content_json),on);route,p,payload=_policy(order,on);routes.append(dict(order=order.name,service_on=on,route=route))
            if p:policies[p.name]=(p,payload)
        base=dict(schema='rehab-insurance-action-v1',intent=intent,stage=stage,control=dict(name=cfg.name,content_digest=cfg.content_digest,source_digest=cfg.source_digest),routes=routes,actor=frappe.session.user,company=doc.company,patient=doc.patient,clock=str(now_datetime()),history_scope=json.loads(cfg.content_json)['history_scope'])
        if all(r['route']['mode']=='Self Pay' for r in routes):
            # The original funding invoice guard checks that self-pay rows do
            # not acquire coverage or insurance amounts. No policy pass claimed.
            base.update(result=dict(status='Self Pay',findings=[],applied_checks=0,can_declare_compliant=False,clinical_execution_authorized=False),facts=None,evidence=None,policies=[],qualifications=[])
        else:
            if any(r['route']['mode']!='Insured' for r in routes) or len(policies)!=1:frappe.throw('当前操作存在混合支付分类或多个医保版本，须按实际来源分别核验。')
            p,payload=next(iter(policies.values()));c=_collect_scope({'Order':'order','Schedule':'task','Execution':'session','Billing':'invoice'}[stage],intent['name'],doc,reader);raw=_raw_records(c['evidence']);proposal=intent['data'];order_map={o.name:o for o in orders}
            for order in orders:
                native={k:str(order.get(k)) if order.get(k) is not None else None for k in HISTORY_FIELDS['Rehab Order']};raw['orders']=_overlay(raw['orders'],native)
                therapy=read_doc('Therapy Type',order.therapy_type);raw['therapies']=_overlay(raw['therapies'],{k:str(therapy.get(k)) if therapy.get(k) is not None else None for k in HISTORY_FIELDS['Therapy Type']})
                raw['departments']=_overlay(raw['departments'],dict(name=order.clinical_department))
            if stage=='Schedule':raw['tasks']=_overlay(raw['tasks'],{k:str(proposal.get(k)) if proposal.get(k) is not None else None for k in HISTORY_FIELDS[dt]})
            elif stage=='Execution':
                # Current intention is evaluated as current, not counted as a
                # prior performed service. The original native draft is sealed
                # separately in c.evidence; unrelated uncertain drafts remain.
                current={k:str(proposal.get(k)) if proposal.get(k) is not None else None for k in HISTORY_FIELDS[dt]};current.update(docstatus='1',name=intent['name']);raw['sessions']=[r for r in raw['sessions'] if r['name']!=doc.name]+[current]
                for t in raw['tasks']:
                    if t['name']==doc.rehab_treatment_task:t['therapy_session']=intent['name']
            elif stage=='Billing':
                raw['invoices']=[r for r in raw['invoices'] if r['name']!=doc.name];header={k:str(proposal.get(k)) if proposal.get(k) is not None else None for k in HISTORY_FIELDS[dt]};raw['invoices'].append(header);raw['items']=[r for r in raw['items'] if r['parent']!=doc.name]+[{k:str(r.get(k)) if r.get(k) is not None else None for k in HISTORY_FIELDS['Sales Invoice Item']} for r in proposal['items']]
            context=dict(patient=doc.patient,company=doc.company,customer=c['evidence']['records']['Patient'][0]['customer'],as_of=base['clock'],time_zone=c['history']['time_zone'],timezone_configured=c['history']['timezone_configured']);h=checked(clinical_sources,checked(assemble,context,raw),raw)
            projected=dict(anchor=c['anchor'],history=h,evidence=dict(records={dt:raw[group] for dt,group in RECORD_GROUPS.items()}),proposal=proposal)
            roles=sorted({role for r in payload['rules'] if stage in r['stages'] and r['kind']=='qualification' for role in r['params']['roles']});actors={};qualifications=[]
            current=[dict(source_name=doc.name,rehab_order=doc.name,starts_at=str(max(day(str(doc.start_date)),day(today()))),assigned_to=doc.assigned_therapist)] if stage=='Order' else [s for s in h['plans'] if s['source_name']==intent['name']] if stage=='Schedule' else [s for s in h['services'] if s['source_name']==intent['name']] if stage=='Execution' else [s for s in h['services'] if any(r.get('reference_dn')==s['source_name'] for r in proposal['items'])]
            for service in current:
                occurrence=('order:' if stage=='Order' else 'task:' if stage=='Schedule' else 'session:')+service['source_name'];actors[occurrence]=_qualifications(doc.company,order_map[service['rehab_order']],service,roles,qualifications)
            built=checked(assemble_facts,payload,projected,actors);result=checked(evaluate,payload,built['facts'])
            base.update(result=result,facts=built['facts'],evidence=c['evidence'],policy_content=payload,policies=[dict(name=p.name,content_digest=p.content_digest,source_digest=p.source_digest)],qualifications=qualifications,resolved_exclusions=built['resolved_exclusions'],unresolved_issues=built['unresolved_issues'])
        return dict(value=base,fingerprint=fingerprint(base))


def collect_batch(documents):
    """All current proposals participate, even when other plans are excluded.

    The caller owns native action authorization and the enclosing transaction.
    No fake performed events are created to make proposed peers count.
    """
    if len(documents)>100:frappe.throw('实时医保批次超过100项完整在线核验范围，不能截断或逐项遗漏后保存。')
    grouped={};entries={};per_patient={}
    for doc in sorted(documents,key=lambda d:(d.company,d.patient,_identity(d)['name'])):
        result=collect_action(doc)
        if result is None:continue
        v=result['value'];scope=(v['company'],v['patient']);policy=tuple(p['name'] for p in v['policies']);prior=per_patient.setdefault(scope,policy)
        if prior!=policy:frappe.throw('同一患者批次跨医保版本或支付分类，须按实际服务依据分别核验，不能合并放行。')
        key=(scope,policy,v['stage']);entry=grouped.get(key)
        if entry is None:
            entry=grouped[key]=dict(value=v,intents=[],current=[],qualifications=[],routes=[],evidence_digest=digest(v['evidence']))
        elif digest(v['evidence'])!=entry['evidence_digest']:frappe.throw('同批核验期间原始患者来源发生变化，本批不能按不一致快照保存。')
        entry['intents'].append(v['intent']);entry['routes']+=v['routes'];entry['qualifications']+=v['qualifications']
        if v['facts']:entry['current']+=v['facts']['current']
        entries[digest(_identity(doc))]=entry
    for entry in grouped.values():
        v=entry['value']
        if len(entry['intents'])>1:
            v['intent']={**entry['intents'][0],'name':'batch:'+digest(entry['intents']),'batch':entry['intents']}
            if v['facts']:
                v['facts']['current']=entry['current'];v['result']=checked(evaluate,v['policy_content'],v['facts'])
            v['qualifications']=entry['qualifications'];v['routes']=entry['routes']
        entry['result']=dict(value=v,fingerprint=fingerprint(v))
    return {k:entry['result'] for k,entry in entries.items()}
