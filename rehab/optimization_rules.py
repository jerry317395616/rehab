"""Scheduling request normalization; no clinical recommendations are inferred."""
import json,re
from datetime import date,time,timedelta
from rehab.assessment_rules import integer


def decode(value,kind):
    if isinstance(value,str):
        if len(value)>250000:raise ValueError('排程申请过大。')
        value=json.loads(value)
    if not isinstance(value,kind):raise ValueError('排程申请格式无效。')
    return value


def identifier(value,label,optional=False):
    if optional and value in (None,''):return None
    if not isinstance(value,str) or not value or len(value)>140 or any(ord(char)<32 for char in value):
        raise ValueError(f'{label}无效。')
    return value


def bounded(value,label,low,high):
    value=integer(value,label)
    if not low<=value<=high:raise ValueError(f'{label}须在 {low} 至 {high} 之间。')
    return value


def selected(values,label):
    if values is None:return []
    if not isinstance(values,list) or len(values)>30:raise ValueError(f'{label}最多选择 30 项。')
    return sorted({identifier(value,label) for value in values})


def minute(value):
    if not isinstance(value,str):raise ValueError('每日排程时间无效。')
    try:result=time.fromisoformat(value)
    except ValueError:raise ValueError('每日排程时间无效。') from None
    if result.tzinfo or result.second or result.microsecond:raise ValueError('每日时间须使用站点本地时间，精确到分钟。')
    return result


def policy(value,today):
    value=decode(value,dict)
    allowed={'starts_on','ends_on','daily_start','daily_end','weekdays','grid','mode','time_weight','load_weight','seconds'}
    if set(value)-allowed:raise ValueError('排程规则包含未知字段。')
    try:start=date.fromisoformat(value['starts_on']);end=date.fromisoformat(value['ends_on'])
    except (ValueError,TypeError,KeyError):raise ValueError('请选择有效的排程起止日期。') from None
    if start<today or end<start or (end-start).days>13:raise ValueError('自动排程须从今天或未来开始，每批最多覆盖 14 天。')
    begin=minute(value.get('daily_start'));finish=minute(value.get('daily_end'))
    if finish<=begin:raise ValueError('每日结束须晚于开始；跨日时段请分批处理。')
    days=value.get('weekdays')
    if not isinstance(days,list) or not days or len(days)>7:raise ValueError('请选择可排程的星期。')
    days=sorted({bounded(v,'星期编码',0,6) for v in days})
    grid=bounded(value.get('grid',15),'排程步长分钟',1,60)
    if grid not in (5,10,15,30,60):raise ValueError('排程步长支持 5、10、15、30、60 分钟。')
    mode=value.get('mode','Earliest')
    if mode not in ('Earliest','Balanced','Custom'):raise ValueError('排程目标无效。')
    time_weight=bounded(value.get('time_weight',1),'尽早权重',0,100) if mode=='Custom' else 1
    load_weight=bounded(value.get('load_weight',1),'均衡权重',0,100) if mode=='Custom' else int(mode=='Balanced')
    if not time_weight+load_weight:raise ValueError('至少启用一个排程目标。')
    seconds=bounded(value.get('seconds',10),'求解时限秒',1,15)
    return dict(starts_on=start.isoformat(),ends_on=end.isoformat(),daily_start=begin.strftime('%H:%M'),daily_end=finish.strftime('%H:%M'),
        weekdays=days,grid=grid,mode=mode,time_weight=time_weight,load_weight=load_weight,seconds=seconds)


def requests(value):
    value=decode(value,list)
    if not 1<=len(value)<=30:raise ValueError('每批请选择 1 至 30 条康复医嘱。')
    result=[];seen=set();total=0
    allowed={'rehab_order','count','duration','priority','assignment_mode','team','therapist','rooms','equipment','need_equipment','daily_limit','gap_days','gap_minutes','risk_digest','risk_acknowledged','native_appointments'}
    appointment_seen=set()
    for row in value:
        if not isinstance(row,dict) or set(row)-allowed:raise ValueError('申请条目包含未知字段。')
        order=identifier(row.get('rehab_order'),'康复医嘱编号')
        if order in seen:raise ValueError('同一医嘱请合并为一条次数申请。')
        seen.add(order);count=bounded(row.get('count',1),'请求次数',1,20);total+=count
        if total>100:raise ValueError('每批最多安排 100 次治疗。')
        mode=row.get('assignment_mode','Individual')
        if mode not in ('Individual','Team'):raise ValueError('请选择个人或团队派工方式。')
        team=identifier(row.get('team'),'治疗组',True);therapist=identifier(row.get('therapist'),'指定治疗师',True)
        if mode=='Individual' and team:raise ValueError('个人派工不能同时指定治疗组。')
        digest=row.get('risk_digest')
        if not isinstance(digest,str) or not re.fullmatch('[a-f0-9]{64}',digest) or row.get('risk_acknowledged') not in (1,True,'1'):
            raise ValueError('请逐项读取并确认当前医嘱注意事项。')
        need=row.get('need_equipment',0)
        if need not in (0,1,False,True,'0','1'):raise ValueError('设备需求标记无效。')
        need=need in (1,True,'1');equipment=selected(row.get('equipment'),'候选设备')
        if equipment and not need:raise ValueError('选择设备后须明确勾选本次需要设备。')
        appointments=selected(row.get('native_appointments'),'原生预约')
        if row.get('native_appointments') and len(appointments)!=len(row['native_appointments']):raise ValueError('同一原生预约不能重复选择。')
        if len(appointments)>count:raise ValueError('所选原生预约数量不能超过本次申请次数。')
        if appointment_seen.intersection(appointments):raise ValueError('同一原生预约不能在多张医嘱中重复选择。')
        appointment_seen.update(appointments)
        item=dict(rehab_order=order,count=count,duration=bounded(row.get('duration'),'治疗时长分钟',5,720),
            priority=bounded(row.get('priority',1),'排程优先级',1,10),assignment_mode=mode,team=team,therapist=therapist,
            rooms=selected(row.get('rooms'),'候选场地'),equipment=equipment,need_equipment=int(need),
            daily_limit=bounded(row.get('daily_limit',1),'每日最多次数',1,20),gap_days=bounded(row.get('gap_days',0),'相邻治疗最少间隔日',0,13),
            gap_minutes=bounded(row.get('gap_minutes',0),'相邻治疗额外间隔分钟',0,10080),risk_digest=digest,risk_acknowledged=1)
        if appointments:item['native_appointments']=appointments
        result.append(item)
    return result
