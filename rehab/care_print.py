"""Authenticated task-label data; the barcode contains only an opaque task ID."""
import re
import frappe
from rehab.care_catalog import require_access


@frappe.whitelist()
def resolve_task(code):
    require_access()
    if not isinstance(code,str) or not re.fullmatch(r"RHB-TASK:[A-Za-z0-9_-]{1,140}",code):
        frappe.throw("请扫描有效的康复治疗任务条码。")
    from rehab.scheduling_api import _read
    task=_read(code.split(":",1)[1])
    return {"treatment_task":task.name}


@frappe.whitelist()
def get_label(treatment_task):
    require_access()
    from rehab.scheduling_api import _read,_order
    task=_read(treatment_task);order=_order(task.rehab_order)
    return {"code":"RHB-TASK:"+task.name,"task":task.name,"patient":task.patient,"patient_name":task.patient_name,
        "therapy_type":task.therapy_type,"order":order.name,"frequency":order.frequency,"order_start":str(order.start_date),
        "order_end":str(order.end_date or ""),"starts_at":str(task.starts_at),"ends_at":str(task.ends_at),
        "care_setting":order.care_setting,"status":task.status,"clinical_notes":task.clinical_notes_snapshot}
