"""Private V15 metadata. Native clinical documents remain the source of truth."""
from contextvars import ContextVar
from datetime import date
from uuid import UUID

import frappe

from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.operations_v13_store import staff, json_text
from rehab.protocol_permissions import fields_allowed

ENTRY = 'Rehab Workbench Entry'
PERSONAL = {'Rehab Physician', 'Rehab Therapist', 'Rehab Nurse', 'Rehab Manager', 'Rehab Clinical Reviewer'}
DEPARTMENT = {'Rehab Manager', 'Rehab Operations Analyst', 'Rehab Auditor', 'Rehab Workbench Summary'}
OPS = 'Rehab Message Operations'
ASSIGN = 'Rehab Workbench Dispatcher'
_writing = ContextVar('v15_workbench_writing', default=False)


def deny(message='当前账号没有此操作或原始记录的权限。'):
    frappe.throw(message, frappe.PermissionError)


def guard(*args, **kwargs):
    if not _writing.get():
        deny('工作台记录只能由受控接口维护。')


def roles(user=None):
    user=user or frappe.session.user
    if user=='Administrator':
        return set(frappe.get_all('Role',filters={'disabled':0},pluck='name'))
    from rehab.patient_v7_api import live_roles
    return live_roles(user)


def enabled():
    return frappe.db.table_exists(ENTRY) and not frappe.conf.get('rehab_v15_frontend_disabled')


def menus():
    if not enabled() or not staff(frappe.session.user):
        return []
    r = roles()
    return [key for key, accepted in (('01', PERSONAL), ('02', DEPARTMENT), ('03', PERSONAL | DEPARTMENT | {OPS}))
            if r & accepted or frappe.session.user == 'Administrator']


def require(menu):
    if menu not in menus():
        deny()


def authorized(role):
    return staff(frappe.session.user) and frappe.session.user != 'Administrator' and role in roles()


def in_scope(user, dt, value, applicable=None):
    if not value or not _visible_link(dt, value, user):
        return False
    permitted = frappe.get_all('User Permission', filters={'user': user, 'allow': dt},
                               fields=['for_value', 'applicable_for'], limit_page_length=2001)
    matches = {r.for_value for r in permitted if not r.applicable_for or r.applicable_for in (ENTRY, applicable)}
    return len(permitted) <= 2000 and (not matches or value in matches)


def scope(company, department, user=None, applicable=None):
    user = user or frappe.session.user
    return staff(user) and in_scope(user, 'Company', company, applicable) and in_scope(user, 'Medical Department', department, applicable)


def choices(dt):
    allowed = checked(frappe.get_list,dt,fields=['name'],order_by='name',limit_page_length=1001)
    if len(allowed or [])>1000:
        frappe.throw('机构或科室选项超过在线范围。')
    return [r.name for r in allowed or [] if in_scope(frappe.session.user,dt,r.name)]


def key(*parts):
    return digest(list(parts))


def text(value, label, maximum=140, required=True):
    if not isinstance(value, str) or len(value) > maximum or (required and not value.strip()):
        frappe.throw(f'{label}无效。')
    return value.strip()


def day(value):
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        frappe.throw('请选择有效的业务日期。')


def exact_version(actual, expected):
    if not expected or str(actual) != str(expected):
        frappe.throw('记录已更新，请刷新后核对最新责任人和业务状态。', frappe.TimestampMismatchError)


def public_attempt(doc):
    return dict(name=doc.name, channel=body(doc)['channel'], status=doc.state, at=str(doc.creation),
                reason=body(doc).get('reason'), actor=body(doc).get('actor'))


def body(doc):
    return frappe.parse_json(doc.payload)


def find(name, kind, lock=False):
    if not isinstance(name, str) or len(name) != 64:
        return None
    if not frappe.db.exists(ENTRY, name):
        return None
    doc = frappe.get_doc(ENTRY, name, for_update=lock)
    return doc if doc.kind == kind else None


def save(kind, name, *, data, state=None, principal=None, company=None, department=None, source=None):
    existing = find(name, kind, True)
    doc = existing or frappe.new_doc(ENTRY)
    doc.update(dict(kind=kind, principal=principal, company=company, department=department,
                    source=source, state=state, payload=json_text(data)))
    token = _writing.set(True)
    try:
        if existing:
            return doc.save(ignore_permissions=True)
        return doc.insert(ignore_permissions=True, set_name=name)
    finally:
        _writing.reset(token)


def rows(kind, filters=None, *, limit=1000, order='creation desc, name desc'):
    return frappe.get_all(ENTRY, filters={'kind': kind, **(filters or {})},
                          fields=['name','principal','company','department','source','state','payload','creation','modified'],
                          limit_page_length=limit, order_by=order)


def visible_rows(doctype, filters, fields, limit=3000):
    if not frappe.has_permission(doctype, 'read') or not fields_allowed(doctype, set(fields)):
        deny('缺少统计来源或必要字段的读取权限。')
    found = frappe.get_list(doctype, filters=filters, fields=list(dict.fromkeys(['name', *fields])),
                           order_by='name', limit_page_length=limit+1)
    if len(found) > limit:
        frappe.throw('原始记录超过在线范围，请缩小机构、科室或日期。')
    return found


def checked(fn, *args, **kwargs):
    messages = list(getattr(frappe.local, 'message_log', []) or [])
    try:
        return fn(*args, **kwargs)
    except (frappe.PermissionError, frappe.DoesNotExistError, frappe.ValidationError):
        frappe.local.message_log = messages
        return None


def request_key(action, request_id):
    try:
        value = str(UUID(str(request_id)))
    except (ValueError, TypeError, AttributeError):
        frappe.throw('请求编号无效。')
    return key('request', frappe.session.user, action, value)


def once(action, request_id, arguments, apply):
    identifier = request_key(action, request_id)
    signature = digest(arguments)
    # The lock covers both lookup and commit for the actor's request stream.
    frappe.db.sql('select name from tabUser where name=%s for update', frappe.session.user)
    old = find(identifier, 'request', True)
    if old:
        prior = body(old)
        if prior['signature'] != signature:
            frappe.throw('原请求参数已变化，请重新确认。')
        return prior['result']
    result = apply()
    save('request', identifier, principal=frappe.session.user, source=action,
         data=dict(signature=signature, result=result))
    return result


def recover(action, request_id):
    doc = find(request_key(action, request_id), 'request')
    return body(doc)['result'] if doc and doc.principal == frappe.session.user else None
