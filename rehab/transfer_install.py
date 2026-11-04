import frappe
from rehab.transfer_rules import REQUEST,DECISION
from rehab.handoff_notice_rules import NOTICE,ROUTING

def ensure_indexes():
    for dt,fields,name in ((REQUEST,['rehab_order','creation'],'rehab_transfer_order'),
        (REQUEST,['patient','company','creation'],'rehab_transfer_patient'),
        (NOTICE,['transfer_request','creation'],'rehab_handoff_notice_history'),(NOTICE,['recipient','creation'],'rehab_handoff_notice_recipient'),
        (REQUEST,['receiver','creation'],'rehab_transfer_receiver'),(REQUEST,['source_task','creation'],'rehab_transfer_task'),(DECISION,['transfer_request','creation'],'rehab_transfer_history')):
        if frappe.db.table_exists(dt):frappe.db.add_index(dt,fields,name)
    if frappe.db.table_exists(ROUTING) and frappe.db.table_exists(NOTICE):
        from rehab.handoff_routing import ensure_job
        ensure_job()
