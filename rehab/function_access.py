"""Business-function checks. Frappe DocType and field permissions remain native."""
from contextvars import ContextVar
from functools import wraps

import frappe

GRANT = "Rehab Individual Authorization"


def assigned_functions(user):
    from rehab.rehab.doctype.rehab_individual_authorization.rehab_individual_authorization import assigned_functions as lookup
    return lookup(user)


_active = ContextVar("rehab_individual_business_action", default=None)


def business_action(method):
    @wraps(method)
    def wrapped(*args, **kwargs):
        if _active.get() is not None:
            return method(*args, **kwargs)
        request = getattr(getattr(frappe, "local", None), "request", None)
        if request is not None:
            rpc = method.__module__ + "." + method.__name__
            paths = {prefix + rpc for prefix in ("/api/method/", "/api/v1/method/", "/api/v2/method/")}
            if request.path.rstrip("/") not in paths:
                return method(*args, **kwargs)
            form = getattr(frappe.local, "form_dict", None) or {}
            if form.get("cmd") not in (None, rpc):
                return method(*args, **kwargs)
        token = _active.set({})
        try:
            return method(*args, **kwargs)
        finally:
            _active.reset(token)
    return wrapped


def individual_functions(user):
    cache = _active.get()
    if cache is None or not user or user in ("Guest", "Administrator"):
        return set()
    if user not in cache:
        cache[user] = frozenset(assigned_functions(user))
    return cache[user]


def business_whitelist(*args, **kwargs):
    """Register a named Rehab RPC. The framework still performs method and HTTP checks."""
    def register(method):
        return frappe.whitelist(*args, **kwargs)(business_action(method))
    return register


def business_functions(user=None):
    user = user or frappe.session.user
    return set(frappe.get_roles(user)) | individual_functions(user)


def require_nonphysician_workstation():
    from rehab.charge_access import roles
    from rehab.role_catalog import physician_only

    if frappe.session.user != "Administrator" and physician_only(roles()):
        frappe.throw("当前康复岗位未获此工作台授权。", frappe.PermissionError)


def dedicated_identity(user, function):
    """Persist the identity boundary after access is revoked or the user is disabled."""
    if not user or user in ("Guest", "Administrator") or not frappe.db.table_exists(GRANT):
        return False
    return bool(frappe.db.exists(GRANT, {"account": user, "function_key": function}))


def in_business_action():
    return _active.get() is not None


def requires_supervision(user):
    key = "Rehab Intern"
    if key in frappe.get_roles(user):
        return True
    if in_business_action():
        return key in individual_functions(user)
    return key in assigned_functions(user)

def company_function(key, company, user=None):
    """Additional company-specific functions only exist inside named business RPCs."""
    user=user or frappe.session.user
    if not in_business_action() or not company:return False
    from rehab.rehab.doctype.rehab_individual_authorization.rehab_individual_authorization import assigned_functions as lookup
    return key in lookup(user,company)
