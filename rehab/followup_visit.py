"""Check a clinician-entered native encounter without creating a visit or a booking."""

from frappe.utils import get_datetime, get_time

from rehab import charge_access as access, patient_visit_console as visits
from rehab.protocol_permissions import fields_allowed


def check(patient, company, name, after, *, lock=False, original=None):
    fields = {"encounter_date", "encounter_time", "status", "patient", "company"}
    if not fields_allowed(visits.PE, fields):
        access.fail("请核对门诊接诊读取权限。")
    doc = visits.checked("pe:" + access.text(name), lock=lock)
    if (
        doc.patient != patient
        or doc.company != company
        or doc.name == original
        or doc.docstatus != 1
        or doc.status == "Cancelled"
        or not visits.occurred(doc)
        or get_datetime(f"{doc.encounter_date} {get_time(doc.encounter_time)}")
        <= get_datetime(after)
    ):
        access.fail("请选择实际联系之后同一患者、同一机构已提交的门诊接诊。")
    return doc.name
