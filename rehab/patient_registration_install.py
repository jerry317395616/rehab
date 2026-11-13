"""Add patient-owned registration fields and retain the existing sidebar."""
import frappe
from rehab.patient_registration_rules import SENSITIVE, TYPES, SOURCES


def install():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    from frappe.custom.doctype.property_setter.property_setter import make_property_setter
    frappe.reload_doc("rehab","report","rehab_patient_registration")
    definitions = [
        dict(fieldname="rehab_id_type",label="登记证件类型",fieldtype="Select",options="\n"+"\n".join(TYPES)),
        dict(fieldname="rehab_id_country",label="证件签发国家或地区",fieldtype="Link",options="Country"),
        dict(fieldname="rehab_contact_name",label="登记联系人姓名",fieldtype="Data"),
        dict(fieldname="rehab_contact_relation",label="登记联系人关系",fieldtype="Data"),
        dict(fieldname="rehab_contact_phone",label="登记联系人电话",fieldtype="Data",options="Phone",mask=1),
        dict(fieldname="rehab_registration_address",label="登记住址",fieldtype="Small Text",mask=1),
        dict(fieldname="rehab_registration_source",label="登记来源",fieldtype="Select",options="\n"+"\n".join(SOURCES)),
        dict(fieldname="rehab_registration_note",label="登记备注",fieldtype="Small Text"),
    ]
    for d in definitions:
        existing=frappe.get_meta("Patient").get_field(d["fieldname"])
        if existing and (existing.fieldtype != d["fieldtype"] or existing.permlevel or existing.read_only):
            frappe.throw("患者登记扩展字段定义冲突，请核对后安装。")
    create_custom_fields({"Patient":definitions},update=False)
    for field in SENSITIVE:
        if frappe.get_meta("Patient").has_field(field) and not frappe.get_meta("Patient").get_field(field).get("mask"):
            make_property_setter("Patient",field,"mask",1,"Check",validate_fields_for_doctype=False)
    from frappe.core.doctype.doctype.doctype import clear_permissions_cache
    clear_permissions_cache("Patient")
    targets=[("Sidebar","Rehab","items")] if frappe.db.exists("Sidebar","Rehab") else []
    targets += [("Custom Sidebar",n,"sidebar_items") for n in frappe.get_all("Custom Sidebar",filters={"module":"Rehab"},pluck="name")]
    previous={k:frappe.flags.get(k) for k in ("in_migrate","in_import")}
    frappe.flags.in_migrate=frappe.flags.in_import=True
    try:
        for dt,name,field in targets:
            doc=frappe.get_doc(dt,name);rows=[dict(r.as_dict()) for r in doc.get(field)]
            if any(r.get("link_to")=="Rehab Patient Registration" and r.get("link_type")=="Report" for r in rows):continue
            entry=next((r for r in rows if r.get("label") in ("患者注册","患者登记") or (r.get("link_type")=="DocType" and r.get("link_to")=="Patient")),None)
            if entry:entry.update(type="Link",link_type="Report",link_to="Rehab Patient Registration",route="")
            else:
                anchor=next((r for r in rows if r.get("link_to") in ("rehab-patient-list","rehab-patients") or r.get("label")=="患者列表"),None)
                if anchor:rows.insert(rows.index(anchor),dict(type="Link",label="患者注册",link_type="Report",link_to="Rehab Patient Registration",child=anchor.get("child",1),parent_item=anchor.get("parent_item")))
                else:continue
            for i,r in enumerate(rows,1):r["idx"]=i
            doc.set(field,rows);doc.save(ignore_permissions=True)
    finally:
        for k,v in previous.items():frappe.flags[k]=v
