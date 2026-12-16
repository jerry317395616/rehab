"""Review and save additional data limits and immutable role permission baselines."""

import json
import secrets
import frappe
from rehab import (
    charge_access as A,
    role_workspace as W,
    role_scope as S,
    console_job_roles as jobs,
)
from rehab.console import console_permission_policy as policy, console_role_permissions as P
from rehab.role_templates import ADMIN, template
from rehab.screening_api import atomic

VERSION = "岗位模板"


def _can_edit(role, doc):
    scope = policy.authority()
    modules = {
        r.name
        for r in frappe.get_all(
            "Module Def", filters={"app_name": ["in", jobs.PERMISSION_APPS]}, fields=["name"]
        )
        if r.name in {"Rehab", "Healthcare"}
    }
    return bool(
        not doc.disabled
        and (
            scope["supervisor"]
            or (
                role != ADMIN
                and role not in frappe.get_roles()
                and modules
                and modules.issubset(scope["edit_modules"])
                and W.management.actions(doc, W.management.access())["can_edit"]
            )
        )
    )


def _version(role, lock=False):
    rows = frappe.db.sql(
        "select name from `tabRehab Role Change` where job=%s and event=%s order by creation desc,name desc limit 1"
        + (" for update" if lock else ""),
        (role, VERSION),
    )
    return rows[0][0] if rows else ""


def _choices(dt):
    if not A.can(dt, "read"):
        return []
    return [r.name for r in A.query(dt, fields=["name"], limit=None, order_by="name")]


def _scope_view(rule, company, departments):
    if rule["mode"] != "指定部门":
        return rule
    if rule["company"] not in company or set(rule["departments"]) - set(departments):
        return dict(mode="指定部门", company="", departments=[], restricted=True)
    return rule


@frappe.whitelist(methods=["GET"])
def scope(role):
    from rehab.medical_departments import enabled

    doc = W._require(role)
    version, rule = S.latest(role)
    companies = _choices("Company")
    departments = [k for k in _choices("Medical Department") if enabled(k)]
    current = _scope_view(rule, companies, departments)
    return A.no_store(
        dict(
            version=version,
            rule=current,
            can_edit=_can_edit(role, doc) and not current.get("restricted"),
            companies=companies,
            departments=departments,
            modes=list(S.MODES),
            summary=template(role)["scope"],
        )
    )


def _catalog(role):
    W._require(role)
    rows = jobs.get_catalog(role)["objects"]
    return {r["doctype"]: r for r in rows if r["app"] in jobs.PERMISSION_APPS}


def _baseline(role, catalog):
    required = {r["doctype"]: r["required"] for r in template(role)["features"]}
    rules = {}
    stored = {}
    if catalog:
        for row in frappe.get_all(
            "DocPerm", filters={"role": role, "parent": ["in", list(catalog)]}, fields="*"
        ):
            if not row.get("is_app_disabled"):
                stored.setdefault(row.parent, []).append(
                    P.rule_value(row, P.all_rights(row.parent))
                )
    for name, entry in catalog.items():
        if not (name in required or entry["rules"] or name in stored):
            continue
        defaults = stored.get(name, [])
        if name in required and not any(r["if_owner"] for r in defaults):
            base = next((r for r in defaults if not r["permlevel"]), None)
            if not base:
                base = P.rule_value({}, P.all_rights(name))
                defaults.append(base)
            for right in required[name]:
                if right in base["rights"]:
                    base["rights"][right] = 1
        rules[name] = sorted(defaults, key=P.rule_key)
    return rules


@frappe.whitelist(methods=["GET"])
def versions(role, current=1):
    doc = W._require(role)
    if not W.policy.capabilities()["can_view"]:
        A.fail("缺少权限配置授权。", frappe.PermissionError)
    current = A.integer(current, 1, 100000)
    rows = frappe.get_all(
        W.LOG,
        filters={"job": role, "event": VERSION},
        fields=["name", "creation", "owner", "reason"],
        order_by="creation desc,name desc",
        limit_start=(current - 1) * 20,
        limit_page_length=21,
    )
    return A.no_store(
        dict(
            data=rows[:20],
            more=len(rows) > 20,
            can_edit=_can_edit(role, doc),
            version=_version(role),
            builtin=template(role)["version"],
        )
    )


@frappe.whitelist(methods=["GET"])
def compare(role, version=""):
    catalog = _catalog(role)
    if version:
        snapshot = frappe.db.get_value(
            W.LOG, {"name": A.text(version), "job": role, "event": VERSION}, "snapshot"
        )
        if not snapshot:
            A.fail("选择的模板版本不存在。")
        rules = json.loads(snapshot)["rules"]
    else:
        rules = _baseline(role, catalog)
    features = {f["doctype"]: f["feature"] for f in template(role)["features"]}
    diff = []
    for dt, target in rules.items():
        current = catalog.get(dt)
        if not current or target == current["rules"]:
            continue
        diff.append(
            dict(
                doctype=dt,
                label=features.get(dt) or current["label"],
                before=target,
                after=current["rules"],
                editable=current["can_edit"],
            )
        )
    return A.no_store(dict(changes=diff, version=version, partial=bool(set(rules) - set(catalog))))


def _intent(data, lock=False):
    data = A.payload(data, {"role", "event", "reason", "version", "rule", "token", "restore"})
    role = A.text(data.get("role"))
    doc = W._require(role)
    if lock:
        doc = W.get_readable_role(role, for_update=True)
    if not _can_edit(role, doc):
        A.fail("当前账号无权维护该岗位的范围或模板。", frappe.PermissionError)
    event = A.text(data.get("event"))
    reason = A.text(data.get("reason"), 300)
    restore = A.text(data.get("restore"), 64, empty=True)
    if restore and (event != S.EVENT or restore != data.get("version")):
        A.fail("只能恢复该岗位最近一次数据范围变更。")
    if event == S.EVENT:
        version, old = S.latest(role, lock)
        if data.get("version") != version:
            A.fail("范围已变化，请重新核对。", frappe.TimestampMismatchError)
        value = A.payload(data.get("rule"), {"mode", "company", "departments"})
        mode = A.text(value.get("mode"))
        if mode not in S.MODES:
            A.fail("请选择有效的数据范围。")
        view = scope(role)
        if not view["can_edit"]:
            A.fail("当前账号无法核对原有范围。", frappe.PermissionError)
        after = {**S.DEFAULT, "mode": mode}
        if mode == "指定部门":
            company = A.text(value.get("company"))
            depts = value.get("departments")
            if (
                company not in view["companies"]
                or not isinstance(depts, list)
                or not 1 <= len(depts) <= 100
                or any(not isinstance(d, str) or d not in view["departments"] for d in depts)
            ):
                A.fail("请选择可见的机构和在用医疗科室。")
            after.update(company=company, departments=sorted(set(depts)))
        if after == old:
            A.fail("范围未变化。")
        payload = dict(before=old, after=after)
        if restore:
            original = frappe.db.get_value(
                W.LOG, {"name": restore, "job": role, "event": S.EVENT}, "snapshot"
            )
            if not original or json.loads(original)["before"] != after:
                A.fail("恢复内容与原始记录不一致，请重新选择。", frappe.PermissionError)
            payload["restore"] = restore
        summary = payload
    elif event == VERSION:
        version = _version(role, lock)
        catalog = _catalog(role)
        if not catalog:
            A.fail("未找到可见的权限规则。")
        payload = dict(rules={dt: r["rules"] for dt, r in catalog.items()})
        summary = dict(
            count=len(catalog), configured=sum(bool(r["rules"]) for r in catalog.values())
        )
    else:
        A.fail("未知操作。")
    if data.get("version") != version:
        A.fail("岗位范围或模板已变化，请刷新后重试。", frappe.TimestampMismatchError)
    refs = frappe.get_all(
        "Has Role",
        filters={"role": role},
        fields=["parent", "parenttype"],
        order_by="parenttype,parent",
    )
    key = P.digest(
        [
            frappe.session.user,
            frappe.session.sid,
            doc.modified,
            role,
            event,
            payload,
            version,
            reason,
            refs,
        ]
    )
    return (
        key,
        dict(role=role, event=event, reason=reason, snapshot=payload),
        dict(**summary, **W.management.preview_summary(refs)),
    )


@frappe.whitelist(methods=["POST"])
def preview(data):
    key, _, summary = _intent(data)
    token = secrets.token_hex(32)
    frappe.cache.set_value("rehab-governance:" + token, key, expires_in_sec=300)
    return A.no_store(dict(token=token, **summary))


@frappe.whitelist(methods=["POST"])
@atomic
def save(data):
    key, record, _ = _intent(data, True)
    token = A.text((frappe.parse_json(data) if isinstance(data, str) else data).get("token"), 64)
    if frappe.cache.get_value("rehab-governance:" + token, use_local_cache=False) != key:
        A.fail("原配置、成员或依据已变化，请重新预览。", frappe.TimestampMismatchError)
    record["job"] = record.pop("role")
    W.record(**record)
    frappe.cache.delete_value("rehab-governance:" + token)
    return A.no_store(dict(saved=True))
