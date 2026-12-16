"""Scope and persistence for V13 operations and equipment workflows."""
from rehab.function_access import business_functions
import json
from contextlib import contextmanager
from contextvars import ContextVar

import frappe
from frappe.model.document import Document
from frappe.utils import now_datetime

from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.protocol_permissions import fields_allowed

RECORD = 'Rehab Operations Workspace'
EVENT = 'Rehab Operations Workspace Event'
RECEIPT = 'Rehab Operations Workspace Request'

SECTIONS = {
    '09/01': ('Overview', 'Snapshot', 'MetricPolicy', 'Screen'),
    '09/02': ('Allocation', 'PeriodClose', 'AttendanceIssue','Output'),
    '09/03': ('Report', 'Output'),
    '09/04': ('ServiceAcceptance',),
    '10/01': ('Intake', 'Retirement'),
    '10/02': ('WorkOrder',),
    '10/03': ('Protocol', 'Verification', 'Collection', 'OfflineBatch', 'Packet', 'Isolation', 'Control'),
}
READ_ROLES = {
    '09/01': {'Rehab Manager', 'Rehab Auditor', 'Rehab Operations Analyst'},
    '09/02': {'Rehab Manager', 'Rehab Auditor', 'Rehab Performance Reviewer'},
    '09/03': {'Rehab Manager', 'Rehab Auditor', 'Rehab Report Operator'},
    '09/04': {'Rehab Manager', 'Rehab Auditor', 'Rehab Discipline Operator'},
    '10/01': {'Rehab Manager', 'Rehab Auditor', 'Rehab Equipment Operator'},
    '10/02': {'Rehab Manager', 'Rehab Auditor', 'Rehab Equipment Operator', 'Rehab Therapist', 'Rehab Nurse'},
    '10/03': {'Rehab Manager', 'Rehab Auditor', 'Rehab Equipment Operator', 'Rehab Device Engineer', 'Rehab Therapist', 'Rehab Device Gateway'},
}
_writing = ContextVar('operations_v13_writing', default=False)


def deny(message='当前账号没有此项操作或原始记录的权限。'):
    frappe.throw(message, frappe.PermissionError)


def no_query(user=None):
    return '1=0'


def no_permission(*args, **kwargs):
    return False


class Record(Document):
    def validate(self):
        if not _writing.get():
            deny('请通过科室运营或设备管理工作台办理。')

    def on_trash(self):
        deny('业务、审计与请求记录须保留。')


@contextmanager
def controlled():
    token = _writing.set(True)
    try:
        yield
    finally:
        _writing.reset(token)


def text(value, label, limit=200, required=True):
    if not isinstance(value, str) or len(value.strip()) > limit or (required and not value.strip()):
        frappe.throw(f'{label}须填写有效内容，最多 {limit} 字。')
    return value.strip()


def roles(user=None):
    return set(business_functions(user or frappe.session.user))


def staff(user):
    if user == 'Guest':
        return False
    row = frappe.db.get_value('User', user, ('enabled','user_type'), as_dict=True)
    return bool(row and row.enabled and row.user_type == 'System User')


def enabled(section, user=None):
    user = user or frappe.session.user
    if not staff(user):
        return False
    if section == '09/04' and not frappe.conf.get('rehab_discipline_operations_enabled'):
        return False
    return user == 'Administrator' or bool(roles(user) & READ_ROLES.get(section, set()))


def can(*allowed, user=None):
    user = user or frappe.session.user
    return user != 'Administrator' and staff(user) and bool(roles(user).intersection(allowed))


def require(*allowed):
    if not can(*allowed):
        deny('须由获授权的实际业务岗位办理。')


def scope(section, company=None, department=None, user=None):
    user = user or frappe.session.user
    if not enabled(section, user):
        deny()
    if company and section in ("09/01","09/02","09/03"):
        from rehab.role_scope import require_report
        require_report(company,department,user=user)
    if company and not (_visible_link('Company', company, user) and in_scope(user, 'Company', company)):
        deny('机构超出当前授权范围。')
    if department and not (_visible_link('Medical Department', department, user) and in_scope(user, 'Medical Department', department)):
        deny('科室超出当前授权范围。')


def in_scope(user, allow, value):
    rows = frappe.get_all('User Permission', filters={'user': user, 'allow': allow},
                          fields=['for_value', 'applicable_for'], limit_page_length=2001)
    matching = {r.for_value for r in rows if not r.applicable_for or r.applicable_for == RECORD}
    return len(rows) <= 2000 and (not matching or value in matching)


def native(doctype, name, fields, lock=False):
    if not fields_allowed(doctype, set(fields)) or not _visible_link(doctype, name):
        deny('原始记录或所需字段当前不可读取。')
    doc = frappe.get_doc(doctype, name, for_update=lock)
    doc.check_permission('read')
    return doc


def json_text(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), default=str)


def value(doc):
    result = json.loads(doc.content_json)
    if digest(result) != doc.content_digest:
        frappe.throw('业务内容摘要不一致，请检查原记录。')
    return result


def read(section, name, kind=None, lock=False):
    doc = frappe.get_doc(RECORD, text(name, '业务编号', 140), for_update=lock)
    if doc.kind not in SECTIONS[section] or (kind and doc.kind != kind):
        deny()
    scope(section, doc.company, doc.department)
    if doc.source_type == 'Rehab Resource':
        from rehab.equipment_api import resource
        resource(doc.source_name)
    if doc.source_type == 'Attendance':
        original = native('Attendance',doc.source_name,('company','employee','attendance_date','status'))
        if original.company != doc.company:
            deny()
    if doc.source_type == 'Rehab Discipline Project':
        from rehab.discipline_sources import read_project
        read_project(doc.source_name)
    value(doc)
    return doc


def public(doc, body=True):
    result = {k: doc.get(k) for k in ('name', 'kind', 'title', 'status', 'company', 'department', 'source_type',
                                      'source_name', 'author', 'reviewer', 'modified', 'creation')}
    if body:
        result['content'] = value(doc)
    return result


def event(doc, action, note='', before=None):
    with controlled():
        frappe.get_doc(dict(doctype=EVENT, record=doc.name, action=action, actor=frappe.session.user,
                            happened_at=now_datetime(), note=note, previous_digest=before,
                            content_digest=doc.content_digest, status=doc.status)).insert(ignore_permissions=True)


def create(kind, title, company, department, status, content, source_type='', source_name='', reviewer='', key=None):
    payload = json.loads(json_text(content))
    doc = frappe.get_doc(dict(doctype=RECORD, kind=kind, title=text(title, '业务名称', 140), company=company,
                              department=department, status=status, content_json=json_text(payload),
                              content_digest=digest(payload), source_type=source_type, source_name=source_name,
                              reviewer=reviewer, author=frappe.session.user, identity_key=key))
    with controlled():
        doc.insert(ignore_permissions=True)
    event(doc, '创建')
    return doc


def update(doc, status, content, action, note=''):
    previous = doc.content_digest
    payload = json.loads(json_text(content))
    doc.status = status
    doc.content_json = json_text(payload)
    doc.content_digest = digest(payload)
    with controlled():
        doc.save(ignore_permissions=True)
    event(doc, action, note, previous)
    return doc


def history(doc):
    return frappe.get_all(EVENT, filters={'record': doc.name},
                          fields=['name', 'action', 'actor', 'happened_at', 'note', 'status', 'content_digest'],
                          order_by='creation desc,name desc', limit_page_length=100)


def version(doc, expected):
    if str(doc.modified) != expected:
        frappe.throw('原记录已变化，请刷新并重新核对。')


def reviewed_by(doc, *allowed):
    require(*allowed)
    if frappe.session.user != doc.reviewer or doc.author == frappe.session.user:
        deny('须由原指定的独立审核人办理。')


def reviewer(user, section, company, department, *allowed):
    user = text(user, '独立审核人', 140)
    if user == frappe.session.user or not can(*allowed, user=user):
        deny('请选择另一名具备相应审核权限的在岗人员。')
    scope(section, company, department, user)
    return user


def state(doc, *expected):
    if doc.status not in expected:
        frappe.throw('当前状态不允许该操作，请刷新原记录。')


def rows(section, company, department, kinds, source=None):
    scope(section, company, department)
    filters = {'company': company, 'kind': ['in', kinds]}
    if department:
        filters['department'] = department
    if source:
        filters.update(source_type=source[0], source_name=source[1])
    items = frappe.get_all(RECORD, filters=filters, fields=['name', 'department', 'source_type', 'source_name'],
                           order_by='modified desc,name', limit_page_length=1001)
    if len(items) > 1000:
        frappe.throw('记录范围超过在线查询上限，请缩小科室或来源。')
    for item in items:
        if item.department and not (_visible_link('Medical Department', item.department)
                                    and in_scope(frappe.session.user, 'Medical Department', item.department)):
            continue
        if item.source_type == 'Rehab Resource' and not _visible_link('Rehab Resource', item.source_name):
            continue
        yield public(read(section, item.name), body=False)


def run_once(action, request_id, args, handler, authorize_result):
    actor = frappe.session.user
    request_id = text(request_id, '请求编号', 128)
    if len(request_id) < 16:
        frappe.throw('请求编号格式无效。')
    frappe.db.sql('select name from tabUser where name=%s for update', actor)
    key = digest([actor, request_id])
    signature = digest([action, args])
    previous = frappe.db.sql(f'select payload_digest,result_json from `tab{RECEIPT}` where request_key=%s for update',
                             key, as_dict=True)
    if previous:
        if previous[0].payload_digest != signature:
            frappe.throw('该请求编号已用于其他内容。')
        result = json.loads(previous[0].result_json)
        authorize_result(result)
        return result
    result = handler()
    with controlled():
        frappe.get_doc(dict(doctype=RECEIPT, request_key=key, actor=actor, action=action,
                            payload_digest=signature, result_json=json_text(result))).insert(ignore_permissions=True)
    return result
