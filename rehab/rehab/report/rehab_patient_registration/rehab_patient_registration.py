"""Patient-owned registration entry in Rehab, retaining native read scopes."""
from rehab import charge_access as A


def execute(filters=None):
    from rehab.patient_registration_console import access
    access()
    return [dict(fieldname="name",label="患者编号",fieldtype="Link",options="Patient",width=200),
            dict(fieldname="patient_name",label="患者姓名",fieldtype="Data",width=220)], A.query(
                "Patient",fields=["name","patient_name"],limit=None,order_by="name")
