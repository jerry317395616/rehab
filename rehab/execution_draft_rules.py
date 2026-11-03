"""Incomplete private input is never a submitted treatment or a clock fact."""
import json
from datetime import datetime
from rehab.execution_rules import end_values
from rehab.onsite_rules import canonical,digest

DRAFT='Rehab Execution Draft'
KEYS=('time_mode','actual_end','entry_reason','amount','unit','result','reaction')
LIMITS={'time_mode':16,'actual_end':40,'entry_reason':4000,'amount':80,'unit':40,'result':4000,'reaction':4000}


def content(value):
    if isinstance(value,str):
        if len(value)>24000:raise ValueError('结束登记草稿内容过长。')
        try:value=json.loads(value)
        except (ValueError,TypeError):raise ValueError('草稿结构无效。') from None
    if not isinstance(value,dict) or not set(value)<=set(KEYS):raise ValueError('草稿只能包含本次结束登记字段。')
    result={k:value.get(k,'') for k in KEYS}
    for key,text in result.items():
        if not isinstance(text,str) or len(text)>LIMITS[key] or '\x00' in text:raise ValueError('草稿字段格式或长度无效。')
    if result['time_mode'] not in ('','Now','Recorded'):raise ValueError('请选择现场结束或补录实际时间。')
    result['time_mode']=result['time_mode'] or 'Now'
    return result


def end_time(start,now,mode='Now',actual_end='',reason=''):
    if mode not in ('Now','Recorded'):raise ValueError('结束登记方式无效。')
    if not isinstance(reason,str) or len(reason)>4000:raise ValueError('补录说明最多4000字。')
    reason=reason.strip()
    if mode=='Now':
        if actual_end or reason:raise ValueError('现场结束使用提交时院内时间；指定历史时间须选择补录并填写说明。')
        end=now
    else:
        if not isinstance(actual_end,str) or len(actual_end)>40:raise ValueError('请填写完整的实际结束时间。')
        if 'T' not in actual_end and ' ' not in actual_end:raise ValueError('请填写完整的实际结束时间。')
        try:end=datetime.fromisoformat(actual_end)
        except (TypeError,ValueError):raise ValueError('请填写完整的实际结束时间。') from None
        if end.tzinfo:raise ValueError('实际结束须使用院内本地时间，不包含时区偏移。')
        if not reason:raise ValueError('补录实际时间须填写真实补录说明。')
    if end<=start:raise ValueError('实际结束须晚于本次实际开始。')
    if end>now:raise ValueError('实际结束不能晚于院内当前时间。')
    return end,reason


def validate(value,start,now,interrupted=False):
    raw=content(value);errors=[]
    # Independent fields receive their own error; missing clinical input is
    # retained by the draft endpoint and blocks only formal submission.
    if raw['time_mode']=='Recorded' and not raw['entry_reason'].strip():errors.append(dict(field='entry_reason',message='补录实际时间须填写真实补录说明。'))
    try:end_time(start,now,raw['time_mode'],raw['actual_end'],raw['entry_reason'].strip() or ('validate-time-only' if raw['time_mode']=='Recorded' else ''))
    except ValueError as error:errors.append(dict(field='actual_end',message=str(error)))
    for key,fallback in (('amount',{'unit':'次','result':'x','reaction':'x'}),('unit',{'amount':'1','result':'x','reaction':'x'}),('result',{'amount':'1','unit':'次','reaction':'x'}),('reaction',{'amount':'1','unit':'次','result':'x'})):
        sample=dict(fallback);sample[key]=raw[key]
        try:end_values(sample['amount'],sample['unit'],sample['result'],sample['reaction'],interrupted)
        except ValueError as error:errors.append(dict(field=key,message=str(error)))
    return errors


def submission_digest(run_name,amount,unit,result,reaction,interrupted,mode='Now',actual_end='',reason=''):
    reason=reason.strip()
    values=[run_name,amount,unit,result,reaction,interrupted]
    # Preserve retries of lifecycle records created before private drafts.
    if mode!='Now' or actual_end or reason:
        end=datetime.fromisoformat(actual_end)
        values += [mode,str(end),reason.strip()]
    return digest(values)


def bind(row,run):
    fields=(('execution','name'),('treatment_task','treatment_task'),('patient','patient'),('company','company'),('rehab_order','rehab_order'),('episode','episode'),('encounter_key','encounter_key'),('actor','actor'),('context_digest','context_digest'))
    if any(row.get(a)!=run.get(b) for a,b in fields):raise ValueError('草稿与原执行的患者、就诊、疗程或执行人不一致。')
    raw=content(row.get('content_json'))
    if canonical(raw)!=row.get('content_json') or digest(raw)!=row.get('content_digest'):raise ValueError('草稿内容摘要不一致。')
    if row.get('status')=='Consumed':
        flag=row.get('form_kind')=='Interrupt'
        values=end_values(raw['amount'],raw['unit'],raw['result'],raw['reaction'],flag)
        if (not row.get('submission_id') or run.get('end_request_key')!=digest([run.get('actor'),'execution-finish',row.get('submission_id')]) or
            run.get('status')!=('Interrupted' if flag else 'Ended') or
            run.get('end_request_digest')!=submission_digest(run.get('name'),*values,flag,raw['time_mode'],raw['actual_end'],raw['entry_reason'])):
            raise ValueError('已保存草稿回执与原结束请求或执行内容不一致。')
    return raw
