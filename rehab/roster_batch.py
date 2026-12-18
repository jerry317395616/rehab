"""Session-bound preview for extra shifts and adjustments. All rows commit together."""

import json
from collections import defaultdict
from datetime import timedelta
import frappe
from frappe.utils import getdate, get_datetime, now_datetime
from rehab import (
    charge_access as A,
    roster_api as R,
    roster_console as C,
    roster_detail_console as D,
    staff_project_scope as S,
)
from rehab.roster_rules import AVAILABLE, day, expand
from rehab.roster_renewal import windows
from rehab.roster_board import catalog, workload
from rehab.roster_permissions import roster_department_scope, require_department
from rehab.scheduling_writes import atomic_task_action, controlled_write
from rehab.treatment_execution_role import matches, project_role

PREFIX = "rehab-roster-batch:"
KEYS = (
    "name",
    "modified",
    "action",
    "reason",
    "evidence",
    "mode",
    "projects",
    "staff",
    "dates",
    "periods",
    "kind",
    "selection",
)
CHANGES = ("append", "remove", "time", "sync", "disable")


def identifiers(raw, limit):
    if not isinstance(raw, list) or not 1 <= len(raw) <= limit:
        A.fail(f"请选择 1 至 {limit} 项。")
    keys = [A.text(x) for x in raw]
    if len(set(keys)) != len(keys):
        A.fail("选择内容不能重复。")
    return sorted(keys)


def authorized(doc, user, visible, lock=False):
    # The visible catalog is an upper bound. A missing deny-list is not a credential.
    result = []
    for p in sorted(visible):
        if (
            S.allowed(user, doc.company, p, lock)
            and matches(user, project_role(p, lock))
            and C._visible_link("Therapy Type", p, user)
        ):
            result.append(p)
    return result


def plan_for(data, lock):
    C.access(write=True)
    D.access()
    doc = A.checked(R.PLAN, data.get("name"), "write", lock=lock)
    require_department(doc.company, doc.department)
    A.version(doc, data.get("modified"))
    if not doc.enabled:
        A.fail("请先启用排班计划。")
    return doc


def extra(doc, data, users, labels, lock):
    kind = A.text(data.get("kind"))
    periods = windows(kind, data.get("periods"))
    try:
        dates = [day(v) for v in identifiers(data.get("dates"), 31)]
    except ValueError as exc:
        A.fail(str(exc))
    if len(users) * len(dates) * len(periods) > 100:
        A.fail("一次最多预览 100 个班次。")
    selected = []
    mode = data.get("mode")
    if kind in AVAILABLE:
        if mode not in ("auto", "only", "except"):
            A.fail("请选择项目分配模式。")
        if mode != "auto":
            selected = identifiers(data.get("projects"), 20 if mode == "only" else 500)
        if set(selected) - set(labels):
            A.fail("所选项目不在本科室启用范围内。")
    for user in users:
        candidates = (
            authorized(doc, user, selected if mode == "only" else labels, lock)
            if kind in AVAILABLE
            else []
        )
        chosen = (
            (selected if data.get("mode") == "only" else sorted(set(candidates) - set(selected)))
            if kind in AVAILABLE
            else []
        )
        if kind in AVAILABLE and (not 1 <= len(chosen) <= 20 or set(chosen) - set(candidates)):
            A.fail(
                "人员没有所选项目权限、无可用项目或超过 20 项，请核对人员项目对照或改为指定项目。"
            )
        for date in dates:
            for r in periods:
                yield (
                    user,
                    date,
                    get_datetime(f"{date} {r['start']}"),
                    get_datetime(f"{date} {r['end']}"),
                    dict(kind=kind, projects=chosen),
                )


def copy_week(doc, data, users, lock):
    try:
        first = day(data.get("dates")[0])
    except TypeError, IndexError, KeyError, ValueError:
        A.fail("请选择要排班的目标周。")
    start = first - timedelta(days=7)
    names = A.query(
        R.SLOT,
        fields=["name"],
        filters=dict(
            plan=doc.name,
            enabled=1,
            therapist=["in", users],
            work_date=["between", [start, first - timedelta(days=1)]],
        ),
        order_by="therapist,starts_at,name",
        limit=101,
    )
    if len(names) > 100:
        A.fail("复制超过 100 个班次，请减少所选人员。")
    for n in names:
        r = A.checked(R.SLOT, n.name, lock=lock)
        if r.work_kind not in AVAILABLE:
            continue
        delta = timedelta(days=7)
        yield (
            r.therapist,
            getdate(r.work_date) + delta,
            get_datetime(r.starts_at) + delta,
            get_datetime(r.ends_at) + delta,
            dict(kind=r.work_kind, projects=json.loads(r.projects_json)),
        )


def slot_text(a, b, kind, projects, labels):
    return dict(
        time=f"{a:%H:%M}–{b:%H:%M}",
        kind=kind,
        projects=[labels.get(p, "不可见项目") for p in sorted(projects)],
    )


def check_add(doc, data, lock):
    A.require(R.SLOT, "create")
    users = identifiers(data.get("staff"), 100)
    valid = {p["therapist"] for p in json.loads(doc.people_json)}
    if set(users) - valid:
        A.fail("人员不在本计划中。", frappe.PermissionError)
    for u in users:
        if lock:
            S.lock_account(u)
        C.check_person(u, doc.company, doc.department)
    names = C.readable_users(users)
    labels = catalog(doc.company, doc.department)
    rows = list(
        copy_week(doc, data, users, lock)
        if data["action"] == "copy"
        else extra(doc, data, users, labels, lock)
    )
    if not rows:
        A.fail("未找到可复制的上周工作班次。")
    if sum(len(r[-1]["projects"]) for r in rows) > 1000:
        A.fail("项目班次超过 1000 个，请缩小范围。")
    review = []
    evidence = A.text(data.get("evidence"), 140) if any(r[-1]["projects"] for r in rows) else ""
    for user, date, a, b, rule in rows:
        result = dict(
            date=str(date),
            person=names.get(user, user),
            after=slot_text(a, b, rule["kind"], rule["projects"], labels),
        )
        messages = list(frappe.local.message_log or [])
        try:
            if not getdate(doc.starts_on) <= date <= getdate(doc.ends_on):
                A.fail("目标日期超出计划有效期。")
            if a <= now_datetime():
                A.fail("开始时间已过，请选择当前时间之后的时段。")
            if set(rule["projects"]) - set(labels):
                A.fail("班次含停用或不适用项目。")
            C.check_candidate(doc, user, a, b, rule, lock)
        except (frappe.ValidationError, frappe.PermissionError) as exc:
            result["issue"] = str(exc)
        finally:
            frappe.local.message_log = messages
        review.append(result)
    return review, rows, {u: evidence for u in users}, C.digest([rows, review])


def current_rule(doc, slot):
    date = getdate(slot.work_date)
    if slot.therapist != (slot.generated_for or slot.therapist) or slot.therapist not in {
        p["therapist"] for p in json.loads(doc.people_json)
    }:
        A.fail("已替班、换班或人员范围已变，请单独调整。")
    rules = [
        r for r in expand(json.loads(doc.slots_json), date, date) if r[3]["kind"] == slot.work_kind
    ]
    exact = [r for r in rules if r[1] == get_datetime(slot.starts_at)]
    if len(exact) == 1:
        return exact[0]
    if len(rules) != 1:
        A.fail("无法唯一匹配计划时段，请单独调整。")
    return rules[0]


def intention(doc, slot, data):
    action = data["action"]
    if slot.plan != doc.name or not D.active(slot):
        A.fail("请选择同一计划的启用明细。")
    date = getdate(slot.work_date)
    args = dict(name=slot.name, modified=str(slot.modified), reason=data["reason"])
    previous = set(json.loads(slot.projects_json))
    if action == "disable":
        return dict(args, action="disable")
    if action == "time":
        times = windows(slot.work_kind, data.get("periods"))
        if len(times) != 1:
            A.fail("批量调整时段只可选择一组时间。")
        return dict(
            args,
            action="adjust",
            starts_at=f"{date} {times[0]['start']}:00",
            ends_at=f"{date} {times[0]['end']}:00",
        )
    if action == "sync":
        if not getdate(doc.starts_on) <= date <= getdate(doc.ends_on):
            A.fail("已不在计划有效期内。")
        _, a, b, rule = current_rule(doc, slot)
        chosen = set(rule["projects"])
        if (a, b) != (get_datetime(slot.starts_at), get_datetime(slot.ends_at)):
            return dict(args, action="adjust", starts_at=str(a), ends_at=str(b))
    else:
        projects = set(identifiers(data.get("projects"), 20))
        chosen = previous | projects if action == "append" else previous - projects
    if chosen == previous:
        return None
    if not chosen:
        A.fail("工作班次须保留至少一个项目。")
    if any(not matches(slot.therapist, project_role(p)) for p in chosen - previous):
        A.fail("人员执行岗位不符合新增项目。")
    return dict(args, action="projects", projects=sorted(chosen), evidence=data.get("evidence"))


def check_changes(doc, data, lock):
    selected = data.get("selection")
    if not isinstance(selected, list) or not 1 <= len(selected) <= 100:
        A.fail("请选择 1 至 100 个班次。")
    versions = {A.text(r.get("name")): r.get("modified") for r in selected if isinstance(r, dict)}
    if len(versions) != len(selected):
        A.fail("明细无效或重复。")
    slots = [A.checked(R.SLOT, n, "write") for n in sorted(versions)]
    if lock:
        for user in sorted({s.therapist for s in slots}):
            S.lock_account(user)
    labels = catalog(doc.company, doc.department)
    if data["action"] == "append" and set(identifiers(data.get("projects"), 20)) - set(labels):
        A.fail("只能追加本科室可用项目。")
    names = C.readable_users([s.therapist for s in slots])
    if any(s.plan != doc.name for s in slots):
        A.fail("不能混用不同计划的班次。", frappe.PermissionError)
    tasks = workload(
        doc.company, doc.department, min(s.starts_at for s in slots), max(s.ends_at for s in slots)
    )
    result = []
    ops = []
    states = []
    ranges = defaultdict(list)
    for s in slots:
        A.version(s, versions[s.name])
        row = dict(
            date=str(s.work_date),
            person=names.get(s.therapist, s.therapist),
            before=slot_text(
                get_datetime(s.starts_at),
                get_datetime(s.ends_at),
                s.work_kind,
                json.loads(s.projects_json),
                labels,
            ),
        )
        messages = list(frappe.local.message_log or [])
        try:
            args = intention(doc, s, data)
            if not args:
                row["skip"] = True
                continue
            _, targets, shifts, report, stamp = D.compile_change(D.normalize_intent(args), lock)
            state = targets[s.name]
            after = json.loads(state.projects_json)
            a, b = get_datetime(state.starts_at), get_datetime(state.ends_at)
            if (
                data["action"] == "sync"
                and args["action"] == "adjust"
                and set(current_rule(doc, s)[3]["projects"]) != set(after)
            ):
                row["note"] = "本次先同步时段。确认后请再同步项目。"
            row["after"] = (
                slot_text(a, b, state.work_kind, after, labels) if D.active(state) else None
            )
            if report["issues"]:
                row["issue"] = "；".join(r["message"] for r in report["issues"])
            if args["action"] == "adjust":
                if any(a < end and b > start for start, end in ranges[s.therapist]):
                    A.fail("调整后同批班次相互重叠。")
                ranges[s.therapist].append((a, b))
            if tasks is not None:
                row["booked"] = sum(
                    a < get_datetime(s.ends_at) and b > get_datetime(s.starts_at)
                    for a, b in tasks[s.therapist]
                )
            ops.append((targets, shifts, report))
            states.append(stamp)
        except (frappe.ValidationError, frappe.PermissionError, ValueError) as exc:
            row["issue"] = str(exc)
        finally:
            result.append(row)
            frappe.local.message_log = messages
    return result, ops, {}, C.digest([states, result])


def compile_batch(data, lock=False):
    doc = plan_for(data, lock)
    data["reason"] = C.note(data.get("reason"))
    action = A.text(data.get("action"))
    if action not in ("add", "copy", *CHANGES):
        A.fail("请选择有效操作。")
    fn = check_changes if action in CHANGES else check_add
    report, ops, evidence, stamp = fn(doc, data, lock)
    return (
        doc,
        ops,
        evidence,
        dict(rows=report, can_confirm=bool(ops) and not any(r.get("issue") for r in report)),
        stamp,
    )


@frappe.whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
@roster_department_scope
def preview(data):
    data = A.payload(data, KEYS)
    _, _, _, report, stamp = compile_batch(data)
    token = ""
    if report["can_confirm"]:
        token = frappe.generate_hash(length=40)
        frappe.cache.set_value(
            PREFIX + token,
            dict(user=frappe.session.user, sid=frappe.session.sid, intent=data, stamp=stamp),
            expires_in_sec=300,
        )
    return A.no_store(dict(**report, token=token))


def perform(token):
    saved = frappe.cache.get_value(PREFIX + token)
    if not saved or (saved["user"], saved["sid"]) != (frappe.session.user, frappe.session.sid):
        A.fail("预览已失效，请重新预览。", frappe.PermissionError)
    data = saved["intent"]
    doc, ops, evidence, report, stamp = compile_batch(data, True)
    if not report["can_confirm"] or stamp != saved["stamp"]:
        A.fail("计划、人员或预约已变化，请重新预览。")
    if data["action"] in CHANGES:
        for targets, shifts, result in ops:
            D.apply_change(targets, shifts, result, data["reason"])
        A.audit(doc, "批量调整排班", f"共 {len(ops)} 条 · " + data["reason"])
    else:
        C.write_ready(
            doc,
            ops,
            evidence,
            data["reason"],
            action="Copy" if data["action"] == "copy" else "Extra",
        )
    return dict(plan=doc.name, count=len(ops))


@frappe.whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
@roster_department_scope
def confirm(data):
    from rehab.operations_v13_store import run_once

    C.access(write=True)
    token = A.text(A.payload(data, ["token"]).get("token"), 40)
    key = C.digest(["roster_batch", frappe.session.user, frappe.session.sid, token])
    return A.no_store(
        run_once(
            "roster_batch",
            key,
            {"preview": key},
            lambda: perform(token),
            lambda r: A.checked(R.PLAN, r["plan"], "write"),
        )
    )


@frappe.whitelist(methods=["POST"])
@roster_department_scope
def common(data):
    data = A.payload(data, ("company", "department", "staff"))
    C.access(write=True)
    if not (A.can(R.PLAN, "create") or A.can(R.PLAN, "write")):
        A.fail("无排班权限。", frappe.PermissionError)
    org = A.checked("Company", data.get("company")).name
    dep = A.checked("Medical Department", data.get("department")).name
    require_department(org, dep)
    users = identifiers(data.get("staff"), 100)
    labels = catalog(org, dep)
    scope = frappe._dict(company=org)
    shared = set(labels)
    for user in users:
        C.check_person(user, org, dep)
        shared.intersection_update(authorized(scope, user, shared))
    return A.no_store([dict(value=p, label=labels[p]) for p in sorted(shared)])
