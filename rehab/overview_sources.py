"""Bounded overview projections; counts and rows share current source permissions."""
import frappe
from rehab.assessment_api import _visible_link
from rehab.protocol_permissions import fields_allowed

MAX_CANDIDATES = 3000
STANDARD_FIELDS = {'name', 'modified', 'creation', 'docstatus'}


def readable(doctype, fields):
    # Non-submittable native types omit docstatus from get_permitted_fields.
    if not frappe.db.table_exists(doctype) or not frappe.has_permission(doctype, 'read'):
        return False
    meta = frappe.get_meta(doctype)
    links = {key for key in ('patient', 'company') if meta.has_field(key)}
    return bool(fields_allowed(doctype, (set(fields) | links) - STANDARD_FIELDS)
                and all(frappe.has_permission(key.title(), 'read') for key in links))


def visible(doctype, fields, filters=None, order='modified desc,name desc', or_filters=None):
    """Verify before projection and before pagination, never return a sample count."""
    meta = frappe.get_meta(doctype)
    links = {key for key in ('patient', 'company') if meta.has_field(key)}
    if not readable(doctype, {*fields, *(filters or {}), *(or_filters or {}), *links}):
        frappe.throw('当前账号不能完整读取该类资料或所需字段。', frappe.PermissionError)
    for target in ('Patient', 'Company'):
        if target.lower() in links and not frappe.has_permission(target, 'read'):
            frappe.throw('当前账号不能读取关联患者或机构。', frappe.PermissionError)
    candidates = frappe.get_list(doctype, filters=filters or {}, or_filters=or_filters, fields=['name'],
                                order_by=order, limit_page_length=MAX_CANDIDATES + 1)
    if len(candidates) > MAX_CANDIDATES:
        raise OverflowError('当前查询超过可完整核验的范围，请缩小条件后重试。')
    decisions, result = {}, []
    for row in candidates:
        doc = frappe.get_doc(doctype, row.name)
        if not doc.has_permission('read'):
            continue
        permitted = True
        for key in links:
            name = doc.get(key)
            # Some legacy native records genuinely have no company. Do not
            # infer one from a patient's current encounter or rewrite history.
            if not name and key == 'company' and not doctype.startswith('Rehab '):
                continue
            reference = (key.title(), name)
            if reference not in decisions:
                decisions[reference] = _visible_link(*reference)
            if not decisions[reference]:
                permitted = False
                break
        if permitted:
            result.append({key: doc.get(key) for key in ('name', *fields)})
    return result


def order_overview():
    fields = {'patient', 'patient_name', 'company', 'therapy_type', 'status',
              'clinical_reviewer', 'modified'}
    blank = dict(counts={key: None for key in ('draft', 'pending_review', 'awaiting_signature', 'authorized')},
                 orders=[], orders_available=False, orders_reason='当前账号不能完整读取医嘱、患者姓名或关联机构。')
    if not readable('Patient', {'patient_name'}):
        return blank
    try:
        rows = visible('Rehab Order', fields)
        counts = {key: sum(r['status'] == status for r in rows) for key, status in (
            ('draft', 'Draft'), ('pending_review', 'Pending Review'),
            ('awaiting_signature', 'Awaiting Signature'), ('authorized', 'Authorized'))}
        names = {}
        for row in rows[:30]:
            if row['patient'] not in names:
                names[row['patient']] = frappe.get_doc('Patient', row['patient']).patient_name
            # The stored order name remains unchanged; display current identity.
            row['patient_name'] = names[row['patient']]
            row.pop('company')
        return dict(counts=counts, orders=rows[:30], orders_available=True, orders_reason='')
    except (frappe.PermissionError, frappe.DoesNotExistError):
        return blank
    except OverflowError as error:
        blank['orders_reason'] = str(error)
        return blank


def order_events(name):
    from rehab.clinical_api import _text
    name = _text(name, '医嘱', 140)
    if not name or not readable('Patient', {'patient_name'}):
        frappe.throw('当前账号不能读取此医嘱的事件记录。', frappe.PermissionError)
    parents = visible('Rehab Order', {'patient', 'patient_name', 'company', 'status'}, {'name': name})
    if not parents:
        frappe.throw('医嘱不存在或当前账号没有访问权限。', frappe.PermissionError)
    fields = ['action', 'from_status', 'to_status', 'actor', 'event_time', 'comment']
    try:
        rows = visible('Rehab Order Event', fields, {'rehab_order': name}, 'creation asc,name asc')
    except OverflowError as error:
        frappe.throw(str(error))
    return [{key: row[key] for key in fields} for row in rows]
