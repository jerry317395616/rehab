import frappe

def install():
    for dt in ('Rehab Clinical Workspace','Rehab Clinical Workspace Event','Rehab Clinical Workspace Operation'):
        if not frappe.db.table_exists(dt):return
    frappe.db.add_unique('Rehab Clinical Workspace',['root_record','revision'],'rehab_clinical_version_unique')
    frappe.db.add_unique('Rehab Clinical Workspace Operation',['actor','request_id'],'rehab_clinical_request_unique')
    for dt,fields,name in [
        ('Rehab Clinical Workspace',['kind','company','status'],'rehab_clinical_company'),
        ('Rehab Clinical Workspace',['patient','encounter_key','kind'],'rehab_clinical_patient'),
        ('Rehab Clinical Workspace',['source_doctype','source_name','kind'],'rehab_clinical_source'),
        ('Rehab Clinical Workspace Event',['record','creation'],'rehab_clinical_history')]:frappe.db.add_index(dt,fields,name)
