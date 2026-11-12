"""Immutable appointment versions and explicit unstarted-appointment changes."""
from contextvars import ContextVar
from contextlib import contextmanager
from rehab.patient_portal_rules import canonical,digest

BOOKING='Rehab Treatment Booking'
CHANGE='Rehab Schedule Change'
NOTICE='Rehab Schedule Notice'
PLAN=('name','patient','company','rehab_order','therapy_type','department','assigned_to','starts_at','ends_at','room','equipment','therapy_team','native_appointment','native_appointment_unit','rehab_resource_snapshot','rehab_resource_plan','rehab_booking_mode','rehab_group_session','rehab_booking_series')
SOURCE=(*PLAN,'modified','status','accepted_by','accepted_at','therapy_session','execution_schema')
FIELDS={
 BOOKING:('treatment_task','patient','company','rehab_order','previous_booking','action','actor','recorded_at','source_json','source_digest','booking_key','predecessor_key'),
 CHANGE:('treatment_task','result_task','patient','company','rehab_order','episode','encounter_key','actor','action','reason','next_step','notice_text','before_booking','after_booking','followup_of','source_json','source_digest','outcome_json','request_key','request_digest'),
 NOTICE:('schedule_change','recipient','actor','role_label','queued_at','notice_key'),
}
_operation=ContextVar('rehab_schedule_change_operation',default=None)
_mutation=ContextVar('rehab_schedule_change_mutation',default=None)

def freeze(doc,fields):return {k:str(doc.get(k)) if doc.get(k) is not None else None for k in fields if not k.startswith("rehab_resource_") and k not in ("rehab_booking_mode","rehab_group_session","rehab_booking_series") or doc.get(k)}
def seal(doc):return digest({k:str(doc.get(k) or '') for k in FIELDS[doc.doctype]})
@contextmanager
def operation(value):
 token=_operation.set(value)
 try:yield
 finally:_operation.reset(token)
def permitted(doc):return _operation.get()==seal(doc)
@contextmanager
def mutation(actor,task,action):
 token=_mutation.set((actor,task,action))
 try:yield
 finally:_mutation.reset(token)
def mutating(actor,task,action):return _mutation.get()==(actor,task,action)

def change_action(action,next_step=None):
 if action not in ('Reschedule','Cancel','Replan'):raise ValueError('请选择改约、取消或取消后的重新排程。')
 if action=='Cancel' and next_step not in ('Replan','MedicalReview','NoFurther'):raise ValueError('请明确取消后的待重新排程、医师复核或本次无需安排去向。')
 if action!='Cancel' and next_step:raise ValueError('只有取消预约需要后续去向。')
 return action

def booking_chain(rows):
 if not rows:return []
 if len(rows)>1000:raise ValueError('预约版本过多，请联系管理岗位核对完整历史。')
 by_previous={}
 for row in rows:
  previous=row.get('previous_booking') or ''
  if previous in by_previous:raise ValueError('预约版本存在分叉，不能继续处理。')
  by_previous[previous]=row
 result=[];current=''
 while current in by_previous:
  row=by_previous[current]
  if any(x['name']==row['name'] for x in result):raise ValueError('预约版本关系无效。')
  result.append(row);current=row['name']
 if len(result)!=len(rows):raise ValueError('预约版本链不完整。')
 return result
