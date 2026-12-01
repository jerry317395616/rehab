"""Equipment workbench projections, with the original write APIs as authority."""
from rehab.function_access import business_whitelist
from collections import Counter, defaultdict
from datetime import timedelta

import frappe
from frappe.utils import get_datetime, get_system_timezone, getdate, now_datetime

from rehab import equipment_api as E
from rehab.assessment_api import _visible_link
from rehab.equipment_availability import PLAN, HOLD, INSPECTION, availability, plan_due
from rehab.equipment_view_rules import inspection_state, matches_view
from rehab.inpatient_context import readable_document
from rehab.protocol_permissions import fields_allowed

RESOURCE_FIELDS = {'resource_name', 'resource_type', 'company', 'department', 'enabled'}
PLAN_FIELDS = {'resource', 'company', 'status', 'plan_title', 'first_due', 'interval_days', 'assigned_to', 'schema_json', 'schema_digest', 'reference', 'created_at'}
HOLD_FIELDS = {'resource', 'company', 'hold_type', 'status', 'starts_at', 'until_at', 'released_at', 'reason', 'inspection', 'resolution'}
INSPECTION_FIELDS = {'resource', 'company', 'inspection_plan', 'performed_at', 'performed_by', 'result', 'content_digest'}
TASK_FIELDS = {'equipment', 'starts_at', 'ends_at', 'status'}
VIEWS = ('all', 'mine', 'today', 'overdue', 'holds', 'review')


def access():
    E.require_access()
    for doctype, fields in (('Rehab Resource', RESOURCE_FIELDS), (PLAN, PLAN_FIELDS), (HOLD, HOLD_FIELDS), (INSPECTION, INSPECTION_FIELDS)):
        if not frappe.has_permission(doctype, 'read') or not fields_allowed(doctype, fields):
            frappe.throw('设备、巡检或停用来源字段不能完整读取，请联系管理员核对权限。', frappe.PermissionError)


def scoped_rows(doctype, names, fields, extra=None):
    if not names:
        return []
    filters = {'resource': ['in', names], **(extra or {})}
    values = frappe.get_list(doctype, filters=filters, fields=['name', *sorted(fields)], order_by='name', limit_page_length=10001)
    if len(values) > 10000:
        frappe.throw('设备巡检来源超过 10000 条，请缩小机构或科室范围。')
    # A partial source must not be presented as a complete work queue.
    clauses = 'resource in (' + ','.join(['%s'] * len(names)) + ')'
    args = list(names)
    for field, value in (extra or {}).items():
        clauses += f' and `{field}`=%s'
        args.append(value)
    count = frappe.db.sql(f'select count(*) from `tab{doctype}` where {clauses}', args)[0][0]
    if count != len(values):
        frappe.throw('设备巡检来源范围不完整，无法计算待办；请联系管理员核对权限。', frappe.PermissionError)
    return values


@business_whitelist()
def get_options():
    access()
    now = now_datetime()
    return dict(now=str(now), timezone=get_system_timezone(), can_manage=E.is_manager(),
                default_scope='mine' if not E.is_manager() else 'all')


@business_whitelist()
def get_queue(company=None, department=None, search='', view='all', page=1, starts_at=None, ends_at=None):
    access()
    page = E.rule(E.integer, page, '页码')
    if page < 1 or page > 10000 or view not in VIEWS:
        frappe.throw('设备队列筛选条件无效。')
    term = E.rule(E.validate_note, search or '', '设备检索', maximum=140).casefold()
    filters = {'resource_type': 'Equipment'}
    for dt, key, value in (('Company', 'company', company), ('Medical Department', 'department', department)):
        if value:
            if not _visible_link(dt, value):
                frappe.throw('设备筛选条件超出授权范围。', frappe.PermissionError)
            filters[key] = value
    start, end = E._window(starts_at, ends_at)
    now = now_datetime()
    values = frappe.get_list('Rehab Resource', filters=filters, fields=['name', *sorted(RESOURCE_FIELDS)],
                             order_by='resource_name,name', limit_page_length=2001)
    if len(values) > 2000:
        frappe.throw('设备超过 2000 台，请缩小机构或科室范围。')
    if term:
        values = [r for r in values if any(term in str(r.get(k) or '').casefold() for k in ('name', 'resource_name', 'company', 'department'))]
    names = [r.name for r in values]
    plans = scoped_rows(PLAN, names, PLAN_FIELDS, {'status': 'Active'})
    holds = scoped_rows(HOLD, names, HOLD_FIELDS, {'status': 'Open'})
    inspections = scoped_rows(INSPECTION, names, INSPECTION_FIELDS)
    grouped_plans, grouped_holds, grouped_inspections = defaultdict(list), defaultdict(list), defaultdict(list)
    for item in plans:
        due = plan_due(item, at=now)
        grouped_plans[item.resource].append(dict(name=item.name, title=item.plan_title, assigned_to=item.assigned_to,
                                                 next_due=str(due), state=inspection_state([due], getdate(now))))
    for item in holds:
        grouped_holds[item.resource].append(item)
    for item in inspections:
        grouped_inspections[item.resource].append(item)
    rows = []
    for value in values:
        doc = E.resource(value.name)
        relevant = grouped_holds[value.name]
        latest = max(grouped_inspections[value.name], key=lambda x: (x.performed_at, x.name), default=None)
        summary = dict(name=value.name, resource_name=value.resource_name, company=value.company,
                       department=value.department, plans=grouped_plans[value.name],
                       open_holds=len(relevant), review_holds=sum(get_datetime(h.starts_at) <= now for h in relevant),
                       latest_inspection=dict(performed_at=str(latest.performed_at), result=latest.result,
                                              performed_by=latest.performed_by) if latest else None,
                       **availability(doc, start, end))
        rows.append(summary)
    counts = Counter({key: sum(matches_view(row, key, frappe.session.user) for row in rows) for key in VIEWS})
    selected = [row for row in rows if matches_view(row, view, frappe.session.user)]
    selected.sort(key=lambda row: (0 if row['review_holds'] else 1 if any(p['state'] == 'overdue' for p in row['plans']) else 2 if not row['available'] else 3 if any(p['state'] == 'today' for p in row['plans']) else 4, row['resource_name'], row['name']))
    return dict(rows=selected[(page-1)*20:page*20], total=len(rows), matched=len(selected), counts=dict(counts),
                page=page, has_more=page*20 < len(selected), starts_at=str(start), ends_at=str(end), now=str(now),
                timezone=get_system_timezone(), basis='按授权设备统计；待办为设备数，一台设备可同时属于多个分类。')


@business_whitelist()
def get_context(name):
    access()
    # The existing detail endpoint applies row permissions and owns the source rules.
    result = E.get_context(name)
    result['resource']['area_display'] = None
    if fields_allowed('Rehab Resource', {'area'}):
        resource = E.resource(name)
        if not resource.area:
            result['resource']['area_display'] = ''
        elif frappe.has_permission('Rehab Treatment Area', 'read') and fields_allowed('Rehab Treatment Area', {'area_name'}):
            area = readable_document('Rehab Treatment Area', resource.area)
            if area:
                result['resource']['area_display'] = area.get('area_name')
    return result


@business_whitelist()
def get_inspection(name):
    access()
    body = {'schema_snapshot', 'schema_digest', 'answers_json', 'notes', 'content_digest'}
    if not fields_allowed(INSPECTION, body):
        frappe.throw('当前账号无完整巡检记录正文读取权限。', frappe.PermissionError)
    return E.get_inspection(name)


@business_whitelist()
def get_affected(name, hold):
    access()
    E.resource(name)
    item = E._read(HOLD, hold)
    if item.resource != name:
        frappe.throw('停用记录与设备不一致。', frappe.PermissionError)
    if not frappe.has_permission('Rehab Treatment Task', 'read') or not fields_allowed('Rehab Treatment Task', TASK_FIELDS):
        return dict(readable=False, rows=[], has_more=False)
    filters = {'equipment': name, 'status': ['in', ['Scheduled', 'Accepted']], 'ends_at': ['>', item.starts_at]}
    if item.until_at:
        filters['starts_at'] = ['<', item.until_at]
    rows = frappe.get_list('Rehab Treatment Task', filters=filters, fields=['name', 'starts_at', 'ends_at', 'status'],
                           order_by='starts_at,name', limit_page_length=31)
    return dict(readable=True, rows=rows[:30], has_more=len(rows) > 30)


@business_whitelist()
def get_events(name):
    access()
    E.resource(name)
    fields = {'resource', 'company', 'entity_type', 'entity_name', 'action', 'actor', 'event_time', 'reason'}
    if not frappe.has_permission(E.EVENT, 'read') or not fields_allowed(E.EVENT, fields):
        frappe.throw('当前账号无完整设备事件读取权限。', frappe.PermissionError)
    rows = frappe.get_list(E.EVENT, filters={'resource': name}, fields=['name', *sorted(fields)],
                           order_by='event_time desc,name desc', limit_page_length=51)
    return dict(rows=rows[:50], has_more=len(rows) > 50)
