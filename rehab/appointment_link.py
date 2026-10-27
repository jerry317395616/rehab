"""Permission-checked binding to one actual native appointment."""
import frappe
from frappe.utils import get_datetime
from rehab.assessment_api import _visible_link
from rehab.appointment_link_rules import ACTIVE_APPOINTMENTS, acceptable_status, same_event
from rehab.protocol_permissions import fields_allowed
from rehab.scheduling_writes import retryable_document_event

APPOINTMENT_FIELDS={'patient','company','practitioner','service_unit','appointment_date','appointment_time',
                    'appointment_based_on_check_in','duration','status'}


def columns_exist():
    return (frappe.db.has_column('Rehab Treatment Task','native_appointment') and
            frappe.db.has_column('Rehab Treatment Task','native_appointment_unit'))


def can_choose(user=None):
    user=user or frappe.session.user
    return bool(frappe.has_permission('Patient Appointment','read',user=user)
        and fields_allowed('Patient Appointment',APPOINTMENT_FIELDS,user)
        and frappe.has_permission('Healthcare Practitioner','read',user=user)
        and fields_allowed('Healthcare Practitioner',{'user_id'},user))


def account(practitioner, lock=False):
    if not practitioner:return None
    rows=frappe.db.sql('select user_id from `tabHealthcare Practitioner` where name=%s'+
        (' for update nowait' if lock else ''),(practitioner,),as_dict=True)
    return rows[0].user_id if rows else None


def event_matches(task, appointment, lock=False):
    from rehab.native_calendar import appointment_period
    try:period=appointment_period(appointment)
    except (ValueError,TypeError,OverflowError):return False
    values=dict(task)
    for key in ('starts_at','ends_at'):
        if values.get(key):values[key]=get_datetime(values[key])
    return same_event(values,appointment,account(appointment.get('practitioner'),lock),period)


def choose(name, order, assignee, start, end, room, lock=False):
    if not isinstance(name,str) or not name or len(name)>140:frappe.throw('原生预约编号无效。')
    if not columns_exist():frappe.throw('预约绑定结构尚未完成迁移。')
    if not can_choose() or not _visible_link('Patient Appointment',name):
        frappe.throw('没有原生预约及执行人员信息的当前读取权限。',frappe.PermissionError)
    appointment=frappe.get_doc('Patient Appointment',name,for_update=lock);appointment.check_permission('read')
    if not appointment.practitioner or not _visible_link('Healthcare Practitioner',appointment.practitioner):
        frappe.throw('没有原生预约执行人员的当前读取权限。',frappe.PermissionError)
    proposed=frappe._dict(native_appointment=name,native_appointment_unit=room.get('native_service_unit'),patient=order.patient,
                          company=order.company,assigned_to=assignee,starts_at=get_datetime(start),ends_at=get_datetime(end))
    if appointment.status not in ACTIVE_APPOINTMENTS or not event_matches(proposed,appointment.as_dict(),lock):
        frappe.throw('原生预约须与本次患者、机构、执行人、准确时段及已关联服务单元一致，且当前有效。')
    sql='select name from `tabRehab Treatment Task` where native_appointment=%s limit 1'+(' for update nowait' if lock else '')
    if frappe.db.sql(sql,(name,)):frappe.throw('该原生预约已有康复任务关联，请核对原记录。')
    return proposed.native_appointment_unit


def bound_task(name, lock=False):
    if not name or not columns_exist():return None
    rows=frappe.db.sql('select name,native_appointment,native_appointment_unit,patient,company,assigned_to,starts_at,ends_at,status '
        'from `tabRehab Treatment Task` where native_appointment=%s limit 1'+(' for update nowait' if lock else ''),(name,),as_dict=True)
    return rows[0] if rows else None


def validate_native_change(appointment, lock=True):
    task=bound_task(appointment.name,lock)
    if not task or task.status not in ('Scheduled','Accepted','Completed'):return None
    if not acceptable_status(task.status,appointment.status) or not event_matches(task,appointment.as_dict(),lock):
        frappe.throw('原生预约已关联康复任务；请先协调任务状态，不能单独更改患者、人员、时段、单元或提前关闭预约。')
    return task


def validate_task(task, lock=False):
    name=task.get('native_appointment')
    if not name:return None
    appointment=frappe.get_doc('Patient Appointment',name,for_update=lock)
    if not acceptable_status(task.status,appointment.status) or not event_matches(task.as_dict(),appointment.as_dict(),lock):
        frappe.throw('关联的原生预约与康复任务已不一致，请先协调核对。')
    return name


@retryable_document_event
def retain_native_appointment(doc, method=None, *args, **kwargs):
    if bound_task(doc.name,True):
        frappe.throw('原生预约已关联康复任务，须保留原始记录，不能删除或改名。',frappe.PermissionError)
