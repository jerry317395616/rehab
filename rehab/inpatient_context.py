"""Current native admission/occupancy projection with native field permissions."""
import frappe
from frappe.utils import get_datetime, now_datetime

ACTIVE_ADMISSIONS = ("Admitted", "Discharge Scheduled")


def readable_document(doctype,name,for_print=False):
    # get_list also enforces query-level User Permissions and owner restrictions.
    if not frappe.has_permission(doctype,"read"):
        return None
    visible=frappe.get_list(doctype,filters={"name":name},fields=["name"],limit_page_length=1)
    if not visible:return None
    doc=frappe.get_doc(doctype,name)
    if not doc.has_permission("read"):return None
    if for_print and not doc.has_permission("print"):return None
    doc.apply_fieldlevel_read_permissions()
    return doc


def occupancy_read_allowed():
    return field_read_allowed("Inpatient Record","inpatient_occupancies")


def field_read_allowed(doctype,fieldname):
    if frappe.session.user=="Administrator":return True
    if not frappe.has_permission(doctype,"read"):return False
    probe=frappe.get_doc({"doctype":doctype})
    level=frappe.get_meta(doctype).get_field(fieldname).permlevel or 0
    return level in probe.get_permlevel_access("read")


def current_admission(patient,company,admission=None,for_print=False):
    result={"state":"unavailable","admission":None,"bed":None,"bed_name":None,
        "occupancy_checked_at":str(now_datetime()),"basis":"当前原生住院及床位信息，非历史执行快照。"}
    person=readable_document("Patient",patient)
    if not person or not field_read_allowed("Patient","inpatient_record"):
        result.update(state="permission_denied",message="无权读取患者住院信息。");return result
    current=person.get("inpatient_record")
    selected=admission or current
    if not selected:
        result.update(state="not_admitted",message="患者当前没有关联住院记录。");return result
    record=readable_document("Inpatient Record",selected,for_print=for_print)
    if not record:
        result.update(state="permission_denied",message="未获授权读取关联住院记录及床位。");return result
    if not all(field_read_allowed("Inpatient Record",field) for field in ("patient","company","status","inpatient_occupancies")):
        result.update(state="permission_denied",message="当前账号无住院或床位字段读取权限。");return result
    if record.get("patient")!=patient or record.get("company")!=company or record.docstatus==2:
        result.update(state="inconsistent",message="住院关联与患者或机构不一致，须核对。");return result
    result['admission']=record.name
    if record.get("status") not in ACTIVE_ADMISSIONS:
        result.update(state="closed",message="关联住院记录已出院、取消或尚未入院。");return result
    if current!=record.name:
        result.update(state="changed",message="患者当前住院关联已变更，不能沿用旧床位。");return result
    if frappe.session.user!="Administrator":
        levels=set(record.get_permlevel_access("read"));meta=frappe.get_meta("Inpatient Occupancy")
        if any(not meta.get_field(field) or (meta.get_field(field).permlevel or 0) not in levels
               for field in ("left","service_unit","check_in","check_out","transferred_for_procedure")):
            result.update(state="permission_denied",message="当前账号无完整床位流转字段读取权限。");return result
    now=now_datetime()
    active=[row for row in (record.get("inpatient_occupancies") or []) if not row.get("left") and row.get("service_unit")
        and row.get("check_in") and get_datetime(row.check_in)<=now
        and (not row.get("check_out") or get_datetime(row.check_out)>now)]
    rows=[row for row in active if not row.get("transferred_for_procedure")]
    procedure=any(row.get("transferred_for_procedure") for row in active)
    if len(rows)>1:
        result.update(state="ambiguous",message="当前床位记录不唯一，请先核对床位流转。");return result
    if not rows:
        result.update(state="no_current_bed",message="存在临时操作流转，当前没有有效保留床位。" if procedure else "当前没有有效床位入住记录。");return result
    # Validate the reference internally without revealing an inaccessible unit.
    if frappe.db.get_value("Healthcare Service Unit",rows[0].service_unit,"company")!=company:
        result.update(state="inconsistent",message="床位所属机构不一致，须核对。");return result
    unit=readable_document("Healthcare Service Unit",rows[0].service_unit,for_print=for_print)
    if not unit or not field_read_allowed("Healthcare Service Unit","healthcare_service_unit_name"):
        result.update(state="permission_denied",message="当前账号无床位名称读取权限。");return result
    result.update(state="current",bed=rows[0].service_unit,
        bed_name=unit.get("healthcare_service_unit_name") or rows[0].service_unit,
        procedure_in_progress=procedure,message="当前保留床位；另有临时操作流转，请核对患者实际位置。" if procedure else "当前在院床位。")
    return result
