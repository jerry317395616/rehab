"""Read-only extension for explicitly delegated scale items, never native write rights."""
import json
import frappe

TABLE='Rehab Clinical Workspace'


def ordered_predicate(user):
    """Read-only provenance: an immutable review receipt names the exact task.

    A doctor authoring an assessment request must be able to read its result
    when the reviewer actually assigned it. Native DocPerm, patient, company
    and encounter scopes are still enforced by the caller's task permission.
    """
    from rehab.patient_v7_api import live_roles
    if not getattr(frappe.db,'table_exists',lambda _:False)('Rehab Clinical Workspace Operation'):return '1=0'
    if 'Rehab Physician' not in live_roles(user):return '1=0'
    escaped=frappe.db.escape(user)
    task='`tabRehab Assessment Task`'
    encounter=f"case when coalesce({task}.inpatient_record,'')!='' then concat('ip:',{task}.inpatient_record) else concat('pe:',{task}.patient_encounter) end"
    routed=f"""exists (select 1 from `tabRehab Clinical Workspace` c
        join `tabRehab Patient Operation` r on r.target=c.name and r.action='assessment_department_assignment'
        where c.kind='AssessmentOrder' and (c.author={escaped} or c.reviewer={escaped})
        and c.patient={task}.patient and c.company={task}.company and c.encounter_key={encounter}
        and r.patient=c.patient and r.encounter_key=c.encounter_key and r.actor={task}.assigned_by
        and JSON_UNQUOTE(JSON_EXTRACT(r.extra_json,'$.task'))={task}.name)"""
    return f"""({routed} or exists (select 1 from `tabRehab Clinical Workspace` c
        join `tabRehab Clinical Workspace Operation` o on o.target=c.name
        and o.action in ('order_review','order_issue') and o.actor=c.reviewer
        where c.kind='AssessmentOrder' and c.author={escaped}
        and c.status in ('Pending Signature','Effective','Cancelled','Completed','Superseded')
        and c.patient={task}.patient and c.company={task}.company
        and c.encounter_key={encounter}
        and JSON_CONTAINS(o.refs_json,JSON_OBJECT('kind','assessment','name',{task}.name))))"""


def predicate(user):
    if not getattr(frappe.db,'table_exists',lambda _:False)(TABLE):return '1=0'
    from rehab.patient_v7_api import live_roles
    roles=live_roles(user)&{'Rehab Physician','Rehab Therapist','Rehab Nurse'}
    conditions=[]
    for role in roles:
        party=frappe.db.escape(json.dumps(dict(user=user,role=role),ensure_ascii=False))
        conditions.append(f"JSON_CONTAINS(c.content_json,{party},'$.responsibilities')")
    ordered=ordered_predicate(user)
    if not conditions:return ordered
    return "("+ordered+" or `tabRehab Assessment Task`.name in (select c.source_name from `tabRehab Clinical Workspace` c where c.kind='Assessment' and c.source_doctype='Rehab Assessment Task' and ("+' or '.join(conditions)+')))'


def authorized(task,user):
    if not getattr(frappe.db,'table_exists',lambda _:False)(TABLE):return False
    from rehab.patient_v7_api import live_roles
    roles=live_roles(user)
    if not roles&{'Rehab Physician','Rehab Therapist','Rehab Nurse'}:return False
    if 'Rehab Physician' in roles and frappe.db.sql('select name from `tabRehab Assessment Task` where name=%s and '+ordered_predicate(user),(task.name,)):
        return True
    rows=frappe.get_all(TABLE,filters={'kind':'Assessment','source_doctype':'Rehab Assessment Task','source_name':task.name,'patient':task.patient,'company':task.company},fields=['content_json'],limit_page_length=2)
    if len(rows)!=1:return False
    return any(p.get('user')==user and p.get('role') in roles for p in json.loads(rows[0].content_json).get('responsibilities',[]))
