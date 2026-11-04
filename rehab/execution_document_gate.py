"""Mandatory execution-document proof at positive native invoice submission."""
import frappe
from rehab.execution_rules import SCHEMA, RUN


def invoice_gate(doc, method=None):
    # Preserve unsubmitted financial drafts and original refund processing.
    # Existing native billing guards independently validate both paths.
    if doc.get('is_return') or doc.get('docstatus') != 1:
        return
    for row in doc.get('items') or []:
        order = row.get('rehab_order')
        if not order:
            continue
        names = frappe.db.sql(f"select distinct t.name from `tabRehab Treatment Task` t "
            f"left join `tab{RUN}` r on r.treatment_task=t.name "
            "where t.rehab_order=%s and (t.execution_schema=%s or r.name is not null) "
            "order by t.name limit 1 for update nowait", (order, SCHEMA))
        if not names:
            continue
        if row.get('reference_dt') != 'Therapy Session' or not row.get('reference_dn'):
            frappe.throw('本医嘱已进入实际执行流程，收费须明确关联原治疗记录及其已验证签署文书。')
        session = frappe.get_doc('Therapy Session', row.reference_dn, for_update=True)
        session.check_permission('read')
        if (session.docstatus != 1 or session.rehab_order != order
                or session.patient != doc.patient or session.company != doc.company
                or not session.get('rehab_treatment_task')):
            frappe.throw('收费的原治疗记录、医嘱、患者及机构关联不一致。')
        from rehab.execution_api import _read, require_run
        task, original_order, run = _read(session.rehab_treatment_task, True)
        if any(task.get(k) != session.get(k) for k in ('patient', 'company', 'rehab_order', 'therapy_type')):
            frappe.throw('收费治疗任务与原执行来源不一致。')
        if task.get('execution_schema') != SCHEMA and not run:
            continue  # An explicit older session keeps its original billing path.
        run = require_run(task, ended=True)
        if not run:
            frappe.throw('本收费来源未绑定已结束的实际执行，请核对原治疗记录。')
        # Consent capture currently has no CA verification adapter and its
        # models prohibit setting verified flags. Never accept a submitted
        # native session, Completed task or forged flag in place of proof.
        frappe.throw('实际执行已保留；治疗文书必需签署及患者确认尚无有效验证依据，CA接入前不能提交本次收费。')
