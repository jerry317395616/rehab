"""Permission-aware current TCM configuration for already visible tasks."""
from collections import defaultdict

import frappe

from rehab.protocol_permissions import fields_allowed
from rehab.tcm_board_rules import classification

TEMPLATE = 'Rehab Clinical Template'
CATEGORY = 'Rehab TCM Category'
TEMPLATE_FIELDS = {'company', 'therapy_type', 'kind', 'status', 'category', 'template_title', 'revision'}
CATEGORY_FIELDS = {'company', 'category_name', 'enabled'}
MAX_ROWS = 5000


def classifications(tasks):
    pairs = {(t.get('company'), t.get('therapy_type')) for t in tasks if t.get('company') and t.get('therapy_type')}
    unknown = {key: classification(key[0], [], False, {}) for key in pairs}
    if not pairs:
        return {}
    if not all(frappe.has_permission(dt, 'read') and fields_allowed(dt, fields)
               for dt, fields in ((TEMPLATE, TEMPLATE_FIELDS), (CATEGORY, CATEGORY_FIELDS))):
        return unknown
    companies = sorted({company for company, _ in pairs})
    types = sorted({therapy for _, therapy in pairs})
    filters = {'company': ['in', companies], 'therapy_type': ['in', types], 'kind': 'TCM',
               'status': ['in', ['Published', 'Superseded', 'Withdrawn']]}
    try:
        # Raw names are used only to detect incomplete permissions; they are
        # never returned. Missing access must not masquerade as no TCM form.
        raw = frappe.get_all(TEMPLATE, filters=filters, fields=['name', 'company', 'therapy_type'],
                             limit_page_length=MAX_ROWS + 1)
        visible = frappe.get_list(TEMPLATE, filters=filters, fields=['name', *sorted(TEMPLATE_FIELDS)],
                                  limit_page_length=MAX_ROWS + 1)
        if len(raw) > MAX_ROWS or len(visible) > MAX_ROWS:
            return unknown
        expected, readable = defaultdict(set), defaultdict(list)
        for row in raw:
            key = (row.company, row.therapy_type)
            if key in pairs: expected[key].add(row.name)
        for row in visible:
            key = (row.company, row.therapy_type)
            if key in pairs: readable[key].append(row)
        cat_names = sorted({r.category for r in visible if r.status == 'Published' and r.category})
        categories = {}
        if cat_names:
            rows = frappe.get_list(CATEGORY, filters={'name': ['in', cat_names], 'company': ['in', companies]},
                                   fields=['name', *sorted(CATEGORY_FIELDS)], limit_page_length=MAX_ROWS + 1)
            if len(rows) > MAX_ROWS:
                return unknown
            categories = {row.name: row for row in rows}
        return {key: classification(key[0], readable[key],
                                    {row.name for row in readable[key]} == expected[key], categories)
                for key in pairs}
    except frappe.PermissionError:
        return unknown
