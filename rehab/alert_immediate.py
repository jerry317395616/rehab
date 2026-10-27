"""Fast, permission-checked detection for explicitly recorded clinical events.

The ordinary bounded scheduler remains the recovery path for queue failures,
time-based rules and old events. No SLA or external delivery is implied.
"""
from datetime import timedelta
import frappe

from rehab.alert_rules import SOURCES, IMMEDIATE_KINDS as KINDS, submitted_for_fast_scan as _submitted
from rehab.assessment_rules import digest

RULE_BATCH = 20


def _diagnostic(error):
    try:
        frappe.logger('rehab_alert', allow_site=True).warning('快速预警排队失败：%s', type(error).__name__)
    except Exception:
        pass


def enqueue_committed(doc, method=None):
    """Queue only after the source commit; rolled-back submissions do nothing."""
    doctype, name = doc.doctype, doc.name
    if doctype not in KINDS or not name or not _submitted(doctype, doc):
        return
    before = doc.get_doc_before_save()
    if _submitted(doctype, before):
        return

    def enqueue_if_current():
        try:
            if frappe.conf.maintenance_mode or frappe.conf.pause_scheduler:
                return
            state = frappe.db.get_value(doctype, name, ['status', 'docstatus', 'company'], as_dict=True)
            if not _submitted(doctype, state) or not frappe.db.exists('Rehab Alert Rule',
                    {'status': 'Enabled', 'kind': KINDS[doctype], 'company': state.company}):
                return
            _enqueue(doctype, name, '')
        except Exception as error:
            # Periodic scanning is the recovery path; clinical commit stays valid.
            _diagnostic(error)

    frappe.db.after_commit.add(enqueue_if_current)


def _enqueue(doctype, name, cursor):
    frappe.enqueue('rehab.alert_immediate.scan_source', queue='short', timeout=120,
                   job_id='rehab-alert-source-' + digest([doctype, name, cursor]),
                   deduplicate=True, doctype=doctype, source_name=name, cursor=cursor)


def scan_source(doctype, source_name, cursor=''):
    """Scan a bounded group of enabled rules under each owner's current scope."""
    if doctype not in KINDS or not isinstance(source_name, str) or not source_name or len(source_name) > 140:
        return
    if frappe.conf.maintenance_mode or frappe.conf.pause_scheduler:
        return
    state = frappe.db.get_value(doctype, source_name, ['status', 'docstatus', 'company'], as_dict=True)
    if not _submitted(doctype, state):
        return
    kind = KINDS[doctype]
    rows = frappe.get_all('Rehab Alert Rule', filters={'status': 'Enabled', 'kind': kind,
        'company': state.company, 'name': ['>', cursor]}, fields=['name'], order_by='name asc',
        limit_page_length=RULE_BATCH + 1)
    from rehab import alert_api as api
    for item in rows[:RULE_BATCH]:
        try:
            original = frappe.get_doc(api.RULE, item.name)
            root = frappe.db.get_value(api.RULE, {'family': original.family, 'version': 1}, 'name')
            if not root:
                continue
            api.lock(api.RULE, root)
            rule = api.lock(api.RULE, item.name)
            rules = api.policy(rule.rule_json)
            if rule.status != 'Enabled' or rules['kind'] != kind or not api.eligible(rule.created_by):
                frappe.db.rollback();continue
            if not api.fields_allowed(kind, rule.created_by) or not api._visible_link('Company', rule.company, rule.created_by):
                frappe.db.rollback();continue
            # Lock and reload the current source, then apply the same owner,
            # recipient and clinical predicates used by the scheduled scanner.
            frappe.db.sql(f'select name from `tab{doctype}` where name=%s for update nowait', (source_name,))
            with api.as_user(rule.created_by):
                if rules['department'] and not api._visible_link('Medical Department', rules['department']):
                    frappe.db.rollback();continue
                source = frappe.get_doc(doctype, source_name)
                at = frappe.utils.now_datetime()
                source_time = source.get(SOURCES[kind][1])
                in_lookback = bool(source_time and frappe.utils.get_datetime(source_time) >=
                                   at - timedelta(days=rules['lookback_days']))
                if _submitted(doctype, source) and in_lookback and api.scoped(rule, rules, source, at):
                    api.detect(rule, rules, source, at)
            frappe.db.commit()
        except Exception as error:
            frappe.db.rollback()
            frappe.log_error(title='康复预警快速扫描失败', message=type(error).__name__)
    if len(rows) > RULE_BATCH:
        try:
            _enqueue(doctype, source_name, rows[RULE_BATCH - 1].name)
        except Exception as error:
            _diagnostic(error)  # Periodic scans continue from their own durable cursors.
