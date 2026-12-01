from rehab.function_access import business_functions
import frappe
from rehab.permissions import is_manager
from rehab.knowledge_permissions import staff
from rehab.patient_portal_permissions import native_scope,base_query
from rehab.assessment_api import _query_for
from rehab.education_rules import ASSIGNMENT,CONSENT,EVENT

ROLES={'Rehab Physician','Rehab Therapist','Rehab Nurse','Rehab Clinical Reviewer'}
def writer(user=None):return bool(staff(user) and (is_manager(user) or ROLES.intersection(business_functions(user or frappe.session.user))))
def reader(user=None):return bool(writer(user) or staff(user) and 'Rehab Auditor' in business_functions(user or frappe.session.user))
def assignment_query(user=None):return base_query(user,ASSIGNMENT) if reader(user) else '1=0'
def consent_query(user=None):return base_query(user,CONSENT) if reader(user) else '1=0'
def event_query(user=None):return base_query(user,EVENT) if reader(user) else '1=0'
def permission(doc,ptype=None,user=None,permission_type=None,**kwargs):
    user=user or frappe.session.user
    return bool((permission_type or ptype or 'read') in ('read','select') and reader(user) and native_scope(doc.patient,doc.company,user))
