"""Explicit external encounter identifiers, preserving exact spelling and leading zeroes."""
from contextlib import contextmanager
from contextvars import ContextVar
from rehab.assessment_rules import digest

_operation=ContextVar('rehab_encounter_reference_operation',default=None)

@contextmanager
def reference_operation(action):
    token=_operation.set(action)
    try:yield
    finally:_operation.reset(token)

def operation():return _operation.get()

def identifier(value,label,maximum=140):
    if not isinstance(value,str) or not value or value!=value.strip() or len(value)>maximum or any(ord(c)<32 or ord(c)==127 or c in '<>' for c in value):
        raise ValueError(label+'须为明确的原始文本，不得含首尾空格或控制字符。')
    return value

def lookup(value):return digest(['rehab-encounter-identifier-v1',identifier(value,'就诊号',100)])
def unique(company,system,value):return digest(['rehab-encounter-reference-v1',identifier(company,'机构'),identifier(system,'来源系统',100),identifier(value,'就诊号',100)])

def source_identity(value):
    fields=('inpatient_record','patient','company','department','admitted_at','discharged_at')
    if not isinstance(value,dict) or not set(fields)<=set(value):raise ValueError('住院来源身份不完整。')
    return {k:str(value[k] or '') for k in fields}
