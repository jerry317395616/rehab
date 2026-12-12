"""Require a completed original session at positive native invoice submission."""
import frappe
from rehab.execution_rules import SCHEMA, RUN


def invoice_gate(doc, method=None):
    # Document hooks always verify a current, locked source before posting.
    check_invoice_sources(doc, lock=True)


def check_invoice_sources(doc, *, lock):
    # Preserve unsubmitted financial drafts and original refund processing.
    # Existing native billing guards independently validate both paths.
    if doc.get('is_return') or doc.get('docstatus') != 1:
        return
    for row in doc.get('items') or []:
        order = row.get('rehab_order')
        if not order:
            continue
        note = frappe.db.get_value('Rehab Order', order, 'clinical_notes') or ''
        if note.startswith('【演练】'):
            frappe.throw('演练医嘱不能产生收费。')
        names = frappe.db.sql(f"select distinct t.name from `tabRehab Treatment Task` t "
            f"left join `tab{RUN}` r on r.treatment_task=t.name "
            "where t.rehab_order=%s and (t.execution_schema=%s or r.name is not null) "
            "order by t.name limit 1" + (" for update nowait" if lock else ""), (order, SCHEMA))
        if not names:
            continue
        if row.get('reference_dt') != 'Therapy Session' or not row.get('reference_dn'):
            frappe.throw('本医嘱已进入实际执行流程，收费须明确关联已提交的原治疗记录。')
        session = frappe.get_doc('Therapy Session', row.reference_dn, for_update=lock)
        session.check_permission('read')
        if (session.docstatus != 1 or session.rehab_order != order
                or session.patient != doc.patient or session.company != doc.company
                or not session.get('rehab_treatment_task')):
            frappe.throw('收费的原治疗记录、医嘱、患者及机构关联不一致。')
        from rehab import scheduling_api
        from rehab.execution_api import require_run
        from rehab.execution_history_rules import match_native, run_period
        from rehab.protocol_api import checked
        from frappe.utils import now_datetime

        task = scheduling_api._read(session.rehab_treatment_task)
        if lock:
            task, _ = scheduling_api._locked_task(task.name, str(task.modified))
        if (task.status != 'Completed' or task.therapy_session != session.name or
                any(task.get(k) != session.get(k) for k in ('patient', 'company', 'rehab_order', 'therapy_type'))):
            frappe.throw('收费治疗任务与原执行来源不一致。')
        run = require_run(task, ended=True, lock=lock)
        if run:
            checked(match_native, run_period(task, run, now_datetime()), session)
