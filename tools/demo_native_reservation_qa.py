"""Read-only native guard regression using retained isolated QA executions."""
import json
from datetime import timedelta
from pathlib import Path

import frappe
from frappe.utils import get_datetime


def run():
    from rehab.scheduling_api import validate_native_reservations

    state=json.loads(Path(frappe.get_site_path(
        'private/files/rehab-demo-billing/REHAB_DEMO_BILLING_20261108_V1-state.json')).read_text())
    name=lambda label:state['objects'][label]['name']
    frappe.set_user(state['users']['therapist-001'])
    task=frappe.get_doc('Rehab Treatment Task',name('task-0'))
    run=frappe.get_doc('Rehab Treatment Execution',name('run-0'))
    native=frappe.get_doc('Therapy Session',name('session-0'))
    assert task.status=='Completed' and run.status=='Ended' and native.docstatus==1
    later=get_datetime(run.actual_end)+timedelta(seconds=1)
    assert later+timedelta(minutes=1)<get_datetime(task.ends_at)

    def candidate(start,patient=None,practitioner=None):
        return frappe._dict(patient=patient or task.patient,company=task.company,
            practitioner=practitioner or native.practitioner,
            start_date=str(start.date()),start_time=str(start.time()),
            duration=1,docstatus=0,rehab_order=task.rehab_order)

    checks=[]
    validate_native_reservations(candidate(later))
    checks.append('verified completed actual end releases the former planned remainder')
    frappe.db.rollback()
    for label,doc in (
        ('actual patient and actor overlap remains blocked',candidate(get_datetime(run.actual_start))),
        ('same actor overlap remains blocked across different patients',
            candidate(get_datetime(run.actual_start),patient=name('patient-1'))),
    ):
        try:validate_native_reservations(doc)
        except frappe.ValidationError:
            checks.append(label);frappe.clear_messages()
        else:raise AssertionError(label)
        frappe.db.rollback()
    return dict(passed=True,checks=checks,count=len(checks),read_only=True,site=frappe.local.site)


if __name__=='__main__':
    frappe.init('test_rehab_adminv11_20261106');frappe.connect()
    try:print(json.dumps(run()),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
