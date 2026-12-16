"""Read only completed treatment sources inside the named collection endpoints."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps

import frappe

from rehab.function_access import business_whitelist, individual_functions

ROLE = "Rehab Billing Clerk"
_scope = ContextVar("rehab_execution_collection_scope", default=None)


@contextmanager
def _collection_scope(rpc):
    """Limit temporary billing reads to this actor and the exact calling RPC."""
    user = frappe.session.user
    if _scope.get() is not None or user in ("Guest", "Administrator") or ROLE not in frappe.get_roles(user):
        yield
        return
    from rehab import charge_access as access
    if ROLE not in access.roles():
        yield
        return
    request = getattr(frappe.local, "request", None)
    if request and (request.path.rstrip("/") not in {
            prefix + rpc for prefix in ("/api/method/", "/api/v1/method/", "/api/v2/method/")
    } or (frappe.form_dict or {}).get("cmd") not in (None, rpc)):
        frappe.throw("请从治疗收费入口办理。", frappe.PermissionError)
    grants = frappe.get_all("User Permission", filters={"user": user, "allow": "Company"},
                            fields=["for_value", "applicable_for", "apply_to_all_doctypes"])
    names = sorted({r.for_value for r in grants if r.apply_to_all_doctypes or r.applicable_for == "Sales Invoice"})
    companies = {r.name for r in access.query("Company", fields=["name"],
                 filters={"name": ["in", names]}, limit=None)} if names else set()
    if not companies:
        frappe.throw("请为收费员设置可办理收费的机构用户权限。", frappe.PermissionError)
    token = _scope.set((user, tuple(sorted(companies))))
    try:
        yield
    finally:
        _scope.reset(token)


def collection_endpoint(**options):
    def decorate(fn):
        @wraps(fn)
        def scoped(*args, **kwargs):
            with _collection_scope(fn.__module__ + "." + fn.__name__):
                return fn(*args, **kwargs)
        return business_whitelist(**options)(scoped)
    return decorate


def companies(user=None):
    current = _scope.get()
    return current[1] if current and current[0] == (user or frappe.session.user) else ()


def completed_source(doctype):
    # The aliases are local to this predicate, including when used inside an order subquery.
    source = {"Rehab Order": "cs.rehab_order", "Rehab Treatment Task": "ct.name",
              "Therapy Session": "cs.name"}[doctype]
    table = "`tab" + doctype + "`"
    allowed = ", ".join(frappe.db.escape(company) for company in companies())
    if not allowed:
        return "1=0"
    return (f"exists(select 1 from `tabTherapy Session` cs join `tabRehab Treatment Task` ct "
            "on ct.name=cs.rehab_treatment_task and ct.therapy_session=cs.name "
            "and ct.company=cs.company and ct.patient=cs.patient and ct.therapy_type=cs.therapy_type "
            "and ct.rehab_order=cs.rehab_order where cs.docstatus=1 and ct.status='Completed' "
            f"and cs.company in ({allowed}) and {source}={table}.name and cs.company={table}.company "
            f"and cs.patient={table}.patient and cs.therapy_type={table}.therapy_type)")


def readable(doc, user=None):
    if not companies(user):
        return False
    from rehab import charge_access as access
    if doc.company not in companies(user) or not access.query("Patient", fields=["name"],
            filters={"name": doc.patient}, limit=1):
        return False
    table = "`tab" + doc.doctype + "`"
    return bool(frappe.db.sql(f"select 1 from {table} where name=%s and " + completed_source(doc.doctype),
                              (doc.name,)))


def check_session(doc):
    if companies() and not readable(doc):
        frappe.throw("只能办理授权机构内已完成治疗的费用。", frappe.PermissionError)


def can_reverse(company=None):
    from rehab.function_access import company_function
    return ("Rehab Refund Reviewer" in individual_functions(frappe.session.user)
            or company_function("Rehab Refund Reviewer",company))


def other_native_right(doctype, user, right, owner=None):
    roles = set(frappe.get_roles(user))
    if ROLE not in roles or user == "Administrator":
        return True
    from rehab.execution_charge_install import MARKER
    from rehab.system_admin_bootstrap import done
    if not done(MARKER + "." + doctype):
        return True
    independent = {row.role for row in frappe.get_meta(doctype).permissions
                   if row.role in roles and row.role != ROLE and not row.permlevel
                   and row.get(right) and (not row.if_owner or owner == user)}
    return bool(independent and frappe.db.exists("Role", {"name": ["in", sorted(independent)], "disabled": 0}))


def native_permission(doc, ptype=None, user=None, permission_type=None, **kwargs):
    user = user or frappe.session.user
    right = ptype or permission_type or "read"
    if right in ("read", "print", "export", "report","select"):
        from rehab.role_scope import finance_read
        if not finance_read(doc,user):return False
    if other_native_right(doc.doctype, user, right, doc.get("owner")):
        return True
    if not companies(user):
        return False
    if doc.doctype == "Customer":
        return bool(frappe.db.sql(
            "select 1 from `tabCustomer` where name=%s and " + linked_customer(user), (doc.name,)))
    return doc.get("company") in companies(user)


def finance_query(doctype, user=None):
    user = user or frappe.session.user
    if companies(user):
        allowed = ", ".join(frappe.db.escape(company) for company in companies(user))
        return f"`tab{doctype}`.company in ({allowed})"
    if other_native_right(doctype, user, "read"):
        return ""
    if other_native_right(doctype, user, "read", user):
        return f"`tab{doctype}`.owner={frappe.db.escape(user)}"
    return "1=0"


def invoice_query(user=None, **kwargs):
    return _with_scope("Sales Invoice",user)


def payment_query(user=None, **kwargs):
    return _with_scope("Payment Entry",user)


def _with_scope(doctype,user):
    from rehab.role_scope import finance_condition
    return " and ".join(f"({term})" for term in (finance_query(doctype,user),finance_condition(doctype,user)) if term)


def account_query(user=None, **kwargs):
    return finance_query("Account", user)


def linked_customer(user):
    from rehab.assessment_api import _query_for
    return ("exists(select 1 from `tabTherapy Session` join `tabPatient` cp "
            "on cp.name=`tabTherapy Session`.patient where cp.customer=`tabCustomer`.name and "
            f"cp.name in ({_query_for('Patient', user)}) and " + completed_source("Therapy Session") + ")")


def customer_query(user=None, **kwargs):
    user = user or frappe.session.user
    if companies(user):
        return linked_customer(user)
    if other_native_right("Customer", user, "read"):
        return ""
    if other_native_right("Customer", user, "read", user):
        return f"`tabCustomer`.owner={frappe.db.escape(user)}"
    return "1=0"
