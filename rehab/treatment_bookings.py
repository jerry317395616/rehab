"""Appointment versions share the task's current resource occupation, never duplicate it."""
import json
import frappe
from frappe.utils import now_datetime
from rehab.schedule_change_rules import BOOKING,CHANGE,NOTICE,PLAN,freeze,seal,operation,booking_chain,canonical,digest

def save(doc):
 doc.content_digest=seal(doc)
 with operation(doc.content_digest):doc.insert(ignore_permissions=True)
 return doc

def checked(doc):
 if doc.content_digest!=seal(doc):frappe.throw('预约或处理记录摘要不一致，请联系管理岗位核对。')
 return doc

def history(task,lock=False):
 if not frappe.db.table_exists(BOOKING):return []
 rows=frappe.db.sql(f'select name,previous_booking from `tab{BOOKING}` where treatment_task=%s order by creation,name limit 1001'+(' for update' if lock else ' lock in share mode'),(task.name,),as_dict=True)
 try:chain=booking_chain(rows)
 except ValueError as e:frappe.throw(str(e))
 result=[]
 for row in chain:
  doc=checked(frappe.get_doc(BOOKING,row.name));value=json.loads(doc.source_json)
  if canonical(value)!=doc.source_json or digest(value)!=doc.source_digest or any(value.get(k)!=str(task.get(k)) for k in ('name','patient','company','rehab_order')):frappe.throw('预约版本与当前患者、机构或原任务不一致。')
  result.append(doc)
 return result

def append(task,action,previous=None,source=None):
 value=freeze(source or task,PLAN);key=digest([task.name,action,str((source or task).get('modified')),value,previous.name if previous else None])
 return save(frappe.get_doc(dict(doctype=BOOKING,treatment_task=task.name,patient=task.patient,company=task.company,rehab_order=task.rehab_order,previous_booking=previous.name if previous else None,
  action=action,actor=frappe.session.user,recorded_at=now_datetime(),source_json=canonical(value),source_digest=digest(value),booking_key=key,predecessor_key=digest([task.name,previous.name if previous else 'root']))))

def record(task,action,reason=''):
 if action not in ('schedule','reschedule','transfer','cancel','complete','not_completed') or not frappe.db.table_exists(BOOKING):return
 rows=history(task,True);prior=rows[-1] if rows else None;old=task.get_doc_before_save()
 if old and not prior:prior=append(task,'Adopted',source=old)
 if old and prior and json.loads(prior.source_json)!=freeze(old,PLAN):frappe.throw('当前任务与预约版本不一致，请核对历史后再处理。')
 result=append(task,{'schedule':'Scheduled','reschedule':'Rescheduled','transfer':'Transferred','cancel':'Cancelled','complete':'Completed','not_completed':'NotCompleted'}[action],prior)
 if action in ('reschedule','transfer','cancel'):
  from rehab.schedule_change_api import invalidate
  invalidate(task,'预约'+{'reschedule':'改约','transfer':'责任转派','cancel':'取消'}[action]+'，旧签到及到诊凭据留痕终止：'+reason[:500])
 return result

