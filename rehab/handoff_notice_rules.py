"""Closed routing scope and immutable in-app enqueue evidence; never external delivery."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date
from rehab.onsite_rules import digest,canonical

ROUTING='Rehab Handoff Routing'
NOTICE='Rehab Handoff Notice'
EVENTS=('Pending','Accepted','Rejected','Withdrawn')
_writing=ContextVar('rehab_handoff_notice_write',default=None)

def route_key(company,department,team=None):return digest([company,department,team or ''])

def select_route(rows,company,department,team,today):
    when=date.fromisoformat(str(today)[:10]);selected=[]
    for row in rows:
        if not row.get('enabled') or (row.get('company'),row.get('department'))!=(company,department):continue
        if date.fromisoformat(str(row['valid_from'])[:10])>when:continue
        if row.get('valid_to') and date.fromisoformat(str(row['valid_to'])[:10])<when:continue
        if (row.get('therapy_team') or '') in ('',team or ''):selected.append(row)
    exact=[r for r in selected if (r.get('therapy_team') or '')==(team or '')]
    choices=exact or [r for r in selected if not r.get('therapy_team')]
    if len(choices)>1:raise ValueError('交接负责组长配置重复，请联系康复管理员核对。')
    return choices[0] if choices else None

def notice_key(request,decision,user):return digest([request,decision or 'Pending',user])

def notice_digest(doc):
    return digest({k:doc.get(k) for k in ('transfer_request','transfer_decision','event','recipient','recipient_roles_json','routing_json','source_digest','actor','notice_key')})

@contextmanager
def writing(value):
    token=_writing.set(value)
    try:yield
    finally:_writing.reset(token)

def writing_digest():return _writing.get()
