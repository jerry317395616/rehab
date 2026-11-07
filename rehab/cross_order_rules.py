"""Hospital-authored cross-order limits; no clinical dose defaults."""
from datetime import date,datetime,timedelta
import json
from rehab.assessment_rules import integer,validate_note
from rehab.prescription_rules import FrequencyViolation

POLICY='Rehab Scheduling Limit'
EVENT='Rehab Scheduling Limit Event'
SCHEMA='rehab-cross-order-limit-v1'
MAX_HISTORY=20000
MAX_POLICIES=1000


def _date(value,label):
    try:result=date.fromisoformat(value)
    except (ValueError,TypeError):raise ValueError(label+'无效。') from None
    if str(result)!=value:raise ValueError(label+'格式无效。')
    return result


def _text(value,label,maximum=140):return validate_note(value,label,required=True,maximum=maximum)


def normalize(value):
    if isinstance(value,str):
        if len(value)>60000:raise ValueError('规则内容过大。')
        try:value=json.loads(value)
        except ValueError:raise ValueError('规则内容无效。') from None
    keys={'schema','company','title','therapy_types','period_kind','period_days','period_limit','gap_minutes','valid_from','valid_to','review_due_on','basis','history_scope'}
    if not isinstance(value,dict) or set(value)!=keys or value.get('schema')!=SCHEMA:raise ValueError('请完整填写跨医嘱频次规则。')
    projects=value['therapy_types']
    if not isinstance(projects,list) or not 1<=len(projects)<=100:raise ValueError('每组须明确选择1至100个治疗项目。')
    projects=[_text(p,'治疗项目') for p in projects]
    if len(projects)!=len(set(projects)):raise ValueError('同组治疗项目不能重复。')
    if value['period_kind'] not in ('Calendar','Rolling'):raise ValueError('请选择固定日历周期或滚动时间窗。')
    if value['history_scope']!='LocalOnly':raise ValueError('当前只核对本系统已登记排程、现场执行及原生记录，不证明外部HIS完整。')
    result={k:integer(value[k],label) for k,label in (('period_days','周期天数'),('period_limit','合计次数上限'),('gap_minutes','项目组相邻服务最少间隔分钟'))}
    if not 1<=result['period_days']<=366 or not 0<=result['period_limit']<=10000 or not 0<=result['gap_minutes']<=527040:raise ValueError('周期、次数或间隔超出支持范围；这些输入边界不是临床推荐值。')
    start,end,review=(_date(value[k],label) for k,label in (('valid_from','生效日期'),('valid_to','结束日期'),('review_due_on','复审日期')))
    if end<start or not start<=review<=end or end==date.max:raise ValueError('结束和复审日期须位于有效期间内，且须保留可计算的次日边界。')
    return dict(schema=SCHEMA,company=_text(value['company'],'机构'),title=_text(value['title'],'规则名称'),therapy_types=sorted(projects),
        period_kind=value['period_kind'],**result,valid_from=str(start),valid_to=str(end),review_due_on=str(review),basis=_text(value['basis'],'院内审核依据',4000),history_scope='LocalOnly')


def applies(value,therapy_type,at):return therapy_type in value['therapy_types'] and value['valid_from']<=str(at.date())<=value['valid_to']


def instant(value):
    try:result=value if isinstance(value,datetime) else datetime.fromisoformat(value)
    except (ValueError,TypeError):raise ValueError('记录缺少完整时段，不能核对项目组合计。') from None
    if result.tzinfo:raise ValueError('服务时间须使用医院本地时间。')
    return result


def validate(value,history,proposals,active_from=None,active_to=None):
    """Only proposed events activate a rule; retain old facts without rewriting.

    Historical overuse in a different window does not forbid a later valid
    slot. Every event, including proposals outside policy validity, contributes
    when it shares a checked window with an applicable proposal.
    """
    value=normalize(value)
    if len(history)>MAX_HISTORY or len(proposals)>100:raise ValueError('跨医嘱核对范围过大，不能截断历史后继续排程。')
    rows=[];keys=set()
    for proposed,items in ((False,history),(True,proposals)):
        for row in items:
            if row['therapy_type'] not in value['therapy_types']:continue
            start,end=instant(row['start']),instant(row['end'])
            if end<=start or not isinstance(row['key'],str) or not row['key'] or row['key'] in keys:raise ValueError('频次来源重复或时段不一致，须先核对。')
            keys.add(row['key']);active=proposed and applies(value,row['therapy_type'],start) and (active_from is None or start>=instant(active_from)) and (active_to is None or start<instant(active_to))
            if active and str(start.date())>value['review_due_on']:raise ValueError('该服务日期超出跨医嘱规则复审期限，须先完成院内复审。')
            rows.append({**row,'start':start,'end':end,'active':active})
    active=[r for r in rows if r['active']]
    if not active:return rows
    gap=timedelta(minutes=value['gap_minutes'])
    for proposed in active:
        for other in rows:
            if proposed['key']!=other['key'] and proposed['start']<other['end']+gap and other['start']<proposed['end']+gap:
                raise FrequencyViolation('同一患者的项目组治疗间隔不符合已审核跨医嘱规则。')
    rows.sort(key=lambda r:(r['start'],r['end'],r['key']));limit=value['period_limit'];days=value['period_days']
    if value['period_kind']=='Calendar':
        anchor=date.fromisoformat(value['valid_from']);counts={};checked=set()
        for row in rows:
            block=(row['start'].date()-anchor).days//days;counts[block]=counts.get(block,0)+1
            if row['active']:checked.add(block)
        if any(counts[k]>limit for k in checked):
            raise FrequencyViolation('同一患者跨医嘱的项目组合计超过固定周期上限。')
    else:
        left=active_count=0;period=timedelta(days=days)
        for right,row in enumerate(rows):
            active_count+=int(row['active'])
            while row['start']-rows[left]['start']>=period:active_count-=int(rows[left]['active']);left+=1
            if active_count and right-left+1>limit:
                raise FrequencyViolation('同一患者跨医嘱的项目组合计超过滚动时间窗上限。')
    return rows


def segments(records):
    """Effective published history; newer versions never fall back silently."""
    if len(records)>MAX_POLICIES:raise ValueError('规则版本范围过大，须核对后继续。')
    families={};result=[]
    for row in records:
        value=normalize(row['value']);published=instant(row['published_at']);stopped=instant(row['withdrawn_at']) if row.get('withdrawn_at') else None
        if stopped is not None and stopped<published:raise ValueError('规则停止时间早于发布。')
        version=integer(row['version'],'规则版本')
        if version<1 or not isinstance(row['family'],str) or not row['family']:raise ValueError('规则系列或版本无效。')
        families.setdefault(row['family'],[]).append({**row,'value':value,'published':published,'stopped':stopped})
    for rows in families.values():
        rows.sort(key=lambda r:r['version']);versions=[r['version'] for r in rows]
        if len(versions)!=len(set(versions)) or any(b['published']<a['published'] for a,b in zip(rows,rows[1:])):raise ValueError('规则发布顺序不一致。')
        for index,row in enumerate(rows):
            value=row['value'];begin=max(row['published'],datetime.combine(date.fromisoformat(value['valid_from']),datetime.min.time()))
            end=datetime.combine(date.fromisoformat(value['valid_to'])+timedelta(days=1),datetime.min.time())
            if row['stopped']:end=min(end,row['stopped'])
            if index+1<len(rows):end=min(end,rows[index+1]['published'])
            if begin<end:result.append({**row,'active_from':begin,'active_to':end})
    return result
