"""Compatibility patient endpoints with the same current-source checks as new pages."""
from rehab.function_access import business_functions
import frappe
from rehab.overview_sources import readable, visible

PAGE_SIZE = 20
OPTIONAL_FIELDS = ('sex', 'dob', 'status', 'mobile', 'email', 'blood_group', 'inpatient_status')


def patient_fields(detail=False):
    candidates = OPTIONAL_FIELDS if detail else OPTIONAL_FIELDS[:3]
    return ['patient_name', *(key for key in candidates if readable('Patient', {key}))]


def patient(name):
    from rehab.clinical_api import _text
    from rehab.patient_center_api import access
    access()
    name = _text(name, '患者', 140)
    if not name or not readable('Patient', {'patient_name'}):
        frappe.throw('患者不存在或当前账号不能读取患者姓名。', frappe.PermissionError)
    rows = visible('Patient', patient_fields(True), {'name': name})
    if not rows:
        frappe.throw('患者不存在或当前账号没有访问权限。', frappe.PermissionError)
    return rows[0]


def scope(care_setting, department, order_status):
    if not (care_setting or department or order_status):
        return None
    specs = [('Rehab Order', {key: value for key, value in (
        ('care_setting', care_setting), ('clinical_department', department), ('status', order_status)) if value})]
    if not order_status:
        specs.append(('Rehab Assessment Task', {key: value for key, value in (
            ('care_setting', care_setting), ('department', department)) if value}))
    patients = set()
    for doctype, filters in specs:
        if not frappe.has_permission(doctype, 'read'):
            continue
        # A filter is a disclosure too: never infer a denied status/department.
        for row in visible(doctype, {'patient'}, filters):
            patients.add(row['patient'])
    return patients


def listing(search='', care_setting='', department='', order_status='', page=1):
    from rehab import clinical_api as C
    from rehab.patient_center_api import access, literal
    access()
    page = C._page(page)
    search = C._text(search, '搜索词')
    care_setting = C._text(care_setting, '就诊场景')
    department = C._text(department, '科室', 140)
    order_status = C._text(order_status, '医嘱状态')
    if care_setting and care_setting not in C.CARE_SETTINGS:
        frappe.throw('不支持的就诊场景。')
    if order_status and order_status not in C.ORDER_STATUSES:
        frappe.throw('不支持的医嘱状态。')
    if not readable('Patient', {'patient_name'}):
        frappe.throw('未获授权读取患者姓名。', frappe.PermissionError)
    try:
        included = scope(care_setting, department, order_status)
        filters = {'name': ['in', sorted(included)]} if included is not None else {}
        # Apply literal search before the bounded query, then verify every row
        # before pagination. `%` and `_` do not broaden the candidate set.
        ors = {key: ['like', literal(search)] for key in ('name', 'patient_name')} if search else None
        people = visible('Patient', patient_fields(), filters, 'patient_name asc,name asc', ors) if included != set() else []
        total = len(people)
        rows = people[(page - 1) * PAGE_SIZE:page * PAGE_SIZE]
        names = [p['name'] for p in rows]
        latest, available = {}, {}
        for doctype, keys, label in (
                ('Rehab Order', ['status', 'care_setting', 'clinical_department'], 'orders'),
                ('Rehab Assessment Task', ['care_setting', 'department'], 'assessments')):
            available[label] = readable(doctype, {'patient', *keys})
            if not names or not available[label]:
                continue
            sources = visible(doctype, ['patient', *keys], {'patient': ['in', names]})
            for source in sources:
                latest.setdefault((label, source['patient']), source)
        for row in rows:
            row.update(latest_order_status=None, care_setting=None, department=None)
            order = latest.get(('orders', row['name']))
            assessment = latest.get(('assessments', row['name']))
            if order:
                row.update(latest_order_status=order['status'], care_setting=order['care_setting'], department=order['clinical_department'])
            if not row['care_setting'] and assessment:
                row.update(care_setting=assessment['care_setting'], department=assessment['department'])
        return dict(patients=rows, total=total, page=page, page_size=PAGE_SIZE,
                    has_more=page * PAGE_SIZE < total, source_availability=available)
    except OverflowError as error:
        frappe.throw(str(error))


def section(person, doctype, fields):
    blank = dict(doctype=doctype, accessible=False, rows=[], truncated=False,
                 reason='当前账号不能完整读取该类资料、字段或关联来源。')
    try:
        records = visible(doctype, ['modified', *fields], {'patient': person})
        return dict(doctype=doctype, accessible=True, rows=records[:PAGE_SIZE],
                    truncated=len(records) > PAGE_SIZE, reason='')
    except (frappe.PermissionError, frappe.DoesNotExistError):
        return blank
    except OverflowError as error:
        blank['reason'] = str(error)
        return blank


def overview(name):
    from rehab.clinical_api import SOURCES
    from rehab.permissions import is_manager
    person = patient(name)
    return dict(patient=person,
                patient_field_availability={key: readable('Patient', {key}) for key in OPTIONAL_FIELDS},
                sections={key: section(person['name'], *spec) for key, spec in SOURCES.items()},
                capabilities=dict(can_assign_assessment=bool(is_manager() or 'Rehab Physician' in business_functions()),
                                  can_create_order=bool(frappe.has_permission('Rehab Order', 'create'))))
