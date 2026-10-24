"""Pure interval and versioned team membership rules for planning."""
from datetime import date,datetime,timedelta
import math
from rehab.assessment_rules import validate_note


def day(value):
    if isinstance(value, datetime):return value.date()
    if isinstance(value, date):return value
    if not isinstance(value,str):raise ValueError('成员日期无效。')
    try:return date.fromisoformat(value)
    except ValueError:raise ValueError('成员日期无效。') from None


def normalize_members(values):
    if not isinstance(values,list) or not 1<=len(values)<=100:raise ValueError('治疗组须配置 1 至 100 条有效成员记录。')
    result=[]
    for row in values:
        if not isinstance(row,dict):raise ValueError('成员记录格式无效。')
        user=row.get('therapist')
        if not isinstance(user,str) or not user or len(user)>140:raise ValueError('治疗组成员账号无效。')
        alias=validate_note(row.get('public_alias'),'大屏人员代号',required=True,maximum=40)
        if '@' in alias or any(ord(char)<32 for char in alias):raise ValueError('大屏人员代号不能填写邮箱或控制字符。')
        start=day(row.get('valid_from'));end=day(row['valid_to']) if row.get('valid_to') else date.max
        if end<start:raise ValueError('成员截止日期不能早于生效日期。')
        for old in result:
            if old['therapist']==user and start<=old['end'] and end>=old['start']:raise ValueError('同一成员的生效日期不能重叠。')
            if old['therapist']!=user and old['public_alias']==alias and start<=old['end'] and end>=old['start']:
                raise ValueError('同时有效的不同成员须使用不同大屏代号。')
        result.append(dict(therapist=user,public_alias=alias,start=start,end=end))
    return result


def member_at(values,user,at):
    when=day(at)
    return next((row for row in values if row['therapist']==user and row['start']<=when<=row['end']),None)


def merge_periods(values):
    result=[]
    for start,end in sorted(values):
        if end<=start:continue
        if result and start<=result[-1][1]:result[-1]=(result[-1][0],max(result[-1][1],end))
        else:result.append((start,end))
    return result


def period_minutes(values,start,end):
    return sum((right-left).total_seconds()/60 for left,right in merge_periods((max(a,start),min(b,end)) for a,b in values))


def period_microseconds(values):
    total=0
    for start,end in merge_periods(values):
        delta=end-start;total+=(delta.days*86400+delta.seconds)*1000000+delta.microseconds
    return total


def subtract_periods(allowed,blocked):
    remaining=merge_periods(allowed)
    for left,right in merge_periods(blocked):
        result=[]
        for start,end in remaining:
            if right<=start or left>=end:result.append((start,end));continue
            if left>start:result.append((start,left))
            if right<end:result.append((right,end))
        remaining=result
    return remaining


def workload(statuses):
    counts={key:int(statuses.get(key,0)) for key in ('Scheduled','Accepted','Completed','Not Completed','Cancelled')}
    total=sum(counts.values())-counts['Cancelled']
    return {'counts':counts,'planned':total,'completed':counts['Completed'],
        'completion_percent':round(100*counts['Completed']/total,1) if total else 0}


def grid_domains(anchor,earliest,latest,duration,grid,boundaries,available):
    """Exact start-tick domains for a piecewise interval predicate.

    Its only transition times are supplied start/end boundaries. Include both
    neighboring grid ticks at a boundary and at boundary minus duration, so
    strict and half-open comparisons remain exact, including microseconds.
    """
    step=grid*60
    first=math.ceil((earliest-anchor).total_seconds()/step)
    last=math.floor((latest-anchor).total_seconds()/step)
    if last<first:return []
    cuts={first,last+1}
    for boundary in boundaries:
        for value in (boundary,boundary-timedelta(minutes=duration)):
            value=(value-anchor).total_seconds()/step
            for tick in (math.floor(value),math.ceil(value),math.floor(value)+1,math.ceil(value)+1):
                if first<tick<last+1:cuts.add(tick)
    cuts=sorted(cuts);result=[]
    for left,right in zip(cuts,cuts[1:]):
        start=anchor+timedelta(seconds=left*step)
        if available(start,start+timedelta(minutes=duration)):
            low,high=left*grid,(right-1)*grid
            if result and low==result[-1][1]+grid:result[-1][1]=high
            else:result.append([low,high])
    return result
