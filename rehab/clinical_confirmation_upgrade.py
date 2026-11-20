"""Move previously confirmed records to the clinical workflow."""

import frappe


def execute():
    from rehab import clinical_v8_store as workspace, workflow
    from rehab.eligibility import execution_time_error
    from rehab.state import clinical_confirmation_error, trusted_transition

    result = {'orders': 0, 'assessments': 0, 'unmatched': 0}
    orders = frappe.get_all('Rehab Order', filters={'status': 'Awaiting Signature'}, pluck='name')
    for name in orders:
        order = frappe.get_doc('Rehab Order', name, for_update=True)
        if order.status != 'Awaiting Signature':
            continue
        reviewer_enabled = frappe.db.get_value('User', order.reviewed_by, 'enabled') if order.reviewed_by else False
        if not reviewer_enabled or clinical_confirmation_error(order) or execution_time_error(order) or not frappe.db.exists('Rehab Order Event', {
            'rehab_order': name, 'action': 'Accepted', 'from_status': 'Pending Review',
            'to_status': order.status, 'order_digest': order.order_digest, 'actor': order.reviewed_by,
        }):
            result['unmatched'] += 1
            continue
        with trusted_transition():
            order.status = 'Authorized'
            order.save(ignore_permissions=True)
            workflow._event(order, 'Clinical Workflow Updated', 'Awaiting Signature', '沿用原医生及医嘱版本的临床确认记录。')
        result['orders'] += 1

    assessments = frappe.get_all(workspace.RECORD, filters={'kind': 'AssessmentOrder', 'status': 'Pending Signature'}, pluck='name')
    for name in assessments:
        doc = workspace.read(name, lock=True, kind='AssessmentOrder')
        if doc.status != 'Pending Signature':
            continue
        if not frappe.db.exists(workspace.EVENT, {'record': name, 'actor': doc.reviewer,
                'action': 'Assessment Order Clinically Confirmed', 'after_digest': doc.content_digest}):
            result['unmatched'] += 1
            continue
        doc.status = 'Effective'
        workspace.save(doc, 'Clinical Workflow Updated', '沿用原临床确认及评估派工记录。')
        result['assessments'] += 1
    return result
