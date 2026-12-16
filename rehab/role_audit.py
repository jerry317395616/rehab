"""One change feed for personnel, native document events and the reviewed job RPCs."""

from contextvars import ContextVar
from functools import wraps

import frappe
from rehab.role_catalog import JOBS, FUNCTIONS, WEBSITE_IDENTITIES

_inside = ContextVar("rehab_role_aggregate_audit", default=False)


def aggregate(method):
    @wraps(method)
    def wrapped(*args, **kwargs):
        token = _inside.set(True)
        try:
            return method(*args, **kwargs)
        finally:
            _inside.reset(token)

    return wrapped


def _jobs(doc):
    values = {r.role for r in doc.roles} if doc else set()
    return [k for k in JOBS if k in values]


def _special(doc):
    return dict(
        enabled=bool(doc and doc.enabled),
        until=str(doc.valid_until) if doc and doc.valid_until else "",
        company=(doc.get("grant_company") or "") if doc else "",
    )


def changed(doc, method=None):
    if (
        _inside.get()
        or frappe.flags.in_install
        or frappe.flags.in_migrate
        or not frappe.db.table_exists("Rehab Role Change")
    ):
        return
    old = doc.get_doc_before_save()
    from rehab.role_workspace import record

    if doc.doctype == "User":
        if doc.name in ("Administrator", "Guest"):
            return
        before, after = _jobs(old), _jobs(doc)
        for key in set(before) ^ set(after):
            record(
                key,
                "添加成员" if key in after else "移除成员",
                dict(before=before, after=after, source="人员或账号管理"),
                account=doc.name,
                reason="人员或账号管理",
            )
    elif doc.doctype == "Rehab Individual Authorization":
        if doc.function_key in WEBSITE_IDENTITIES or doc.function_key not in FUNCTIONS:
            return
        record(
            "",
            "专项授权" if doc.enabled else "撤销专项",
            dict(
                key=doc.function_key,
                label=FUNCTIONS[doc.function_key],
                before=_special(old),
                after=_special(doc),
            ),
            account=doc.account,
            reason=doc.reason,
        )
    elif doc.doctype == "Custom DocPerm" and doc.role in JOBS and doc.parent:
        from rehab.console.console_role_permissions import all_rights, rule_value

        rights = all_rights(doc.parent)
        before = (
            rule_value(doc if method == "after_delete" else old, rights)
            if old or method == "after_delete"
            else None
        )
        after = None if method == "after_delete" else rule_value(doc, rights)
        if before != after:
            record(
                doc.role,
                "单据权限",
                dict(doctype=doc.parent, before=before, after=after),
                reason="原生单据权限变更",
            )
