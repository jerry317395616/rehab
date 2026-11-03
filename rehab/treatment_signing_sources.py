"""Permission-checked source material for treatment acknowledgements."""
import json

import frappe

from rehab.assessment_api import _visible_link
from rehab.care_catalog import requires_tcm_record
from rehab.care_rules import record_digest
from rehab.protocol_permissions import fields_allowed
from rehab.treatment_signing_rules import treatment_source


TASK_FIELDS = {'patient', 'company', 'therapy_type', 'rehab_order', 'assigned_to', 'starts_at',
               'ends_at', 'status', 'therapy_session', 'closed_at'}
SESSION_FIELDS = {'patient', 'company', 'therapy_type', 'rehab_order', 'rehab_treatment_task',
                  'practitioner', 'start_date', 'start_time', 'duration', 'docstatus', 'exercises'}
EXERCISE_FIELDS = ('exercise_type', 'difficulty_level', 'counts_target', 'counts_completed', 'assistance_level')
RECORD_FIELDS = {'treatment_task', 'patient', 'company', 'therapy_type', 'rehab_order', 'kind', 'status',
                 'docstatus', 'recorded_by', 'template', 'template_digest', 'schema_snapshot', 'answers_json',
                 'point_snapshots', 'outcome', 'adverse_event', 'adverse_notes', 'actual_start', 'actual_end',
                 'content_digest', 'nursing_task', 'record_schema', 'care_course', 'course_session_index'}


def scope(user):
    if not all(fields_allowed(dt, fields, user) for dt, fields in (
        ('Rehab Treatment Task', TASK_FIELDS), ('Therapy Session', SESSION_FIELDS),
        ('Healthcare Practitioner', {'user_id'}), ('Rehab Clinical Record', RECORD_FIELDS),
    )):
        return False
    if user != 'Administrator':
        levels = set(frappe.get_meta('Therapy Session').get_permlevel_access(permission_type='read', user=user))
        if any(frappe.get_meta('Exercise').get_field(k).permlevel not in levels for k in EXERCISE_FIELDS):
            return False
    return True


def _read(doctype, name, user, lock):
    if not name or not _visible_link(doctype, name, user):
        frappe.throw('无权读取关联的治疗记录。', frappe.PermissionError)
    if lock:
        frappe.db.sql(f'select name from `tab{doctype}` where name=%s for update nowait', (name,))
    doc = frappe.get_doc(doctype, name, for_update=lock)
    doc.check_permission('read')
    return doc


def snapshot(task, user, lock=False):
    """Read every included field under the current user's native permissions."""
    if not scope(user):
        frappe.throw('当前账号缺少治疗记录所需字段权限。', frappe.PermissionError)
    session = _read('Therapy Session', task.therapy_session, user, lock)
    practitioner = _read('Healthcare Practitioner', session.practitioner, user, lock)
    names = frappe.get_all('Rehab Clinical Record', filters={'treatment_task': task.name, 'kind': 'TCM',
                                                            'docstatus': ['!=', 2]}, pluck='name',
                           order_by='name', limit_page_length=2)
    records = []
    for name in names:
        record = _read('Rehab Clinical Record', name, user, lock)
        try:
            calculated = record_digest(record)
        except (ValueError, TypeError):
            frappe.throw('专项治疗记录摘要无效。')
        records.append((record, calculated))
    try:
        treatment_source(task, session, practitioner.user_id, records,
                         require_tcm=requires_tcm_record(task.company, task.therapy_type))
    except ValueError as error:
        frappe.throw(str(error))
    result = {k: str(task.get(k)) if task.get(k) is not None else '' for k in sorted(TASK_FIELDS - {'status'})}
    result.update(doctype=task.doctype, name=task.name,
                  session={k: str(session.get(k)) if session.get(k) is not None else ''
                           for k in sorted(SESSION_FIELDS - {'exercises'})})
    result['session']['name'] = session.name
    # Integer historical values retain their pre-extension signed projection.
    from decimal import Decimal
    duration=Decimal(str(session.duration))
    if duration==duration.to_integral_value():result['session']['duration']=str(int(duration))
    result['session']['practitioner_user'] = practitioner.user_id
    result['session']['exercises'] = [{k: row.get(k) for k in EXERCISE_FIELDS} for row in session.exercises]
    result['clinical_records'] = []
    for record, _ in records:
        value = {k: str(record.get(k)) if record.get(k) is not None else ''
                 for k in sorted(RECORD_FIELDS - {'schema_snapshot', 'answers_json', 'point_snapshots'})}
        value['name'] = record.name
        try:
            value.update(schema=json.loads(record.schema_snapshot), answers=json.loads(record.answers_json or '{}'),
                         points=json.loads(record.point_snapshots or '{}'))
        except (TypeError, ValueError):
            frappe.throw('专项治疗记录内容无法读取。')
        result['clinical_records'].append(value)
    return result
