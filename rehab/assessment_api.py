"""Permission-aware rehabilitation assessment assignment and completion APIs."""
from rehab.function_access import business_whitelist
import json
import re

import frappe
from frappe.utils import getdate, now_datetime

from rehab.assessment_rules import (ACTIVE_STATES, ASSESSOR_ROLES, CARE_SETTINGS, STAGES,
    assessment_operation, digest, integer,
    snapshot_from_task, validate_note)

TASK = "Rehab Assessment Task"
READ_ROLES = {*ASSESSOR_ROLES, "Rehab Manager", "Rehab Auditor", "Rehab Clinical Reviewer"}
LIST_FIELDS = ["name", "patient", "patient_name", "company", "department", "assessment_template",
               "stage", "due_date", "assigned_to", "assigned_role", "assigned_by", "status",
               "total_score", "modified", "template_digest", "docstatus"]
PUBLIC_FIELDS = (*LIST_FIELDS, "doctype", "creation", "owner", "modified_by", "care_setting", "remarks",
    "template_name_snapshot", "template_description", "score_algorithm", "scale_min", "scale_max", "conclusion", "recommendations",
    "submitted_by", "submitted_at", "signature_status", "signature_verified", "cancel_reason", "cancelled_by",
    "cancelled_at", "inpatient_record", "patient_encounter", "assessed_at", "context_schema", "scoring_profile_json")
SCORE_FIELDS = ("idx", "parameter", "description", "minimum_score", "maximum_score", "answered", "score", "allowed_scores_json")


def _roles(user=None):
    user = user or frappe.session.user
    staff = frappe.db.get_value('User', user, ['enabled', 'user_type'], as_dict=True)
    if not staff or not staff.enabled or staff.user_type != 'System User':
        return set()
    from rehab.patient_v7_api import live_roles
    return live_roles(user)


def is_manager(user=None, roles=None):
    user = user or frappe.session.user
    if user == 'Administrator':
        staff = frappe.db.get_value('User', user, ['enabled', 'user_type'], as_dict=True)
        return bool(staff and staff.enabled and staff.user_type == 'System User')
    return 'Rehab Manager' in (_roles(user) if roles is None else roles)


def _deny(message="您没有该评估任务的操作权限。"):
    frappe.throw(message, frappe.PermissionError)


def _require_access():
    if frappe.session.user == "Guest" or not (
        is_manager() or READ_ROLES.intersection(_roles())
    ):
        _deny()


def _can_assign(user=None):
    return is_manager(user) or "Rehab Physician" in _roles(user)


def _visible_link(doctype, name, user=None):
    if not isinstance(name, str) or not name or len(name) > 140:
        return False
    user = user or frappe.session.user
    def ordinary():
        try:
            visible = frappe.get_list(doctype, filters={"name": name}, fields=["name"],
                                      user=user, limit_page_length=1)
        except frappe.PermissionError:
            return False
        return bool(visible and frappe.has_permission(doctype, "read", doc=frappe.get_doc(doctype, name), user=user))
    from rehab.read_projection import linked
    return linked(doctype, name, user, ordinary)


def _check_links(patient, company=None, user=None):
    if not _visible_link("Patient", patient, user) or (company and not _visible_link("Company", company, user)):
        _deny("您或指定执行人没有所选患者、机构的读取权限。")


def _query_for(doctype, user):
    # Callers often use permission denial to build a fail-closed subquery. Frappe
    # also queues a dialog for that denial; do not leak it into a successful
    # parent request after the caller intentionally handles the exception.
    local = getattr(frappe, 'local', None)
    messages = list(getattr(local, 'message_log', []) or [])
    try:
        query = frappe.get_list(doctype, fields=["name"], user=user, run=False, limit_page_length=0)
        return query.get_sql()
    except frappe.PermissionError:
        if local is not None:local.message_log = messages
        raise


def _scoring_fields_allowed(user=None):
    user=user or frappe.session.user
    if user=='Administrator':return True
    meta=frappe.get_meta(TASK);levels=set(meta.get_permlevel_access(permission_type='read',user=user))
    parent={'scoring_profile_json','score_algorithm','scale_min','scale_max','template_digest','template_description','responses'}
    child=frappe.get_meta('Rehab Assessment Score')
    return all(meta.get_field(k) and meta.get_field(k).permlevel in levels for k in parent) and all(child.get_field(k) and child.get_field(k).permlevel in levels for k in SCORE_FIELDS if k!='idx')


def _rule_fields_allowed(user=None):
    from rehab.protocol_permissions import fields_allowed
    return fields_allowed(TASK, {"rule_context_json", "rule_result_json"}, user)


def task_query(user=None):
    user = user or frappe.session.user
    if user == "Guest":
        return "1=0"
    roles = _roles(user)
    if not is_manager(user, roles) and not READ_ROLES.intersection(roles):
        return "1=0"
    try:
        clauses = [f"`tab{TASK}`.patient in ({_query_for('Patient', user)})",
                   f"`tab{TASK}`.company in ({_query_for('Company', user)})"]
    except frappe.PermissionError:
        return "1=0"
    from rehab.assessment_context import episode_query
    clauses.append(episode_query(user))
    if not _scoring_fields_allowed(user):clauses.append("coalesce(`tabRehab Assessment Task`.score_algorithm,'')!='sum-options-integer-v2'")
    if not _rule_fields_allowed(user):clauses.append("coalesce(`tabRehab Assessment Task`.rule_context_json,'')=''")
    if not is_manager(user, roles) and "Rehab Auditor" not in roles:
        escaped = frappe.db.escape(user)
        from rehab.clinical_v8_participation import predicate
        clauses.append(f"(`tab{TASK}`.assigned_by={escaped} or `tab{TASK}`.assigned_to={escaped} or ({predicate(user)}))")
    return " and ".join(clauses)


def task_permission(doc, ptype=None, user=None, permission_type=None, **kwargs):
    user = user or frappe.session.user
    action = ptype or permission_type or "read"
    if user == "Guest" or action in ("share", "delete", "cancel", "amend", "create"):
        return False
    roles = _roles(user)
    if not (is_manager(user, roles) or roles.intersection(READ_ROLES)):
        return False
    if doc.get('score_algorithm')=='sum-options-integer-v2' and not _scoring_fields_allowed(user):return False
    if doc.get('rule_context_json') and not _rule_fields_allowed(user):return False
    if not _visible_link("Patient", doc.get("patient"), user) or not _visible_link("Company", doc.get("company"), user):
        return False
    from rehab.assessment_context import episode_access
    if not episode_access(doc,user):return False
    if action in ("write", "submit"):
        return (doc.get("assigned_to") == user and doc.get("assigned_role") in roles
                and doc.get("status") in ACTIVE_STATES and not doc.docstatus)
    from rehab.clinical_v8_participation import authorized
    return bool(is_manager(user, roles) or "Rehab Auditor" in roles
                or user in (doc.get("assigned_to"), doc.get("assigned_by")) or authorized(doc,user))


def _read_task(name, lock=False):
    _require_access()
    if not isinstance(name, str) or not name or len(name) > 140:
        frappe.throw("评估任务编号无效。")
    doc = frappe.get_doc(TASK, name, for_update=lock)
    doc.check_permission("read")
    # Explicitly enforce linked-document permissions even for Administrator and custom grants.
    if not task_permission(doc, "read"):
        _deny()
    return doc


def _capabilities(doc):
    roles = _roles()
    active = doc.status in ACTIVE_STATES and not doc.docstatus
    edit = active and doc.assigned_to == frappe.session.user and doc.assigned_role in roles
    can_cancel = is_manager(roles=roles)
    if active and not can_cancel and 'Rehab Physician' in roles:
        from rehab.assessment_routing import reviewer_of
        can_cancel = doc.assigned_by == frappe.session.user or reviewer_of(doc)
    return {"can_edit": edit, "can_submit": edit, "can_cancel": active and can_cancel}


def _public_task(doc):
    # Future custom fields are never implicitly exposed by this clinical API.
    if doc.get('score_algorithm')=='sum-options-integer-v2' and not _scoring_fields_allowed():_deny('当前账号不能读取本评估的全部冻结评分规则。')
    if doc.get("rule_context_json") and not _rule_fields_allowed():
        _deny("当前账号缺少冻结量表规则结果字段权限。")
    doc.apply_fieldlevel_read_permissions()
    values = doc.as_dict()
    result = {field: values[field] for field in PUBLIC_FIELDS if field in values}
    result["responses"] = [{field: row[field] for field in SCORE_FIELDS if field in row}
                           for row in values.get("responses", [])]
    from rehab.assessment_profile_rules import ALGORITHM as OPTIONS
    if result.get('score_algorithm')!=OPTIONS:
        result.pop('scoring_profile_json',None)
        for row in result['responses']:row.pop('allowed_scores_json',None)
    # Frappe Int columns may store zero for SQL NULL. The explicit answered
    # flag is authoritative; publish an unanswered value as null, never 0 points.
    for row in result['responses']:
        if 'score' in row and 'answered' in row and not row['answered']:
            row['score'] = None
    if values.get("rule_context_json"):
        result["rule_context"] = json.loads(values["rule_context_json"])
        if values.get("rule_result_json"):
            result["rule_result"] = json.loads(values["rule_result_json"])
    return result


def _task_result(doc):
    capabilities = _capabilities(doc)
    phrases = frappe.get_list("Rehab Assessment Phrase", filters={"enabled": 1},
        or_filters=[['assessment_template','=',doc.assessment_template],['assessment_template','is','not set']],
        fields=["name", "title", "kind", "content", "assessment_template"],
        order_by="title asc", limit_page_length=500)
    phrases = [p for p in phrases if not p.assessment_template or p.assessment_template == doc.assessment_template]
    return {"task": _public_task(doc), "capabilities": capabilities, "phrases": phrases}


def _json_list(value, label):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (ValueError, TypeError):
            frappe.throw(f"{label}不是有效的 JSON 数据。")
    if not isinstance(value, list):
        frappe.throw(f"{label}必须为列表。")
    return value


def _rule(function, *args, **kwargs):
    try:
        return function(*args, **kwargs)
    except ValueError as error:
        frappe.throw(str(error))


@business_whitelist()
def get_workbench(patient=None, status=None, stage=None, search="", page=1):
    _require_access()
    page = _rule(integer, page, "页码")
    if page < 1:
        frappe.throw("页码必须大于零。")
    filters = {}
    if patient:
        _check_links(patient)
        filters["patient"] = patient
    if status:
        if status not in (*ACTIVE_STATES, "Completed", "Cancelled"):
            frappe.throw("无效的任务状态。")
        filters["status"] = status
    if stage:
        if stage not in STAGES:
            frappe.throw("无效的评估阶段。")
        filters["stage"] = stage
    search = _rule(validate_note, search or "", "检索词", maximum=100)
    or_filters = None
    if search:
        # Literal search rather than exposing SQL wildcard behavior.
        search = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        or_filters = [[TASK, f, "like", f"%{search}%"] for f in ("name", "patient_name", "assessment_template")]
    common = {"filters": filters, "or_filters": or_filters}
    rows = frappe.get_list(TASK, **common, fields=LIST_FIELDS, order_by="modified desc, name desc",
                           limit_start=(page - 1) * 20, limit_page_length=20)
    counts = frappe.get_list(TASK, **common, fields=[{"COUNT": "name", "as": "total"}], order_by=None)
    total = int(counts[0].total) if counts else 0
    return {"tasks": rows, "total": total, "has_more": page * 20 < total,
            "page": page, "page_size": 20, "can_assign": _can_assign()}


@business_whitelist()
def get_assignment_options(patient):
    _require_access()
    if not _can_assign():
        _deny("只有康复管理者或康复医生可以分派评估。")
    _check_links(patient)
    templates = [];unavailable_templates=[]
    for row in frappe.get_list("Patient Assessment Template", fields=["name"], limit_page_length=500):
        from rehab.assessment_profile_sources import source,resolved_snapshot
        template = source(row.name)
        messages=list(getattr(frappe.local,'message_log',None) or [])
        try:
            snapshot = resolved_snapshot(template)
        except frappe.PermissionError:raise
        except (ValueError,frappe.ValidationError) as error:
            frappe.local.message_log=messages;unavailable_templates.append(dict(name=row.name,reason=str(error)))
            continue
        templates.append({"name": row.name, "parameter_count": len(snapshot["parameters"]),
                          "scale_min": snapshot["scale_min"], "scale_max": snapshot["scale_max"],
                          "score_algorithm":snapshot['algorithm']})
    companies = frappe.get_list("Company", fields=["name"], limit_page_length=500)
    assignees = []
    # This directory exposes only eligible clinical staff, after checking patient and company visibility.
    for row in frappe.get_all("User", filters={"enabled": 1, "user_type": "System User"},
                               fields=["name", "full_name"], limit_page_length=5000):
        roles = _roles(row.name)
        if not roles.intersection(ASSESSOR_ROLES) or not _visible_link("Patient", patient, row.name):
            continue
        if not any(_visible_link("Company", company.name, row.name) for company in companies):
            continue
        for role in ASSESSOR_ROLES:
            if role in roles:
                assignees.append({"name": row.name, "full_name": row.full_name, "role": role})
    departments = frappe.get_list("Medical Department", fields=["name"], limit_page_length=500)
    return {"templates": templates, "unavailable_templates":unavailable_templates,"assignees": assignees, "companies": companies,
            "departments": departments, "can_assign": True}


def _assignee(user, role, patient, company):
    if role not in ASSESSOR_ROLES:
        frappe.throw("评估执行角色必须是康复医生、治疗师或护士。")
    enabled = frappe.db.get_value("User", user, ["enabled", "user_type"], as_dict=True)
    if not enabled or not enabled.enabled or enabled.user_type != "System User" or role not in _roles(user):
        frappe.throw("指定执行人必须是启用的系统用户，并具有指定康复评估角色。")
    _check_links(patient, company, user)


def _eligible_role(user, role, patient, company, care_setting, inpatient_record=None, patient_encounter=None):
    """Check the same patient, institution and visit access at lookup, preview and assignment."""
    from rehab.assessment_context import validate_binding

    _assignee(user, role, patient, company)
    validate_binding(patient, company, care_setting, inpatient_record, patient_encounter,
                     user=user, assigning=True, assigned_role=role)
    return role


@business_whitelist(methods=["POST"])
def assign_assessments(patient, company, care_setting, department, stage, due_date,
                       assignments, remarks="", request_id=None, inpatient_record=None, patient_encounter=None):
    _require_access()
    if not _can_assign():
        _deny("只有康复管理者或康复医生可以分派评估。")
    _check_links(patient, company)
    if not _visible_link("Medical Department", department):
        _deny("您没有所选科室的读取权限。")
    if stage not in STAGES or care_setting not in CARE_SETTINGS:
        frappe.throw("请选择有效的评估阶段与就诊场景。")
    from rehab.assessment_context import validate_binding
    validate_binding(patient, company, care_setting, inpatient_record, patient_encounter, assigning=True)
    if not due_date:
        frappe.throw("请填写评估到期日期。")
    try:
        due_date = str(getdate(due_date))
    except (ValueError, TypeError):
        frappe.throw("评估到期日期无效。")
    from rehab.assessment_context import require_initial_date
    require_initial_date(patient_encounter, stage, due_date)
    remarks = _rule(validate_note, remarks or "", "派工备注", maximum=2000)
    if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", request_id):
        frappe.throw("请提供有效的派工请求编号。")
    assignments = _json_list(assignments, "派工项目")
    if not 1 <= len(assignments) <= 30:
        frappe.throw("每次分派须包含 1 至 30 个评估任务。")
    normalized, seen = [], set()
    for assignment in assignments:
        if not isinstance(assignment, dict) or set(assignment) != {"template", "assignee", "role"}:
            frappe.throw("派工项目包含无效字段。")
        if not all(isinstance(v, str) and v and len(v) <= 140 for v in assignment.values()):
            frappe.throw("请完整填写量表、执行人和角色。")
        key = (assignment["template"], assignment["assignee"])
        if key in seen:
            frappe.throw("同一次派工不能重复选择相同量表和执行人。")
        seen.add(key)
        normalized.append(assignment.copy())
    request_key = digest({"actor": frappe.session.user, "request_id": request_id})
    payload = {"patient": patient, "company": company, "department": department,
        "care_setting": care_setting, "stage": stage, "due_date": due_date, "remarks": remarks,
        "assignments": normalized}
    if inpatient_record or patient_encounter:
        payload.update(inpatient_record=inpatient_record or None, patient_encounter=patient_encounter or None)
    payload_digest = digest(payload)
    # Hold transaction locks through Frappe's request commit. Same-user idempotency and
    # same-patient active-duplicate checks are serialized without manual commits.
    frappe.db.sql("select name from `tabUser` where name=%s for update", (frappe.session.user,))
    existing = frappe.db.sql(f"select name, request_payload_digest from `tab{TASK}` "
                            "where request_key=%s order by assignment_index for update", (request_key,), as_dict=True)
    if existing:
        if len(existing) != len(normalized) or any(r.request_payload_digest != payload_digest for r in existing):
            frappe.throw("此请求编号已用于不同的派工内容，请刷新后重试。")
        return {"tasks": [_public_task(_read_task(row.name)) for row in existing], "reused": True}
    frappe.db.sql("select name from `tabPatient` where name=%s for update", (patient,))
    prepared = []
    for assignment in normalized:
        _eligible_role(assignment["assignee"], assignment["role"], patient, company, care_setting,
                       inpatient_record, patient_encounter)
        from rehab.assessment_profile_sources import source,resolved_snapshot
        template = source(assignment["template"],lock=True)
        snapshot = _rule(resolved_snapshot, template)
        if snapshot['algorithm']=='sum-options-integer-v2' and not _scoring_fields_allowed(assignment['assignee']):_deny('指定执行人缺少冻结评分字段权限，不能分派该逐项评分量表。')
        episode_clause = ''
        episode_args = []
        if inpatient_record:
            episode_clause = " and coalesce(inpatient_record,'') in ('',%s) and coalesce(patient_encounter,'')=''"
            episode_args = [inpatient_record]
        elif patient_encounter:
            episode_clause = " and coalesce(patient_encounter,'') in ('',%s) and coalesce(inpatient_record,'')=''"
            episode_args = [patient_encounter]
        duplicate = frappe.db.sql(f"select name from `tab{TASK}` where patient=%s "
            "and assessment_template=%s and assigned_to=%s and stage=%s "
            "and status in ('Assigned', 'In Progress') and docstatus=0" + episode_clause + " for update",
            [patient, template.name, assignment["assignee"], stage, *episode_args])
        if duplicate:
            frappe.throw("所选患者已有相同量表、阶段与执行人的待完成评估任务。")
        from rehab.assessment_runtime import assignment_context
        context = _rule(assignment_context, snapshot, patient, care_setting, stage)
        if context and (not _rule_fields_allowed() or not _rule_fields_allowed(assignment["assignee"])):
            _deny("派工人及执行人须有权读取量表规则结果。")
        prepared.append((assignment, snapshot, context))
    return _insert_prepared(patient, company, care_setting, department, stage, due_date, remarks,
                            request_key, payload_digest, prepared, inpatient_record, patient_encounter)


def _insert_prepared(patient, company, care_setting, department, stage, due_date, remarks,
                     request_key, payload_digest, prepared, inpatient_record, patient_encounter, *, routed=False):
    from rehab.assessment_context import SCHEMA
    # A savepoint also preserves all-or-nothing behavior when a server caller catches errors.
    frappe.db.savepoint("rehab_assessment_batch")
    tasks = []
    try:
        with assessment_operation("assign"):
            from rehab.assessment_runtime import serialized
            from rehab.assessment_rules import named_answers, score_evaluation
            for index, (assignment, snapshot, context) in enumerate(prepared, 1):
                initial_result = _rule(score_evaluation, snapshot, named_answers(snapshot, {}), context=context)[2] if context else None
                task = frappe.get_doc({"doctype": TASK, "patient": patient, "company": company,
                    "patient_name": frappe.db.get_value("Patient", patient, "patient_name"),
                    "care_setting": care_setting, "department": department, "stage": stage,
                    "inpatient_record": inpatient_record, "patient_encounter": patient_encounter, "context_schema": SCHEMA,
                    "due_date": due_date, "remarks": remarks, "assessment_template": assignment["template"],
                    "assigned_to": assignment["assignee"], "assigned_role": assignment["role"],
                    "assigned_by": frappe.session.user, "status": "Assigned", "total_score": 0,
                    "template_name_snapshot": snapshot["template"],
                    "template_description": snapshot["description"], "score_algorithm": snapshot["algorithm"],
                    "scoring_profile_json": json.dumps(snapshot['scoring_profile'],ensure_ascii=False,sort_keys=True,separators=(',',':')) if 'scoring_profile' in snapshot else None,
                    "rule_context_json": serialized(context),
                    "rule_result_json": serialized(initial_result),
                    "scale_min": snapshot["scale_min"], "scale_max": snapshot["scale_max"],
                    "template_digest": digest(snapshot), "signature_status": "Not Connected", "signature_verified": 0,
                    "request_key": request_key, "request_payload_digest": payload_digest,
                    "assignment_index": index, "assignment_key": digest({"request": request_key, "index": index}),
                    "responses": [{**{k:v for k,v in row.items() if k!='allowed_scores'}, **({'allowed_scores_json':json.dumps(row['allowed_scores'],ensure_ascii=False,sort_keys=True,separators=(',',':'))} if 'allowed_scores' in row else {}), "answered": 0, "score": None} for row in snapshot["parameters"]]})
                task.insert(ignore_permissions=True)
                tasks.append(dict(name=task.name) if routed else _public_task(task))
    except Exception:
        frappe.db.rollback(save_point="rehab_assessment_batch")
        raise
    return {"tasks": tasks, "reused": False}


@business_whitelist()
def get_task(name):
    return _task_result(_read_task(name))


def _editable_task(name, expected_modified, capability):
    doc = _read_task(name, lock=True)
    if not _capabilities(doc)[capability]:
        _deny("只有指定执行人可填写和提交评估；任务关闭后不能修改。" if capability != "can_cancel"
              else "只有派工者或康复管理员可取消尚未完成的评估。")
    if not expected_modified or str(doc.modified) != str(expected_modified):
        frappe.throw("此任务已被更新，请刷新后重新操作。", frappe.TimestampMismatchError)
    return doc


def _save_result(name, responses, conclusion, recommendations, expected_modified, submit, assessed_at=None):
    doc = _editable_task(name, expected_modified, "can_submit" if submit else "can_edit")
    if doc.get("patient_encounter") or doc.get("inpatient_record"):
        from rehab.assessment_coordination import guard_save
        guard_save(doc, submit)
    responses = _json_list(responses, "评估评分")
    from rehab.assessment_runtime import calculate, serialized
    ordered, total, rule_result = _rule(calculate, doc, responses, complete=submit)
    conclusion = _rule(validate_note, conclusion or "", "评估结论", required=submit)
    recommendations = _rule(validate_note, recommendations or "", "评估建议")
    for row, value in zip(doc.responses, ordered):
        row.answered, row.score = value["answered"], value["score"]
    doc.total_score, doc.conclusion, doc.recommendations = total, conclusion, recommendations
    doc.rule_result_json = serialized(rule_result)
    if assessed_at is not None:
        doc.assessed_at = assessed_at or None
    doc.status = "Completed" if submit else "In Progress"
    if submit:
        doc.submitted_by, doc.submitted_at = frappe.session.user, now_datetime()
    with assessment_operation("submit" if submit else "save"):
        if submit:
            doc.flags.ignore_permissions = True
            doc.submit()
        else:
            doc.save(ignore_permissions=True)
    return _task_result(doc)


@business_whitelist(methods=["POST"])
def save_assessment(name, responses, conclusion="", recommendations="", expected_modified=None, assessed_at=None):
    return _save_result(name, responses, conclusion, recommendations, expected_modified, False, assessed_at)


@business_whitelist(methods=["POST"])
def submit_assessment(name, responses, conclusion="", recommendations="", expected_modified=None, assessed_at=None):
    return _save_result(name, responses, conclusion, recommendations, expected_modified, True, assessed_at)


@business_whitelist(methods=["POST"])
def preview_rule_score(name, responses, expected_modified, complete=False):
    from rehab.assessment_runtime import calculate
    from frappe.utils import cint
    doc = _read_task(name)
    if not _capabilities(doc)["can_edit"] or str(doc.modified) != str(expected_modified):
        _deny("请刷新当前评估任务后试算。")
    _, _, result = _rule(calculate, doc, _json_list(responses, "评估作答"),
                         complete=bool(cint(complete)), discard_hidden=not cint(complete))
    return result


@business_whitelist(methods=["POST"])
def cancel_task(name, reason, expected_modified=None):
    doc = _editable_task(name, expected_modified, "can_cancel")
    reason = _rule(validate_note, reason or "", "取消原因", required=True, maximum=2000)
    doc.status, doc.cancel_reason = "Cancelled", reason
    doc.cancelled_by, doc.cancelled_at = frappe.session.user, now_datetime()
    with assessment_operation("cancel"):
        doc.save(ignore_permissions=True)
    return _task_result(doc)


@business_whitelist()
def get_comparison(patient, template):
    _require_access()
    _check_links(patient)
    if not isinstance(template, str) or not template or len(template) > 140:
        frappe.throw("请选择有效的评估量表。")
    rows = frappe.get_list(TASK, filters={"patient": patient, "assessment_template": template,
        "status": "Completed", "docstatus": 1}, fields=["name"],
        order_by="submitted_at asc, name asc", limit_page_length=501)
    if len(rows) > 500:
        frappe.throw("该量表历史记录较多，请联系管理员导出分段记录。")
    from rehab.assessment_history_sources import read
    from rehab.assessment_history_rules import chronological
    from rehab.protocol_permissions import fields_allowed
    groups = {}
    for row in rows:
        doc,value,snapshot,_=read(row.name)
        key=(doc.company,value['template_digest'])
        if key not in groups:
            groups[key] = {"template_digest":value['template_digest'],"company":doc.company,
                "score_algorithm":doc.score_algorithm,"scale_min":doc.scale_min,
                "scale_max":doc.scale_max,"template_description":doc.template_description,
                "parameters":snapshot['parameters'],"records":[]}
        if fields_allowed(TASK,{'signature_status'}):value['signature_status']=doc.signature_status
        groups[key]['records'].append(value)
    for group in groups.values():group['records']=chronological(group['records'])
    return {"patient": patient, "template": template, "groups": list(groups.values())}
