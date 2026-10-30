"""Every listed and retrieved inventory requires every current report scope."""
import frappe
from rehab.assessment_api import _query_for,_visible_link
from rehab.quality_exchange_permissions import sources_readable
from rehab.quality_inventory_rules import INVENTORY,EVENT,CHILD
from rehab.quality_permissions import reader

REPORT='Rehab Quality Report'

def query(user=None):
    user=user or frappe.session.user
    if not reader(user) or not sources_readable(user):return '1=0'
    try:
        t=f'`tab{INVENTORY}`';child=f'`tab{CHILD}`'
        reports=_query_for(REPORT,user);companies=_query_for('Company',user)
        return (f"{t}.company in ({companies}) and exists (select 1 from {child} c where c.parent={t}.name and c.parenttype='{INVENTORY}' and c.parentfield='source_reports') "
                f"and not exists (select 1 from {child} c where c.parent={t}.name and c.parenttype='{INVENTORY}' and c.parentfield='source_reports' and (coalesce(c.report,'')='' or c.report not in ({reports})))")
    except frappe.PermissionError:return '1=0'

def event_query(user=None):
    user=user or frappe.session.user
    if not reader(user) or not sources_readable(user):return '1=0'
    try:return f'`tab{EVENT}`.inventory in ({_query_for(INVENTORY,user)})'
    except frappe.PermissionError:return '1=0'

def permission(doc,ptype=None,user=None,permission_type=None,**kwargs):
    user=user or frappe.session.user
    if (permission_type or ptype or 'read') not in ('read','select') or not reader(user) or not sources_readable(user):return False
    if doc.doctype==EVENT:return bool(_visible_link(INVENTORY,doc.inventory,user))
    if doc.doctype!=INVENTORY or not _visible_link('Company',doc.company,user):return False
    rows=doc.get('source_reports') or []
    return bool(rows and all(r.report and _visible_link(REPORT,r.report,user) for r in rows))
