"""One read-only measurement per short-lived, patient-bound assessment session."""

from copy import deepcopy
from datetime import timedelta
import json
import re
from uuid import uuid4

import frappe
from frappe.utils import get_datetime, now_datetime, getdate, get_system_timezone

from rehab import assessment_api as tasks, assessment_workbench_api as bench
from rehab import assessment_capture_rules as rules, assessment_coordination as team
from rehab import (
    assessment_profile_sources as profiles,
    assessment_self,
    charge_access as access,
    intake_hub,
)
from rehab.assessment_rules import digest, snapshot_from_task, validate_note
from rehab.assessment_profile_rules import frozen_snapshot
from rehab.assessment_context import require_initial_date
from rehab.assessment_runtime import task_context
from rehab.equipment_availability import availability
from rehab.function_access import business_whitelist, assigned_functions
from rehab.protocol_api import actor_lock, request_key
from rehab.role_catalog import JOBS
from rehab.screening_api import atomic
from rehab.workbench_v15_tasks import encounter, active_visit

EVENT = "assessment_capture"
PENDING = ("open", "received", "isolated")
WINDOW = 15
HOOK = "rehab_v13_device_batch_verifier"
RESOURCE = "Rehab Resource"


def _events(task, lock=False):
    rows = frappe.db.sql(
        """select name,creation,actor,extra_json,request_id,request_digest from `tabRehab Patient Operation`
        where action=%s and target=%s and patient=%s and encounter_key=%s
        order by creation desc,name desc"""
        + (" for update" if lock else ""),
        (EVENT, task.name, task.patient, encounter(task)),
        as_dict=True,
    )
    return [
        dict(
            json.loads(r.extra_json),
            event=r.name,
            at=str(r.creation),
            actor=r.actor,
            request=r.request_id,
            stamp=r.request_digest,
        )
        for r in rows
    ]


def workspace(task):
    if (
        not encounter(task)
        or task.assigned_to != frappe.session.user
        or task.assigned_role not in tasks._roles()
    ):
        return None
    events = _events(task) if task.get("scoring_profile_json") else []
    if (task.docstatus or task.status == "Completed") and not events:
        return None
    return events[0]["status"] if events else "idle"


def guard_edit(task):
    if not task.get("scoring_profile_json"):
        return
    events = _events(task, True)
    if events and events[0]["status"] in PENDING:
        frappe.throw("设备采集尚未办结，请在设备采集中核对或结束本次接收。")


def _write(task, entry, key, stamp):
    return intake_hub.append(
        EVENT, task.name, key, entry, person=task.patient, encounter=encounter(task), stamp=stamp
    )


def _gateway(account):
    return (
        account not in ("Administrator", "Guest")
        and "Rehab Device Gateway" in assigned_functions(account)
        and not (set(frappe.get_roles(account)) & (set(JOBS) | {"System Manager"}))
    )


def _settings():
    entries = frappe.conf.get("rehab_assessment_devices")
    return [c for c in entries if isinstance(c, dict)] if isinstance(entries, list) else []


def _configs(task, snap):
    scoring = snap["scoring_profile"]
    return [
        c
        for c in _settings()
        if (c.get("template"), c.get("profile_digest"), c.get("company"), c.get("department"))
        == (task.assessment_template, scoring["content_digest"], task.company, task.department)
    ]


def _snapshot(task, lock):
    if (
        not tasks.task_permission(task, "write", user=task.assigned_to)
        or task.docstatus
        or not task.due_date
        or getdate(task.due_date) < getdate()
    ):
        frappe.throw("任务已关闭、逾期或不可编辑。")
    active_visit(task)
    require_initial_date(task.patient_encounter, task.stage, task.due_date)
    if (
        task.patient_encounter
        and frappe.db.get_value(
            "Patient Encounter", task.patient_encounter, "docstatus", for_update=lock
        )
        != 0
    ):
        frappe.throw("本次门诊已结束。")
    coord = team.state(task, lock)
    if coord["transfer"] or coord["issue"]:
        frappe.throw("请先办理交接或解除任务异常。")
    if assessment_self._latest(task, lock).get("action") in assessment_self.OPEN:
        frappe.throw("请先处理患者自评。")
    snap = frozen_snapshot(snapshot_from_task(task))
    if not snap.get("scoring_profile") or digest(snap) != task.template_digest:
        frappe.throw("需要当前已发布的量表版本。")
    profiles.require_published(task, snap["scoring_profile"], lock)
    return snap


def _binding(task, snap, device, lock=False, from_time=None):
    matched = [c for c in _configs(task, snap) if c.get("device") == device]
    if len(matched) != 1:
        raise ValueError("设备与量表映射未配置或不唯一。")
    config = matched[0]
    rules.configuration(config, snap)
    if len(frappe.get_hooks(HOOK) or []) != 1 or not _gateway(config["gateway"]):
        raise ValueError("设备网关授权或厂商验签适配未就绪。")
    resource = frappe.get_doc(RESOURCE, device, for_update=lock)
    if (
        resource.company,
        resource.department,
        resource.resource_type,
        resource.equipment_identifier,
    ) != (task.company, task.department, "Equipment", config["identifier"]):
        raise ValueError("设备档案、物理标识或所属科室已变更。")
    now = now_datetime()
    health = availability(resource, from_time or now, now + timedelta(seconds=1), lock=lock)
    if not health["available"]:
        raise ValueError("；".join(health["reasons"]))
    return config, resource


def _public(entry):
    keys = (
        "status",
        "at",
        "device",
        "title",
        "protocol",
        "firmware",
        "approval",
        "opened",
        "expires",
        "record",
        "captured",
        "rows",
        "reason",
        "receipt",
        "mode",
    )
    out = {k: entry[k] for k in keys if k in entry}
    if entry.get("status") == "open":
        out["session"] = entry["session"]
    return out


def _version(task, last):
    return digest([str(task.modified), task.name, task.template_digest, last.get("event")])


def _view(task):
    events = _events(task)
    last = events[0] if events else {}
    form = dict(
        version=_version(task, last),
        modified=str(task.modified),
        devices=[],
        timezone=get_system_timezone(),
        current=_public(last) if last else None,
        history=[_public(e) for e in events if e["status"] in ("adopt", "cancel")][:20],
    )
    if task.docstatus or task.status == "Completed":
        return dict(form, blocked="已归档，仅供核对。")
    if not _settings():
        return dict(
            form,
            blocked="本机构尚未配置评估设备映射。请联系管理员核对设备台账、量表版本及网关协议，仍可手工评估。",
        )
    try:
        snap = _snapshot(task, False)
        if last.get("status") in PENDING:
            if last["status"] == "open" and now_datetime() >= get_datetime(last["expires"]):
                return dict(form, blocked="接收已超时，请结束接收后重新发起。")
            if last["status"] == "isolated":
                return form
            _live(task, last, snap, False)
            return form
        reasons = []
        for row in _configs(task, snap):
            try:
                cfg, resource = _binding(task, snap, row.get("device"))
                form["devices"].append(
                    dict(
                        value=resource.name,
                        label=resource.resource_name,
                        code=resource.display_label,
                        protocol=cfg["protocol"],
                        firmware=cfg["firmware"],
                        approval=cfg["approval"],
                        fields=cfg["fields"],
                        stamp=digest(cfg),
                    )
                )
            except ValueError, frappe.DoesNotExistError:
                reasons.append("有设备未通过台账、巡检、字段映射或网关授权核验。")
        if not form["devices"]:
            form["blocked"] = reasons[0] if reasons else "当前科室与量表版本尚未关联设备。"
    except ValueError, frappe.ValidationError, frappe.PermissionError, frappe.DoesNotExistError:
        form["blocked"] = (
            "接收窗口已过期，或任务、量表、设备资格已变化。请核对就诊、待办自评和交接状态。"
        )
    return form


def _staff(name, lock=False):
    name = access.text(name)
    bench.access(detail=True, own_task=name)
    if not lock:
        doc = tasks._read_task(name)
        if (
            not encounter(doc)
            or doc.assigned_to != frappe.session.user
            or doc.assigned_role not in tasks._roles()
        ):
            tasks._deny()
        return doc
    return team._worker(name, True)


@business_whitelist(methods=["GET"])
def status(name):
    return access.no_store(_view(_staff(name)))


def _live(task, last, snap, lock):
    if (last["worker"], last["modified"], last["fingerprint"]) != (
        task.assigned_to,
        str(task.modified),
        task.template_digest,
    ):
        raise ValueError("任务或评估草稿已更新，请重新核对。")
    if last["status"] == "open" and now_datetime() >= get_datetime(last["expires"]):
        raise ValueError("接收窗口已过期。")
    config, _ = _binding(task, snap, last["device"], lock, get_datetime(last["opened"]))
    if digest(config) != last["mapping"]:
        raise ValueError("设备映射已更新。")
    return config


def _start(task, snap, p):
    config, resource = _binding(task, snap, access.text(p.get("device")), True)
    if p.get("stamp") != digest(config):
        raise ValueError("设备配置已变化，请刷新。")
    previous = frappe.db.sql(
        """select o.extra_json from `tabRehab Patient Operation` o
        where o.action=%s and JSON_UNQUOTE(JSON_EXTRACT(o.extra_json,'$.device'))=%s
        and JSON_UNQUOTE(JSON_EXTRACT(o.extra_json,'$.status'))='open'
        and not exists (select 1 from `tabRehab Patient Operation` e
            where e.action=o.action and e.target=o.target
            and JSON_UNQUOTE(JSON_EXTRACT(e.extra_json,'$.source'))=o.name for update)
        order by o.creation desc,o.name desc limit 1 for update""",
        (EVENT, resource.name),
    )
    now = now_datetime().replace(microsecond=0)
    if previous:
        prior = json.loads(previous[0][0])
        if prior["status"] == "open" and now < get_datetime(prior["expires"]):
            raise ValueError("此设备已有接收会话，请在原任务结束后重试。")
    return dict(
        status="open",
        device=resource.name,
        title=resource.resource_name,
        session=uuid4().hex,
        worker=task.assigned_to,
        modified=str(task.modified),
        fingerprint=task.template_digest,
        mapping=digest(config),
        approval=config["approval"],
        protocol=config["protocol"],
        firmware=config["firmware"],
        opened=str(now),
        expires=str(now + timedelta(minutes=WINDOW)),
    )


def _merged(task, snap, rows):
    answers = [
        dict(idx=q.idx, answered=int(bool(q.answered)), score=q.score if q.answered else None)
        for q in task.responses
    ]
    return rules.merge_scores(snap, answers, rows, task_context(task, snap))


@business_whitelist(methods=["POST"])
@atomic
def handle(data):
    p = access.payload(
        data, {"name", "action", "version", "reason", "confirmed", "device", "stamp", "request_id"}
    )
    actor_lock()
    task = _staff(p.get("name"), True)
    if task.docstatus or task.status == "Completed":
        tasks._deny()
    events = _events(task, True)
    last = events[0] if events else {}
    key = request_key(EVENT, p.get("request_id"))
    prior = next((r for r in events if r["request"] == key), None)
    if prior:
        if prior["stamp"] != digest(p):
            frappe.throw("重复请求的内容发生变化。")
        return access.no_store(dict(status=prior["status"]))
    if p.get("version") != _version(task, last) or p.get("confirmed") is not True:
        frappe.throw("请刷新任务并重新核对。")
    action = p.get("action")
    state = last.get("status")
    answers = None
    try:
        if action == "cancel" and state in PENDING:
            entry = dict(
                status=action,
                device=last["device"],
                title=last["title"],
                source=last["event"],
                reason=validate_note(p.get("reason"), "结束原因", True, 500),
            )
        elif action == "open" and state not in PENDING:
            entry = _start(task, _snapshot(task, True), p)
        elif action == "adopt" and state == "received":
            snap = _snapshot(task, True)
            _live(task, last, snap, True)
            entry = dict(_public(last), source=last["event"], status="adopt", mode="reference")
            if any("idx" in r for r in last["rows"]):
                answers = _merged(task, snap, last["rows"])
                entry["mode"] = "scores"
        else:
            raise ValueError("当前状态不允许此操作。")
    except ValueError as exc:
        frappe.throw(str(exc))
    _write(task, entry, key, digest(p))
    if answers is not None:
        tasks._save_result(
            task.name,
            answers,
            task.conclusion or "",
            task.recommendations or "",
            str(task.modified),
            False,
            task.assessed_at,
        )
    return access.no_store(dict(status=entry["status"]))


def _verify(device, session, packet):
    handlers = frappe.get_hooks(HOOK) or []
    if len(handlers) != 1:
        tasks._deny()
    verify = frappe.get_attr(handlers[0])
    checked = verify(device, session, [deepcopy(packet)])
    if not isinstance(checked, list) or digest(checked) != digest([packet]):
        tasks._deny()


@business_whitelist(methods=["POST"])
@atomic
def receive(data):
    """The installed adapter must verify the entire original request, including session and device."""
    actor_lock()
    actor = frappe.session.user
    if not _gateway(actor):
        tasks._deny()
    if not isinstance(data, dict) or len(json.dumps(data, ensure_ascii=False).encode()) > 32768:
        frappe.throw("请发送单条结构化数据。")
    device = access.text(data.get("device"))
    session = access.text(data.get("session"))
    if not re.fullmatch("[a-f0-9]{32}", session) or not any(
        c.get("gateway") == actor and c.get("device") == device for c in _settings()
    ):
        tasks._deny()
    _verify(device, session, data)
    record = tasks._rule(rules.identifier, data.get("record_id"))
    # Resolve only a session we issued. Never use a patient or task chosen by the gateway for lookup.
    start = frappe.db.sql(
        """select target from `tabRehab Patient Operation` where action=%s
        and JSON_UNQUOTE(JSON_EXTRACT(extra_json,'$.status'))='open'
        and JSON_UNQUOTE(JSON_EXTRACT(extra_json,'$.session'))=%s
        and JSON_UNQUOTE(JSON_EXTRACT(extra_json,'$.device'))=%s limit 2""",
        (EVENT, session, device),
    )
    if len(start) != 1:
        tasks._deny()
    task = frappe.get_doc(tasks.TASK, start[0][0], for_update=True)
    events = _events(task, True)
    last = events[0] if events else {}
    key = digest([EVENT, device, record])
    stamp = digest(data)
    frappe.db.sql("select name from `tabRehab Resource` where name=%s for update nowait", (device,))
    existing = frappe.db.sql(
        """select name,actor,target,request_digest,extra_json from `tabRehab Patient Operation`
        where action=%s and request_id=%s limit 1 for update""",
        (EVENT, key),
        as_dict=True,
    )
    if existing:
        row = existing[0]
        if row.actor != actor or row.target != task.name or row.request_digest != stamp:
            frappe.throw("原始记录号已被使用，禁止更改内容或重复关联。")
        return access.no_store(
            dict(receipt=row.name, status=json.loads(row.extra_json)["status"], reused=True)
        )
    if last.get("status") != "open" or last["session"] != session or last["device"] != device:
        tasks._deny()
    snap = tasks._rule(_snapshot, task, True)
    cfg = tasks._rule(_live, task, last, snap, True)
    if cfg["gateway"] != actor:
        tasks._deny()
    expected = dict(
        device=device,
        identifier=cfg["identifier"],
        firmware=cfg["firmware"],
        protocol=cfg["protocol"],
        patient=task.patient,
        encounter=encounter(task),
        task=task.name,
        session=session,
    )
    entry = {
        k: last[k]
        for k in (
            "device",
            "title",
            "protocol",
            "firmware",
            "approval",
            "opened",
            "expires",
            "mapping",
            "worker",
            "modified",
            "fingerprint",
        )
    }
    entry.update(source=last["event"], receipt=stamp)
    try:
        rows = rules.observation(
            data,
            expected,
            get_datetime(last["opened"]),
            get_datetime(last["expires"]),
            now_datetime(),
            cfg["fields"],
        )
        if any("idx" in row for row in rows):
            _merged(task, snap, rows)
        entry.update(status="received", rows=rows, record=record, captured=data["captured_at"])
    except ValueError as exc:
        # Never attach a mismatched identity, arbitrary raw text or suspect values to a patient.
        entry.update(status="isolated", reason=str(exc))
    receipt = _write(task, entry, key, stamp)
    return access.no_store(dict(receipt=receipt.name, status=entry["status"], reused=False))
