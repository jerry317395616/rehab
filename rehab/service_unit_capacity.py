"""Shared native service-unit occupancy. Never expose another patient's identity."""
import frappe
from frappe.utils import get_datetime
from rehab.assessment_api import _visible_link
from rehab.service_unit_rules import capacity, fits
from rehab.scheduling_writes import retryable_document_event

MAX_OCCUPANCY = 20000


def lock_units(names):
    for name in sorted(set(name for name in names if name)):
        frappe.db.sql('select name from `tabHealthcare Service Unit` where name=%s for update', (name,))


def unit(name, company=None, lock=False):
    rows = frappe.db.sql('select name,company,is_group,allow_appointments,overlap_appointments,service_unit_capacity '
        'from `tabHealthcare Service Unit` where name=%s' + (' for update' if lock else ''), (name,), as_dict=True)
    if not rows:
        frappe.throw('关联的医疗服务单元不存在。')
    item = rows[0]
    if item.is_group or not item.allow_appointments or (company and item.company != company):
        frappe.throw('关联的医疗服务单元须允许预约、不是分组且属于同一机构。')
    try:limit = capacity(item.overlap_appointments, item.service_unit_capacity)
    except ValueError as error:frappe.throw(str(error))
    return item, limit


@retryable_document_event
def validate_resource_mapping(doc, old):
    before = old.get('native_service_unit') if old else None
    after = doc.get('native_service_unit')
    if not before and not after:
        return
    # Resource and unit locks serialize edits with both scheduling paths.
    if not doc.is_new():
        frappe.db.sql('select name from `tabRehab Resource` where name=%s for update', (doc.name,))
    lock_units([before, after])
    if after:
        if doc.resource_type != 'Room':frappe.throw('仅治疗场地可关联原生医疗服务单元。')
        if not _visible_link('Healthcare Service Unit', after):
            frappe.throw('没有所选医疗服务单元的读取权限。', frappe.PermissionError)
        unit(after, doc.company, lock=True)


@retryable_document_event
def lock_native_unit(doc, method=None):
    old = doc.get_doc_before_save() if not doc.is_new() else None
    lock_units([doc.name, old.name if old else None])


@retryable_document_event
def validate_native_unit(doc, method=None):
    old = doc.get_doc_before_save()
    if not old or not frappe.db.has_column('Rehab Resource','native_service_unit'):return
    fields = ('company','is_group','allow_appointments','overlap_appointments','service_unit_capacity')
    if any(doc.get(k) != old.get(k) for k in fields):
        linked = frappe.db.sql('select name from `tabRehab Resource` where native_service_unit=%s limit 1 for update nowait', (doc.name,))
        if linked:frappe.throw('该服务单元已关联康复场地；请先处理未关闭任务并解除关联，再修改机构或预约容量。')


def mapped_rooms(name, lock=False):
    if not frappe.db.has_column('Rehab Resource','native_service_unit'):return []
    rows = frappe.db.sql('select name from `tabRehab Resource` where native_service_unit=%s order by name limit '+str(MAX_OCCUPANCY+1) +
        (' for update nowait' if lock else ''), (name,), as_dict=True)
    if len(rows)>MAX_OCCUPANCY:frappe.throw('关联场地过多，请联系管理员缩小范围。')
    return [row.name for row in rows]


def periods(name, start, end, lock=False, exclude_task=None, exclude_appointment=None):
    """Return only times; lock reads see committed rows after unit serialization."""
    from rehab.native_calendar import appointment_period
    suffix = ' for update nowait' if lock else ''
    rooms = mapped_rooms(name, lock)
    if not rooms:return []
    from rehab.appointment_link import columns_exist,event_matches
    from rehab.appointment_link_rules import deduplicable
    linked=columns_exist()
    fields='name,starts_at,ends_at,native_appointment,native_appointment_unit,patient,company,assigned_to,status' if linked else 'name,starts_at,ends_at'
    task_sql = ("select "+fields+" from `tabRehab Treatment Task` where room in ("+','.join(['%s']*len(rooms))+
        ") and status in ('Scheduled','Accepted','Completed') and starts_at<%s and ends_at>%s")
    from datetime import timedelta
    args = [*rooms, end, get_datetime(start)-timedelta(minutes=240)]
    excluded = [exclude_task] if isinstance(exclude_task,str) else list(exclude_task or [])
    from rehab.booking_context import current
    excluded = sorted(set(excluded) | set(current().get('change_names') or []))
    if excluded:
        task_sql += ' and name not in ('+','.join(['%s']*len(excluded))+')';args.extend(excluded)
    tasks = frappe.db.sql(task_sql+' limit '+str(MAX_OCCUPANCY+1)+suffix, args, as_dict=True)
    unknown = '(appointment_based_on_check_in=1 or duration is null or duration<=0 or appointment_time is null)'
    begins = f'(case when {unknown} then timestamp(appointment_date) else timestamp(appointment_date,appointment_time) end)'
    finishes = f'(case when {unknown} then timestampadd(DAY,1,timestamp(appointment_date)) else timestampadd(MINUTE,duration,timestamp(appointment_date,appointment_time)) end)'
    sql = 'select name,patient,company,practitioner,service_unit,status,docstatus,appointment_date,appointment_time,duration,appointment_based_on_check_in from `tabPatient Appointment` where service_unit=%s and status not in (\'Cancelled\',\'Closed\',\'Checked Out\',\'No Show\') and '+begins+'<%s and '+finishes+'>%s'
    args = [name,end,start]
    excluded = [exclude_appointment] if isinstance(exclude_appointment,str) else list(exclude_appointment or [])
    if excluded:
        sql+=' and name not in ('+','.join(['%s']*len(excluded))+')';args.extend(excluded)
    appointments = frappe.db.sql(sql+' limit '+str(MAX_OCCUPANCY+1)+suffix, args, as_dict=True)
    if len(tasks)+len(appointments)>MAX_OCCUPANCY:frappe.throw('服务单元占用过多，请缩小排程日期范围后重试。')
    from rehab.therapy_resources import installed,frozen
    result = [(get_datetime(row.starts_at),get_datetime(row.ends_at)+timedelta(minutes=frozen(frappe.get_doc('Rehab Treatment Task',row.name))['room_buffer'] if installed() else 0)) for row in tasks]
    result = [(left,right) for left,right in result if left<end and right>start]
    bindings={row.native_appointment:row for row in tasks if linked and row.native_appointment}
    for row in appointments:
        period=appointment_period(row);task=bindings.get(row.name)
        # A corrupt or changed link is conservatively counted twice, never
        # treated as proof that another appointment is the same event.
        if task and deduplicable(task,row,task.assigned_to,period) and event_matches(task,row,lock):continue
        result.append(period)
    if any(not period or not period[0] or not period[1] or period[0]>=period[1] for period in result):
        frappe.throw('服务单元存在无法核对的占用时间，请先核对原始数据。')
    return result


def assert_capacity(name, company, proposed, lock=False, exclude_task=None, exclude_appointment=None):
    _, limit = unit(name, company, lock)
    start=min(x[0] for x in proposed);end=max(x[1] for x in proposed)
    try:allowed=fits(periods(name,start,end,lock,exclude_task,exclude_appointment),proposed,limit)
    except ValueError as error:frappe.throw(str(error))
    if not allowed:frappe.throw('所选时段的医疗服务单元容量不足，请调整安排。')
