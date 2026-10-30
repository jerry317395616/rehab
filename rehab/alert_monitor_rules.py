"""Measure detection relative to recorded thresholds, never delivery."""
from datetime import date,datetime,time,timedelta
import json,math
from rehab.alert_rules import SOURCES,instant,normalize,OVERDUE_KINDS
from rehab.assessment_rules import digest

EVENT_KINDS=frozenset(('ClinicalAdverse','EvaluationAdverse','FollowupAction'))

def period(start,end):
    try:a=date.fromisoformat(start);b=date.fromisoformat(end)
    except (TypeError,ValueError):raise ValueError('请选择有效的检测日期范围。') from None
    if str(a)!=start or str(b)!=end or a>b or (b-a).days>=31:raise ValueError('检测日期范围须为1至31天。')
    return a,b+timedelta(days=1)

def detection_delay(doc):
    """Return exact timedelta or None when stored evidence cannot establish it."""
    try:
        raw=doc.get('rule_snapshot');policy=json.loads(raw) if isinstance(raw,str) else raw
        facts=doc.get('facts_json');facts=json.loads(facts) if isinstance(facts,str) else facts
        if not isinstance(policy,dict) or not isinstance(facts,dict) or facts.get('escalation') is True or normalize(policy)!=policy or digest(policy)!=doc.get('rule_digest'):
            return None
        kind=doc.get('kind')
        if kind!=policy['kind'] or kind not in SOURCES or facts.get('time_field')!=SOURCES[kind][1]:return None
        seen=instant(doc.get('detected_at'));recorded=instant(facts['detected_at']);source=instant(facts['source_time'])
        if seen!=recorded:return None
        if kind in OVERDUE_KINDS:
            if SOURCES[kind][2]=='days':
                threshold=datetime.combine(source.date()+timedelta(days=policy['threshold']+1),time.min)
            else:threshold=source+timedelta(minutes=policy['threshold'])
        elif kind in EVENT_KINDS:threshold=source
        else:return None
        if seen<threshold:return None
        return seen-threshold
    except (ValueError,TypeError,KeyError,OverflowError,AttributeError):return None

def summarize(delays):
    valid=sorted(x for x in delays if x is not None);unknown=len(delays)-len(valid)
    if not valid:return dict(records=len(delays),measurable=0,unknown=unknown,within_30_seconds=None,p50_seconds=None,p95_seconds=None,max_seconds=None)
    seconds=lambda x:round(x.total_seconds(),6)
    return dict(records=len(delays),measurable=len(valid),unknown=unknown,
        within_30_seconds=sum(x<=timedelta(seconds=30) for x in valid),
        p50_seconds=seconds(valid[math.ceil(len(valid)*0.5)-1]),p95_seconds=seconds(valid[math.ceil(len(valid)*0.95)-1]),max_seconds=seconds(valid[-1]))
