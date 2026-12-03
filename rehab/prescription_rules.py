"""Signed, explicit rehabilitation constraints. Never infer a dose from prose."""
import json,re
from datetime import date,datetime,timedelta
from rehab.assessment_rules import integer,validate_note
from rehab.role_catalog import TREATMENT_EXECUTION_ROLES

SCHEMA='rehab-prescription-v1'
SPECIALTY_SCHEMA='rehab-prescription-v2'

class FrequencyViolation(ValueError):
    pass


def specialty(value):
    fields = {'points': ('point', 'side'), 'device_modes': ('resource', 'mode'),
              'vr_scenes': ('scene', 'difficulty')}
    if not isinstance(value, dict) or set(value) != set(fields):
        raise ValueError('专科处方范围格式无效。')
    result = {}
    for kind, keys in fields.items():
        rows = value[kind]
        if not isinstance(rows, list) or len(rows) > 100:
            raise ValueError('专科处方条目数量无效。')
        items = []
        for row in rows:
            if not isinstance(row, dict) or set(row) != set(keys):
                raise ValueError('专科处方条目不完整。')
            pair = tuple(validate_note(row[key], '专科处方条目', required=True, maximum=140) for key in keys)
            if kind == 'points' and pair[1] not in ('Left', 'Right', 'Midline'):
                raise ValueError('穴位侧别无效。')
            if pair in items:
                raise ValueError('专科处方不能包含重复条目。')
            items.append(pair)
        result[kind] = [dict(zip(keys, pair)) for pair in sorted(items)]
    return result


def execution_schema_error(order):
    from rehab.state import STRUCTURED_CONTENT_SCHEMAS
    if order.get('content_schema') not in STRUCTURED_CONTENT_SCHEMAS:
        return '历史医嘱未签署结构化治疗规则；新增治疗及收费前须重新开立医嘱并完成临床确认和签章。'
    return None


def bounded(value,label,low,high):
    result=integer(value,label)
    if not low<=result<=high:raise ValueError(f'{label}须在 {low} 至 {high} 之间。')
    return result


def duration_limits(planned, minimum, maximum):
    low = bounded(minimum, '单次最短分钟', 1, 720)
    high = bounded(maximum, '单次最长分钟', 1, 720)
    if high < low:
        raise ValueError('单次最长时长不能小于最短时长。')
    result = dict(duration_min=low, duration_max=high)
    if planned is not None:
        result['planned_duration'] = bounded(planned, '单次预约分钟', low, high)
    return result


def project_duration(planned, minimum, maximum):
    planned = bounded(planned, '项目默认时长', 1, 720)
    if not minimum and not maximum:
        minimum = maximum = planned
    return duration_limits(planned, minimum, maximum)


def saved_duration(prescription):
    if not prescription:
        return None
    if 'planned_duration' in prescription:
        return prescription['planned_duration']
    if prescription['duration_min'] == prescription['duration_max']:
        return prescription['duration_min']
    return None


def normalize(value):
    if isinstance(value,str):
        if len(value)>60000:raise ValueError('结构化医嘱内容过大。')
        try:value=json.loads(value)
        except ValueError:raise ValueError('结构化医嘱不是有效 JSON。') from None
    allowed={'schema','duration_min','duration_max','period_kind','period_days','period_limit','gap_minutes','weekdays','equipment','risk'}
    if not isinstance(value, dict) or value.get('schema') not in (SCHEMA, SPECIALTY_SCHEMA):
        raise ValueError('请完整填写本版本结构化治疗规则。')
    version = value['schema']
    if version == SPECIALTY_SCHEMA:
        allowed.add('specialty')
    if 'planned_duration' in value:
        allowed.add('planned_duration')
    if 'execution_role' in value:
        if value['execution_role'] not in TREATMENT_EXECUTION_ROLES:
            raise ValueError('结构化医嘱的执行岗位无效。')
        allowed.add('execution_role')
    if set(value) != allowed:
        raise ValueError('请完整填写本版本结构化治疗规则。')
    result={key:bounded(value.get(key),label,low,high) for key,label,low,high in (
        ('period_days','频次周期天数',1,366),('period_limit','每周期次数上限',1,10000),('gap_minutes','相邻治疗结束后最少间隔分钟',0,527040))}
    if 'planned_duration' in value and value['planned_duration'] is None:
        raise ValueError('请填写单次预约时长。')
    result.update(duration_limits(value.get('planned_duration'),value['duration_min'],value['duration_max']))
    if value['period_kind'] not in ('Calendar','Rolling'):raise ValueError('请选择固定日历周期或滚动时间窗。')
    days=value['weekdays']
    if not isinstance(days,list) or not 1<=len(days)<=7:raise ValueError('请选择允许治疗的星期。')
    days=sorted({bounded(day,'星期编码',0,6) for day in days})
    if value['equipment'] not in ('Required','Optional'):raise ValueError('请明确治疗是否必须使用设备。')
    risk=value['risk'];keys={'disposition','assessed_at','checks','precautions'}
    if not isinstance(risk,dict) or set(risk)!=keys or risk['disposition'] not in ('Clear','Precautions','Do Not Treat'):
        raise ValueError('临床风险核对结论无效。')
    try:assessed=datetime.fromisoformat(risk['assessed_at'])
    except (ValueError,TypeError):raise ValueError('请填写临床风险核对时间。') from None
    if assessed.tzinfo:raise ValueError('风险核对时间须使用站点本地时间。')
    if not isinstance(risk['checks'],list) or not 1<=len(risk['checks'])<=40:raise ValueError('请填写 1 至 40 项临床适应证、禁忌或注意事项核对。')
    checks=[];seen=set()
    for row in risk['checks']:
        if not isinstance(row,dict) or set(row)!={'key','label','result','finding'}:raise ValueError('风险核对条目格式无效。')
        key=row['key']
        if not isinstance(key,str) or not re.fullmatch('[a-z][a-z0-9_]{0,39}',key) or key in seen:raise ValueError('风险条目标识须唯一且有效。')
        seen.add(key)
        if row['result'] not in ('Clear','Precaution','Contraindicated','Unknown'):raise ValueError('风险核对条目结论无效。')
        checks.append({'key':key,'label':validate_note(row['label'],'风险项目',required=True,maximum=200),
            'result':row['result'],'finding':validate_note(row['finding'],'核对发现',required=row['result']!='Clear',maximum=1000)})
    precautions=validate_note(risk['precautions'],'注意及处置方案',required=risk['disposition']=='Precautions' or any(r['result']=='Precaution' for r in checks),maximum=4000)
    if any(r['result'] in ('Contraindicated','Unknown') for r in checks) and risk['disposition']!='Do Not Treat':
        raise ValueError('存在禁忌或未核实风险时，结论必须为暂不治疗。')
    if any(r['result']=='Precaution' for r in checks) and risk['disposition']=='Clear':raise ValueError('存在需注意事项时不能标记为无风险。')
    return {'schema':version,**result,'period_kind':value['period_kind'],'weekdays':days,'equipment':value['equipment'],
        **({'execution_role': value['execution_role']} if 'execution_role' in value else {}),
        **({'specialty': specialty(value['specialty'])} if version == SPECIALTY_SCHEMA else {}),
        'risk':{'disposition':risk['disposition'],'assessed_at':str(assessed),'checks':checks,'precautions':precautions}}


def canonical(value):return json.dumps(normalize(value),ensure_ascii=False,sort_keys=True,separators=(',',':'))


def safety_error(value,at=None):
    if value['risk']['disposition']=='Do Not Treat':return '医嘱记录了禁忌或未核实风险，不能提交治疗流程、排程、执行或计费。'
    if at and datetime.fromisoformat(value['risk']['assessed_at'])>at:return '风险核对时间不能晚于当前时间。'
    return None


def interval_error(value,start,end,equipment=True):
    duration=(end-start).total_seconds()/60
    if not value['duration_min']<=duration<=value['duration_max']:return '治疗时长不符合已签署的结构化医嘱范围。'
    if start.date()!=end.date() or start.weekday() not in value['weekdays']:return '治疗日期或星期不符合已签署的结构化医嘱。'
    if value['equipment']=='Required' and not equipment:return '此结构化医嘱明确要求使用设备。'
    if datetime.fromisoformat(value['risk']['assessed_at'])>start:return '治疗时间不能早于医嘱风险核对时间。'
    return safety_error(value)


def validate_occurrences(value,occurrences,anchor,total=None):
    """One canonical occurrence per reserved task / native actual record.

    Calendar blocks are anchored to the signed order start date. Rolling windows
    count starts in half-open intervals, so exactly one period apart is allowed.
    Gaps are end-to-start, not merely start-to-start.
    """
    rows=sorted(occurrences,key=lambda r:(r['start'],r['end'],r.get('key','')))
    if total is not None and len(rows)>total:raise FrequencyViolation('排程与实际治疗的合计次数超过医嘱总次数。')
    for row in rows:
        if row.get('interrupted'):
            if not row.get('interruption_review'):raise ValueError('本医嘱存在中断执行，须先完成异常处置与临床复核，不能按完整治疗继续安排。')
            # A trusted server-side physician review accepts the original
            # partial-time deviation. This exposure still counts toward total,
            # period and gap limits; it never becomes a completed service.
            if row.get('source')!='actual-execution' or row.get('actual_end')!=row['end'] or row['end']<=row['start']:
                raise ValueError('已复核中断须保留完整的原始实际发生时段。')
            continue
        error=interval_error(value,row['start'],row['end'],row.get('equipment',True))
        if error:raise ValueError('已保存实际执行与原医嘱时段要求不一致，须复核偏差；原始时间不会改写。' if row.get('source')=='actual-execution' else error)
    for a,b in zip(rows,rows[1:]):
        if b['start']<a['end']+timedelta(minutes=value['gap_minutes']):raise FrequencyViolation('相邻治疗间隔不符合已签署的结构化医嘱。')
    if value['period_kind']=='Calendar':
        counts={}
        for row in rows:
            block=(row['start'].date()-anchor).days//value['period_days'];counts[block]=counts.get(block,0)+1
        if any(n>value['period_limit'] for n in counts.values()):raise FrequencyViolation('治疗次数超过医嘱固定日历周期上限。')
    else:
        left=0;period=timedelta(days=value['period_days'])
        for right,row in enumerate(rows):
            while row['start']-rows[left]['start']>=period:left+=1
            if right-left+1>value['period_limit']:raise FrequencyViolation('治疗次数超过医嘱滚动时间窗上限。')
    return rows
