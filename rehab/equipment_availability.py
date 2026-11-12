"""Current equipment gates, including native rows under MariaDB repeatable read.

Native document writers lock linked Rehab resources before changing their rows.
Planning locks a resource first, then reads native rows with NOWAIT current reads.
A native writer may already own its document lock: NOWAIT makes the controlled
planning transaction roll back/retry instead of waiting in the opposite order.
Read-only projections never take locks. No native permissions are granted here.
"""
from datetime import datetime, timedelta
import json
import frappe
from frappe.utils import get_datetime, getdate, now_datetime
from rehab.equipment_rules import next_due, overlaps, record_digest
from rehab.assessment_rules import digest

PLAN = "Rehab Equipment Plan"
INSPECTION = "Rehab Equipment Inspection"
HOLD = "Rehab Equipment Hold"


def rows(table, columns, where, params=(), lock=False, order="name"):
    return frappe.db.sql(f"select {columns} from `tab{table}` where {where} order by {order}"
                         + (" for update nowait" if lock else ""), params, as_dict=True)


def lock_native_resources(doc, method=None):
    if not frappe.db.has_column("Rehab Resource", "asset"):
        return
    old = doc.get_doc_before_save() if not doc.is_new() else None
    assets = set()
    for value in (doc, old):
        if not value:
            continue
        if doc.doctype == "Asset":
            assets.add(value.name)
        elif doc.doctype == "Asset Repair":
            assets.add(value.asset)
        elif doc.doctype in ("Asset Maintenance", "Asset Maintenance Log"):
            assets.add(value.asset_name)
        elif doc.doctype == "Asset Movement":
            assets.update(row.asset for row in value.get("assets", []))
    assets.discard(None); assets.discard("")
    if assets:
        frappe.db.sql("select name from `tabRehab Resource` where asset in (" + ",".join(["%s"] * len(assets))
                      + ") order by name for update", tuple(sorted(assets)))


def plan_due(plan, lock=False, at=None, snapshot=None):
    query=snapshot.query if snapshot else rows
    if snapshot and lock:raise ValueError('A planning snapshot cannot authorize equipment writes')
    passed = query(INSPECTION, "*", "inspection_plan=%s and result='Passed' and performed_at<=%s", (plan.name, at or now_datetime()), lock,
                  "performed_at desc,name desc")
    if passed and record_digest(passed[0]) != passed[0].content_digest:
        frappe.throw("合格巡检记录摘要不一致，设备须核对后使用。")
    return next_due(getdate(plan.first_due), plan.interval_days, get_datetime(passed[0].performed_at) if passed else None)


def hold_end(hold):
    ends = [get_datetime(v) for v in (hold.until_at, hold.released_at if hold.status == "Released" else None) if v]
    return min(ends) if ends else None


def availability(resource, start, end, lock=False, snapshot=None):
    if snapshot and lock:raise ValueError('A planning snapshot cannot authorize equipment writes')
    query=snapshot.query if snapshot else rows
    start, end = get_datetime(start), get_datetime(end)
    if end <= start:
        frappe.throw("设备检查时段无效。")
    reasons = []
    if not resource.enabled:
        reasons.append("设备资源已停用")
    if resource.resource_type != "Equipment":
        frappe.throw("所选资源不是治疗设备。")
    holds = query(HOLD, "name,status,starts_at,until_at,released_at", "resource=%s and status!='Cancelled'", (resource.name,), lock)
    if any(overlaps(start, end, get_datetime(h.starts_at), hold_end(h)) for h in holds):
        reasons.append("所选时段存在设备故障、巡检异常或计划停用")
    plans = query(PLAN, "name,first_due,interval_days,schema_json,schema_digest", "resource=%s and created_at<%s and (status='Active' or retired_at>%s)", (resource.name, end, start), lock)
    if any(digest(json.loads(p.schema_json)) != p.schema_digest for p in plans):
        frappe.throw("巡检计划版本摘要不一致，设备须核对后使用。")
    if any(end > datetime.combine(plan_due(p, lock, start, snapshot), datetime.min.time()) for p in plans):
        reasons.append("所选时段有尚未完成的到期巡检，须先完成合格巡检")
    asset_name = resource.get("asset")
    if asset_name:
        assets = query("Asset", "name,company,docstatus,status,available_for_use_date,disposal_date", "name=%s", (asset_name,), lock)
        if not assets or assets[0].docstatus != 1 or assets[0].company != resource.company:
            reasons.append("关联资产未有效提交或机构不一致")
        else:
            asset = assets[0]
            if asset.available_for_use_date and start.date() < getdate(asset.available_for_use_date):
                reasons.append("所选时段早于资产可用日期")
            if asset.disposal_date and end > datetime.combine(getdate(asset.disposal_date), datetime.min.time()):
                reasons.append("所选时段资产已处置")
            # Undated current statuses cannot be evidence against an earlier
            # actual treatment. Dated repair/maintenance/hold windows below can.
            if end > now_datetime() and asset.status not in ("Submitted", "Partially Depreciated", "Fully Depreciated"):
                reasons.append("关联资产当前不处于可用状态")
        repairs = query("Asset Repair", "failure_date,completion_date,repair_status", "asset=%s and docstatus<2 and repair_status in ('Pending','Completed')", (asset_name,), lock)
        for repair in repairs:
            finish = get_datetime(repair.completion_date) if repair.repair_status == "Completed" and repair.completion_date else None
            if not repair.failure_date or overlaps(start, end, get_datetime(repair.failure_date), finish):
                reasons.append("所选时段存在未修复的原生资产维修故障"); break
        logs = query("Asset Maintenance Log", "due_date,completion_date,maintenance_status,docstatus", "asset_name=%s and docstatus<2 and maintenance_status!='Cancelled'", (asset_name,), lock)
        for log in logs:
            if not log.due_date:
                reasons.append("关联维保或校准记录缺少到期日期，须核对"); break
            due = datetime.combine(getdate(log.due_date), datetime.min.time())
            # Native completion has day precision, so same-day historical use
            # cannot be proven safe from this source alone.
            finish = datetime.combine(getdate(log.completion_date) + timedelta(days=1), datetime.min.time()) if log.docstatus == 1 and log.maintenance_status == "Completed" and log.completion_date else None
            if finish and finish <= due:
                continue
            if overlaps(start, end, due, finish):
                reasons.append("所选时段存在到期未完成或未能确认完成时刻的维保、校准"); break
    return {"available": not reasons, "reasons": reasons, "asset_linked": bool(asset_name)}


def assert_available(resource, start, end, lock=True):
    result = availability(resource, start, end, lock)
    if not result["available"]:
        frappe.throw("设备不可用于本次时段：" + "；".join(result["reasons"]) + "。请处理设备或调整排程。")


def assert_task_equipment(task, start=None, end=None, lock=True):
    from rehab.planning_masters import assert_task_planning
    assert_task_planning(task,start,end,lock)
    from rehab.therapy_resources import assert_task
    assert_task(task, start, end, lock)
    if not task.equipment:
        return
    resource = frappe.get_doc("Rehab Resource", task.equipment, for_update=lock)
    if resource.company != task.company or resource.department != task.department:
        frappe.throw("治疗设备所属机构或科室已变化，请核对。")
    if (task.get('equipment_asset') or None)!=(resource.get('asset') or None):
        frappe.throw("治疗设备资产关联与排程快照不一致。")
    assert_available(resource, start or task.starts_at, end or task.ends_at, lock)
