"""Opt-in rolling generation. A plan revision and its approving operator are inseparable."""

import json
from datetime import timedelta
import frappe
from frappe.utils import getdate, now_datetime
from rehab import charge_access as A, roster_api as R, roster_console as C
from rehab.roster_permissions import roster_department_scope, require_department
from rehab.roster_rules import AVAILABLE, KINDS, normalize_slots
from rehab.scheduling_writes import atomic_task_action, controlled_write

FIELD = "rehab_roster_controls"
JOB = "rehab.roster_renewal.tick"
CRON = "10 2 * * *"


def install():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    field = frappe.get_meta(R.PLAN).get_field(FIELD)
    if not field:
        create_custom_fields(
            {
                R.PLAN: [
                    dict(
                        fieldname=FIELD,
                        label="排班模板和续排授权",
                        fieldtype="Long Text",
                        read_only=1,
                        hidden=1,
                        no_copy=1,
                        print_hide=1,
                    )
                ]
            },
            update=False,
        )
    elif field.fieldtype != "Long Text" or not field.read_only:
        frappe.throw("排班控制字段冲突。")


def install_job():
    from frappe.core.doctype.scheduled_job_type.scheduled_job_type import insert_single_event

    insert_single_event("Cron", JOB, CRON)
    if not frappe.db.exists("Scheduled Job Type", dict(method=JOB)):
        frappe.throw("续排任务尚未建立。")


def settings(doc):
    return json.loads(doc.get(FIELD) or "{}")


def controls(doc):
    if FIELD not in A.fields(R.PLAN, [FIELD]):
        return dict(days=0, templates=[], notice="排班设置尚不可用", configured=False)
    value = settings(doc)
    days = value.get("days", 0)
    current = days and value.get("revision") == doc.revision
    return dict(
        configured=True,
        days=days if current else 0,
        templates=value.get("templates", []),
        notice="计划已变更，自动续排已暂停，请重新核对并开启。"
        if days and not current
        else value.get("notice", ""),
        last_run=value.get("last_run", ""),
        last_count=value.get("last_count", 0),
    )


def windows(kind, periods):
    if kind not in KINDS or not isinstance(periods, list) or not 1 <= len(periods) <= 4:
        A.fail("请配置 1 至 4 个有效时段。")
    try:
        rules = normalize_slots(
            [
                dict(
                    weekday=0,
                    kind=kind,
                    start=r.get("start"),
                    end=r.get("end"),
                    projects=["period"] if kind in AVAILABLE else [],
                )
                for r in periods
                if isinstance(r, dict)
            ]
        )
    except ValueError as exc:
        A.fail(str(exc))
    if len(rules) != len(periods):
        A.fail("时段格式错误。")
    return [dict(start=r["start"], end=r["end"]) for r in rules]


def store(doc, value):
    frappe.db.set_value(
        R.PLAN, doc.name, FIELD, json.dumps(value, ensure_ascii=False), update_modified=False
    )


@frappe.whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
@roster_department_scope
def configure(data):
    data = A.payload(
        data, ("name", "modified", "action", "days", "reason", "label", "periods", "kind")
    )
    C.access(write=True)
    doc = A.checked(R.PLAN, data.get("name"), "write", lock=True)
    require_department(doc.company, doc.department)
    A.version(doc, data.get("modified"))
    if FIELD not in A.fields(R.PLAN, [FIELD]):
        A.fail("当前账号无法读取排班设置。", frappe.PermissionError)
    value = settings(doc)
    action = data.get("action")
    if action == "renew":
        days = A.integer(data.get("days"), 0, 30)
        if days not in (0, 7, 14, 30):
            A.fail("请选择续排周期。")
        reason = C.note(data.get("reason"))
        if days:
            C.access(doctype=R.SLOT)
            A.require(R.SLOT, "create")
            if not C.present(doc)["can_generate"]:
                A.fail("请核对计划有效期、人员和生成权限。")
            if not frappe.db.exists("Scheduled Job Type", dict(method=JOB, stopped=0)):
                A.fail("自动续排定时任务未启用。")
        value.update(
            days=days,
            actor=frappe.session.user,
            revision=doc.revision,
            notice="",
            last_run="",
            last_count=0,
        )
        label = (f"开启自动续排 {days} 天" if days else "关闭自动续排") + " · " + reason
    elif action in ("template", "remove"):
        name = A.text(data.get("label"), 36)
        templates = value.get("templates", [])
        if action == "template":
            if any(r["label"] == name for r in templates):
                A.fail("模板名称重复。")
            if len(templates) >= 20:
                A.fail("每个计划最多保存 20 个模板。")
            templates.append(
                dict(
                    label=name,
                    kind=data.get("kind"),
                    periods=windows(data.get("kind"), data.get("periods")),
                )
            )
            label = "保存班次模板 " + name
        else:
            templates = [r for r in templates if r["label"] != name]
            label = "删除班次模板 " + name
        value["templates"] = templates
    else:
        A.fail("未知排班设置。")
    frappe.db.set_value(R.PLAN, doc.name, FIELD, json.dumps(value, ensure_ascii=False))
    A.audit(doc, "排班设置", label)
    return A.no_store(dict(name=doc.name))


@roster_department_scope
def renew(name):
    """Do not call as a system fallback when the original grant has expired."""
    if not frappe.db.get_value("User", frappe.session.user, "enabled"):
        A.fail("续排授权人已停用。", frappe.PermissionError)
    C.access(write=True)
    doc = A.checked(R.PLAN, name, "write", lock=True)
    require_department(doc.company, doc.department)
    value = settings(doc)
    days = value.get("days")
    if (
        not doc.enabled
        or days not in (7, 14, 30)
        or value.get("actor") != frappe.session.user
        or value.get("revision") != doc.revision
        or str(value.get("last_run", ""))[:10] == str(getdate())
    ):
        return
    first = max(getdate(), getdate(doc.starts_on))
    last = min(getdate() + timedelta(days=days - 1), getdate(doc.ends_on))
    if last < first:
        return
    people = json.loads(doc.people_json)
    # Work one date at a time. Existing, stopped or swapped rows retain the original day.
    created = blocked = 0
    while first <= last:
        intent = dict(
            name=name,
            modified=str(doc.modified),
            starts_on=str(first),
            ends_on=str(first),
            therapists=[p["therapist"] for p in people],
        )
        _, rows, counts, ready, evidence = C.compile_generation(intent, lock=True)
        # Generation protects a whole person-day. Avoid making a partial day permanent.
        conflicts = {r["therapist"] for r in rows if r["status"] == "Blocked"}
        blocked += counts["Blocked"] + sum(r[0] in conflicts for r in ready)
        ready = [r for r in ready if r[0] not in conflicts]
        if ready:
            created += C.write_ready(doc, ready, evidence, "按审核计划自动续排", action="Renew")[
                "created"
            ]
        first += timedelta(days=1)
    value.update(
        last_run=str(now_datetime()),
        last_count=created,
        notice=f"自动续排中有 {blocked} 个时段因同日冲突未生成，请在生成排班中复核。"
        if blocked
        else "",
    )
    store(doc, value)


def tick():
    if not frappe.get_meta(R.PLAN).has_field(FIELD):
        return
    prior = frappe.session.user
    try:
        for r in frappe.get_all(
            R.PLAN,
            fields=["name", FIELD],
            filters={FIELD: ["is", "set"], "enabled": 1, "ends_on": [">=", getdate()]},
        ):
            value = settings(r)
            if not value.get("days") or not value.get("actor"):
                continue
            try:
                frappe.set_user(value["actor"])
                renew(r.name)
                frappe.db.commit()
            except Exception:
                frappe.db.rollback()
                frappe.set_user(prior)
                current = frappe.get_doc(R.PLAN, r.name, for_update=True)
                if settings(current) == value:
                    value.update(
                        notice="自动续排未完成，请核对启用人的排班权限、人员资质与计划范围。"
                    )
                    store(current, value)
                frappe.log_error("排班自动续排失败", frappe.get_traceback())
                frappe.db.commit()
            finally:
                frappe.set_user(prior)
    finally:
        frappe.set_user(prior)
