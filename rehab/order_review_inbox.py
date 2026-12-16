"""Personal clinical order reviews, scoped to current source and write permissions."""
import frappe
from rehab.assessment_api import _visible_link
from rehab.protocol_permissions import fields_allowed

ORDER='Rehab Order'
MAX_ORDERS=1000
LIMIT=12
PENDING_FIELDS={'patient','patient_name','company','therapy_type','clinical_reviewer','status','submitted_at','docstatus'}
COMPLETED_FIELDS={'patient','company','clinical_reviewer','reviewed_by','reviewed_at','status','docstatus'}

def candidates(filters,fields,order):
    patients=frappe.get_list('Patient',fields=['name'],run=False,limit_page_length=0,order_by=None)
    companies=frappe.get_list('Company',fields=['name'],run=False,limit_page_length=0,order_by=None)
    task=frappe.qb.DocType(ORDER)
    q=frappe.get_list(ORDER,filters=filters,fields=['name',*sorted(fields)],run=False,order_by=order,limit_page_length=MAX_ORDERS+1)
    rows=q.where(task.patient.isin(patients)).where(task.company.isin(companies)).run(as_dict=True)
    if len(rows)>MAX_ORDERS:return None
    cache={}
    def visible(dt,name):
        key=(dt,name)
        if key not in cache:cache[key]=_visible_link(dt,name)
        return cache[key]
    result=[]
    for row in rows:
        if not visible('Patient',row.patient) or not visible('Company',row.company):continue
        doc=frappe.get_doc(ORDER,row.name)
        if not frappe.has_permission(ORDER,'read',doc=doc) or not frappe.has_permission(ORDER,'write',doc=doc):continue
        result.append(row)
    return result

def section(roles,now):
    actor=frappe.session.user
    company=None
    if actor!='Administrator' and 'Rehab Clinical Reviewer' not in roles:
        from rehab.function_access import company_function
        scoped=frappe.db.get_value('Rehab Individual Authorization',{'account':actor,'function_key':'Rehab Clinical Reviewer','enabled':1},'grant_company')
        if scoped and company_function("Rehab Clinical Reviewer",scoped):company=scoped
    applicable=actor=='Administrator' or 'Rehab Clinical Reviewer' in roles or bool(company)
    if not applicable:return dict(applicable=False,available=True,count=0,today_count=0,completed_today=0,rows=[],has_more=False)
    if (not all(frappe.has_permission(dt,'read') for dt in (ORDER,'Patient','Company')) or
        not frappe.has_permission(ORDER,'write') or not fields_allowed(ORDER,PENDING_FIELDS) or not fields_allowed('Patient',{'patient_name'})):
        return dict(applicable=True,available=False,count=None,today_count=None,completed_today=None,rows=[],has_more=False)
    pending=candidates({'clinical_reviewer':actor,'status':'Pending Review','docstatus':0},PENDING_FIELDS,'submitted_at asc,name asc')
    if pending is not None and company:pending=[r for r in pending if r.company==company]
    if pending is None:return dict(applicable=True,available=False,count=None,today_count=None,completed_today=None,rows=[],has_more=False)
    today=str(now.date());bounds=[today+' 00:00:00',today+' 23:59:59.999999']
    completed=None
    if fields_allowed(ORDER,COMPLETED_FIELDS):
        finished=candidates({'reviewed_by':actor,'reviewed_at':['between',bounds],'docstatus':0},COMPLETED_FIELDS,'reviewed_at asc,name asc')
        if finished is not None:completed=sum(not company or r.company==company for r in finished)
    # The current Patient row, not the potentially stale order snapshot, supplies the displayed name.
    rows=[]
    for item in pending[:LIMIT]:
        current=frappe.get_doc('Patient',item.patient)
        rows.append(dict(name=item.name,patient=item.patient,patient_name=current.patient_name,company=item.company,
                         therapy_type=item.therapy_type,submitted_at=item.submitted_at,status=item.status))
    return dict(applicable=True,available=True,count=len(pending),today_count=sum(str(x.submitted_at or '')[:10]==today for x in pending),
                completed_today=completed,rows=rows,has_more=len(pending)>LIMIT)
