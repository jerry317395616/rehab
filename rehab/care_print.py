"""Authenticated task-label data; the barcode contains only an opaque task ID."""
from rehab.function_access import business_whitelist
import re
import frappe
from frappe.utils import now_datetime, get_system_timezone
from rehab.care_catalog import require_access
from rehab.care_catalog import rule
from rehab.eligibility import order_readiness
from rehab.inpatient_context import current_admission
from rehab.nursing_rules import order_names
from rehab.state import PREVIOUS_CONTENT_SCHEMA,STRUCTURED_CONTENT_SCHEMAS


def admission_for(order,for_print=True):
    if order.care_setting not in ("Inpatient","Bedside"):
        return {"state":"outpatient","message":"门诊医嘱。","admission":None,"bed":None,"bed_name":None}
    return current_admission(order.patient,order.company,order.get("inpatient_record"),for_print=for_print)


def printable_order(name):
    from rehab.scheduling_api import _order
    order=_order(name);order.check_permission("print")
    fields=("patient","patient_name","company","care_setting","order_term","inpatient_record","therapy_type",
        "clinical_department","frequency","start_date","end_date","clinical_notes","sessions_planned","requested_by",
        "clinical_reviewer","reviewed_by","reviewed_at","status","content_schema","prescription_json")
    values={key:order.get(key) for key in fields}
    order.apply_fieldlevel_read_permissions()
    if any(order.get(key)!=value for key,value in values.items()):
        frappe.throw("当前账号无完整医嘱打印字段权限。",frappe.PermissionError)
    return order


@business_whitelist()
def resolve_task(code):
    require_access()
    if isinstance(code,str) and code.startswith('RHB-SHEET:'):
        from rehab.nursing_sheet import resolve
        value=resolve(code)
        if not value['current']:frappe.throw(value['message'])
        return {'treatment_task':value['treatment_task']}
    if not isinstance(code,str) or not re.fullmatch(r"RHB-TASK:[A-Za-z0-9_-]{1,140}",code):
        frappe.throw("请扫描有效的康复治疗任务条码。")
    from rehab.scheduling_api import _read
    task=_read(code.split(":",1)[1])
    return {"treatment_task":task.name}


@business_whitelist()
def get_label(treatment_task):
    require_access()
    from rehab.protocol_permissions import fields_allowed
    if not fields_allowed('Rehab Treatment Task',{'patient','patient_name','therapy_type','clinical_notes_snapshot','starts_at','ends_at','status'}):
        frappe.throw('当前账号无完整治疗任务标签来源字段权限。',frappe.PermissionError)
    from rehab.scheduling_api import _read
    task=_read(treatment_task);order=printable_order(task.rehab_order)
    return {"code":"RHB-TASK:"+task.name,"task":task.name,"patient":task.patient,"patient_name":task.patient_name,
        "therapy_type":task.therapy_type,"order":order.name,"frequency":order.frequency,"order_start":str(order.start_date),
        "order_end":str(order.end_date or ""),"starts_at":str(task.starts_at),"ends_at":str(task.ends_at),
        "care_setting":order.care_setting,"status":task.status,"clinical_notes":task.clinical_notes_snapshot,
        "order_status":order.status,"order_term":order.get("order_term"),"admission_context":admission_for(order),
        "readiness":order_readiness(order),"generated_at":str(now_datetime()),"timezone":get_system_timezone()}


@business_whitelist()
def get_long_term_sheet(orders):
    require_access();names=rule(order_names,orders);rows=[];identity=None;first=None
    for name in names:
        order=printable_order(name)
        if order.get("content_schema") not in (PREVIOUS_CONTENT_SCHEMA,*STRUCTURED_CONTENT_SCHEMAS) or order.get("order_term")!="Long Term":
            frappe.throw("仅可选择开立人明确分类且纳入签署内容的长期医嘱；历史未分类医嘱不可自动归类。")
        key=(order.patient,order.company,order.get("inpatient_record") or "")
        if identity and identity!=key:frappe.throw("同一张长期医嘱单须属于同一患者、机构和同一次住院。")
        identity=key;first=first or order
        rows.append({**{key:order.get(key) for key in ("name","therapy_type","clinical_department","sessions_planned","frequency",
            "start_date","end_date","clinical_notes","requested_by","submitted_at","clinical_reviewer","reviewed_by","reviewed_at","status")},
            "readiness":order_readiness(order)})
        from rehab.prescription_rules import normalize
        rows[-1]['prescription']=rule(normalize,order.prescription_json) if order.get('prescription_json') else None
    return {"patient":first.patient,"patient_name":first.patient_name,"company":first.company,
        "admission_context":admission_for(first),"orders":rows,"generated_at":str(now_datetime()),"timezone":get_system_timezone(),
        "all_effective":all(row['readiness']['effective'] for row in rows),
        "notice":"打印预览不产生医嘱授权、CA 签章、治疗执行或收费。实际执行时须重新核对当前状态。"}
