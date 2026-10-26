"""Permission-complete native funding sources. No payer-network assumptions."""
import json
import frappe
from frappe.utils import today
from rehab.assessment_api import _visible_link
from rehab.protocol_permissions import fields_allowed
from rehab.protocol_api import checked
from rehab.insurance_rules import POLICY,normalize_policy,day
from rehab.insurance_case_rules import SCOPE,CASE,select_version,normalize_scope,normalize_case,digest
from rehab.insurance_sources import native,own_fields,policy_sources,deny
from rehab.patient_portal_rules import text
from rehab.insurance_current import read_doc,read_all,read_list,source_visible,remember,remember_selection

FIELDS={
 'Patient':{'name'},
 'Patient Insurance Policy':{'name','patient','insurance_payor','insurance_plan','policy_expiry_date','docstatus'},
 'Insurance Payor Eligibility Plan':{'name','insurance_payor','is_active'},
 'Insurance Payor Contract':{'name','company','insurance_payor','docstatus','is_active','start_date','end_date'},
 'Inpatient Record':{'name','patient','company','medical_department','admitted_datetime','discharge_datetime','status','docstatus','insurance_policy','insurance_payor'},
 'Patient Appointment':{'name','patient','company','inpatient_record','appointment_date','status','docstatus','insurance_policy','insurance_payor'},
 'Patient Encounter':{'name','patient','company','inpatient_record','encounter_date','status','docstatus','insurance_policy','insurance_payor'},
}
SCOPE_FIELDS={'name','company','status','family','version','title','valid_from','valid_to','review_due_on','reviewed_at','content_json','content_digest','source_json','source_digest'}
POLICY_FIELDS={'name','family','version','company','payor','jurisdiction','valid_from','valid_to','review_due_on','reviewed_at','status','content_json','content_digest','source_digest'}


def read_native(dt,name,user=None):
    user=user or frappe.session.user;name=checked(text,name,'原生医保来源编号')
    if dt not in FIELDS or not fields_allowed(dt,FIELDS[dt],user) or not source_visible(dt,name,user):deny()
    d=read_doc(dt,name)
    return remember(dt,{k:str(d.get(k)) if d.get(k) is not None else None for k in sorted(FIELDS[dt])})


def complete_native(dt,filters,user=None,limit=1000):
    """Global coverage proof is internal; hidden rows are never reported as zero."""
    user=user or frappe.session.user
    if dt not in FIELDS or not fields_allowed(dt,FIELDS[dt],user):deny()
    all_names=read_all(dt,filters=filters,pluck='name',limit_page_length=limit+1)
    if len(all_names)>limit:frappe.throw('所需原生资料超出在线完整核对上限，须完成后台核对，不能截断后放行。')
    visible=read_list(dt,filters=filters,fields=['name'],user=user,limit_page_length=limit+1)
    if set(all_names)!={r.name for r in visible}:deny('所需原生医保资料的当前读取范围不完整，不能按无记录处理。')
    if dt=='Patient Insurance Policy' and filters.get('docstatus')==1:
        from rehab.insurance_current import remember_policy_set
        remember_policy_set(filters['patient'],all_names)
    return [read_native(dt,n,user) for n in sorted(all_names)]


def anchor(name,company,payor,jurisdiction,user=None):
    user=user or frappe.session.user
    if not own_fields(POLICY,{'name','family','company','payor','jurisdiction'},user):deny()
    d=read_doc(POLICY,name)
    native('Company',d.company,user);native('Insurance Payor',d.payor,user)
    if (d.company,d.payor,d.jurisdiction)!=(company,payor,jurisdiction):frappe.throw('目录系列与机构、支付方或统筹地区不一致。')
    return dict(name=d.name,family=d.family,company=d.company,payor=d.payor,jurisdiction=d.jurisdiction)


def directory(binding,company,service_on,user=None):
    user=user or frappe.session.user;a=anchor(binding['policy_anchor'],company,binding['payor'],binding['jurisdiction'],user)
    if not own_fields(POLICY,POLICY_FIELDS,user):deny()
    rows=read_all(POLICY,filters={'family':a['family']},fields=['name','version','status','valid_from','valid_to','review_due_on','reviewed_at'],limit_page_length=0)
    selected=checked(select_version,rows,service_on,today(),require_review=True)
    d=read_doc(POLICY,selected['name']);value=checked(normalize_policy,d.content_json)
    if (d.company,d.payor,d.jurisdiction)!=(company,binding['payor'],binding['jurisdiction']) or (value['company'],value['payor'],value['jurisdiction'])!=(d.company,d.payor,d.jurisdiction) or digest(value)!=d.content_digest:frappe.throw('当前医保目录系列范围或冻结内容不一致。')
    snapshot=policy_sources(value,user,True)
    if digest(snapshot)!=d.source_digest:frappe.throw('实际适用医保目录的原生编码或收费来源已变化，须复核。')
    remember_selection(POLICY,d);return d


def scope_sources(value,user=None,active=False):
    user=user or frappe.session.user;company=native('Company',value['company'],user);bindings=[]
    for row in value['bindings']:
        payor=native('Insurance Payor',row['payor'],user)
        if active and payor['disabled']=='1':frappe.throw('机构适用配置的原生支付方已停用。')
        a=anchor(row['policy_anchor'],value['company'],row['payor'],row['jurisdiction'],user)
        if active:directory(row,value['company'],value['valid_from'],user)
        bindings.append(dict(payor=payor,anchor=a))
    return dict(company=company,bindings=bindings)


def get_scope(name,company,user=None):
    user=user or frappe.session.user
    if not own_fields(SCOPE,SCOPE_FIELDS,user):deny()
    d=read_doc(SCOPE,name)
    if d.company!=company:frappe.throw('资费分类与机构适用配置不一致。')
    native('Company',d.company,user);value=checked(normalize_scope,d.content_json)
    if value['company']!=company or digest(value)!=d.content_digest:frappe.throw('机构适用配置摘要不一致。')
    return d,value


def episode(value,user=None,active=False,service_on=None):
    user=user or frappe.session.user;dt=value['episode_type'];d=read_native(dt,value['episode'],user)
    read_native('Patient',d['patient'],user);native('Company',d['company'],user)
    if (d['patient'],d['company'])!=(value['patient'],value['company']):frappe.throw('原生就诊来源与所选患者或机构不一致。')
    if dt=='Inpatient Record':
        if d['medical_department']:native('Medical Department',d['medical_department'],user)
        start=str(d['admitted_datetime'] or '')[:10]
        if active and (d['status'] not in ('Admitted','Discharge Scheduled','Discharged') or not start):frappe.throw('须绑定已经实际入院且未取消的原生住院记录。')
        if start and day(value['valid_from'])<day(start):frappe.throw('本次资费分类适用开始日期不能早于实际入院。')
        if service_on and (not start or day(service_on)<day(start) or d['discharge_datetime'] and day(service_on)>day(d['discharge_datetime'][:10])):frappe.throw('服务日期不在本次实际住院期间。')
    else:
        start=d['appointment_date' if dt=='Patient Appointment' else 'encounter_date']
        if d['inpatient_record']:frappe.throw('住院关联的预约或接诊不能作为独立门诊分类，请绑定实际住院记录。')
        if active and (d['status'] in ('Cancelled','No Show') or not start):frappe.throw('原生门诊来源已取消、未到诊或缺少明确日期。')
        if start and day(value['valid_from'])<day(start):frappe.throw('资费分类适用开始日期不能早于原生门诊日期。')
    if active and d['docstatus']=='2':frappe.throw('原生就诊记录已作废。')
    # Discharge/status can advance through ordinary care. They are checked live
    # at service time; a normal discharge does not rewrite the funding decision.
    identity=dict(doctype=dt,name=d['name'],patient=d['patient'],company=d['company'],started_on=start)
    return d,identity


def current_scope(company,service_on,user=None):
    user=user or frappe.session.user
    if not own_fields(SCOPE,SCOPE_FIELDS,user):deny()
    native('Company',company,user)
    rows=read_all(SCOPE,filters={'company':company},fields=['name','version','status','valid_from','valid_to','review_due_on','reviewed_at'],limit_page_length=0)
    row=checked(select_version,rows,service_on,today(),require_review=True)
    d,value=get_scope(row['name'],company,user);remember_selection(SCOPE,d);return d,value


def case_sources(value,user=None,active=False,service_on=None):
    user=user or frappe.session.user
    company=native('Company',value['company'],user);patient=read_native('Patient',value['patient'],user)
    original,identity=episode(value,user,active,service_on);scope,config=get_scope(value['scope'],value['company'],user)
    if day(value['valid_from'])<day(config['valid_from']) or day(value['valid_to'])>day(config['valid_to']):frappe.throw('资费分类期间超出所选机构适用配置的期间。')
    if active:
        selected,_=current_scope(value['company'],service_on or value['valid_from'],user)
        if scope.status!='Published' or selected.name!=scope.name:frappe.throw('所选机构配置不是该服务日期的最新已审核版本。')
    snapshot=dict(company=company,patient=patient,episode=identity,scope=dict(name=scope.name,company=scope.company,content_digest=scope.content_digest))
    if value['mode']=='Self Pay':
        if original['insurance_policy'] or original['insurance_payor']:frappe.throw('原生就诊已有关联医保支付依据，不能用自费分类覆盖。')
        policies=complete_native('Patient Insurance Policy',{'patient':value['patient'],'docstatus':1},user)
        relevant=[r for r in policies if not r['policy_expiry_date'] or day(r['policy_expiry_date'])>=day(value['valid_from'])]
        snapshot['self_pay_policies']=relevant
        if active and relevant:frappe.throw('原生患者已有未过期或有效期不明确的已提交保单，须先核对实际医保适用关系。')
        return snapshot
    p=read_native('Patient Insurance Policy',value['insurance_policy'],user)
    if p['patient']!=value['patient']:frappe.throw('原生患者保单不属于本次患者。')
    payor=native('Insurance Payor',p['insurance_payor'],user)
    if original['insurance_policy'] and original['insurance_policy']!=p['name'] or original['insurance_payor'] and original['insurance_payor']!=payor['name']:frappe.throw('原生就诊的医保支付依据与本次分类矛盾。')
    contract=read_native('Insurance Payor Contract',value['contract'],user)
    if (contract['company'],contract['insurance_payor'])!=(value['company'],payor['name']):frappe.throw('原生合同的机构或支付方不一致。')
    bindings=[b for b in config['bindings'] if b['payor']==payor['name'] and b['jurisdiction']==value['jurisdiction']]
    if len(bindings)!=1:frappe.throw('机构适用配置未明确该支付方和统筹地区的目录系列。')
    a=anchor(bindings[0]['policy_anchor'],value['company'],payor['name'],value['jurisdiction'],user)
    snapshot.update(policy=p,payor=payor,contract=contract,directory=a)
    if p['insurance_plan']:
        plan=read_native('Insurance Payor Eligibility Plan',p['insurance_plan'],user)
        if plan['insurance_payor']!=payor['name'] or active and plan['is_active']!='1':frappe.throw('原生保障计划的支付方或启用状态不一致。')
        snapshot['plan']=plan
    if active:
        if p['docstatus']!='1' or payor['disabled']=='1':frappe.throw('须使用已提交的有效保单及启用的原生支付方。')
        # Native policy.date is not declared as a verified benefit start.
        # The hospital explicitly attests this case's benefit interval.
        if not p['policy_expiry_date'] or day(value['valid_to'])>day(p['policy_expiry_date']):frappe.throw('分类期间超出原生保单有效期或有效期不明确。')
        if contract['docstatus']!='1' or contract['is_active']!='1' or not contract['start_date'] or not contract['end_date'] or day(value['valid_from'])<day(contract['start_date']) or day(value['valid_to'])>day(contract['end_date']):frappe.throw('须核对已提交、启用且覆盖本次期间的原生支付方合同。')
        directory(bindings[0],value['company'],service_on or value['valid_from'],user)
    return snapshot


def resolve_case(company,patient,episode_type,episode_name,service_on,user=None):
    """Financial-source preview only; no clinical execution or billing authority."""
    from rehab.insurance_case_rules import episode_key
    user=user or frappe.session.user
    service_on=str(checked(day,service_on))
    if episode_type not in ('Inpatient Record','Patient Appointment','Patient Encounter'):frappe.throw('不支持此原生就诊类型。')
    native('Company',company,user);read_native('Patient',patient,user)
    # Authorize the requested episode before looking up a classification. A
    # guessed hidden episode must not reveal whether a funding record exists.
    parent=read_native(episode_type,episode_name,user)
    if (parent['company'],parent['patient'])!=(company,patient):deny('所选原生就诊不属于本次患者及机构。')
    required={'name','company','patient','episode_type','episode','mode','scope','family','version','status','valid_from','valid_to','reviewed_at','content_json','content_digest','source_digest'}
    if not own_fields(CASE,required,user):deny()
    family=episode_key(dict(company=company,patient=patient,episode_type=episode_type,episode=episode_name))
    rows=read_all(CASE,filters={'family':family},fields=['name','version','status','valid_from','valid_to','reviewed_at'],limit_page_length=0)
    selected=checked(select_version,rows,service_on,today(),accepted='Verified')
    d=read_doc(CASE,selected['name']);value=checked(normalize_case,d.content_json)
    if d.family!=family or episode_key(value)!=family or digest(value)!=d.content_digest:frappe.throw('本次资费分类系列或冻结摘要不一致。')
    snapshot=case_sources(value,user,True,service_on)
    if digest(snapshot)!=d.source_digest:frappe.throw('本次资费分类的原生来源已变化，须以新版本复核。')
    policy=None
    if value['mode']=='Insured':
        _,config=get_scope(value['scope'],company,user)
        binding=next(b for b in config['bindings'] if b['payor']==snapshot['payor']['name'] and b['jurisdiction']==value['jurisdiction'])
        policy=directory(binding,company,service_on,user)
    remember_selection(CASE,d);return d,policy
