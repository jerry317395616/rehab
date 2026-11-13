"""Retain the hospital menu hierarchy and integrate native dispatch authority."""
import frappe
from rehab.dispatch_permissions import ITEM


def install():
    targets=[("Sidebar","Rehab","items")] if frappe.db.exists("Sidebar","Rehab") else []
    targets += [("Custom Sidebar",n,"sidebar_items") for n in frappe.get_all("Custom Sidebar",filters={"module":"Rehab"},pluck="name")]
    previous={k:frappe.flags.get(k) for k in ("in_migrate","in_import")}
    frappe.flags.in_migrate=frappe.flags.in_import=True
    try:
        for dt,name,field in targets:
            doc=frappe.get_doc(dt,name);rows=[dict(r.as_dict()) for r in doc.get(field)]
            if any(r.get("link_to")==ITEM for r in rows):continue
            entry=next((r for r in rows if r.get("label")=="治疗分派"),None)
            if entry:entry.update(type="Link",link_type="DocType",link_to=ITEM,route="")
            else:
                anchor=next((r for r in rows if r.get("link_to")=="rehab-schedule" or r.get("label") in ("治疗排程","治疗预约")),None)
                if anchor:
                    rows.insert(rows.index(anchor),dict(type="Link",label="治疗分派",link_type="DocType",link_to=ITEM,child=anchor.get("child",1),parent_item=anchor.get("parent_item")))
                else:
                    section=next((i for i,r in enumerate(rows) if r.get("type")=="Section Break" and r.get("label")=="治疗管理"),None)
                    if section is None:
                        # A separate operational section is only added when the
                        # hospital has neither a dispatch entry nor a treatment section.
                        rows.append(dict(type="Section Break",label="治疗管理",collapsible=1,indent=1));section=len(rows)-1
                    rows.insert(section+1,dict(type="Link",label="治疗分派",link_type="DocType",link_to=ITEM,child=1))
            for i,r in enumerate(rows,1):r["idx"]=i
            doc.set(field,rows);doc.save(ignore_permissions=True)
    finally:
        for k,v in previous.items():frappe.flags[k]=v
