"""Versioned scale sets, independent of clinical results and personal quick picks."""

import json
from uuid import uuid4

import frappe

from rehab import assessment_api as tasks, charge_access as A, initial_assessment as initial
from rehab import intake_hub, patient_center_api
from rehab.assessment_rules import digest, STAGES
from rehab.function_access import business_whitelist
from rehab.protocol_api import actor_lock, request_key
from rehab.screening_api import atomic

ACTION = "assessment_package_version"


def _admin():
    if frappe.session.user != "Administrator" and "康复系统管理员" not in A.roles():
        A.fail("仅康复系统管理员可维护机构和科室评估套餐。", frappe.PermissionError)


def _scope(company, department=""):
    if not tasks._visible_link("Company", company) or (
        department and not tasks._visible_link("Medical Department", department)
    ):
        A.fail("无法访问所选机构或科室。", frappe.PermissionError)


def _history(company, lock=False):
    rows = frappe.db.sql(
        """select target,actor,creation,extra_json,request_id,request_digest
           from `tabRehab Patient Operation` where action=%s and target=%s
           order by creation desc,name desc"""
        + (" for update" if lock else ""),
        (ACTION, digest(company)),
        as_dict=True,
    )
    return [(json.loads(row.extra_json), row) for row in rows]


def _latest(history):
    current = {}
    for value, _ in history:
        if value["id"] not in current or current[value["id"]]["version"] < value["version"]:
            current[value["id"]] = value
    return current


def _usable(row, catalog):
    return all(i["template"] in catalog for i in row["items"])


@business_whitelist(methods=["GET"])
def options():
    _admin()
    return A.no_store(
        dict(
            companies=frappe.get_list("Company", pluck="name", order_by="name", limit_page_length=0),
            departments=frappe.get_list(
                "Medical Department", pluck="name", order_by="name", limit_page_length=0
            ),
            scales=list(initial._catalog().values()),
        )
    )


@business_whitelist(methods=["GET"])
def listing(company):
    _admin()
    _scope(company)
    history = _history(company)
    visible = {d for d in frappe.get_list("Medical Department", pluck="name", limit_page_length=0)}
    catalog = initial._catalog()
    data = [
        dict(v, actor=r.actor, saved_at=str(r.creation))
        for v, r in history
        if (not v["department"] or v["department"] in visible) and _usable(v, catalog)
    ]
    return A.no_store(data)


def _age(value):
    if value is None:
        return None
    if type(value) is not int or not 0 <= value <= 150:
        A.fail("适用年龄须为 0 至 150 的整数。")
    return value


@business_whitelist(methods=["POST"])
@atomic
def save(data):
    _admin()
    p = A.payload(
        data,
        {
            "request_id",
            "id",
            "version",
            "title",
            "company",
            "department",
            "enabled",
            "stages",
            "min_age",
            "max_age",
            "items",
            "indication",
        },
    )
    actor_lock()
    company, department = A.text(p.get("company")), A.text(p.get("department"), empty=True)
    _scope(company, department)
    frappe.db.sql("select name from tabCompany where name=%s for update", company)
    history = _history(company, True)
    rid = request_key(ACTION, p.get("request_id"))
    for v, row in history:
        if row.request_id == rid:
            if row.request_digest != digest(p):
                A.fail("请勿重复使用保存编号。")
            return A.no_store(v)
    versions = _latest(history)
    code = A.text(p.get("id"), empty=True)
    prior = versions.get(code)
    if code and (not prior or prior["version"] != p.get("version")):
        A.fail("套餐已变化，请刷新后重试。")
    if prior:
        _scope(company, prior["department"])
        if prior["department"] != department:
            A.fail("修订时不能改变套餐所属范围，请新建套餐。")
    title = A.text(p.get("title"), 60)
    if any(
        v["id"] != code and v["title"] == title and v["department"] == department for v in versions.values()
    ):
        A.fail("当前范围已有同名套餐。")
    low, high = _age(p.get("min_age")), _age(p.get("max_age"))
    if low is not None and high is not None and low > high:
        A.fail("最小年龄不能超过最大年龄。")
    stages = p.get("stages")
    if (
        not isinstance(stages, list)
        or not stages
        or any(not isinstance(x, str) or x not in STAGES for x in stages)
    ):
        A.fail("请选择适用评估阶段。")
    if (
        type(p.get("enabled")) is not bool
        or not isinstance(p.get("items"), list)
        or not 1 <= len(p["items"]) <= 30
    ):
        A.fail("请核对启用状态及套餐量表（1 至 30 项）。")
    items, seen = [], set()
    for raw in p["items"]:
        item = A.payload(raw, {"template", "required", "role"})
        name = A.text(item.get("template"))
        role = A.text(item.get("role"), empty=True)
        if (
            name in seen
            or type(item.get("required")) is not bool
            or (role and role not in tasks.ASSESSOR_ROLES)
        ):
            A.fail("请核对量表重复、必选标记及执行岗位。")
        seen.add(name)
        if p["enabled"]:
            try:
                initial.resolved_snapshot(initial.source(name))
            except ValueError as error:
                A.fail(str(error))
        elif not tasks._visible_link("Patient Assessment Template", name):
            tasks._deny()
        items.append(dict(template=name, required=item["required"], role=role))
    value = dict(
        id=code or "AP-" + uuid4().hex[:16],
        version=prior["version"] + 1 if prior else 1,
        title=title,
        company=company,
        department=department,
        stages=list(dict.fromkeys(stages)),
        min_age=low,
        max_age=high,
        indication=A.text(p.get("indication"), 160, empty=True),
        enabled=p["enabled"],
        items=items,
    )
    intake_hub.append(ACTION, digest(company), rid, value, stamp=digest(p))
    return A.no_store(value)


def available(visit, catalog, lock=False):
    from rehab.protocol_permissions import fields_allowed

    age = None
    if fields_allowed("Patient", {"dob"}):
        age = patient_center_api.age(frappe.db.get_value("Patient", visit.patient, "dob"))
    result = []
    for row in _latest(_history(visit.company, lock)).values():
        if not row["enabled"] or (row["department"] and row["department"] != visit.medical_department):
            continue
        low, high = row["min_age"], row["max_age"]
        if low is not None and (age is None or age < low) or high is not None and (age is None or age > high):
            continue
        if _usable(row, catalog):
            result.append(row)
    return result


def check_order(visit, items, lock=False):
    selected = [item for item in (items or []) if isinstance(item, dict) and item.get("package_id")]
    if not selected:
        return
    if lock:
        frappe.db.sql("select name from tabCompany where name=%s for update", visit.company)
    current = {r["id"]: r for r in available(visit, initial._catalog(), lock=lock)}
    for item in selected:
        package = current.get(A.text(item["package_id"]))
        stage = item.get("stage")
        if not package or package["version"] != item.get("package_version") or stage not in package["stages"]:
            frappe.throw("套餐版本、适用范围或阶段已变化，请重新选择。")
        required = {i["template"] for i in package["items"] if i["required"]}
        included = {
            i.get("template")
            for i in selected
            if i["package_id"] == package["id"] and i.get("stage") == stage
        }
        if not required.issubset(included) or not included.issubset(
            {i["template"] for i in package["items"]}
        ):
            frappe.throw("套餐缺少必选量表或包含未知项目，请核对后重新提交。")
