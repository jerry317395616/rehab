"""Per-encounter outpatient queue. Append receipts under the same lock as doctor start."""

import json

import frappe
from frappe.utils import getdate, now_datetime

from rehab import charge_access as A, patient_visit_console as V, waiting_rules as rules
from rehab.assessment_rules import digest
from rehab.function_access import business_whitelist
from rehab.protocol_api import actor_lock, request_key
from rehab.role_catalog import BOOKING
from rehab.screening_api import atomic

PREFIX = "patient_visit_queue_"
ACTIONS = [PREFIX + name for name in rules.EVENTS]


def strict():
    return frappe.conf.get("rehab_require_outpatient_checkin") in (1, "1", True)


def events(visits, lock=False):
    pairs = {d.name: d.patient for d, _, _ in visits if d.doctype == V.PE}
    if not pairs:
        return {}
    rows = frappe.db.sql(
        """select name, target, patient, action, creation, extra_json from `tabRehab Patient Operation`
           where target in %s and action in %s order by creation desc, name desc"""
        + (" for update" if lock else ""),
        (tuple(pairs), tuple(ACTIONS)),
        as_dict=True,
    )
    result = {}
    for row in rows:
        if pairs.get(row.target) != row.patient:
            continue
        action = row.action.removeprefix(PREFIX)
        item = result.setdefault(
            row.target,
            dict(
                event=action,
                version=row.name,
                at=str(row.creation),
                arrival=None,
                called=None,
            ),
        )
        if action in ("call", "recall") and not item["called"]:
            item["called"] = str(row.creation)
        if action in ("arrive", "requeue"):
            item["arrival"] = str(row.creation)
            for change in json.loads(row.extra_json or "{}").get("changes", []):
                if change.get("field") == "queue_ticket":
                    item["ticket"] = change["after"]
    return result


def current(doc, lock=False):
    return events([(doc, None, "")], lock).get(doc.name, {})


def check_care(doc, lock=False):
    if doc.doctype != V.PE:
        return
    if doc.status == "Cancelled" or doc.docstatus == 2:
        A.fail("本次门诊已退诊或作废，请核对就诊记录。")
    if doc.docstatus or V.started(doc.name, lock):
        return
    event = current(doc, lock).get("event")
    if event in ("withdraw", "absent", "miss"):
        A.fail("本次门诊已退诊、过号或未到诊，请先核对候诊状态。")
    if strict() and event in (None, "redirect") and not V.has_rehab_links(doc.name, lock):
        A.fail("院内启用了签到，请先在候诊管理确认到诊。")


def may_handle(doc):
    if not V.P.can_access_encounter(doc, "write"):
        return False
    if frappe.session.user == "Administrator" or "康复系统管理员" in A.roles():
        return True
    scope = V.P.registrar_scope(frappe.session.user) if BOOKING in A.roles() else None
    return bool(
        (scope and scope.includes(doc.company, doc.medical_department)) or V.clinical_actor(doc)
    )


def available(doc, phase, info):
    if phase not in ("registered", "waiting", "called", "missed", "absent"):
        return []
    if (
        doc.docstatus
        or doc.status not in ("Open", None, "")
        or V.limitation(doc)
        or not V.occurred(doc)
        or not may_handle(doc)
        or V.has_rehab_links(doc.name)
    ):
        return []
    linked = bool(
        doc.appointment
        or doc.get("diagnosis")
        or doc.get("symptoms")
        or doc.get("encounter_comment")
    )
    result = rules.options(
        phase,
        bool(info.get("arrival")),
        today=getdate(doc.encounter_date) == getdate(),
        linked=linked,
    )
    if "practitioner" not in A.fields(V.PE, ("practitioner",), "write"):
        result = [v for v in result if v != "redirect"]
    return result


def order(doc, phase, info, fallback):
    return rules.rank(phase, info.get("event"), info.get("at") or fallback, doc.name)


@business_whitelist(methods=["POST"])
def board(data):
    from rehab.doctor_reception import reception_states

    V.access()
    p = A.payload(
        data, ("company", "department", "practitioner", "keyword", "state", "page", "size", "date")
    )
    day = str(getdate(p.get("date") or None))
    size = A.integer(p.get("size", 20), 1, 100)
    offset = (A.integer(p.get("page", 1), 1, 100000) - 1) * size
    state = A.text(p.get("state"), 40, empty=True)
    names = (
        "registered",
        "waiting",
        "called",
        "active",
        "missed",
        "absent",
        "withdrawn",
        "completed",
        "cancelled",
        "other",
    )
    if state and state not in names:
        A.fail("候诊状态无效。")
    doctor = A.text(p.get("practitioner"), empty=True)
    query = A.text(p.get("keyword"), 120, empty=True)
    by_number = query.startswith("#") and query[1:].isdigit()
    visits = V.visit_rows(
        keyword="" if by_number else query,
        company=A.text(p.get("company"), empty=True),
        department=A.text(p.get("department"), empty=True),
        practitioners=(doctor,) if doctor else (),
        kind="outpatient",
        date_from=day,
        date_to=day,
    )
    info = events(visits)
    if by_number:
        ticket = query[1:].zfill(4)
        visits = [v for v in visits if info.get(v[0].name, {}).get("ticket") == ticket]
    states, _ = reception_states(visits, info)
    counts = dict.fromkeys(names, 0)
    filtered = []
    for doc, person, base in visits:
        phase = states[doc.name]
        counts[phase] += 1
        if not state or state == phase:
            filtered.append((doc, person, base))
    filtered.sort(key=lambda r: order(r[0], states[r[0].name], info.get(r[0].name, {}), r[2]))
    rows = []
    for doc, person, _ in filtered[offset : offset + size]:
        row = V.public(doc, person)
        phase = states[doc.name]
        flow = info.get(doc.name, {})
        row.update(reception_state=phase, flow=flow, actions=available(doc, phase, flow))
        rows.append(row)
    return A.no_store(
        dict(
            rows=rows,
            total=len(filtered),
            counts=counts,
            day=day,
            today=str(getdate()),
            strict=strict(),
            updated=str(now_datetime()),
        )
    )


@business_whitelist(methods=["POST"])
@atomic
def change(data):
    from rehab.doctor_reception import reception_states

    p = A.payload(
        data, ("key", "patient", "modified", "version", "request_id", "action", "reason", "doctor")
    )
    action = A.text(p.get("action"), 40)
    if action not in rules.EVENTS or V.ref(p.get("key"))[0] != V.PE:
        A.fail("请选择有效门诊与候诊操作。")
    actor_lock()
    request_key("outpatient-flow", p.get("request_id"))
    previous = V.replay(p)
    if previous:
        previous["ticket"] = current(V.checked(previous["key"])).get("ticket")
        return previous
    patient = A.text(p.get("patient"))
    V.R.checked(patient, lock=True)
    doc = V.checked(p["key"], "write", lock=True)
    if patient != doc.patient:
        A.fail("请核对本次门诊患者。", frappe.PermissionError)
    A.version(doc, p.get("modified"))
    info = current(doc, True)
    if (p.get("version") or "") != info.get("version", ""):
        A.fail("候诊状态已变化，请刷新核对。")
    phase = reception_states([(doc, None, "")], {doc.name: info})[0][doc.name]
    if action not in available(doc, phase, info) or V.started(doc.name, True):
        A.fail("当前门诊状态或岗位不允许此操作，请刷新候诊队列。")
    reason = V.plain(p.get("reason"), 500) if action in rules.REASONS else "门诊候诊办理"
    delta = []
    if V.has_rehab_links(doc.name, True):
        A.fail("已有临床资料，请先核对关联业务。")
    if action == "redirect":
        target = A.text(p.get("doctor"))
        if doc.practitioner == target:
            A.fail("请选择其他接诊医生。")
        doc, before, _, _ = V.prepare(
            dict(
                key=p["key"],
                modified=p["modified"],
                values={"practitioner": target},
                queue_redirect=True,
            ),
            True,
        )
        delta = V.changes(doc, before, {"practitioner": target})
        if V.duplicate_state(doc, True)[0]["has_possible_duplicates"]:
            A.fail("目标科室已有未完成门诊，请先核对。")
    if action == "withdraw":
        doc.status = "Cancelled"
    if action in ("withdraw", "redirect"):
        with V.operation(doc, "queue_redirect" if action == "redirect" else "save"):
            doc.save(ignore_permissions=True)
        if action == "withdraw" and doc.status != "Cancelled":
            A.fail("原生就诊状态已变化，未办理退诊。")
    ticket = info.get("ticket")
    if action in ("arrive", "requeue") and not ticket:
        ticket = issue_ticket()
        delta.append(dict(field="queue_ticket", label="候诊号", before="", after=ticket))
    if action == "redirect" and info.get("arrival"):
        action = "redirect_signed"
    V.record(doc, p["request_id"], "queue_" + action, digest(p), reason, delta)
    return A.no_store(dict(key=p["key"], replayed=False, ticket=ticket))


def issue_ticket():
    from frappe.model.naming import make_autoname

    # One sequence per site day. Tickets contain no patient identifiers.
    return make_autoname("RHC-" + getdate().strftime("%Y%m%d") + "-.####").rsplit("-", 1)[-1]
