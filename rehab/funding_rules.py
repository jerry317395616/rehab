"""Explicit, versioned institutional routing; no invented insurance benefits."""
from rehab.insurance_rules import obj,day
from rehab.insurance_case_rules import payload,dates,select_version
from rehab.patient_portal_rules import text,digest

TYPES={'control':'Rehab Funding Control','binding':'Rehab Funding Binding','allocation':'Rehab Funding Allocation','enforcement':'Rehab Insurance Enforcement'}
CONTROLS=('control','enforcement')
EVENT='Rehab Funding Event'
ORDER_FIELDS=('name','company','patient','therapy_type','care_setting','inpatient_record','start_date','end_date')


def kind(value):
    if not isinstance(value,str) or value not in TYPES:raise ValueError('不支持此支付管控记录类型。')
    return value


def normalize(k,value):
    kind(k);v=payload(value)
    extra={'control':('title','mode','review_due_on'),'enforcement':('title','mode','review_due_on','history_scope'),'binding':('patient','rehab_order','insurance_case'),'allocation':('patient','treatment_task','coverage_link')}[k]
    obj(v,('schema','company','valid_from','valid_to','reference',*extra))
    if v['schema']!=('rehab-insurance-enforcement-v1' if k=='enforcement' else 'rehab-funding-'+k+'-v1'):raise ValueError('管控内容版本无效。')
    r=dict(schema=v['schema'],company=text(v['company'],'机构'),reference=text(v['reference'],'本次实际核对依据',2000),**dates(v,k in CONTROLS))
    for name in extra:
        if name=='review_due_on':continue
        r[name]=text(v[name],{'title':'机构管控版本名称','mode':'机构管控模式','patient':'患者','rehab_order':'原康复医嘱','insurance_case':'已核对本次资费分类','treatment_task':'已完成实际治疗任务','coverage_link':'已核对项目保障关联','history_scope':'实际历史覆盖范围'}[name],140)
    if k in CONTROLS and r['mode'] not in ('Required','Suspended'):raise ValueError('须明确强制核对或经审核暂停。')
    if k=='enforcement' and r['history_scope']!='LocalOnly':raise ValueError('HIS历史适配器尚未接通，目前只能明确选择本系统来源；不能虚报外部历史完整。')
    if k=='allocation' and r['valid_from']!=r['valid_to']:raise ValueError('已发生服务的分配须明确单一实际服务日。')
    return r


def family(k,v):return digest([k,v['company'],v.get('rehab_order') or v.get('treatment_task') or 'institution'])


def identity(k,v):return {x:v[x] for x in ('company',*({'control':(),'enforcement':(),'binding':('patient','rehab_order'),'allocation':('patient','treatment_task')}[k]))}


def order_snapshot(d):
    # Keep previously frozen snapshots byte-compatible for orders without an
    # outpatient encounter; new explicit associations become part of evidence.
    value={k:str(d.get(k)) if d.get(k) not in (None,'') else None for k in ORDER_FIELDS}
    if d.get('patient_encounter'):value['patient_encounter']=str(d.get('patient_encounter'))
    return value


def compatible(order,case):
    if (order['company'],order['patient'])!=(case['company'],case['patient']):raise ValueError('医嘱与本次资费分类的患者或机构不一致。')
    if case['episode_type']=='Inpatient Record':
        if order['care_setting'] not in ('Inpatient','Bedside') or order.get('inpatient_record')!=case['episode']:raise ValueError('医嘱与本次资费分类不是同一实际住院。')
    elif order['care_setting']!='Outpatient' or order.get('inpatient_record'):raise ValueError('不能把门诊资费分类用于住院或床旁医嘱。')
    elif order.get('patient_encounter') and order['patient_encounter']!=case['episode']:raise ValueError('医嘱与本次资费分类不是同一次门诊接诊。')


def in_period(value,on):
    if not day(value['valid_from'])<=day(str(on)[:10])<=day(value['valid_to']):raise ValueError('实际服务日不在已核对支付关联期间内。')


def selected(rows,on,clock,review=False,optional=False):
    prior=[r for r in rows if r['status'] in ('Verified','Withdrawn') and r.get('reviewed_at') and day(str(r['valid_from']))<=day(on)]
    if not prior and optional:return None
    return select_version(rows,on,clock,accepted='Verified',require_review=review)
