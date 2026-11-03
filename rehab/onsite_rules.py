"""Onsite identity and risk facts; these checks do not create an actual run."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
import hashlib,json

SCHEMA='onsite-check-v1'
CHECK='Rehab Treatment Check'
_action=ContextVar('rehab_onsite_action',default=None)

@contextmanager
def operation(action):
    token=_action.set(action)
    try:yield
    finally:_action.reset(token)

def action():return _action.get()
def canonical(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),default=str)
def digest(value):return hashlib.sha256(canonical(value).encode()).hexdigest()

def identity_matches(expected,patient,encounter,task,episode):
    return all(isinstance(value,str) and value for value in (patient,encounter,task,episode)) and all(
        expected[key]==value for key,value in (('patient',patient),('encounter',encounter),('task',task),('episode',episode)))

def fresh(check,context,actor,now,kind):
    try:
        return bool(check and check.get('kind')==kind and check.get('actor')==actor
            and check.get('context_digest')==digest(context)
            and datetime.fromisoformat(str(check.get('checked_at')))<=now<datetime.fromisoformat(str(check.get('expires_at'))))
    except (ValueError,KeyError,TypeError):return False

def risk_ack(risk,keys,onsite_clear):
    if risk['disposition']=='Do Not Treat' or any(r['result'] in ('Contraindicated','Unknown') for r in risk['checks']):
        raise ValueError('存在禁忌或未核实风险，请转交医师复核，不能开始治疗。')
    if not isinstance(keys,list) or any(not isinstance(k,str) for k in keys) or len(keys)!=len(set(keys)) or set(keys)!={r['key'] for r in risk['checks']}:
        raise ValueError('请逐项核对全部当前风险及注意事项。')
    if onsite_clear not in (True,1,'1'):raise ValueError('现场出现新风险或尚未核实，请先交医师复核。')
