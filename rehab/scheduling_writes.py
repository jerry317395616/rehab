"""Translate transaction contention into a safe, explicit retryable user error."""
from functools import wraps
import frappe
from frappe.exceptions import QueryDeadlockError, QueryTimeoutError


def atomic_task_action(function):
    """Keep task, nursing and quota side effects atomic for internal callers too."""
    @wraps(function)
    def wrapped(*args,**kwargs):
        from rehab.screening_api import atomic
        return atomic(function)(*args,**kwargs)
    return wrapped


def controlled_write(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except (QueryDeadlockError, QueryTimeoutError):
            # The entire request must be abandoned, including any task/event
            # written before a later lock failed. Never commit or auto-retry
            # a subset of a transfer batch.
            frappe.db.rollback()
            frappe.throw("排程资源正在由其他请求更新，本次操作未保存。请刷新任务后重试。", frappe.ValidationError)
    return wrapped


def retryable_document_event(function):
    """Translate contention without trying to roll back inside document hooks.

    Frappe disables transaction control inside validation events. Raising the
    error lets the outer request or calling transaction perform its rollback.
    """
    @wraps(function)
    def wrapped(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except (QueryDeadlockError, QueryTimeoutError):
            frappe.throw('排程资源正在由其他请求更新，本次操作未保存。请刷新后重试。', frappe.ValidationError)
    return wrapped
