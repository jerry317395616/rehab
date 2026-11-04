"""Immutable interruption responsibility and professional review contracts."""
from contextlib import contextmanager
from contextvars import ContextVar
from rehab.onsite_rules import digest

HANDOFF='Rehab Interruption Handoff'
EVENT='Rehab Interruption Event'
DECISIONS=('AllowMakeup','Hold','NoFurther')
FACTS=('name','treatment_task','patient','company','rehab_order','episode','encounter_key','actor','status',
       'actual_start','actual_end','amount','unit','result','reaction','context_digest','end_request_digest')
_action=ContextVar('rehab_interruption_operation',default=None)

@contextmanager
def operation(value):
    token=_action.set(value)
    try:yield
    finally:_action.reset(token)

def action():return _action.get()

def facts_digest(run):
    return digest({key:str(run.get(key)) if run.get(key) is not None else None for key in FACTS})

def required_text(value,label,maximum=4000):
    if not isinstance(value,str) or not value.strip() or len(value)>maximum:
        raise ValueError('请填写'+label+'，最多'+str(maximum)+'字。')
    return value.strip()

def matches(handoff,run):
    return bool(run and run.get('status')=='Interrupted' and
        all(handoff.get(k)==run.get(k) for k in ('patient','company','rehab_order','episode','encounter_key','treatment_task')) and
        handoff.get('execution')==run.get('name') and handoff.get('facts_digest')==facts_digest(run))

def reviewed(handoff,run,event):
    return bool(matches(handoff,run) and event and event.get('handoff')==handoff.get('name') and
        event.get('action')=='Review' and event.get('decision')=='AllowMakeup' and
        event.get('facts_digest')==handoff.get('facts_digest') and event.get('content') and event.get('actor'))
