"""Doctor workstation presets. Only relative, non-patient scheduling data is shared."""

import json
from uuid import uuid4

import frappe

from rehab import charge_access as access, clinical_v8_store as store, doctor_pathway as pathway
from rehab import doctor_workstation as station, intake_hub, plan_schedule
from rehab.assessment_rules import digest
from rehab.function_access import business_whitelist
from rehab.protocol_api import actor_lock, request_key
from rehab.screening_api import atomic

VERSION = "course_preset_version"
STAR = "course_preset_star"


def _scope(visit):
    user = frappe.session.user
    department = visit.medical_department
    personal = digest(["personal", visit.company, user])
    targets = {"personal": personal}
    if department and any(r.department == department for r in station.identities(visit.company)):
        targets["department"] = digest(["department", visit.company, department])
    return targets


def _events(action, targets, lock=False):
    rows = frappe.db.sql(
        """select extra_json,request_id,request_digest,actor,creation from `tabRehab Patient Operation`
        where action=%s and target in %s order by creation desc,name desc"""
        + (" for update" if lock else ""),
        (action, tuple(targets)),
        as_dict=True,
    )
    return [(json.loads(row.extra_json), row) for row in rows]


def _latest(events):
    out = {}
    for data, _ in events:
        out.setdefault(data["id"], data)
    return out


def _catalog(visit):
    settings = ["", "Bedside"] if visit.doctype == station.V.IP else [""]
    return {
        p["value"]: p
        for care in settings
        for p in station.treatment_project_choices(
            "", station.project_care_field(visit, care), "", directory=True
        )
    }


def _review(visit, value):
    user = frappe.session.user
    return (
        value["scope"] == "department"
        and value["status"] == "pending"
        and value["owner"] != user
        and pathway._review_role(user, visit.company)
    )


def _visible(visit, value):
    return (
        value["status"] == "active"
        or value["owner"] == frappe.session.user
        or _review(visit, value)
    )


def _get(visit, rows, ref):
    ref = access.payload(ref, {"id", "version"})
    item = rows.get(access.text(ref.get("id")))
    if not item or not _visible(visit, item):
        store.deny()
    if type(ref.get("version")) is not int or item["version"] != ref["version"]:
        access.fail("模板已更新，请刷新模板库后重新选择。")
    return item


def resolve(visit, ref):
    value = _get(visit, _latest(_events(VERSION, _scope(visit).values(), True)), ref)
    if value["status"] != "active":
        access.fail("该模板尚未通过复核或已停用。")
    store.rule(plan_schedule.template, value["body"], _catalog(visit))
    return {k: value[k] for k in ("id", "title", "version", "scope")}


@business_whitelist(methods=["GET"])
def listing(key):
    station.clinician()
    visit = station.source(key, active=True)
    scope = _scope(visit)
    stars = _latest(_events(STAR, [scope["personal"]]))
    catalog = _catalog(visit)
    result = []
    for value in _latest(_events(VERSION, scope.values())).values():
        if not _visible(visit, value) or value["status"] == "retired":
            continue
        blocker = ""
        try:
            plan_schedule.template(value["body"], catalog)
        except ValueError as error:
            blocker = str(error)
        result.append(
            dict(
                id=value["id"],
                title=value["title"],
                scope=value["scope"],
                version=value["version"],
                status=value["status"],
                own=value["owner"] == frappe.session.user,
                author=value["owner"],
                reviewable=_review(visit, value),
                note=value.get("note"),
                favorite=stars.get(value["id"], {}).get("favorite", False),
                blocker=blocker,
                body=None if blocker else value["body"],
            )
        )
    return access.no_store(
        dict(rows=result, department=visit.medical_department if "department" in scope else None)
    )


@business_whitelist(methods=["POST"])
@atomic
def change(data):
    args = access.payload(
        data, {"key", "request_id", "action", "ref", "scope", "title", "body", "note", "favorite"}
    )
    station.clinician()
    actor_lock()
    visit = station.source(args["key"], active=True)
    scope = _scope(visit)
    user = frappe.session.user
    action = access.text(args.get("action"))
    if action not in ("save", "approve", "return", "retire", "favorite"):
        access.fail("请选择有效的模板操作。")
    event = STAR if action == "favorite" else VERSION
    rid = request_key(event, args.get("request_id"))
    stamp = digest(args)
    frappe.db.sql("select name from tabCompany where name=%s for update", visit.company)
    history = _events(VERSION, scope.values(), True)
    for prev, row in _events(STAR, [scope["personal"]], True) if event == STAR else history:
        if row.request_id == rid:
            if row.actor != user or row.request_digest != stamp:
                access.fail("请勿重复使用保存编号。")
            return access.no_store(dict(id=prev["id"], version=prev["version"]))
    latest = _latest(history)
    prior = _get(visit, latest, args["ref"]) if action != "save" or args.get("ref") else None
    if action == "favorite":
        if prior["status"] != "active" or type(args.get("favorite")) is not bool:
            access.fail("只能收藏可用模板。")
        value = dict(id=prior["id"], version=prior["version"], favorite=args["favorite"])
        target = scope["personal"]
    elif action == "save":
        level = access.text(args.get("scope"))
        if prior and prior["scope"] == "department" and prior["status"] == "active":
            access.fail("请将调整后的安排另存为新模板，通过复核后再停用原模板。")
        if (
            level not in scope
            or prior
            and (
                prior["owner"] != user
                or prior["scope"] != level
                or prior["status"] not in ("returned", "active")
            )
        ):
            store.deny()
        title = access.text(args.get("title"), 60)
        if any(
            v is not prior
            and v["scope"] == level
            and v["title"] == title
            and v["status"] != "retired"
            for v in latest.values()
        ):
            access.fail("该范围下已有同名模板，请更换名称或修订原模板。")
        body = store.rule(plan_schedule.template, args.get("body"), _catalog(visit))
        value = dict(
            id=prior["id"] if prior else uuid4().hex,
            version=prior["version"] + 1 if prior else 1,
            scope=level,
            title=title,
            owner=user,
            body=body,
            status="active" if level == "personal" else "pending",
        )
        target = scope[level]
    else:
        if action == "retire":
            if prior["owner"] != user or prior["status"] == "retired":
                store.deny()
            value = dict(prior, status="retired")
        else:
            if not _review(visit, prior):
                store.deny()
            if action == "approve":
                store.rule(plan_schedule.template, prior["body"], _catalog(visit))
            value = dict(
                prior,
                status="active" if action == "approve" else "returned",
                note=access.text(args.get("note"), 300),
            )
        target = scope[prior["scope"]]
    intake_hub.append(event, target, rid, value, stamp=stamp)
    return access.no_store(dict(id=value["id"], version=value["version"]))
