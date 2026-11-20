"""Translate transaction contention into a safe, explicit retryable user error."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
import frappe
from frappe.exceptions import QueryDeadlockError, QueryTimeoutError

_confirmed_session = ContextVar('rehab_confirmed_session', default=None)


@contextmanager
def confirmed_session(task, session, plan):
    key = _confirmed_session.set((task, session, plan, frappe.session.user))
    try:
        yield
    finally:
        _confirmed_session.reset(key)


def session_confirmed_here(task, session):
    scope = _confirmed_session.get()
    return bool(scope and scope[:2] == (task, session) and scope[3] == frappe.session.user)


class ConfirmedPlanCounterMixin:
    def _save(self, ignore_permissions=None, *args, **kwargs):
        scope = _confirmed_session.get()
        # Healthcare increments this exact locked plan when its native session is submitted.
        if scope and (self.name, frappe.session.user) == (scope[2], scope[3]):
            ignore_permissions = True
        return super()._save(ignore_permissions, *args, **kwargs)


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
