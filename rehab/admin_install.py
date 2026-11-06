import frappe

ROLES=('Rehab System Administrator','Rehab Security Reviewer','Rehab Operations Engineer','Rehab Business Approver','Rehab Security Responsible')

def setup():
    for name in (*ROLES,'Rehab Staff Account','Rehab Audit Exporter'):
        if not frappe.db.exists('Role',name):frappe.get_doc(dict(doctype='Role',role_name=name,desk_access=1)).insert(ignore_permissions=True)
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
        for role in (('System Manager',*ROLES) if dt in {'Company','Medical Department'} else ('System Manager','Rehab System Administrator')):
            if any(p.role==role and int(p.permlevel or 0)==0 for p in meta.permissions):continue
            name=add_permission(dt,role,permlevel=0)
            if name:
                doc=frappe.get_doc('Custom DocPerm',name)
                for key in ('read','select','write','create','submit','cancel','delete','print','export','share','report'):doc.set(key,1 if key in {'read','select'} else 0)
                doc.save(ignore_permissions=True)
    # This app owns this one technical role. Keep all native clinical role rows
    # unchanged; technical identity maintenance must not require Physician.
    dt='Healthcare Practitioner';role='Rehab System Administrator'
    if frappe.db.exists('DocType',dt):
        rows=frappe.get_all('Custom DocPerm',filters={'parent':dt,'role':role,'permlevel':0},pluck='name')
        if not rows:
            add_permission(dt,role,permlevel=0)
            rows=frappe.get_all('Custom DocPerm',filters={'parent':dt,'role':role,'permlevel':0},pluck='name')
        for name in rows:
            doc=frappe.get_doc('Custom DocPerm',name)
            for key in ('read','select','write','create','submit','cancel','delete','print','export','share','report','email'):
                if doc.meta.has_field(key):doc.set(key,1 if key in {'read','select','write','create'} else 0)
            doc.save(ignore_permissions=True)
        frappe.clear_cache(doctype=dt)
