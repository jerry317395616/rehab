"""Read-only extension for explicitly delegated scale items, never native write rights."""
import json
import frappe

TABLE='Rehab Clinical Workspace'


def predicate(user):
    if not getattr(frappe.db,'table_exists',lambda _:False)(TABLE):return '1=0'
    from rehab.patient_v7_api import live_roles
    roles=live_roles(user)&{'Rehab Physician','Rehab Therapist','Rehab Nurse'}
    conditions=[]
    for role in roles:
        party=frappe.db.escape(json.dumps(dict(user=user,role=role),ensure_ascii=False))
        conditions.append(f"JSON_CONTAINS(c.content_json,{party},'$.responsibilities')")
    if not conditions:return '1=0'
    return "`tabRehab Assessment Task`.name in (select c.source_name from `tabRehab Clinical Workspace` c where c.kind='Assessment' and c.source_doctype='Rehab Assessment Task' and ("+' or '.join(conditions)+'))'


def authorized(task,user):
    if not getattr(frappe.db,'table_exists',lambda _:False)(TABLE):return False
    from rehab.patient_v7_api import live_roles
    roles=live_roles(user)
    if not roles&{'Rehab Physician','Rehab Therapist','Rehab Nurse'}:return False
    rows=frappe.get_all(TABLE,filters={'kind':'Assessment','source_doctype':'Rehab Assessment Task','source_name':task.name,'patient':task.patient,'company':task.company},fields=['content_json'],limit_page_length=2)
    if len(rows)!=1:return False
    return any(p.get('user')==user and p.get('role') in roles for p in json.loads(rows[0].content_json).get('responsibilities',[]))
