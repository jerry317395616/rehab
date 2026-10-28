"""Clinical abstraction rules; missing evidence never becomes a negative finding."""
from datetime import datetime
import json
import re
from rehab.knowledge_rules import text
from rehab.assessment_rules import digest

CASE='Rehab Quality Case'
EVENT='Rehab Quality Case Event'
CLASSIFICATIONS=dict(rehab='本次属于康复医学科收治',stroke='脑卒中',spinal='脊髓损伤',replacement='髋膝关节置换术后',spinal_bladder='脊髓损伤神经源性膀胱')
FACTS=dict(ivg='接受静脉输液',shoulder_pain='住院期间发生肩痛',shoulder_prevent='实施肩痛预防',urinary_infection='住院期间发生泌尿系感染',catheter='实施间歇性导尿',vte='发生静脉血栓栓塞症',vte_prevent='实施规范血栓预防')
TIMES=dict(vitals_stable='生命体征稳定时间',neuro_stable='神经功能缺损稳定时间',spinal_complete='专科处置完成时间',replacement_surgery='关节置换手术完成时间')
ASSESSMENTS=dict(adl='ADL评估',motor='运动功能评估',speech='言语评估',swallow='吞咽评估',spinal='神经平面及ASIA分级',joint='关节功能评估')
PURPOSES=('ADL','Motor','Speech','Swallow','SpinalLevel','ASIA','SpinalCombined','Joint')

def stamp(value):
    if not isinstance(value,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?',value):raise ValueError('发生时间须明确到秒，并使用医院时区。')
    result=datetime.fromisoformat(value)
    if result.tzinfo:raise ValueError('请使用医院时区时间，不混用带时区及无时区时间。')
    return str(result)

def shape(value,keys):
    if not isinstance(value,dict) or set(value)!=set(keys):raise ValueError('病例证据字段无效。')
    return value

def declaration(row,states):
    shape(row,('state','reference'))
    if row['state'] not in states:raise ValueError('证据状态无效。')
    return dict(state=row['state'],reference=text(row['reference'],'病例来源',2000,required=row['state']!='Unknown'))

def normalize(value):
    if isinstance(value,str):value=json.loads(value)
    shape(value,('schema','classification','facts','times','assessments','bindings','adl','first_intervention','note')+(('diagnosis_map',) if isinstance(value,dict) and value.get('schema') in ('rehab-quality-case-v4','rehab-quality-case-v5') else ()))
    if value['schema'] not in ('rehab-quality-case-v1','rehab-quality-case-v2','rehab-quality-case-v3','rehab-quality-case-v4','rehab-quality-case-v5'):raise ValueError('病例证据版本无效。')
    out=dict(schema=value['schema'],note=text(value['note'],'抽取范围与病例依据',4000))
    if value['schema'] in ('rehab-quality-case-v4','rehab-quality-case-v5'):out['diagnosis_map']=text(value['diagnosis_map'],'病种映射版本',140,required=False)
    for key,labels,states in (('classification',CLASSIFICATIONS,('Yes','No','Unknown')),('facts',FACTS,('Yes','No','Unknown')),('assessments',ASSESSMENTS,('Done','NotDone','Unknown'))):
        shape(value[key],labels);out[key]={k:declaration(row,states) for k,row in value[key].items()}
    if out['classification']['spinal_bladder']['state']=='Yes' and out['classification']['spinal']['state']=='No':raise ValueError('神经源性膀胱亚组不能与脊髓损伤判定矛盾。')
    shape(value['times'],TIMES);out['times']={}
    for key,row in value['times'].items():
        shape(row,('at','reference'));at=stamp(row['at']) if row['at'] else None
        out['times'][key]=dict(at=at,reference=text(row['reference'],'发生时间依据',2000,required=bool(at)))
    bindings=value['bindings']
    if not isinstance(bindings,list) or len(bindings)>16:raise ValueError('每份病例最多绑定16份评估证据。')
    out['bindings']=[];seen=set()
    for row in bindings:
        shape(row,('purpose','task','observed_at','reference')+(('scale_map',) if value['schema']=='rehab-quality-case-v5' else ()))
        if row['purpose'] not in PURPOSES or (row['purpose'],row['task']) in seen:raise ValueError('评估用途无效或绑定重复。')
        seen.add((row['purpose'],row['task']))
        out['bindings'].append(dict(purpose=row['purpose'],task=text(row['task'],'归档评估',140),observed_at=stamp(row['observed_at']),reference=text(row['reference'],'实际评估时间及量表适用性依据',2000)))
        if value['schema']=='rehab-quality-case-v5':out['bindings'][-1]['scale_map']=text(row['scale_map'],'量表映射版本',140,required=False)
    shape(value['adl'],('direction','minimum_change','reference'));adl=value['adl'];minimum=adl['minimum_change']
    if adl['direction'] not in ('Unknown','Higher','Lower') or (minimum is not None and (type(minimum) is not int or not 1<=minimum<=100000)):raise ValueError('ADL改善方向及最小变化量无效；不能默认临床阈值。')
    out['adl']=dict(direction=adl['direction'],minimum_change=minimum,reference=text(adl['reference'],'ADL改善判据来源',2000,required=adl['direction']!='Unknown' or minimum is not None))
    first=value['first_intervention']
    shape(first,('state','at','reference','therapy_session','assessment_task') if value['schema'] in ('rehab-quality-case-v3','rehab-quality-case-v4','rehab-quality-case-v5') else ('state','at','reference','therapy_session') if value['schema']=='rehab-quality-case-v2' else ('state','at','reference'))
    if first['state'] not in ('Recorded','NotDone','Unknown'):raise ValueError('首次康复诊疗状态无效。')
    at=stamp(first['at']) if first['at'] else None
    if (first['state']=='Recorded')!=bool(at):raise ValueError('仅已记录的首次康复诊疗须填写实际发生时间。')
    out['first_intervention']=dict(state=first['state'],at=at,reference=text(first['reference'],'全院首次康复诊疗核对依据',2000,required=first['state']!='Unknown'))
    if value['schema'] in ('rehab-quality-case-v2','rehab-quality-case-v3','rehab-quality-case-v4','rehab-quality-case-v5'):
        session=text(first['therapy_session'],'治疗来源编号',140,required=False)
        if session and first['state']!='Recorded':raise ValueError('仅已记录的首次诊疗可绑定治疗来源。')
        out['first_intervention']['therapy_session']=session
        if value['schema'] in ('rehab-quality-case-v3','rehab-quality-case-v4','rehab-quality-case-v5'):
            assessment=text(first['assessment_task'],'评估来源编号',140,required=False)
            if assessment and (first['state']!='Recorded' or session):raise ValueError('首次诊疗只能绑定一项已记录的治疗或评估来源。')
            out['first_intervention']['assessment_task']=assessment
    return out

def result(value,sources):
    """Return tri-state per-case operands. None means unresolved, including no ADL pair."""
    c={k:None if r['state']=='Unknown' else r['state']=='Yes' for k,r in value['classification'].items()}
    data={**c,**{k:None if r['state']=='Unknown' else r['state']=='Yes' for k,r in value['facts'].items()}}
    by={k:[] for k in PURPOSES}
    for b in value['bindings']:by[b['purpose']].append((b,sources[b['task']]))
    required={'motor':('Motor',),'speech':('Speech',),'swallow':('Swallow',),'joint':('Joint',)}
    for key,purposes in required.items():
        state=value['assessments'][key]['state'];present=any(by[p] for p in purposes)
        if state=='Done' and not present:raise ValueError(ASSESSMENTS[key]+'已完成但未绑定归档来源。')
        if state=='NotDone' and present:raise ValueError('未进行评估与实际绑定的完成证据矛盾。')
        data['eval_'+key]=True if present else False if state=='NotDone' else None
    spinal=bool(by['SpinalCombined'] or by['SpinalLevel'] and by['ASIA']);state=value['assessments']['spinal']['state']
    if state=='Done' and not spinal:raise ValueError('神经评定须证明神经损伤平面及ASIA分级均完成。')
    if state=='NotDone' and any(by[p] for p in ('SpinalCombined','SpinalLevel','ASIA')):raise ValueError('神经评估完成来源与未进行声明矛盾。')
    data['eval_spinal']=True if spinal else False if state=='NotDone' else None
    data['adl_improved']=None
    if by['ADL']:
        initial=[x for x in by['ADL'] if x[1]['stage']=='Initial'];final=[x for x in by['ADL'] if x[1]['stage']=='Final']
        if len(initial)>1 or len(final)>1:raise ValueError('每份病例只能明确绑定一份初期和一份末期ADL评估。')
        if initial and final:
            a,b=initial[0],final[0]
            if a[1]['template_digest']!=b[1]['template_digest'] or a[1]['template']!=b[1]['template']:raise ValueError('ADL比较须使用同一固定量表版本。')
            if a[0]['observed_at']>=b[0]['observed_at']:raise ValueError('末期实际评估必须晚于初期。')
            rule=value['adl']
            if rule['direction']!='Unknown' and rule['minimum_change'] is not None:
                delta=b[1]['score']-a[1]['score'];data['adl_improved']=(delta if rule['direction']=='Higher' else -delta)>=rule['minimum_change']
    if value['assessments']['adl']['state']=='NotDone' and by['ADL']:raise ValueError('未进行ADL评估与归档绑定矛盾。')
    if value['assessments']['adl']['state']=='Done' and data['adl_improved'] is None:raise ValueError('ADL须绑定初末期同版评估并明确有来源的改善判据。')
    first=value['first_intervention'];intervention=datetime.fromisoformat(first['at']) if first['at'] else None
    for key,clocks,hours in (('stroke',('vitals_stable','neuro_stable'),48),('spinal',('spinal_complete',),48),('replacement',('replacement_surgery',),24)):
        times=[value['times'][k]['at'] for k in clocks];early=None
        if first['state']=='NotDone':early=False
        elif intervention and all(times):
            baseline=max(datetime.fromisoformat(t) for t in times);early=0<=(intervention-baseline).total_seconds()<=hours*3600
        data['early_'+key]=early
    return data

OPERAND_SPECS={
  'inpatients':('rehab',),'stroke_hospital':('stroke',),'spinal_hospital':('spinal',),'replacement_hospital':('replacement',),
  'stroke':('rehab','stroke'),'spinal':('rehab','spinal'),'replacement':('rehab','replacement'),'spinal_bladder':('rehab','spinal','spinal_bladder'),
  'early_stroke':('stroke','early_stroke'),'early_spinal':('spinal','early_spinal'),'early_replacement':('replacement','early_replacement'),
  'adl_all':('rehab','adl_improved'),'adl_stroke':('rehab','stroke','adl_improved'),'adl_spinal':('rehab','spinal','adl_improved'),
  **{'eval_'+k:('rehab','stroke' if k in ('motor','speech','swallow') else 'spinal' if k=='spinal' else 'replacement','eval_'+k) for k in ('motor','speech','swallow','spinal','joint')},
  **{k:('rehab',*({'shoulder_pain':('stroke',),'shoulder_prevent':('stroke',),'urinary_infection':('spinal',),'catheter':('spinal','spinal_bladder')}.get(k,())),k) for k in FACTS}}


def episode_operand(row,keys):
    vals=[row.get('values',{}).get(k) for k in keys]
    return False if False in vals else None if None in vals else True


def population_summary(rows):
    """One unit per patient; repeated episodes use OR with Unknown propagated."""
    from rehab.quality_catalog import VARIABLES
    out={k:dict(value=None,confirmed=0,unknown=None) for k in VARIABLES}
    for name,keys in OPERAND_SPECS.items():
        people={}
        for row in rows:
            people.setdefault(row['patient'],[]).append(episode_operand(row,keys))
        known=unknown=0
        for values in people.values():
            if True in values:known+=1
            elif None in values:unknown+=1
        out[name]=dict(value=None if unknown else known,confirmed=known,unknown=unknown)
    return dict(variables=out,patients=len({r['patient'] for r in rows}),admissions=len(rows),digest=digest(rows))

def preview_summary(rows):
    summary=population_summary(rows);summary['hospital_scope_verified']=False
    # An interactive user-scoped query cannot establish whole-hospital import
    # coverage. Keep scoped confirmed/missing counts without promoting these
    # six operands to complete national early-intervention figures.
    for key in ('stroke_hospital','spinal_hospital','replacement_hospital','early_stroke','early_spinal','early_replacement'):
        summary['variables'][key]['value']=None;summary['variables'][key]['scope_unknown']=True
    return summary
