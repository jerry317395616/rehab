"""Dashboard measures derived from currently readable source documents."""
from collections import Counter
import frappe
from frappe.utils import getdate
from rehab.protocol_permissions import fields_allowed

# A complete answer or an explicit unavailable state: never silently rank a
# truncated sample as the full set. This bound protects the interactive page.
MAX_SOURCE_ROWS = 3000


def _unavailable(reason):
    return {'available': False, 'reason': reason}


def _readable_source(doctype, fields):
    dependencies = ((doctype, fields), ('Patient', set()), ('Company', set()))
    return all(frappe.has_permission(dt, 'read') and fields_allowed(dt, permitted) for dt, permitted in dependencies)


def _visible_documents(doctype, filters, decisions, order_by='name asc', limit=None):
    """Apply both list-level and document-level permissions, including links."""
    from rehab.assessment_api import _visible_link

    maximum = MAX_SOURCE_ROWS if limit is None else limit
    rows = frappe.get_list(doctype, filters=filters, fields=['name'], order_by=order_by,
                           limit_page_length=maximum + 1)
    if len(rows) > maximum:
        return None
    visible = []
    for row in rows:
        doc = frappe.get_doc(doctype, row.name)
        if not frappe.has_permission(doctype, 'read', doc=doc):
            continue
        allowed = True
        for dt, name in (('Patient', doc.get('patient')), ('Company', doc.get('company'))):
            if not name and dt == 'Company' and doctype == 'Therapy Session':
                continue  # older native sessions can have no company
            key = (dt, name)
            if key not in decisions:
                decisions[key] = _visible_link(dt, name)
            if not decisions[key]:
                allowed = False
                break
        if allowed:
            visible.append(doc)
    return visible


def assessment_activity(first, today):
    dt = 'Rehab Assessment Task'
    fields = {'patient', 'company', 'status', 'due_date', 'assigned_to', 'assigned_role', 'submitted_at'}
    denied = '当前账号不能完整读取评估任务、患者、机构或相关字段。'
    if not _readable_source(dt, fields):
        return _unavailable(denied)
    try:
        decisions = {}
        pending = _visible_documents(dt, {'docstatus': 0, 'status': ['in', ['Assigned', 'In Progress']]}, decisions)
        archived = _visible_documents(dt, {'docstatus': 1, 'submitted_at': ['between',
            [f'{first} 00:00:00', f'{today} 23:59:59.999999']]}, decisions)
        if pending is None or archived is None:
            return _unavailable('评估记录超过工作台完整统计范围，请使用评估明细核对。')
        dates, ranked, physician = Counter(), Counter(), Counter()
        for doc in archived:
            date = str(getdate(doc.submitted_at))
            dates[date] += 1
            if doc.assigned_to:
                ranked[doc.assigned_to] += 1
                if doc.assigned_role == 'Rehab Physician':
                    physician[doc.assigned_to] += 1
        def rank(counter):
            return [{'assigned_to': user, 'completed': count} for user, count in
                    sorted(counter.items(), key=lambda pair: (-pair[1], pair[0]))[:10]]
        return {'available': True, 'reason': '', 'pending': len(pending),
                'overdue': sum(bool(doc.due_date and getdate(doc.due_date) < today) for doc in pending),
                'dates': dates, 'ranking': rank(ranked), 'physician': rank(physician)}
    except (frappe.PermissionError, frappe.DoesNotExistError):
        return _unavailable(denied)


def therapy_activity(first, today):
    dt = 'Therapy Session'
    denied = '当前账号不能完整读取治疗记录、患者、机构或相关字段。'
    if not _readable_source(dt, {'patient', 'company', 'start_date'}):
        return _unavailable(denied)
    try:
        records = _visible_documents(dt, {'docstatus': 1, 'start_date': ['between', [first, today]]}, {})
        if records is None:
            return _unavailable('治疗记录超过工作台完整统计范围，请使用治疗明细核对。')
        return {'available': True, 'reason': '', 'dates': Counter(str(getdate(doc.start_date)) for doc in records)}
    except (frappe.PermissionError, frappe.DoesNotExistError):
        return _unavailable(denied)
