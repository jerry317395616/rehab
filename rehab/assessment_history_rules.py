"""Actual assessment chronology, explicit episodes and reproducible clinical facts."""
from datetime import datetime
from collections import Counter
import re
from rehab.assessment_rules import advanced_rules,digest,integer,snapshot_from_task,STAGES
from rehab.assessment_profile_rules import frozen_snapshot
from rehab.assessment_runtime import checked_result
from rehab.patient_portal_rules import assessment_episode

def stamp(value,label,blank=False):
    if value in (None,'') and blank:return None
    try:
        if not isinstance(value,datetime) and not re.fullmatch(r'\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?',str(value)):raise ValueError()
        result=value if isinstance(value,datetime) else datetime.fromisoformat(str(value))
        if result.tzinfo is not None:raise ValueError()
    except (ValueError,TypeError):raise ValueError(label+'须为医院时区的实际时间。') from None
    return result

def context(task,native=None):
    value=assessment_episode(task)
    if value['kind']=='Unlinked':return value
    key=value['inpatient_record'] or value['patient_encounter']
    if not native or native.get('name')!=key or native.get('patient')!=task.get('patient') or native.get('company')!=task.get('company') or native.get('docstatus')==2:
        raise ValueError('评估关联就诊与原生患者、机构或有效状态不一致。')
    return value

def actual_time(task,native,now,*,verify_reassessment=None):
    actual=stamp(task.get('assessed_at'),'实际评估时间',True)
    submitted=stamp(task.get('submitted_at'),'归档时间',True)
    if submitted and submitted>now:raise ValueError('归档时间晚于当前医院时间，请核对来源。')
    if not actual:return None
    if actual>now or submitted and actual>submitted:raise ValueError('实际评估时间不能晚于归档或当前医院时间。')
    if task.get('inpatient_record'):
        start=stamp(native.get('admitted_datetime'),'本次实际入院时间')
        end=stamp(native.get('discharge_datetime'),'本次实际出院时间',True)
        if actual<start or end and actual>end or native.get('status')=='Discharged' and not end:raise ValueError('实际评估时间超出可核验的本次住院期间。')
    elif task.get('patient_encounter'):
        if not native.get('encounter_date') or str(actual.date())!=str(native.get('encounter_date'))[:10]:
            if not verify_reassessment or not verify_reassessment(task,native,actual):
                raise ValueError('实际评估时间须属于本次门诊接诊日期或已核验的复评疗程。')
    return str(actual)

def record(task,native,now,complete=True,*,verify_reassessment=None):
    if complete and (task.get('status')!='Completed' or task.get('docstatus')!=1 or not task.get('submitted_at') or not task.get('submitted_by')):
        raise ValueError('历史评估及报告只能使用已实际归档的记录。')
    if task.get('stage') not in STAGES:raise ValueError('评估阶段无效。')
    episode=context(task,native);actual=actual_time(task,native,now,verify_reassessment=verify_reassessment)
    snapshot=frozen_snapshot(snapshot_from_task(task))
    answers=[dict(idx=r.get('idx'),answered=r.get('answered'),score=r.get('score') if r.get('answered') else None) for r in task.get('responses') or []]
    ordered,total,details=checked_result(task,answers,complete=task.get('docstatus')==1 if advanced_rules(snapshot) is not None else complete,snapshot=snapshot)
    stored=task.get('total_score')
    if digest(snapshot)!=task.get('template_digest') or (total!=stored if details else total!=integer(stored,'归档总分')):
        raise ValueError('评估量表版本、项目评分或总分与归档摘要不一致。')
    selected=[]
    for index,(item,answer) in enumerate(zip(snapshot['parameters'],ordered)):
        row=dict(idx=item['idx'],parameter=item['parameter'],description=item['description'],minimum_score=item['minimum_score'],maximum_score=item['maximum_score'],score=answer['score'],answered=answer['answered'])
        row['score_kind']='Choices' if item.get('allowed_scores') else 'Range'
        if item.get('allowed_scores'):row['allowed_values']=[o['score'] for o in item['allowed_scores']]
        if answer['answered'] and item.get('allowed_scores'):row['selected_label']=next(o['label'] for o in item['allowed_scores'] if o['score']==answer['score'])
        if details:
            trace=details['trace'][index]
            row.update(answer_state=trace['state'], transformed_score=trace['transformed'], weighted_score=trace['weighted'])
        selected.append(row)
    value=dict(name=task.get('name'),company=task.get('company'),template=task.get('template_name_snapshot') or task.get('assessment_template'),template_digest=task.get('template_digest'),stage=task.get('stage'),assessed_at=actual,submitted_at=str(task.get('submitted_at') or ''),submitted_by=task.get('submitted_by'),total_score=total,episode=episode,scores=[r['score'] for r in ordered],responses=selected,conclusion=task.get('conclusion') or '',recommendations=task.get('recommendations') or '')
    # Record digest is independent of names, live episode dates and output clocks.
    value['record_digest']=digest(dict(snapshot=snapshot,answers=ordered,stage=value['stage'],episode=episode,assessed_at=actual,submitted_at=value['submitted_at'],submitted_by=value['submitted_by'],conclusion=value['conclusion'],recommendations=value['recommendations']))
    if snapshot.get('scoring_profile'):
        scoring=snapshot['scoring_profile'];value['scoring_rule']=dict(name=scoring['definition'],version=scoring['version'],title=scoring['content']['title'])
    if details:
        value['rule_result']={key: val for key,val in details.items() if key!='trace'}
        value['record_digest']=digest([value['record_digest'],task.get('rule_context_json'),details])
    return value,snapshot

def chronological(records):
    return sorted(records,key=lambda r:(not bool(r['assessed_at']),r['assessed_at'] or '',r['submitted_at'],r['name']))

def comparison_key(row):
    e=row['episode'];return (row['company'],row['template_digest'],e['kind'],e['inpatient_record'],e['patient_encounter']) if e['kind']!='Unlinked' and row.get('assessed_at') else None

def previous(records,metric=0):
    """Never compare different visits, missing times, or simultaneous observations."""
    if type(metric) is not int or metric<0:raise ValueError('对比项目无效。')
    if any(metric>len(r['scores']) for r in records):raise ValueError('对比项目超出冻结量表范围。')
    counts=Counter((comparison_key(r),r.get('assessed_at')) for r in records if comparison_key(r))
    result={};by_episode={}
    for row in chronological(records):
        key=comparison_key(row)
        if not key:continue
        if counts[key,row['assessed_at']]>1:
            by_episode.pop(key,None);continue
        prior=by_episode.get(key)
        if prior and row['assessed_at']>prior['assessed_at']:
            a=row['total_score'] if metric==0 else row['scores'][metric-1]
            b=prior['total_score'] if metric==0 else prior['scores'][metric-1]
            if a is not None and b is not None:
                result[row['name']]=dict(name=prior['name'],difference=a-b)
        by_episode[key]=row
    return result


def approved_comparisons(records, definitions):
    """Convert only an explicit earlier version, in the same known episode."""
    from decimal import Decimal
    from rehab.assessment_advanced import rounding, serial

    result = {}
    last = {}
    episode = lambda row, key: (row['company'], *key[2:])
    counts = Counter((episode(row, comparison_key(row)), row['assessed_at']) for row in records if comparison_key(row))
    for row in chronological(records):
        key = comparison_key(row)
        if not key:
            continue
        identifier = episode(row, key)
        if counts[identifier, row['assessed_at']] > 1:
            last.pop(identifier, None)
            continue
        prior = last.get(identifier)
        last[identifier] = row
        if not prior or prior['template_digest'] == row['template_digest']:
            continue
        rules = advanced_rules(definitions[row['template_digest']])
        version = (prior.get('scoring_rule') or {}).get('version')
        if not rules or not version:
            continue
        conversion = next((entry for entry in rules['comparisons'] if entry['version']==version), None)
        if conversion:
            exact = Decimal(prior['total_score'])*Decimal(conversion['factor'])+Decimal(conversion['offset'])
            aligned = int(rounding(exact, 0, rules['rounding']))
            result[row['name']] = dict(name=prior['name'], from_version=version,
                                       to_version=row['scoring_rule']['version'], mapped_prior=aligned,
                                       mapped_exact=serial(exact), difference=row['total_score']-aligned,
                                       reference=conversion['reference'])
    return result

def episode_filters(source,scope):
    if scope not in ('episode','patient'):raise ValueError('历史比较范围无效。')
    if scope=='patient':return {}
    e=assessment_episode(source)
    if e['kind']=='Unlinked':return {'name':source.get('name')}
    return {key:e[key] or ['is','not set'] for key in ('inpatient_record','patient_encounter')}
