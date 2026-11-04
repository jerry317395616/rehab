import frappe
from rehab.schedule_change_rules import BOOKING,CHANGE,NOTICE

def ensure_indexes():
 for dt,fields,name in ((BOOKING,['treatment_task','creation'],'rehab_booking_task'),(CHANGE,['treatment_task','creation'],'rehab_change_task'),(CHANGE,['patient','company','creation'],'rehab_change_patient'),(NOTICE,['recipient','creation'],'rehab_schedule_notice_recipient')):
  if frappe.db.table_exists(dt):frappe.db.add_index(dt,fields,name)
