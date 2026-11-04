"""Frozen operational handoff scope; clinical authorization remains independent."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from rehab.onsite_rules import digest,canonical

REQUEST='Rehab Transfer Request'
DECISION='Rehab Transfer Decision'
TASK_FIELDS=('name','modified','patient','patient_name','company','rehab_order','therapy_type','department','assigned_to',
    'scheduled_by','starts_at','ends_at','status','room','equipment','therapy_team','accepted_by','accepted_at',
    'execution_schema','native_appointment','native_appointment_unit','therapy_session')
ORDER_FIELDS=('name','modified','patient','company','therapy_type','care_setting','patient_encounter',
    'inpatient_record','status','order_digest','content_schema','start_date','end_date')
_operation=ContextVar('rehab_transfer_operation',default=None)
_reading=ContextVar('rehab_transfer_read_scope',default=None)

@contextmanager
def operation(value):
    token=_operation.set(value)
    try:yield
    finally:_operation.reset(token)

def action():return _operation.get()

@contextmanager
def source_scope(actor,patient,company,order,tasks,orders=None):
    """Server-only, exact source scope after personal pending-request validation."""
    token=_reading.set(dict(actor=actor,patient=patient,company=company,order=order,orders=tuple(orders or [order]),tasks=tuple(tasks)))
    try:yield
    finally:_reading.reset(token)

def reading(user):
    value=_reading.get()
    return value if value and value['actor']==user else None

def frozen(value,fields):
    return {key:str(value.get(key)) if value.get(key) is not None else None for key in fields}

def task_snapshot(task):return frozen(task,TASK_FIELDS)

def range_kind(value,mode):
    if value not in ('order','episode-project') or mode=='single' and value!='order':
        raise ValueError('单次转派限原任务；长期范围须明确选择原医嘱或本疗程同项目。')
    return value

def source_orders(value):
    rows=value['orders'] if 'orders' in value else [value['order']]
    names=[r['name'] for r in rows]
    if not rows or len(rows)>100 or len(set(names))!=len(names) or value['order'] not in rows:
        raise ValueError('转派医嘱范围不完整或重复。')
    for row in rows:
        if any(row.get(k)!=value['order'].get(k) for k in ('patient','company','therapy_type')):
            raise ValueError('转派医嘱不能混入其他患者、机构或治疗项目。')
    if range_kind(value.get('scope_kind','order'),value['mode'])=='order' and len(rows)!=1:
        raise ValueError('原医嘱转派不能扩展到其他医嘱。')
    return rows

def validate_scope(tasks,source,mode,start=None,end=None,orders=None,operational=True):
    if mode not in ('single','remaining','permanent'):raise ValueError('转派范围无效。')
    if not tasks or len(tasks)>100:raise ValueError('一次转派须包含1至100条明确任务，请缩小范围。')
    names=[row['name'] for row in tasks]
    if len(set(names))!=len(names) or source['name'] not in names:raise ValueError('原任务必须位于完整转派范围内，且不能重复。')
    if mode=='single' and names!=[source['name']]:raise ValueError('单次转派只能包含原任务。')
    allowed={row['name'] for row in orders} if orders is not None else {source['rehab_order']}
    if orders is not None:
        for row in orders:
            if any(row.get(k)!=source.get(k) for k in ('patient','company','therapy_type')):
                raise ValueError('转派医嘱与原任务患者、机构或项目不一致。')
    if source['rehab_order'] not in allowed:raise ValueError('原医嘱必须位于明确范围内。')
    periods=[]
    for task in tasks:
        if any(task.get(k)!=source.get(k) for k in ('patient','company','therapy_type','assigned_to')) or task.get('rehab_order') not in allowed:
            raise ValueError('转派范围不能混入其他患者、医嘱、项目或原责任人的任务。')
        if operational and task.get('status') not in ('Scheduled','Accepted'):raise ValueError('已关闭任务不能转派。')
        if operational and (task.get('native_appointment') or task.get('therapy_session')):raise ValueError('范围包含原生预约或实际治疗记录，请先核对原业务。')
        left=datetime.fromisoformat(str(task['starts_at']));right=datetime.fromisoformat(str(task['ends_at']))
        if right<=left:raise ValueError('原任务计划时段无效。')
        if start and left<datetime.fromisoformat(str(start)):raise ValueError('任务早于转派生效范围。')
        if end and right>datetime.fromisoformat(str(end)):raise ValueError('任务超出转派结束范围。')
        periods.append((left,right))
    periods.sort()
    if operational and any(a[1]>b[0] for a,b in zip(periods,periods[1:])):raise ValueError('范围内任务时段重叠，不能同时转派给同一治疗师。')
    return sorted(tasks,key=lambda row:row['name'])

def source_matches(snapshot,tasks):
    expected={row['name']:row for row in snapshot['tasks']}
    return len(expected)==len(tasks) and expected=={t['name']:task_snapshot(t) for t in tasks}

def request_digest(doc):
    return digest({k:doc.get(k) for k in ('source_task','patient','company','rehab_order','episode','encounter_key',
        'actor','from_therapist','receiver','mode','effective_from','effective_to','reason','handoff',
        'therapy_team','team_mode','source_json','source_digest','request_key','request_digest')})

def decision_digest(doc):
    return digest({k:doc.get(k) for k in ('transfer_request','actor','decision','reason_category','reason',
        'suggested_at','source_digest','result_json','request_key','request_digest')})
