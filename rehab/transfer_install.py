import frappe
from rehab.transfer_rules import REQUEST,DECISION

def ensure_indexes():
    for dt,fields,name in ((REQUEST,['rehab_order','creation'],'rehab_transfer_order'),
        (REQUEST,['patient','company','creation'],'rehab_transfer_patient'),
        (REQUEST,['receiver','creation'],'rehab_transfer_receiver'),(REQUEST,['source_task','creation'],'rehab_transfer_task'),(DECISION,['transfer_request','creation'],'rehab_transfer_history')):
        if frappe.db.table_exists(dt):frappe.db.add_index(dt,fields,name)
