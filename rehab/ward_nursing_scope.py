"""Explicit ward nurse read scope; no clinical write or generic sharing grant."""
import frappe
from contextlib import contextmanager

ROLE='Rehab Ward Nurse'


@contextmanager
def reads():
    old=getattr(frappe.local,'rehab_ward_read_scope',None)
    frappe.local.rehab_ward_read_scope={}
    try:yield
    finally:frappe.local.rehab_ward_read_scope=old


def reading(user=None,doctype='Rehab Treatment Task'):
    user=user or frappe.session.user
    cache=getattr(frappe.local,'rehab_ward_read_scope',None);key=(user,doctype)
    if cache is not None and key in cache:return cache[key]
    value=_reading(user,doctype)
    if cache is not None:cache[key]=value
    return value


def _reading(user,doctype):
    if user=='Guest':return None
    from rehab.patient_v7_api import live_roles
    if not {'Rehab Nurse',ROLE}<=live_roles(user):return None
    account=frappe.db.get_value('User',user,['enabled','user_type'],as_dict=True)
    if not account or not account.enabled or account.user_type!='System User':return None
    rows=frappe.get_all('User Permission',filters={'user':user,'allow':['in',['Company','Medical Department']]},fields=['allow','for_value','apply_to_all_doctypes','applicable_for'],limit_page_length=2001)
    if len(rows)>2000:return None
    result={dt:{r.for_value for r in rows if r.allow==dt and (r.apply_to_all_doctypes or r.applicable_for==doctype)} for dt in ('Company','Medical Department')}
    return result if all(result.values()) else None


def condition(table,user=None,doctype='Rehab Treatment Task'):
    scope=reading(user,doctype)
    if not scope:return ''
    department='clinical_department' if doctype=='Rehab Order' else 'department'
    quoted=lambda values:','.join(frappe.db.escape(v) for v in sorted(values))
    return f"({table}.company in ({quoted(scope['Company'])}) and {table}.{department} in ({quoted(scope['Medical Department'])}))"


def allows(company,department,user=None,doctype='Rehab Treatment Task'):
    scope=reading(user,doctype)
    return bool(scope and company in scope['Company'] and department in scope['Medical Department'])
