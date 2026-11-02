"""Pure validation contracts for retained patient case notes."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
from rehab.patient_portal_rules import canonical, digest, text

NOTE='Rehab Case Note'
EVENT='Rehab Case Note Event'
OPERATION=ContextVar('rehab_case_note_operation',default=None)
WARNING='系统内记录，未接入医院病历归档或 CA 验签，不代表医嘱授权。'
SUMMARY_FIELDS=('assessment','goals','treatment','outcome','followup')

@contextmanager
def operation(value):
    token=OPERATION.set(value)
    try:yield
    finally:OPERATION.reset(token)

def parse(value):
    if isinstance(value,str):
        if len(value)>100000:raise ValueError('提交内容过大。')
        value=json.loads(value)
    required={'title','body','summary','participants','sources'}
    if not isinstance(value,dict) or set(value) not in (required,required|{'revision_reason'}):raise ValueError('记录字段无效。')
    title=text(value['title'],'标题',140)
    body=text(value['body'],'讨论内容',8000,True)
    summary=value['summary']
    if not isinstance(summary,dict) or set(summary)!=set(SUMMARY_FIELDS):raise ValueError('康复小结字段无效。')
    summary={k:text(summary[k],'小结内容',8000,True) for k in SUMMARY_FIELDS}
    participants=value['participants']
    if not isinstance(participants,list) or not 1<=len(participants)<=20:raise ValueError('请选择 1 至 20 位参与人员。')
    participants=[text(x,'参与人员',140) for x in participants]
    if len(set(participants))!=len(participants):raise ValueError('参与人员不可重复。')
    sources=value['sources']
    if not isinstance(sources,list) or len(sources)>30:raise ValueError('来源记录最多选择 30 条。')
    parsed=[]
    for item in sources:
        if not isinstance(item,dict) or set(item)!={'section','name','modified','scope'}:raise ValueError('来源记录格式无效。')
        if item['scope'] not in ('patient','encounter'):raise ValueError('来源范围无效。')
        parsed.append(dict(section=text(item['section'],'来源类型',40),name=text(item['name'],'来源编号',140),modified=text(item['modified'],'来源版本',40),scope=item['scope']))
    if len({(x['section'],x['name']) for x in parsed})!=len(parsed):raise ValueError('来源记录不可重复。')
    result=dict(title=title,body=body,summary=summary,participants=participants,sources=parsed)
    if 'revision_reason' in value:result['revision_reason']=text(value['revision_reason'],'修订原因及依据',2000,True)
    return result

def validate_kind(kind,payload,complete=False):
    if kind=='Discussion':
        if not payload['body'] or any(payload['summary'].values()):raise ValueError('病例沟通须填写讨论内容。')
        if len(payload['participants'])<2:raise ValueError('病例沟通须指定至少一名其他参与人。')
    elif kind=='Summary':
        if payload['body']:raise ValueError('康复小结请填写结构化小结字段。')
        if complete and not any(payload['summary'].values()):raise ValueError('归档前须填写实际小结内容。')
    else:raise ValueError('记录类型无效。')
    return payload
