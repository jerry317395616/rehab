"""A multi-patient plan is readable only with access to every request."""
from rehab.function_access import business_functions
import frappe
from rehab.assessment_api import _query_for,_visible_link
from rehab.permissions import is_manager

RUN='Rehab Scheduling Run'


def reader(user):
    roles=set(business_functions(user))
    return user!='Guest' and (is_manager(user) or bool(roles & {'Rehab Physician','Rehab Auditor'}))


def query(user=None):
    user=user or frappe.session.user
    if not reader(user):return '1=0'
    try:
        company=_query_for('Company',user);orders=_query_for('Rehab Order',user);patients=_query_for('Patient',user)
    except frappe.PermissionError:return '1=0'
    result=[f'`tab{RUN}`.company in ({company})',f"not exists (select 1 from `tabRehab Scheduling Request` request where request.parent=`tab{RUN}`.name and (request.rehab_order is null or request.patient is null or request.rehab_order not in ({orders}) or request.patient not in ({patients})))"]
    if not is_manager(user) and 'Rehab Auditor' not in business_functions(user):result.append(f'`tab{RUN}`.operator='+frappe.db.escape(user))
    return ' and '.join(result)


def permission(doc,ptype=None,user=None,permission_type=None,**kwargs):
    user=user or frappe.session.user
    if (ptype or permission_type or 'read') not in ('read','select') or not reader(user):return False
    if not is_manager(user) and 'Rehab Auditor' not in business_functions(user) and doc.operator!=user:return False
    if not _visible_link('Company',doc.company,user) or not doc.requests:return False
    return all(_visible_link('Rehab Order',row.rehab_order,user) and _visible_link('Patient',row.patient,user) for row in doc.requests)
