"""Filtered role history and purpose-bound export. No files are stored on the site."""

import csv
from datetime import date, timedelta
from io import StringIO
import json
import secrets
import unicodedata

import frappe

from rehab import charge_access as A, role_workspace as W, role_scope as S
from rehab.function_access import assigned_functions, business_whitelist, individual_functions
from rehab.screening_api import atomic
from rehab.console.console_role_permissions import digest

EXPORT = "Rehab Audit Exporter"


def filters_for(actor, account, date_from, date_to, risk):
    result = {}
    for key, value in (("owner", actor), ("account", account)):
        if value:
            result[key] = ["like", A.like(value)]
    if risk not in ("", "high"):
        A.fail("请选择有效的风险级别。")
    try:
        start = date.fromisoformat(date_from) if date_from else None
        end = date.fromisoformat(date_to) + timedelta(days=1) if date_to else None
    except ValueError, TypeError, OverflowError:
        A.fail("请核对筛选日期。")
    if start and end and start >= end:
        A.fail("起始日期不能晚于结束日期。")
    if start and end:
        result["creation"] = [
            "between",
            [str(start) + " 00:00:00", str(end - timedelta(days=1)) + " 23:59:59.999999"],
        ]
    elif start:
        result["creation"] = [">=", str(start)]
    elif end:
        result["creation"] = ["<", str(end)]
    return result


def rows(filters):
    for start in range(0, 5000, 100):
        batch = frappe.get_all(
            W.LOG,
            filters=filters,
            fields=["name", "job", "event", "account", "owner", "creation", "reason", "snapshot"],
            order_by="creation desc,name desc",
            limit_start=start,
            limit_page_length=101,
        )
        yield from batch[:100]
        if len(batch) <= 100:
            return
    A.fail("记录较多，请缩小日期或岗位范围。")


def high(row):
    return (
        row.job == W.ADMIN
        or row.event in ("数据权限", "岗位设置", "单据权限", "业务权限", "审计导出")
        or not row.job
    )


def can_export():
    return frappe.session.user == "Administrator" or (
        EXPORT in assigned_functions(frappe.session.user) and not S.restrictions()
    )


def safe(value):
    text = str(value or "")
    first = unicodedata.normalize("NFKC", text).lstrip(" \t\r\n\ufeff\u200b")
    return (
        "'" + text
        if first.startswith(("=", "@", "+", "-")) or text.startswith(("\t", "\r", "\n"))
        else text
    )


def render(rows):
    buf = StringIO(newline="")
    writer = csv.writer(buf, quoting=csv.QUOTE_ALL)
    writer.writerow(
        [
            "记录编号",
            "操作时间",
            "操作人",
            "涉及账号",
            "岗位",
            "变更类型",
            "风险",
            "变更内容",
            "原因",
            "恢复来源",
        ]
    )
    for r in rows:
        details = {
            k: r[k]
            for k in (
                "before",
                "after",
                "settings",
                "limits",
                "changes",
                "individual_rule",
                "special",
                "count",
                "digest",
            )
            if k in r
        }
        writer.writerow(
            [
                safe(x)
                for x in (
                    r.name,
                    r.creation,
                    r.owner,
                    r.account,
                    W.JOBS.get(r.job),
                    r.event,
                    "高风险" if r.high else "一般",
                    json.dumps(details, ensure_ascii=False, sort_keys=True),
                    r.reason,
                    r.restore,
                )
            ]
        )
    return "\ufeff" + buf.getvalue()


@business_whitelist(methods=["POST"])
@atomic
def export(data):
    W._require(people=True)
    actor = frappe.session.user
    if actor != "Administrator" and (EXPORT not in individual_functions(actor) or S.restrictions()):
        A.fail("岗位审计导出需要独立的全局审计导出授权和可见范围。", frappe.PermissionError)
    data = A.payload(data, {"filters", "purpose", "token"})
    filters = A.payload(
        data.get("filters"), {"user", "role", "actor", "account", "date_from", "date_to", "risk"}
    )
    reason = A.text(data.get("purpose"), 300)
    if len(reason) < 5:
        A.fail("请填写至少 5 个字的实际导出用途。")
    token = A.text(data.get("token"), 64, empty=True)
    if token:
        frappe.db.sql("select name from tabUser where name=%s for update", (actor,))
    result = W._history(**filters, exporting=True)
    rows = result["data"]
    if result["more"] or not rows:
        A.fail("仅支持导出 1 至 500 条记录，请调整筛选条件。")
    key = digest([actor, frappe.session.sid, filters, reason, rows])
    prefix = "rehab-job-export:"
    if not token:
        token = secrets.token_hex(32)
        frappe.cache.set_value(prefix + token, key, expires_in_sec=300)
        return A.no_store(dict(token=token, count=len(rows), high=sum(r.high for r in rows)))
    if frappe.cache.get_value(prefix + token, use_local_cache=False) != key:
        A.fail("记录、权限或用途已变化，请重新预览。", frappe.TimestampMismatchError)
    body = render(rows)
    W.record(
        "",
        "审计导出",
        dict(count=len(rows), digest=digest(body), filters=filters, records=[r.name for r in rows]),
        reason=reason,
    )
    frappe.cache.delete_value(prefix + token)
    return A.no_store(dict(csv=body))
