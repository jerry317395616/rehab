import frappe
def install():
    names=('Rehab Document Workspace','Rehab Document Workspace Event','Rehab Document Workspace Operation')
    if not all(frappe.db.table_exists(dt) for dt in names):return
    frappe.db.add_unique(names[0],['root_record','revision'],'rehab_document_version_unique')
    frappe.db.add_unique(names[2],['actor','request_id'],'rehab_document_request_unique')
    for dt,fields,name in [(names[0],['kind','company','status'],'rehab_document_company'),(names[0],['patient','encounter_key','kind'],'rehab_document_patient'),(names[0],['source_doctype','source_name','kind'],'rehab_document_source'),(names[1],['record','creation'],'rehab_document_history')]:frappe.db.add_index(dt,fields,name)
