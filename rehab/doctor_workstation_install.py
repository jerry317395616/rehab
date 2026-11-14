"""An independent workstation entry; no clinical roles granted implicitly."""
import frappe


def install():
    frappe.reload_doc("rehab","report","rehab_doctor_workstation")
    targets=[("Sidebar","Rehab","items")] if frappe.db.exists("Sidebar","Rehab") else []
    targets += [("Custom Sidebar",n,"sidebar_items") for n in frappe.get_all("Custom Sidebar",filters={"module":"Rehab"},pluck="name")]
    previous={k:frappe.flags.get(k) for k in ("in_migrate","in_import")};frappe.flags.in_migrate=frappe.flags.in_import=True
    try:
        for dt,name,field in targets:
            doc=frappe.get_doc(dt,name);rows=[dict(r.as_dict()) for r in doc.get(field)]
            if any(r.get("link_to")=="Rehab Doctor Workstation" for r in rows):continue
            anchor=next((r for r in rows if r.get("label")=="患者中心"),None)
            # Independent module-level function alongside Patient Center.
            entry=dict(type="Link",label="医生工作站",link_type="Report",link_to="Rehab Doctor Workstation",child=0)
            rows.insert(rows.index(anchor) if anchor else 0,entry)
            for i,row in enumerate(rows,1):row["idx"]=i
            doc.set(field,rows);doc.save(ignore_permissions=True)
    finally:
        for key,value in previous.items():frappe.flags[key]=value
