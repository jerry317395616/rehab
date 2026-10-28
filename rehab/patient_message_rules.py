"""Explicit recipient acknowledgements, independent of clinical task status."""
from datetime import datetime
import hashlib,json,re

EVENT='Rehab Patient Message Receipt'
STATES=('Unread','Read','Handled')
ACTIONS=('Read','Handled','Reopened')
SNAPSHOT_FIELDS={'state','sequence','read_at','handled_at','last_action','last_action_at','note'}

def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)

def digest(value):return hashlib.sha256(canonical(value).encode()).hexdigest()

def timestamp(value):
    try:clock=datetime.fromisoformat(str(value))
    except (TypeError,ValueError):raise ValueError('留言回执时间无效。')
    if clock.tzinfo is not None:raise ValueError('留言回执须使用医院时区的实际时间。')
    return clock.isoformat(sep=' ',timespec='microseconds')

def initial():
    return dict(state='Unread',sequence=0,read_at=None,handled_at=None,last_action=None,last_action_at=None,note='')

def public_note(value):
    if not isinstance(value,str) or len(value.strip())>1000 or re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]',value):raise ValueError('留言处理说明须为1000字以内、不含控制字符的文字。')
    return value.strip()

def command(action,note,version):
    if not isinstance(action,str) or action not in ACTIONS:raise ValueError('请选择有效的留言回执动作。')
    public_note(note)
    if not isinstance(version,str) or not re.fullmatch('[0-9a-f]{64}',version):raise ValueError('留言回执版本无效，请刷新后重试。')

def advance(previous,action,note,when,direction):
    if action not in ACTIONS or direction not in ('Patient','Staff'):raise ValueError('请选择有效的留言回执动作。')
    note=public_note(note);when=timestamp(when)
    if set(previous)!=SNAPSHOT_FIELDS or previous['state'] not in STATES or type(previous['sequence']) is not int or previous['sequence']<0:raise ValueError('留言回执来源状态无效。')
    if previous['last_action_at'] and when<timestamp(previous['last_action_at']):raise ValueError('留言回执时间不能早于前一次实际操作。')
    result=dict(previous,sequence=previous['sequence']+1,last_action=action,last_action_at=when,note=note)
    if action=='Read':
        if previous['state']!='Unread' or note:raise ValueError('只有待确认留言可以确认已阅；确认已阅不附加处理说明。')
        result.update(state='Read',read_at=when)
    elif action=='Handled':
        if direction!='Patient' or previous['state']!='Read' or not note:raise ValueError('请先确认已阅，再由实际接收医护填写患者可见的处理说明。')
        result.update(state='Handled',handled_at=when)
    else:
        if direction!='Patient' or previous['state']!='Handled' or not note:raise ValueError('只有已处理的患者来信可以填写说明后重新待处理。')
        result.update(state='Read',handled_at=None)
    return result

def source(doc):
    if doc.direction not in ('Patient','Staff') or not isinstance(doc.body,str) or not doc.body.strip() or digest(doc.body)!=doc.body_digest:raise ValueError('留言原始内容或摘要不一致。')
    row={k:str(doc.get(k) or '') for k in ('name','access','patient','company','direction','sender','recipient','sent_at','body_digest')}
    row['sent_at']=timestamp(doc.sent_at)
    return digest(row)

PAYLOAD_FIELDS=('message','access','patient','company','recipient','source_digest','sequence','action','actor','acted_at','note','snapshot_json','prior_digest','request_key','request_digest')

def payload(doc):
    row={k:doc.get(k) for k in PAYLOAD_FIELDS}
    row['sequence']=int(row['sequence']);row['acted_at']=timestamp(row['acted_at'])
    row['note']=row['note'] or ''
    return row

def verify(doc):
    row=payload(doc)
    if type(doc.sequence) is not int or doc.sequence<1 or doc.action not in ACTIONS:raise ValueError('留言回执序号或动作无效。')
    if digest(row)!=doc.event_digest:raise ValueError('留言回执摘要不一致。')
    value=json.loads(doc.snapshot_json)
    if canonical(value)!=doc.snapshot_json or set(value)!=SNAPSHOT_FIELDS or value['sequence']!=doc.sequence or value['last_action']!=doc.action or value['last_action_at']!=timestamp(doc.acted_at) or value['note']!=(doc.note or ''):raise ValueError('留言回执快照不一致。')
    if doc.sequence_key!=digest([doc.message,doc.sequence]):raise ValueError('留言回执唯一序号不一致。')
    return value
