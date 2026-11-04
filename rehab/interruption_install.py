import frappe
from rehab.interruption_rules import HANDOFF,EVENT

def ensure_indexes():
    for dt,fields,name in ((HANDOFF,['receiver','creation'],'rehab_interruption_receiver'),
                           (EVENT,['handoff','creation'],'rehab_interruption_history')):
        if frappe.db.table_exists(dt):frappe.db.add_index(dt,fields,name)
