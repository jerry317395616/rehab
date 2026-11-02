"""Per-encounter inpatient state and safe default display rules.

An absent or inconsistent source is unknown; it must not silently become
either a discharge or permission to schedule care.
"""
from datetime import date, datetime

ACTIVE = ('Admitted', 'Discharge Scheduled')
ACTIVE_TASKS = ('Scheduled', 'Accepted')


def _time(value):
    if not value:return None
    if isinstance(value, datetime):return value if value.tzinfo is None else None
    if isinstance(value, date):return datetime.combine(value, datetime.min.time())
    try:
        parsed=datetime.fromisoformat(str(value))
        return parsed if parsed.tzinfo is None else None
    except (TypeError, ValueError):return None


def admission_state(order, record, patient, now):
    if not order:return 'unknown'
    care=order.get('care_setting')
    reference=order.get('inpatient_record')
    if care=='Outpatient':return 'outpatient' if not reference else 'unknown'
    if care not in ('Inpatient','Bedside') or not reference or not record or not patient:return 'unknown'
    if (record.get('name')!=reference or record.get('patient')!=order.get('patient') or
        record.get('company')!=order.get('company') or patient.get('name')!=order.get('patient') or
        str(record.get('docstatus') or '0')=='2'):
        return 'unknown'
    admitted=_time(record.get('admitted_datetime'))
    discharged=_time(record.get('discharge_datetime'))
    current=_time(now)
    if not current:return 'unknown'
    if record.get('status')=='Discharged':
        if not discharged or discharged>current or admitted and admitted>discharged:return 'unknown'
        return 'discharged'
    if record.get('status') in ACTIVE:
        if not admitted or admitted>current or discharged or patient.get('inpatient_record')!=reference:return 'unknown'
        return 'inpatient'
    return 'unknown'


def in_schedule_view(state, task_status, view):
    if view=='all':return True
    if view=='discharged':return state=='discharged' and task_status in ACTIVE_TASKS
    if view=='current':return state!='discharged'
    raise ValueError('出院范围无效。')
