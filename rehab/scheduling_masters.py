"""Master edits serialize with planning; existing active reservations are retained."""
from rehab.function_access import business_functions
import frappe
from frappe.utils import get_datetime
from rehab.assessment_api import _visible_link
from rehab.permissions import is_manager
from rehab.scheduling_rules import interval


def validate_master(doc):
    from rehab.roster_change_guard import allows_retirement
    if allows_retirement(doc):
        return
    previous_shift = doc.get_doc_before_save()
    if doc.doctype == "Rehab Staff Shift" and previous_shift and previous_shift.get("roster_slot"):
        frappe.throw("关联可用班次须通过排班明细预览确认后维护。", frappe.PermissionError)
    from rehab.therapy_resources import protect_master
    protect_master(doc)
    if doc.docstatus:
        frappe.throw("排程资源和班次只能通过启用状态管理，不能直接作废。", frappe.PermissionError)
    old = doc.get_doc_before_save()
    if doc.doctype == "Rehab Resource" and (doc.resource_type == "Equipment" or old and old.resource_type == "Equipment"):
        from rehab.equipment_console import validate_device
        validate_device(doc, old)
    elif not is_manager():
        from rehab.resource_console import managing_room
        from rehab.roster_console import is_projecting
        if not managing_room(doc) and not is_projecting(doc):
            frappe.throw("仅康复管理者可维护排程资源和资质班次。", frappe.PermissionError)
    for doctype, name in (("Company", doc.company), ("Medical Department", doc.department)):
        if not _visible_link(doctype, name):
            frappe.throw("无权使用所选机构或科室。", frappe.PermissionError)
    if doc.doctype == "Rehab Resource":
        if doc.get("equipment_category"):
            if doc.resource_type != "Equipment":
                frappe.throw("仅治疗设备可设置设备类型。")
            from rehab.project_equipment import category_reference
            category_reference(doc.equipment_category)
        if doc.get('portable') and doc.resource_type!='Equipment':
            frappe.throw('仅设备资源可设置跨区域移动。')
        if doc.get('area'):
            from rehab.planning_masters import current
            if doc.resource_type == "Equipment":
                from rehab.charge_access import checked
                area = checked('Rehab Treatment Area', doc.area, lock=True)
            else:
                area=current('Rehab Treatment Area',doc.area,True)
            if not area.enabled or area.company!=doc.company or area.department!=doc.department:
                frappe.throw('资源归属区域须启用并属于同一机构、科室。')
        old = doc.get_doc_before_save()
        from rehab.operations_v13_equipment import protect_resource
        protect_resource(doc, old)
        from rehab.service_unit_capacity import validate_resource_mapping
        validate_resource_mapping(doc, old)
        from rehab.equipment_rules import operation
        if (doc.get("asset") or "") != ((old.get("asset") if old else None) or "") and operation.get() != "bind":
            frappe.throw("原生资产关联须从设备管理工作台设置，不能直接改写。", frappe.PermissionError)
        if doc.get("asset") and doc.resource_type != "Equipment":
            frappe.throw("仅治疗设备可关联原生资产。")
        if not doc.is_new():
            frappe.db.sql("select name from `tabRehab Resource` where name=%s for update", (doc.name,))
            if frappe.db.sql("select name from `tabRehab Treatment Task` where status in ('Scheduled','Accepted') "
                             "and (room=%s or equipment=%s) limit 1 for update", (doc.name, doc.name)):
                frappe.throw("该资源仍有未关闭治疗任务，请先处理任务后再修改。")
    else:
        old = doc.get_doc_before_save()
        for user in sorted({doc.therapist, old.therapist if old else doc.therapist}):
            frappe.db.sql("select name from tabUser where name=%s for update", (user,))
        from rehab.roster_api import guard_native_shift, retiring_projection
        if retiring_projection(doc, old):
            return
        enabled = frappe.db.get_value("User", doc.therapist, ["enabled", "user_type"], as_dict=True)
        if not enabled or not enabled.enabled or enabled.user_type != "System User" or "Rehab Therapist" not in business_functions(doc.therapist):
            frappe.throw("班次人员须为已启用的康复治疗师系统账号。")
        if not _visible_link("Therapy Type", doc.therapy_type) or not _visible_link("Company", doc.company, doc.therapist):
            frappe.throw("治疗师或当前账号没有对应基础资料权限。", frappe.PermissionError)
        try:
            interval(doc.starts_at, doc.ends_at)
        except ValueError as error:
            frappe.throw(str(error))
        if not (doc.credential_reference or "").strip():
            frappe.throw("请填写由医院核验的资质依据。")
        guard_native_shift(doc, old)
        if old and frappe.db.sql("select name from `tabRehab Treatment Task` where assigned_to=%s "
            "and status in ('Scheduled','Accepted') and starts_at < %s and ends_at > %s limit 1 for update",
            (old.therapist, get_datetime(old.ends_at), get_datetime(old.starts_at))):
            frappe.throw("原班次仍有未关闭治疗任务，请先处理任务后再修改。")
        doc.verified_by = frappe.session.user


def prevent_delete():
    frappe.throw("排程基础资料须保留追溯，请停用，不能删除或重命名。", frappe.PermissionError)
