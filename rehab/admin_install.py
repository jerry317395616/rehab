import frappe

def setup():
    for dt,fields in [('Rehab Admin Record',['module_code','kind','status']),('Rehab Admin Event',['record','creation']),('Rehab Admin Command',['actor','request_id'])]:
        if frappe.db.exists('DocType',dt):frappe.db.add_index(dt,fields,'rehab_admin_lookup')
    if frappe.db.exists('DocType','Rehab Admin Record'):frappe.db.add_index('Rehab Admin Record',['company','module_code','modified'],'rehab_admin_company')
    if frappe.db.exists('DocType','Rehab Admin Record'):frappe.db.add_index('Rehab Admin Record',['kind','assigned_to','company','status'],'rehab_admin_owner')
    # Only organizational metadata. No Patient, clinical signing, billing or HR
    # dossier permission is granted to a technical management role.
    from frappe.permissions import add_permission
    for dt in ('Healthcare Practitioner','Company','Medical Department','Therapy Type','Role','Rehab Therapy Team','Rehab Resource','Rehab Staff Shift','Item Group'):
        if not frappe.db.exists('DocType',dt):continue
        meta=frappe.get_meta(dt)
        for role in ("System Manager",):
            if any(p.role==role and int(p.permlevel or 0)==0 for p in meta.permissions):continue
            name=add_permission(dt,role,permlevel=0)
            if name:
                doc=frappe.get_doc('Custom DocPerm',name)
                for key in ('read','select','write','create','submit','cancel','delete','print','export','share','report'):doc.set(key,1 if key in {'read','select'} else 0)
                doc.save(ignore_permissions=True)
