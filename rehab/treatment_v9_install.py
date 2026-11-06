import frappe
def install():
    names=('Rehab Treatment Workspace','Rehab Treatment Workspace Event','Rehab Treatment Workspace Operation')
    if not all(frappe.db.table_exists(dt) for dt in names):return
    frappe.db.add_unique(names[0],['root_record','revision'],'rehab_treatment_version_unique')
    frappe.db.add_unique(names[2],['actor','request_id'],'rehab_treatment_request_unique')
    for dt,fields,name in [(names[0],['kind','company','status'],'rehab_treatment_company'),
                           (names[0],['patient','encounter_key','kind'],'rehab_treatment_patient'),
                           (names[0],['source_doctype','source_name','kind'],'rehab_treatment_source'),
                           (names[1],['record','creation'],'rehab_treatment_history')]:frappe.db.add_index(dt,fields,name)
    if frappe.db.table_exists('Rehab Arrival Delegation'):
        frappe.db.add_index('Rehab Arrival Delegation',['caregiver','status','expires_at'],'rehab_arrival_delegate_queue')
        frappe.db.add_index('Rehab Arrival Delegation',['patient_user','treatment_task','kind'],'rehab_arrival_delegate_patient')
    if frappe.db.table_exists('Rehab Arrival Delegation Event'):
        frappe.db.add_index('Rehab Arrival Delegation Event',['reference','creation'],'rehab_arrival_delegate_history')
