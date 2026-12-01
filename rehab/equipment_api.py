"""Permission-scoped asset links, inspections, holds and equipment usage."""
from rehab.function_access import business_whitelist, business_functions
import json
import re
from datetime import timedelta
import frappe
from frappe.utils import get_datetime, getdate, now_datetime, today
from rehab.assessment_api import _query_for, _visible_link
from rehab.assessment_rules import digest, integer, validate_note
from rehab.care_catalog import require_access, rule, check_version
from rehab.equipment_availability import PLAN, INSPECTION, HOLD, availability, plan_due, hold_end, rows
from rehab.equipment_rules import DEFAULT_CHECKLIST, answers, checklist, cycle_days, equipment_operation, record_digest
from rehab.inpatient_context import readable_document, field_read_allowed
from rehab.permissions import is_manager
from rehab.scheduling_writes import controlled_write

EVENT = "Rehab Equipment Event"


def manager():
    from rehab.inspection_console import in_console
    if in_console():
        return
    require_access()
    if not is_manager():
        frappe.throw("仅康复管理者可维护巡检计划、资产关联及停用复核。", frappe.PermissionError)


def resource(name, lock=False):
    from rehab.inspection_console import in_console
    if not in_console():
        require_access()
    if not isinstance(name, str) or not name or len(name) > 140:
        frappe.throw("设备资源编号无效。")
    value = frappe.get_doc("Rehab Resource", name, for_update=lock)
    value.check_permission("read")
    if value.resource_type != "Equipment" or not _visible_link("Company", value.company) or not _visible_link("Rehab Resource", name):
        frappe.throw("无权操作所选康复设备。", frappe.PermissionError)
    return value


def query(user=None):
    user = user or frappe.session.user
    from rehab.equipment_console import explicit, scope_sql
    if not explicit(user, "Rehab Resource"):
        return '1=0'
    try:
        resource_query = scope_sql("Rehab Resource", user)
        company_query = scope_sql("Company", user)
    except frappe.PermissionError:
        return "1=0"
    # Shared by all equipment tables; Frappe substitutes no table aliases here.
    return f"resource in ({resource_query}) and company in ({company_query})"


def permission(doc, ptype=None, user=None, permission_type=None, **kwargs):
    user = user or frappe.session.user
    if user == "Guest" or (ptype or permission_type or "read") not in ("read", "select"):
        return False
    from rehab.equipment_console import explicit
    if not explicit(user, "Rehab Resource") or not explicit(user, doc.doctype):
        return False
    return _visible_link("Rehab Resource", doc.resource, user) and _visible_link("Company", doc.company, user)


def event(doc, action, reason=""):
    fields = {key: str(doc.get(key) or "") for key in ("status", "schema_digest", "content_digest", "starts_at", "until_at", "released_at", "result", "inspection", "resolution_reference")}
    with equipment_operation("event"):
        frappe.get_doc(dict(doctype=EVENT, resource=doc.get("resource") or doc.name, company=doc.company, entity_type=doc.doctype,
            entity_name=doc.name, action=action, actor=frappe.session.user, event_time=now_datetime(), reason=reason,
            snapshot_json=json.dumps(fields, ensure_ascii=False, sort_keys=True))).insert(ignore_permissions=True)


def public(doc):
    doc.apply_fieldlevel_read_permissions()
    return {k: v for k, v in doc.as_dict().items() if k not in ("owner", "_user_tags", "_comments", "_assign", "_liked_by")}


def _read(doctype, name, lock=False):
    if not isinstance(name, str) or not name or len(name) > 140:
        frappe.throw("设备业务记录编号无效。")
    value = frappe.get_doc(doctype, name, for_update=lock)
    value.check_permission("read")
    resource(value.resource)
    return value


def _window(start=None, end=None):
    start = rule(get_datetime, start) if start else now_datetime()
    end = rule(get_datetime, end) if end else start + timedelta(minutes=30)
    if start.tzinfo or end.tzinfo or end <= start or end - start > timedelta(days=366):
        frappe.throw("检查或统计时段须为不超过 366 天的站点本地时间。")
    return start, end


@business_whitelist()
def get_board(company=None, department=None, page=1, starts_at=None, ends_at=None):
    require_access(); page = rule(integer, page, "页码")
    if page < 1:
        frappe.throw("页码无效。")
    filters = {"resource_type": "Equipment"}
    for dt, key, value in (("Company", "company", company), ("Medical Department", "department", department)):
        if value:
            if not _visible_link(dt, value):
                frappe.throw("无权使用该筛选条件。", frappe.PermissionError)
            filters[key] = value
    start, end = _window(starts_at, ends_at)
    values = frappe.get_list("Rehab Resource", filters=filters, fields=["name", "resource_name", "company", "department", "enabled"],
        order_by="resource_name,name", limit_start=(page - 1) * 30, limit_page_length=31)
    result = []
    for value in values[:30]:
        doc = resource(value.name)
        result.append({**value, **availability(doc, start, end)})
    return {"rows": result, "has_more": len(values) > 30, "page": page, "starts_at": str(start), "ends_at": str(end), "can_manage": is_manager()}


def _native_list(doctype, filters, fields, start=0):
    if not frappe.has_permission(doctype, "read") or not all(field_read_allowed(doctype, f) for f in fields if f not in ("name", "docstatus")):
        return {"readable": False, "rows": []}
    result = frappe.get_list(doctype, filters=filters, fields=fields, order_by="modified desc,name", limit_start=start, limit_page_length=31)
    return {"readable": True, "rows": result[:30], "has_more": len(result) > 30}


@business_whitelist()
def get_context(name):
    doc = resource(name); now = now_datetime()
    result = {"resource": {k: doc.get(k) for k in ("name", "resource_name", "company", "department", "enabled", "modified")},
        "availability": availability(doc, now, now + timedelta(minutes=30)), "can_manage": is_manager(),
        "can_report": is_manager() or bool(set(business_functions()) & {"Rehab Physician", "Rehab Therapist", "Rehab Nurse"}),
        "checklist_draft": DEFAULT_CHECKLIST,
        "plans": [], "holds": [], "inspections": [], "asset": None,
        "native_basis": "资产入库、流转、处置、维修、维保沿用原生业务及权限。此页不创建财务凭证。"}
    for p in frappe.get_list(PLAN, filters={"resource": name}, fields=["name"], order_by="creation desc", limit_page_length=50):
        plan = _read(PLAN, p.name)
        result["plans"].append({**public(plan), "next_due": str(plan_due(plan)), "can_inspect": plan.status == "Active" and (is_manager() or plan.assigned_to == frappe.session.user)})
    for h in frappe.get_list(HOLD, filters={"resource": name}, fields=["name"], order_by="creation desc", limit_page_length=50):
        hold = _read(HOLD, h.name); result["holds"].append({**public(hold), "effective_end": str(hold_end(hold) or "")})
    result['inspections'] = frappe.get_list(INSPECTION, filters={"resource": name}, fields=["name", "inspection_plan", "performed_at", "performed_by", "result"], order_by="performed_at desc,name", limit_page_length=30)
    if doc.get("asset"):
        asset = readable_document("Asset", doc.asset)
        if asset:
            result["asset"] = {k: asset.get(k) for k in ("name", "asset_name", "item_code", "company", "status", "location", "custodian", "supplier", "purchase_date", "available_for_use_date", "disposal_date", "purchase_receipt", "purchase_invoice", "net_purchase_amount", "value_after_depreciation")}
            for key, doctype in (("location", "Location"), ("custodian", "Employee"), ("supplier", "Supplier"), ("purchase_receipt", "Purchase Receipt"), ("purchase_invoice", "Purchase Invoice")):
                if result['asset'].get(key) and not readable_document(doctype, result['asset'][key]):
                    result['asset'][key] = None
            result['repairs'] = _native_list("Asset Repair", {"asset": doc.asset}, ["name", "failure_date", "completion_date", "repair_status", "docstatus"])
            result['maintenance'] = _native_list("Asset Maintenance Log", {"asset_name": doc.asset}, ["name", "due_date", "completion_date", "maintenance_type", "maintenance_status", "docstatus"])
    return result


@business_whitelist(methods=["POST"])
@controlled_write
def bind_asset(name, expected_modified, asset):
    manager(); doc = resource(name, True); check_version(doc, expected_modified)
    if not isinstance(asset, str) or not asset or len(asset) > 140:
        frappe.throw("原生资产编号无效。")
    value = readable_document("Asset", asset)
    if not value or value.get("company") != doc.company or value.docstatus != 1:
        frappe.throw("须选择有读取权限、已提交且属于同一机构的原生资产。", frappe.PermissionError)
    # Read the native row as a current read even when permissions established
    # an earlier repeatable-read snapshot. Conflicting writers cause retry.
    current = rows("Asset", "name,company,docstatus,disposal_date", "name=%s", (asset,), True)[0]
    if current.company != doc.company or current.docstatus != 1 or current.disposal_date:
        frappe.throw("关联资产状态已变化或已处置。")
    if doc.get('asset'):
        frappe.throw("已有资产关联不能改写；资产更换须新建设备资源以保留历史。")
    if frappe.db.sql("select name from `tabRehab Treatment Task` where equipment=%s limit 1", (name,)):
        frappe.throw("已有治疗历史的资源不能补写资产归属，请新建设备资源。")
    doc.asset = asset
    with equipment_operation("bind"):
        doc.save(ignore_permissions=True)
    event(doc, "asset_bind", "原生资产关联已冻结")
    return get_context(name)


@business_whitelist(methods=["POST"])
@controlled_write
def create_plan(name, plan_title, first_due, interval_days, assigned_to, checklist_items, reference):
    manager(); doc = resource(name, True)
    if not isinstance(assigned_to, str) or not assigned_to or len(assigned_to) > 140:
        frappe.throw("巡检责任人账号无效。")
    schema = rule(checklist, checklist_items); days = rule(cycle_days, interval_days); first = rule(getdate, first_due)
    if first < getdate(today()):
        frappe.throw("首次应检日期不能早于建立日期。")
    if not _visible_link("Company", doc.company, assigned_to) or not _visible_link("Rehab Resource", doc.name, assigned_to):
        frappe.throw("巡检责任人没有设备及机构权限。", frappe.PermissionError)
    staff = frappe.db.get_value("User", assigned_to, ["enabled", "user_type"], as_dict=True)
    from rehab.inspection_console import in_console, validate_assignee, supersedes
    if in_console():
        validate_assignee(assigned_to, doc)
    else:
        allowed = {"Rehab Manager", "Rehab Physician", "Rehab Therapist", "Rehab Nurse", "Rehab Clinical Reviewer"}
        if not staff or not staff.enabled or staff.user_type != 'System User' or not allowed.intersection(business_functions(assigned_to)):
            frappe.throw("巡检责任人须为已启用且获康复业务授权的系统账号。")
    value = frappe.get_doc(dict(doctype=PLAN, resource=name, company=doc.company, status="Active", plan_title=rule(validate_note, plan_title, "计划名称", required=True, maximum=120),
        first_due=first, interval_days=days, assigned_to=assigned_to, schema_json=json.dumps(schema, ensure_ascii=False, sort_keys=True), schema_digest=digest(schema),
        reference=rule(validate_note, reference, "院内巡检规范依据", required=True, maximum=2000), created_by=frappe.session.user, created_at=now_datetime(), supersedes_plan=supersedes()))
    with equipment_operation("plan_create"):
        value.insert(ignore_permissions=True)
    event(value, "plan_create", value.reference)
    return public(value)


@business_whitelist(methods=["POST"])
@controlled_write
def retire_plan(name, expected_modified, reason):
    manager(); original = _read(PLAN, name); resource(original.resource, True)
    doc = _read(PLAN, name, True); check_version(doc, expected_modified)
    if doc.status != "Active":
        frappe.throw("巡检计划已停用。")
    from rehab.inspection_console import retirement_guard
    retirement_guard(doc)
    if frappe.db.sql(f"select h.name from `tab{HOLD}` h join `tab{INSPECTION}` i on h.inspection=i.name where i.inspection_plan=%s and h.status='Open' limit 1 for update", (doc.name,)):
        frappe.throw("此计划仍有未完成复核的巡检异常，不能停用。")
    doc.status = "Retired"; doc.retired_by = frappe.session.user; doc.retired_at = now_datetime()
    doc.retirement_reason = rule(validate_note, reason, "停用原因", required=True, maximum=2000)
    with equipment_operation("plan_retire"):
        doc.save(ignore_permissions=True)
    event(doc, "plan_retire", doc.retirement_reason)
    return public(doc)


def _hold(doc, kind, start, end, reason, inspection=None):
    value = frappe.get_doc(dict(doctype=HOLD, resource=doc.name, company=doc.company, hold_type=kind, status="Open",
        starts_at=start, until_at=end, reason=reason, inspection=inspection, reported_by=frappe.session.user, reported_at=now_datetime()))
    with equipment_operation("hold_create"):
        value.insert(ignore_permissions=True)
    event(value, "hold_create", reason)
    return value


@business_whitelist(methods=["POST"])
@controlled_write
def report_hold(name, hold_type, reason, starts_at=None, until_at=None):
    doc = resource(name, True)
    if not (is_manager() or set(business_functions()) & {"Rehab Physician", "Rehab Therapist", "Rehab Nurse"}):
        frappe.throw("当前角色只能查看设备状态。", frappe.PermissionError)
    if hold_type not in ("Fault", "Maintenance", "Administrative"):
        frappe.throw("停用类型无效。")
    start = rule(get_datetime, starts_at) if starts_at else now_datetime()
    end = rule(get_datetime, until_at) if until_at else None
    if start.tzinfo or (end and end.tzinfo) or (end and end <= start) or start < now_datetime() - timedelta(hours=24):
        frappe.throw("停用开始最多追溯 24 小时，结束须晚于开始；更早历史请按院内审计流程处理。")
    if hold_type == "Fault" and (start > now_datetime() or end):
        frappe.throw("故障须登记已发生时间，复核解除前不能预填结束时间。")
    if not is_manager() and hold_type != "Fault":
        frappe.throw("计划维保和行政停用须由管理者登记。", frappe.PermissionError)
    reason = rule(validate_note, reason, "停用原因", required=True, maximum=2000)
    hold = _hold(doc, hold_type, start, end, reason)
    return {"hold": public(hold), "affected": affected_tasks(doc.name, start, end)}


def affected_tasks(name, start, end=None):
    return frappe.get_list("Rehab Treatment Task", filters={"equipment": name, "status": ["in", ["Scheduled", "Accepted"]],
        "ends_at": [">", start], **({"starts_at": ["<", end]} if end else {})},
        fields=["name", "starts_at", "ends_at", "status"], order_by="starts_at,name", limit_page_length=30)


@business_whitelist(methods=["POST"])
@controlled_write
def inspect(name, answers_json, notes="", performed_at=None, request_id=None):
    original = _read(PLAN, name); parent = resource(original.resource, True); plan = _read(PLAN, name, True)
    from rehab.inspection_console import in_console
    if not (in_console() or is_manager() or plan.assigned_to == frappe.session.user):
        frappe.throw("仅计划责任人或获授权管理者可登记巡检。", frappe.PermissionError)
    at = rule(get_datetime, performed_at) if performed_at else now_datetime()
    schema = json.loads(plan.schema_json)
    if digest(schema) != plan.schema_digest:
        frappe.throw("巡检清单版本摘要不一致。")
    normalized, result = rule(answers, schema, answers_json)
    if not isinstance(request_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,128}', request_id):
        frappe.throw("请提供有效的巡检请求编号。")
    request_key = digest({'actor': frappe.session.user, 'request_id': request_id})
    payload_digest = digest({'plan': name, 'answers': normalized, 'notes': notes or '', 'performed_at': str(performed_at or '')})
    existing = rows(INSPECTION, 'name,request_payload_digest', 'request_key=%s', (request_key,), True)
    if existing:
        if existing[0].request_payload_digest != payload_digest:
            frappe.throw("该巡检请求编号已用于其他内容，请重新打开录入窗口。")
        saved = _read(INSPECTION, existing[0].name, True)
        if record_digest(saved) != saved.content_digest:
            frappe.throw("已保存巡检记录摘要不一致。")
        holds = rows(HOLD, 'name', 'inspection=%s', (saved.name,), True)
        hold = ({'name': holds[0].name} if in_console() else public(_read(HOLD, holds[0].name, True))) if holds else None
        return {'inspection': public(saved), 'hold': hold, 'reused': True}
    if plan.status != "Active":
        frappe.throw("巡检计划已停用，请重新加载。")
    if at.tzinfo or at > now_datetime() or at < get_datetime(plan.created_at) or at < now_datetime() - timedelta(hours=24):
        frappe.throw("巡检时间须在计划建立后、最近 24 小时内，且不晚于当前时间。")
    doc = frappe.get_doc(dict(doctype=INSPECTION, resource=parent.name, company=parent.company, inspection_plan=name, performed_at=at,
        performed_by=frappe.session.user, schema_snapshot=plan.schema_json, schema_digest=plan.schema_digest,
        answers_json=json.dumps(normalized, ensure_ascii=False, sort_keys=True), result=result, notes=rule(validate_note, notes or "", "巡检说明", maximum=2000), request_key=request_key, request_payload_digest=payload_digest))
    doc.content_digest = record_digest(doc)
    with equipment_operation("inspection"):
        doc.insert(ignore_permissions=True)
    event(doc, "inspection", result)
    hold = _hold(parent, "Inspection", at, None, "巡检不合格，须整改、复检并由管理者复核解除。", doc.name) if result == 'Failed' else None
    return {"inspection": public(doc), "hold": public(hold) if hold else None, 'reused': False}


@business_whitelist(methods=["POST"])
@controlled_write
def close_hold(name, expected_modified, resolution, reference, cancel=0):
    manager(); original = _read(HOLD, name); resource(original.resource, True); doc = _read(HOLD, name, True); check_version(doc, expected_modified)
    from rehab.operations_v13_equipment import guard_hold_release
    guard_hold_release(doc.name)
    if doc.status != "Open":
        frappe.throw("该停用记录已关闭。")
    cancel = rule(integer, cancel, "取消标记")
    if cancel not in (0, 1) or (cancel and (doc.hold_type in ('Fault', 'Inspection') or get_datetime(doc.starts_at) <= now_datetime())):
        frappe.throw("只能取消尚未开始的计划停用；已发生故障须复核解除。")
    if not cancel and get_datetime(doc.starts_at) > now_datetime():
        frappe.throw("尚未开始的计划请使用取消并保留原因。")
    if doc.inspection:
        failed = _read(INSPECTION, doc.inspection)
        if record_digest(failed) != failed.content_digest:
            frappe.throw("不合格巡检记录摘要不一致。")
        passed = rows(INSPECTION, "name", "inspection_plan=%s and result='Passed' and performed_at>=%s", (failed.inspection_plan, failed.performed_at), True)
        if not passed:
            frappe.throw("巡检异常须先完成同计划的整改后合格复检。")
        if not any(record_digest(value) == value.content_digest for value in (_read(INSPECTION, p.name, True) for p in passed)):
            frappe.throw("复检记录摘要不一致，不能解除设备停用。")
    doc.resolution = rule(validate_note, resolution, "处理复核说明", required=True, maximum=2000)
    doc.resolution_reference = rule(validate_note, reference, "修复复核依据", required=True, maximum=2000)
    doc.released_at = now_datetime(); doc.released_by = frappe.session.user; doc.status = "Cancelled" if cancel else "Released"
    with equipment_operation("hold_cancel" if cancel else "hold_release"):
        doc.save(ignore_permissions=True)
    event(doc, "hold_cancel" if cancel else "hold_release", doc.resolution)
    return public(doc)


@business_whitelist()
def get_inspection(name):
    require_access(); doc = _read(INSPECTION, name)
    if record_digest(doc) != doc.content_digest:
        frappe.throw("巡检归档记录摘要不一致。")
    return public(doc)


@business_whitelist()
def get_usage(name, starts_at, ends_at):
    doc = resource(name); start, end = _window(starts_at, ends_at)
    # Both task and native session permissions constrain actual-use aggregates.
    task_query = _query_for('Rehab Treatment Task', frappe.session.user)
    planned = frappe.db.sql(f"select status,count(*) count,sum(timestampdiff(SECOND,greatest(starts_at,%s),least(ends_at,%s)))/60 minutes from `tabRehab Treatment Task` where name in ({task_query}) and equipment=%s and starts_at<%s and ends_at>%s group by status", (start, end, name, end, start), as_dict=True)
    result = {"resource": name, "starts_at": str(start), "ends_at": str(end), "reservations": planned, "actual": None,
        "basis": "预约分钟按与查询时段交集计算，包含取消与未完成的单独分组；实际使用只计已完成任务关联的已提交原生治疗记录，按实际开始时间归期。未关联资产的历史记录不补写归属。",
        "financial": {"profit": None, "message": "本页维修记录不代表完整设备成本。请在运营与效益分析中，按已审核的收入分摊、总账成本规则及期间核对结果查看设备效益。"}}
    if frappe.has_permission('Therapy Session', 'read') and all(field_read_allowed('Therapy Session', f) for f in ('start_date', 'start_time', 'duration')):
        session_query = _query_for('Therapy Session', frappe.session.user)
        result['actual'] = frappe.db.sql(f"select count(*) count,coalesce(sum(s.duration),0) minutes,sum(case when t.equipment_asset is null or t.equipment_asset='' then 1 else 0 end) unattributed_count from `tabRehab Treatment Task` t join `tabTherapy Session` s on t.therapy_session=s.name where t.name in ({task_query}) and s.name in ({session_query}) and t.equipment=%s and t.status='Completed' and s.docstatus=1 and timestamp(s.start_date,s.start_time)>=%s and timestamp(s.start_date,s.start_time)<%s", (name, start, end), as_dict=True)[0]
    if doc.get('asset') and readable_document('Asset', doc.asset) and frappe.has_permission('Asset Repair','read') and all(field_read_allowed('Asset Repair', f) for f in ('asset','completion_date','total_repair_cost','company','capitalize_repair_cost')):
        repair_query = _query_for('Asset Repair', frappe.session.user)
        costs = frappe.db.sql(f"select coalesce(sum(total_repair_cost),0) recorded_repair_cost,coalesce(sum(case when capitalize_repair_cost=1 then total_repair_cost else 0 end),0) capitalized_repair_cost,count(*) repair_count from `tabAsset Repair` where name in ({repair_query}) and asset=%s and company=%s and docstatus=1 and repair_status='Completed' and completion_date>=%s and completion_date<%s", (doc.asset, doc.company, start, end), as_dict=True)[0]
        company = readable_document('Company', doc.company)
        if company and company.get('default_currency'):
            result['financial'].update(costs=costs, currency=company.default_currency, cost_basis='按完成日期计已提交原生维修单记录成本；资本化金额单列，非现金支付、非完整设备成本。')
    return result
