"""Internal permissions and a separate minimal public education projection."""
from rehab.function_access import business_functions
import frappe
from frappe.utils import today
from rehab.knowledge_rules import ARTICLE, MEDIA, EVENT
from rehab.assessment_api import _query_for, _visible_link
from rehab.permissions import ROLES, is_manager


def staff(user=None):
    user = user or frappe.session.user
    state = frappe.db.get_value('User', user, ['enabled', 'user_type'], as_dict=True)
    return bool(state and state.enabled and state.user_type == 'System User' and
                (user == 'Administrator' or ROLES.intersection(business_functions(user))))


def reviewer(user=None):
    user = user or frappe.session.user
    return staff(user) and (user == 'Administrator' or bool({'Rehab Physician', 'Rehab Clinical Reviewer'}.intersection(business_functions(user))))


def editor(user=None):
    user = user or frappe.session.user
    return staff(user) and bool({'Rehab Physician','Rehab Therapist','Rehab Nurse','Rehab Clinical Reviewer'}.intersection(business_functions(user)))


def article_query(user=None):
    user = user or frappe.session.user
    if not staff(user):
        return '1=0'
    try:
        scope = f'`tab{ARTICLE}`.company in ({_query_for("Company", user)})'
    except frappe.PermissionError:
        return '1=0'
    if not (is_manager(user) or reviewer(user) or 'Rehab Auditor' in business_functions(user)):
        actor = frappe.db.escape(user)
        assigned = f" or (`tab{ARTICLE}`.status in ('Draft','In Review') and `tab{ARTICLE}`.draft_editor={actor})" if editor(user) else ''
        scope += f" and (`tab{ARTICLE}`.status in ('Published','Superseded','Withdrawn') or `tab{ARTICLE}`.created_by={actor}{assigned})"
    return scope


def media_query(user=None):
    user = user or frappe.session.user
    if not staff(user):
        return '1=0'
    try:
        articles=_query_for(ARTICLE,user)
        clause=(f'`tab{MEDIA}`.company in ({_query_for("Company", user)}) and exists (select 1 from `tab{ARTICLE}` ka '
                f'where ka.family=`tab{MEDIA}`.family and ka.name in ({articles}))')
        if not (is_manager(user) or reviewer(user) or 'Rehab Auditor' in business_functions(user)):
            clause+=(f" and (`tab{MEDIA}`.created_by={frappe.db.escape(user)} or exists (select 1 from `tabRehab Knowledge Media Link` ml "
                     f"where ml.media=`tab{MEDIA}`.name and ml.parent in ({articles})))")
        return clause
    except frappe.PermissionError:
        return '1=0'


def event_query(user=None):
    user = user or frappe.session.user
    try:
        return f'`tab{EVENT}`.article in ({_query_for(ARTICLE,user)})'
    except frappe.PermissionError:
        return '1=0'


def permission(doc, ptype=None, user=None, permission_type=None, **kwargs):
    user = user or frappe.session.user
    if (ptype or permission_type or 'read') not in ('read', 'select') or not staff(user):
        return False
    if doc.doctype == ARTICLE:
        return bool(_visible_link('Company',doc.company,user) and
                    (is_manager(user) or reviewer(user) or 'Rehab Auditor' in business_functions(user) or
                     doc.created_by == user or doc.status in ('Published','Superseded','Withdrawn') or
                     (editor(user) and doc.status in ('Draft','In Review') and doc.draft_editor==user)))
    if doc.doctype == MEDIA:
        if not _visible_link('Company',doc.company,user):
            return False
        # Internal family access does not make a not-yet-referenced upload visible.
        if doc.created_by == user or is_manager(user) or reviewer(user) or 'Rehab Auditor' in business_functions(user):
            return bool(frappe.get_list(ARTICLE,filters={'family':doc.family},fields=['name'],user=user,limit_page_length=1))
        return bool(frappe.db.sql(f'select ml.name from `tabRehab Knowledge Media Link` ml where ml.media=%s and ml.parent in ({_query_for(ARTICLE,user)}) limit 1',(doc.name,)))
    return doc.doctype == EVENT and _visible_link(ARTICLE,doc.article,user)


def public_article(doc):
    return bool(doc.status=='Published' and doc.audience=='Education' and doc.public_access and
                doc.reviewed_by and doc.reviewed_at and doc.review_due_on and str(doc.review_due_on)>=today())


def public_media(name):
    # No Guest native DocPerm is granted. Only the dedicated public projection
    # and byte endpoint use these fixed conditions.
    return bool(frappe.db.sql(f"select a.name from `tab{ARTICLE}` a inner join `tabRehab Knowledge Media Link` l on l.parent=a.name "
        "and l.parenttype=%s and l.parentfield='media' inner join `tabRehab Knowledge Media` m on m.name=l.media "
        "where l.media=%s and a.status='Published' and a.audience='Education' and a.public_access=1 "
        "and a.reviewed_by is not null and a.reviewed_at is not null and a.review_due_on>=%s "
        "and m.status='Ready' and m.contains_patient_information='No' limit 1",(ARTICLE,name,today())))


def file_permission(doc, ptype=None, user=None, permission_type=None, **kwargs):
    if doc.get('attached_to_doctype') != MEDIA:
        return None
    if not frappe.db.exists(MEDIA,doc.get('attached_to_name')):
        return False
    return permission(frappe.get_doc(MEDIA,doc.attached_to_name),ptype,user,permission_type)


def file_query(user=None):
    if not frappe.db.table_exists(MEDIA):
        return ''
    user = user or frappe.session.user
    try:
        subquery=_query_for(MEDIA,user)
    except frappe.PermissionError:
        return f"coalesce(`tabFile`.attached_to_doctype,'')!={frappe.db.escape(MEDIA)}"
    return f"(coalesce(`tabFile`.attached_to_doctype,'')!={frappe.db.escape(MEDIA)} or `tabFile`.attached_to_name in ({subquery}))"
