"""Recover only an already-committed identical receipt after a full rollback."""
from functools import wraps
from inspect import signature
import frappe
from frappe.exceptions import QueryDeadlockError,QueryTimeoutError

def receipt_write(function):
    @wraps(function)
    def wrapped(*args,**kwargs):
        own_transaction=not frappe.db.transaction_writes
        try:return function(*args,**kwargs)
        except (QueryDeadlockError,QueryTimeoutError):
            # MariaDB snapshot isolation can reject a locking read of a receipt
            # another identical request just committed. Never retry any write,
            # and never report success for a caller's rolled-back prior writes.
            frappe.db.rollback()
            if own_transaction:
                bound=signature(function).bind(*args,**kwargs);bound.apply_defaults()
                frappe.clear_cache(user=frappe.session.user)
                from rehab.transfer_api import recorded_result
                result=recorded_result(function.__name__,dict(bound.arguments))
                if result:return result
            frappe.local.response['rehab_keep_request']=True
            frappe.throw('交接来源正在更新，本次操作已整笔回滚。请查询原转派结果，或使用同一请求编号重试。',frappe.ValidationError)
    return wrapped
