"""Clinical snapshots and revocable, named participation in a single document."""
from rehab.function_access import business_functions
import json
import frappe
from rehab.assessment_api import _visible_link
from rehab.protocol_permissions import fields_allowed
from rehab.patient_portal_permissions import native_scope, portal_account
from rehab.patient_portal_api import as_user, live
from rehab.knowledge_permissions import staff
from rehab.consent_rules import ROLES, digest
from rehab.treatment_signing_sources import TASK_FIELDS, scope as treatment_scope, snapshot as treatment_snapshot
from rehab.execution_rules import RUN

# Rehab Order is not submittable: native get_permitted_fields deliberately omits
# its framework docstatus column. It is checked internally, never projected.
ORDER_FIELDS = {'patient', 'company', 'therapy_type', 'sessions_planned', 'start_date', 'end_date', 'frequency', 'prescription_json', 'clinical_notes', 'order_digest', 'reviewed_at', 'status'}
ASSESSMENT_FIELDS = {'patient', 'company', 'template_name_snapshot', 'stage', 'due_date', 'submitted_at', 'status', 'docstatus', 'responses', 'total_score', 'conclusion', 'recommendations','score_algorithm','scoring_profile_json'}
FIELDS = {'Rehab Order': ORDER_FIELDS, 'Rehab Assessment Task': ASSESSMENT_FIELDS, 'Rehab Treatment Task': TASK_FIELDS}


def deny(message='文书超出当前患者、机构、原始资料或指定参与权限。'):
    frappe.throw(message, frappe.PermissionError)


def filtered_read(fn):
    """Omit inaccessible rows without leaking their denial text into list responses."""
    messages=list(getattr(frappe.local, 'message_log', None) or [])
    try:
        return fn()
    except (frappe.PermissionError, frappe.ValidationError):
        return None
    finally:
        frappe.local.message_log=messages


def field_scope(doctype, user):
    if doctype == RUN:
        from rehab.execution_document_sources import scope
        return scope(user)
    if doctype not in FIELDS or not fields_allowed(doctype, FIELDS[doctype], user):
        return False
    if doctype == 'Rehab Treatment Task' and not treatment_scope(user):
        return False
    if doctype == 'Rehab Assessment Task' and user != 'Administrator':
        levels = set(frappe.get_meta(doctype).get_permlevel_access(permission_type='read', user=user))
        if any(frappe.get_meta('Rehab Assessment Score').get_field(k).permlevel not in levels for k in ('parameter', 'description', 'answered', 'score', 'minimum_score', 'maximum_score','allowed_scores_json')):
            return False
    return True


def source(doctype, name, user, lock=False, ready=True):
    if not staff(user) or not field_scope(doctype, user):
        deny()
    with as_user(user):
        if doctype == RUN:
            from rehab.execution_document_sources import source as execution_source
            doc, snapshot = execution_source(name, user, lock)
            if not native_scope(doc.patient, doc.company, user):
                deny()
            return doc, snapshot
        if not _visible_link(doctype, name):
            deny()
        if lock:
            frappe.db.sql(f'select name from `tab{doctype}` where name=%s for update nowait', (name,))
        doc = frappe.get_doc(doctype, name, for_update=lock)
        doc.check_permission('read')
        if not native_scope(doc.patient, doc.company, user):
            deny()
        if doctype == 'Rehab Order':
            if ready and (doc.docstatus != 0 or doc.status not in ('Awaiting Signature', 'Authorized') or not doc.reviewed_at):
                frappe.throw('仅支持已临床签收、未作废的医嘱。')
            keys = ORDER_FIELDS - {'status', 'docstatus'}
        elif doctype == 'Rehab Assessment Task':
            if ready:
                from rehab.clinical_v8_reports import assert_usable
                assert_usable(doc)
            if ready and (doc.docstatus != 1 or doc.status != 'Completed'):
                frappe.throw('评估多方签署须绑定已完成归档的评估。')
            keys = ASSESSMENT_FIELDS - {'status', 'docstatus', 'responses','score_algorithm','scoring_profile_json'}
        else:
            if ready and (doc.docstatus != 0 or doc.status != 'Completed'):
                frappe.throw('治疗签署须绑定已完成的治疗任务。')
            return doc, treatment_snapshot(doc, user, lock)
        snapshot = {k: str(doc.get(k)) if doc.get(k) is not None else '' for k in sorted(keys)}
        snapshot.update(doctype=doctype, name=doc.name)
        if doctype == 'Rehab Assessment Task':
            snapshot['responses'] = [{k: row.get(k) for k in ('parameter', 'description', 'answered', 'score', 'minimum_score', 'maximum_score')} for row in doc.responses]
            from rehab.assessment_profile_rules import ALGORITHM as OPTIONS,score_options
            if doc.score_algorithm==OPTIONS:
                from rehab.assessment_rules import snapshot_from_task,score_responses,digest
                template=snapshot_from_task(doc);answers=[dict(idx=r.idx,answered=r.answered,score=r.score if r.answered else None) for r in doc.responses]
                _,total=score_responses(template,answers,complete=ready)
                if digest(template)!=doc.template_digest or total!=doc.total_score:frappe.throw('评估评分版本或计分不一致。')
                snapshot['scoring_profile_digest']=digest(template['scoring_profile'])
                for row,original in zip(snapshot['responses'],doc.responses):
                    choices=score_options(original)
                    if choices:row['score_label']=next((c['label'] for c in choices if c['score']==row['score']),'未作答')
        return doc, snapshot


def participant(party, user, doc):
    if party == 'Patient':
        return portal_account(user)
    eligible = bool(staff(user) and ROLES[party] in business_functions(user) and
                native_scope(doc.patient, doc.company, user) and field_scope(doc.doctype, user) and
                fields_allowed('User', {'full_name'}, user))
    if eligible and doc.doctype in ('Rehab Treatment Task', RUN):
        if party == 'Therapist' and user != (doc.actor if doc.doctype == RUN else doc.assigned_to):
            return False
        return bool(filtered_read(lambda: source(doc.doctype, doc.name, user, ready=False)))
    return eligible


def current(case, lock=False):
    """The original issuer's delegation is re-evaluated on every read and write."""
    execution_issuer = case.source_doctype == RUN and 'Rehab Therapist' in business_functions(case.issued_by)
    if not staff(case.issued_by) or (case.issued_by != 'Administrator' and not execution_issuer and not {'Rehab Physician', 'Rehab Manager'}.intersection(business_functions(case.issued_by))):
        deny()
    doc, snapshot = source(case.source_doctype, case.source_name, case.issued_by, lock, ready=False)
    if execution_issuer and not {'Rehab Physician', 'Rehab Manager'}.intersection(business_functions(case.issued_by)) and doc.actor != case.issued_by:
        deny()
    if doc.patient != case.patient or doc.company != case.company:
        deny()
    grant = frappe.get_doc('Rehab Patient Access', case.access, for_update=lock)
    if grant.patient != case.patient or grant.company != case.company or grant.portal_user != case.portal_user:
        deny()
    if case.source_doctype in ('Rehab Treatment Task', RUN):
        source(case.source_doctype, case.source_name, grant.granted_by, lock, ready=False)
    if not fields_allowed('Patient', {'patient_name'}, case.issued_by):
        deny()
    stored = json.loads(case.snapshot_json)
    # A changed name/account requires re-issuance rather than a signature on stale identity.
    # Revoking a portal entry blocks new capture, while the hospital retains
    # original clinical-scope access to issued consent history.
    person = filtered_read(lambda: live(grant, lock=lock))
    identity_current = bool(person and person.patient_name == stored['patient_name'])
    if doc.doctype == 'Rehab Order':
        eligible = doc.docstatus == 0 and doc.status in ('Awaiting Signature', 'Authorized') and doc.reviewed_at
    elif doc.doctype == 'Rehab Treatment Task':
        eligible = doc.docstatus == 0 and doc.status == 'Completed'
    elif doc.doctype == RUN:
        eligible = doc.docstatus == 0 and doc.status == 'Ended'
    else:
        eligible = doc.docstatus == 1 and doc.status == 'Completed'
    return doc, stored, bool(eligible and identity_current and digest(snapshot) == case.source_digest)
