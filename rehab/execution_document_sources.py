"""The private run is readable only through its original native clinical scope."""
import frappe
from frappe.utils import now_datetime
from rehab.execution_rules import RUN, OBSERVATION
from rehab.protocol_permissions import fields_allowed


def scope(user):
    from rehab.treatment_signing_sources import TASK_FIELDS
    return all(fields_allowed(dt, fields, user) for dt, fields in (
        ('Rehab Treatment Task', TASK_FIELDS), ('Patient', {'patient_name'}), ('User', {'full_name'})))


def source(name, user, lock=False):
    from rehab.execution_api import _read
    from rehab.execution_document_rules import execution_source
    if not scope(user):
        frappe.throw('缺少原执行文书所需字段权限。', frappe.PermissionError)
    task_name = frappe.db.get_value(RUN, name, 'treatment_task')
    if not task_name:
        frappe.throw('原执行文书来源不可读取。', frappe.PermissionError)
    task, order, run = _read(task_name, lock)
    if not run or run.name != name:
        frappe.throw('原执行与治疗任务不一致。', frappe.PermissionError)
    observations = frappe.get_all(OBSERVATION, filters={'execution': run.name},
        fields=['name', 'execution', 'treatment_task', 'patient', 'company', 'rehab_order', 'episode',
                'encounter_key', 'actor', 'observed_at', 'content'],
        order_by='observed_at,name', limit_page_length=2001)
    if len(observations) > 2000:
        frappe.throw('过程观察过多，不能截断正文后签署；请联系医院核对文书归集。')
    try:
        return run, execution_source(task, run, observations, now_datetime())
    except ValueError as error:
        frappe.throw(str(error))
