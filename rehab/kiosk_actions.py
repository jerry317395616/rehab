"""Close other unused arrival credentials under the common patient/fact lock."""
import frappe
from rehab.patient_service_rules import CODE
from rehab.kiosk_rules import PASS

def stop_pending(patient,company,treatment_task,reason=None):
 from rehab.patient_service_api import lock,save,event
 from rehab.kiosk_api import save as save_pass,event as pass_event
 for dt in (CODE,PASS):
  rows=frappe.db.sql(f"select name from `tab{dt}` where patient=%s and company=%s and treatment_task=%s and status='Issued' order by name limit 1001 for update nowait",(patient,company,treatment_task))
  if len(rows)>1000:frappe.throw('本次安排的历史凭据超过在线核对范围，请先由医院核对。')
  for row in rows:
   d=lock(dt,row[0]);d.status='Cancelled';d.active_key=None
   if dt==CODE:save(d);event(d,'Code closed after change' if reason else 'Code closed after arrival',reason or '本次安排已有有效行政签到，终止其他未使用的到诊凭据。')
   else:save_pass(d,'cancel');pass_event(d,'Cancelled')
