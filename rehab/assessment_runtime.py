"""Freeze and verify the real context used by advanced scale rules."""

import json

from rehab.assessment_advanced import normalize_context
from rehab.assessment_rules import advanced_rules, score_evaluation, snapshot_from_task


def task_context(task, snapshot):
    if advanced_rules(snapshot) is None:
        return None
    raw = task.get("rule_context_json")
    if not raw:
        raise ValueError("高级量表任务缺少冻结的评估上下文。")
    context = normalize_context(json.loads(raw))
    if context["care"] != task.get("care_setting") or context["stage"] != task.get("stage"):
        raise ValueError("冻结量表上下文与派工场景或阶段不一致。")
    return context


def calculate(task, responses, complete=False, discard_hidden=False, snapshot=None):
    snapshot = snapshot or snapshot_from_task(task)
    return score_evaluation(snapshot, responses, complete=complete, context=task_context(task, snapshot),
                            discard_hidden=discard_hidden)


def checked_result(task, responses, complete=False, snapshot=None):
    ordered, total, result = calculate(task, responses, complete, snapshot=snapshot)
    saved = task.get("rule_result_json")
    if (json.loads(saved) if saved else None) != result:
        raise ValueError("评估规则结果与冻结作答不一致。")
    return ordered, total, result


def serialized(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) if value is not None else None


def assignment_context(snapshot, patient, care, stage):
    rules = advanced_rules(snapshot)
    if rules is None:
        return None
    import frappe
    from frappe.utils import getdate
    from rehab.assessment_advanced import applicability, source_fields
    from rehab.protocol_permissions import fields_allowed

    fields = source_fields(rules)
    data = {}
    if fields:
        if not fields_allowed("Patient", fields):
            frappe.throw("缺少核验本量表所需的患者资料字段权限。", frappe.PermissionError)
        data = frappe.db.get_value("Patient", patient, sorted(fields), as_dict=True) or {}
    today = getdate()
    birth = getdate(data["dob"]) if data.get("dob") else None
    age = None
    if birth and birth <= today:
        age = today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))
    context = normalize_context(dict(care=care, stage=stage, age=age, sex=data.get("sex"), as_of=str(today)))
    applicability(rules, context)
    return context
