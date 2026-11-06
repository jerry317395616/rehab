"""Actor-bound, single-call read optimization. Never used by writes or files."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
import frappe

_current=ContextVar('rehab_v11_read_cache',default=None)

@contextmanager
def request():
    token=_current.set((frappe.session.user,{}))
    try:yield
    finally:_current.reset(token)

def endpoint(fn):
    @wraps(fn)
    def wrapped(*args,**kwargs):
        with request():return fn(*args,**kwargs)
    return wrapped

def cached(namespace,key,read,lock=False):
    scope=_current.get()
    if lock or not scope or scope[0]!=frappe.session.user:return read()
    values=scope[1];identity=(namespace,key)
    if identity not in values:values[identity]=read()
    return values[identity]
