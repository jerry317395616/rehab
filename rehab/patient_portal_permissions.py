from rehab.function_access import business_functions
import json
import frappe
from rehab.function_access import assigned_functions
from rehab.assessment_api import _query_for,_visible_link
from rehab.knowledge_permissions import staff
from rehab.permissions import is_manager
from rehab.protocol_permissions import fields_allowed
from rehab.patient_portal_rules import ACCESS,EVENT,MESSAGE,CHANGE,ROLE

PATIENT_FIELDS={'user_id','status','patient_name'}
def portal_account(user=None):
    user=user or frappe.session.user
    state=frappe.db.get_value('User',user,['enabled','user_type'],as_dict=True)
    roles=set(frappe.get_roles(user)) | assigned_functions(user)
    return bool(state and state.enabled and state.user_type=='Website User' and ROLE in roles and roles<={ROLE,'All','Guest','Patient'})

def clinician(user=None):
    return bool(staff(user) and (is_manager(user) or {'Rehab Physician','Rehab Nurse','Rehab Clinical Reviewer'}.intersection(business_functions(user))))

def native_scope(patient,company,user=None,contact=False):
    user=user or frappe.session.user
    fields=PATIENT_FIELDS|({'mobile','phone','modified'} if contact else set())
    return bool(staff(user) and fields_allowed('Patient',fields,user) and _visible_link('Patient',patient,user) and _visible_link('Company',company,user))

def base_query(user=None,dt=ACCESS):
    user=user or frappe.session.user
    if not staff(user) or not fields_allowed('Patient',PATIENT_FIELDS,user):return '1=0'
    try:return f'`tab{dt}`.patient in ({_query_for("Patient",user)}) and `tab{dt}`.company in ({_query_for("Company",user)})'
    except frappe.PermissionError:return '1=0'

def access_query(user=None):
    user=user or frappe.session.user
    return base_query(user) if staff(user) and (is_manager(user) or 'Rehab Auditor' in business_functions(user)) else '1=0'
def event_query(user=None):
    try:return f'`tab{EVENT}`.access in ({_query_for(ACCESS,user or frappe.session.user)})'
    except frappe.PermissionError:return '1=0'
def contact_query(user=None):
    user=user or frappe.session.user
    if not ((clinician(user) or (staff(user) and 'Rehab Auditor' in business_functions(user))) and fields_allowed('Patient',{'mobile','phone'},user)):return '1=0'
    scope=base_query(user,CHANGE)
    if not fields_allowed('Patient',{'email'},user):scope+=f" and coalesce(JSON_CONTAINS_PATH(`tab{CHANGE}`.content_json,'one','$.email'),1)=0"
    return scope
def message_query(user=None):
    user=user or frappe.session.user
    q=base_query(user,MESSAGE)
    if not (clinician(user) or (staff(user) and 'Rehab Auditor' in business_functions(user))):return '1=0'
    if is_manager(user) or 'Rehab Auditor' in business_functions(user):return q
    who=frappe.db.escape(user)
    return q+f' and (`tab{MESSAGE}`.sender={who} or `tab{MESSAGE}`.recipient={who})'
def permission(doc,ptype=None,user=None,permission_type=None,**kw):
    user=user or frappe.session.user
    if (permission_type or ptype or 'read') not in ('read','select') or not staff(user):return False
    if doc.doctype==EVENT:return bool(frappe.db.sql(f'select name from `tab{ACCESS}` where name=%s and ({access_query(user)})',(doc.access,)))
    if not native_scope(doc.patient,doc.company,user,doc.doctype==CHANGE):return False
    if doc.doctype==ACCESS:return bool(is_manager(user) or 'Rehab Auditor' in business_functions(user))
    if doc.doctype==CHANGE:
        try:content=json.loads(doc.content_json)
        except (ValueError,TypeError):return False
        if not isinstance(content,dict) or ('email' in content and not fields_allowed('Patient',{'email'},user)):return False
        return bool(clinician(user) or 'Rehab Auditor' in business_functions(user))
    return doc.doctype==MESSAGE and bool(is_manager(user) or 'Rehab Auditor' in business_functions(user) or (clinician(user) and user in (doc.sender,doc.recipient)))
