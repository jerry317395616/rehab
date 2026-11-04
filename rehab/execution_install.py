"""App-owned Property Setters preserve sub-minute actual duration in Healthcare."""
import frappe

def ensure_precision():
    from frappe.custom.doctype.property_setter.property_setter import make_property_setter
    dt='Therapy Session';field=frappe.get_meta(dt).get_field('duration')
    if not field or field.fieldtype not in ('Int','Float'):frappe.throw('治疗时长字段配置不兼容，请先核对。')
    for prop,value,kind in (('fieldtype','Float','Select'),('precision','9','Int')):
        existing=frappe.db.get_value('Property Setter',dict(doc_type=dt,field_name='duration',property=prop),['name','value'],as_dict=True)
        if existing:
            if existing.value!=value:frappe.throw('治疗时长已有不同配置，请保留原配置并核对。')
        else:make_property_setter(dt,'duration',prop,value,kind)
    frappe.clear_cache(doctype=dt)
    frappe.db.updatedb(dt)
    from rehab.execution_rules import RUN
    if frappe.db.table_exists(RUN):
        for columns,name in ((['rehab_order'],'rehab_execution_order'),(['patient','company','actual_start'],'rehab_execution_history_scope'),
            (['status','patient'],'rehab_execution_live_patient'),(['status','actor'],'rehab_execution_live_actor')):
            frappe.db.add_index(RUN,columns,name)
    from rehab.execution_draft_rules import DRAFT
    if frappe.db.table_exists(DRAFT):frappe.db.add_index(DRAFT,['execution','revision'],'rehab_execution_draft_revision')
    from rehab.consent_rules import CASE
    if frappe.db.table_exists(CASE):
        frappe.db.add_index(CASE,['source_doctype','source_name','creation'],'rehab_execution_document_source')
