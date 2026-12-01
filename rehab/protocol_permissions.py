"""Company-scoped libraries; patient application receipts do not grant access."""
from rehab.function_access import business_functions
import json
import frappe
from rehab.assessment_api import _visible_link, _query_for
from rehab.knowledge_permissions import staff, reviewer
from rehab.permissions import is_manager
from rehab.protocol_rules import PROTOCOL, USE, EVENT

ORDER_FIELDS = {'patient', 'company', 'care_setting', 'clinical_department', 'therapy_type', 'sessions_planned', 'frequency',
                'clinical_notes', 'order_term', 'start_date', 'end_date', 'inpatient_record', 'prescription_json',
                'assigned_therapist', 'clinical_reviewer', 'protocol_use', 'protocol_item_key', 'protocol_defaults_json'}
ASSIGNMENT_FIELDS = {'patient', 'company', 'care_setting', 'department', 'assessment_template', 'template_digest',
                     'stage', 'assigned_role', 'assigned_to', 'due_date'}
SOURCE_FIELDS = {'patient', 'company', 'assessment_template', 'template_digest', 'total_score', 'status', 'submitted_at',
                 'responses', 'scale_min', 'scale_max', 'template_name_snapshot', 'template_description', 'score_algorithm', 'scoring_profile_json'}


def fields_allowed(doctype, fields, user=None):
    user = user or frappe.session.user
    if user == 'Administrator':
        return True
    from frappe.model import get_permitted_fields
    permitted = set(get_permitted_fields(doctype, user=user, permission_type='read'))
    meta = frappe.get_meta(doctype)
    levels = set(meta.get_permlevel_access(permission_type='read', user=user))
    # Frappe's value-column helper omits child-table containers. Their own
    # permlevel must be checked explicitly, rather than treating them as absent.
    permitted.update(df.fieldname for df in meta.fields if df.fieldtype in ('Table', 'Table MultiSelect') and df.permlevel in levels)
    return fields.issubset(permitted)


def output_scope(user):
    table = f'`tab{USE}`';clauses=[]
    for key, kind, dt, fields in (('orders', 'Treatment', 'Rehab Order', ORDER_FIELDS),
                                  ('assessments', 'Assessment', 'Rehab Assessment Task', ASSIGNMENT_FIELDS)):
        if not fields_allowed(dt, fields, user):
            clauses.append(f"JSON_CONTAINS(JSON_EXTRACT({table}.input_json,'$.items[*].kind'),{frappe.db.escape(json.dumps(kind))})=0")
        array = f"JSON_EXTRACT({table}.result_json,'$.{key}')"
        try:
            visible = _query_for(dt, user)
        except frappe.PermissionError:
            clauses.append(f'JSON_LENGTH({array})=0');continue
        clauses.append(f"JSON_LENGTH({array})=(select count(*) from `tab{dt}` po where po.patient={table}.patient and po.company={table}.company "
                       f"and po.name in ({visible}) and JSON_CONTAINS({array},JSON_QUOTE(po.name)))")
    if not fields_allowed('Rehab Assessment Task', SOURCE_FIELDS, user):
        clauses.append(f"coalesce({table}.source_assessment,'')=''")
    return ' and '.join(clauses)


def query(user=None):
    user = user or frappe.session.user
    if not staff(user):
        return '1=0'
    try:
        result = f'`tab{PROTOCOL}`.company in ({_query_for("Company", user)})'
    except frappe.PermissionError:
        return '1=0'
    if not (is_manager(user) or reviewer(user) or 'Rehab Auditor' in business_functions(user)):
        result += f" and (`tab{PROTOCOL}`.status in ('Published','Superseded','Withdrawn') or `tab{PROTOCOL}`.created_by={frappe.db.escape(user)})"
    return result


def use_query(user=None):
    user = user or frappe.session.user
    if not staff(user):
        return '1=0'
    try:
        result = f'`tab{USE}`.patient in ({_query_for("Patient", user)}) and `tab{USE}`.company in ({_query_for("Company", user)})'
        result += f" and (coalesce(`tab{USE}`.source_assessment,'')='' or `tab{USE}`.source_assessment in ({_query_for('Rehab Assessment Task', user)}))"
    except frappe.PermissionError:
        return '1=0'
    if not (is_manager(user) or 'Rehab Auditor' in business_functions(user)):
        result += f' and `tab{USE}`.actor={frappe.db.escape(user)}'
    return result + f" and `tab{USE}`.status='Applied' and " + output_scope(user)


def event_query(user=None):
    try:
        return f'`tab{EVENT}`.protocol in ({_query_for(PROTOCOL, user or frappe.session.user)})'
    except frappe.PermissionError:
        return '1=0'


def permission(doc, ptype=None, user=None, permission_type=None, **kwargs):
    user = user or frappe.session.user
    if (ptype or permission_type or 'read') not in ('read', 'select') or not staff(user):
        return False
    if doc.doctype == PROTOCOL:
        return bool(_visible_link('Company', doc.company, user) and (is_manager(user) or reviewer(user) or
                    'Rehab Auditor' in business_functions(user) or doc.created_by == user or
                    doc.status in ('Published', 'Superseded', 'Withdrawn')))
    if doc.doctype == USE:
        if doc.status != 'Applied':
            return False
        try:
            outputs=json.loads(doc.result_json)
            for key, dt, fields in (('orders', 'Rehab Order', ORDER_FIELDS), ('assessments', 'Rehab Assessment Task', ASSIGNMENT_FIELDS)):
                if outputs[key] and (not fields_allowed(dt, fields, user) or any(not _visible_link(dt, name, user) for name in outputs[key])):
                    return False
        except (ValueError, TypeError, KeyError):
            return False
        return bool(_visible_link('Patient', doc.patient, user) and _visible_link('Company', doc.company, user) and
                    (not doc.source_assessment or fields_allowed('Rehab Assessment Task', SOURCE_FIELDS, user)) and
                    (not doc.source_assessment or _visible_link('Rehab Assessment Task', doc.source_assessment, user)) and
                    (doc.actor == user or is_manager(user) or 'Rehab Auditor' in business_functions(user)))
    return doc.doctype == EVENT and _visible_link(PROTOCOL, doc.protocol, user)
