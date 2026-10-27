"""Current user's actionable tasks, using the original native permissions."""
import frappe
from frappe.utils import get_system_timezone, now_datetime

from rehab.assessment_rules import ACTIVE_STATES
from rehab.permissions import has_app_permission
from rehab.protocol_permissions import fields_allowed
from rehab.scheduling_rules import ACTIVE


SOURCES = {
    'assessments': dict(doctype='Rehab Assessment Task',
        fields=('patient', 'patient_name', 'company', 'assigned_to', 'assigned_role', 'stage', 'due_date', 'status', 'docstatus'),
        order='due_date asc,name asc'),
    'treatments': dict(doctype='Rehab Treatment Task',
        fields=('patient', 'patient_name', 'company', 'assigned_to', 'therapy_type', 'starts_at', 'ends_at', 'status'),
        order='starts_at asc,name asc'),
}
LIMIT = 12


def section(kind, roles):
    spec = SOURCES[kind]
    if (not frappe.has_permission(spec['doctype'], 'read') or
            not fields_allowed(spec['doctype'], set(spec['fields'])) or
            not fields_allowed('Patient', {'patient_name'})):
        return dict(available=False, count=None, rows=[], has_more=False)
    filters = {'assigned_to': frappe.session.user, 'docstatus': 0}
    if kind == 'assessments':
        assessor_roles = sorted(roles.intersection({'Rehab Physician', 'Rehab Therapist', 'Rehab Nurse'}))
        if not assessor_roles:
            return dict(available=True, count=0, rows=[], has_more=False)
        filters.update(status=['in', list(ACTIVE_STATES)], assigned_role=['in', assessor_roles])
    else:
        if 'Rehab Therapist' not in roles:
            return dict(available=True, count=0, rows=[], has_more=False)
        filters.update(status=['in', list(ACTIVE)])
    # get_list applies the original task, patient, company and User Permission
    # queries. Never query a caller-supplied user, or use an unscoped count.
    rows = frappe.get_list(spec['doctype'], filters=filters, fields=['name', *spec['fields']],
                           order_by=spec['order'], limit_page_length=LIMIT + 1)
    count = frappe.get_list(spec['doctype'], filters=filters, fields=[{'COUNT': 'name', 'as': 'total'}],
                            order_by=None, limit_page_length=0)
    return dict(available=True, count=int(count[0].total) if count else 0,
                rows=rows[:LIMIT], has_more=len(rows) > LIMIT)


@frappe.whitelist(methods=['POST'])
def get_my_tasks():
    if not has_app_permission():
        frappe.throw('当前账号没有康复任务访问权限。', frappe.PermissionError)
    roles = set(frappe.get_roles())
    return dict(assessments=section('assessments', roles), treatments=section('treatments', roles),
                as_of=str(now_datetime()), timezone=get_system_timezone(),
                external_notifications_sent=False)
