"""Install the native outpatient registration extensions and one Rehab entry."""
import frappe


def install():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    frappe.reload_doc("rehab","report","rehab_patient_visits")
    definitions=[dict(fieldname="rehab_visit_type",label="初诊／复诊",fieldtype="Select",options="\n初诊\n复诊"),dict(fieldname="rehab_visit_reason",label="就诊原因",fieldtype="Small Text")]
    for field in definitions:
        old=frappe.get_meta("Patient Encounter").get_field(field["fieldname"])
        if old and (old.fieldtype!=field["fieldtype"] or old.permlevel or old.read_only):frappe.throw("门诊接诊扩展字段定义不一致，请核对后安装。")
    create_custom_fields({"Patient Encounter":definitions},update=False)
    targets=[("Sidebar","Rehab","items")] if frappe.db.exists("Sidebar","Rehab") else []
    targets += [("Custom Sidebar",n,"sidebar_items") for n in frappe.get_all("Custom Sidebar",filters={"module":"Rehab"},pluck="name")]
    previous={k:frappe.flags.get(k) for k in ("in_migrate","in_import")};frappe.flags.in_migrate=frappe.flags.in_import=True
    try:
        for dt,name,field in targets:
            doc=frappe.get_doc(dt,name);rows=[dict(r.as_dict()) for r in doc.get(field)]
            if any(r.get("link_to")=="Rehab Patient Visits" for r in rows):continue
            entry=next((r for r in rows if r.get("label") in ("患者就诊","就诊管理")),None)
            if entry:entry.update(type="Link",link_type="Report",link_to="Rehab Patient Visits",route="")
            else:
                anchor=next((r for r in rows if r.get("link_to")=="Rehab Patient Registration"),None)
                if not anchor:frappe.throw("请先安装患者注册入口，再安装患者就诊。")
                rows.insert(rows.index(anchor)+1,dict(type="Link",label="患者就诊",link_type="Report",link_to="Rehab Patient Visits",child=anchor.get("child",1),parent_item=anchor.get("parent_item")))
            for i,r in enumerate(rows,1):r["idx"]=i
            doc.set(field,rows);doc.save(ignore_permissions=True)
    finally:
        for k,v in previous.items():frappe.flags[k]=v
    from frappe.core.doctype.doctype.doctype import clear_permissions_cache
    clear_permissions_cache("Patient Encounter")
