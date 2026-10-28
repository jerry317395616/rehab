"""Bulk native population capture and bounded, current-source validation."""
import json
import frappe
from frappe.utils import get_datetime
from rehab.assessment_api import _query_for
from rehab.assessment_rules import digest
from rehab.quality_case_rules import CASE
from rehab.quality_case_sources import allowed
from rehab.quality_data_rules import period

def population(company,start,end,mode,department,as_of,visible=True):
    first,_,after=period(start,end)
    if mode not in ('Admissions','Discharges'):frappe.throw('须选择实际入院或实际出院日期口径。')
    if not allowed():frappe.throw('缺少住院字段的完整读取权限。',frappe.PermissionError)
    clock='admitted_datetime' if mode=='Admissions' else 'discharge_datetime'
    projection='ip.name,ip.patient,ip.company,ip.medical_department,ip.admitted_datetime,ip.discharge_datetime,ip.status,p.patient_name' if visible else 'count(*)'
    query=f"select {projection} from `tabInpatient Record` ip inner join tabPatient p on p.name=ip.patient where ip.docstatus!=2 and ip.status in ('Admitted','Discharge Scheduled','Discharged') and ip.admitted_datetime is not null and ip.{clock}>=%s and ip.{clock}<%s and ip.{clock}<=%s and ip.company=%s"
    params=[first,after,str(as_of),company]
    if department:query+=' and ip.medical_department=%s';params.append(department)
    if visible:
        query+=f" and ip.name in ({_query_for('Inpatient Record',frappe.session.user)}) and ip.patient in ({_query_for('Patient',frappe.session.user)}) and (coalesce(ip.medical_department,'')='' or ip.medical_department in ({_query_for('Medical Department',frappe.session.user)}))"
    if not visible:return frappe.db.sql(query,params)[0][0]
    rows=frappe.db.sql(query+' order by ip.name limit 50001',params,as_dict=True)
    if len(rows)>50000:frappe.throw('住院队列超过50000次，请按期间及科室拆分。')
    return rows

def snapshots(rows):
    diagnoses={r.name:[] for r in rows};names=list(diagnoses)
    for i in range(0,len(names),500):
        dx=frappe.get_all('Patient Encounter Diagnosis',filters={'parent':['in',names[i:i+500]],'parenttype':'Inpatient Record','parentfield':'diagnosis'},fields=['parent','diagnosis'],limit_page_length=0)
        for row in dx:
            if row.diagnosis:diagnoses[row.parent].append(row.diagnosis)
    return {r.name:dict(name=r.name,patient=r.patient,company=r.company,department=r.medical_department or '',patient_name=r.patient_name,
        admitted_at=str(r.admitted_datetime or ''),discharged_at=str(r.discharge_datetime or ''),status=r.status,diagnoses=sorted(set(diagnoses[r.name]))) for r in rows}

def active_cases(names):
    out={}
    for i in range(0,len(names),500):
        for row in frappe.get_list(CASE,filters={'inpatient_record':['in',names[i:i+500]],'status':'Verified'},fields=['name','inpatient_record','content_digest','source_digest'],limit_page_length=501):out[row.inpatient_record]=row
    return out

def source_state(doc,data):
    """No copied clinical values escape current native row/field scope."""
    from rehab.quality_data_api import read
    from rehab.quality_data_rules import LEDGER
    now=population(doc.company,str(doc.period_start),str(doc.period_end),doc.mode,doc.department,data['as_of'])
    old={r['admission']:r for r in data['rows']};live=snapshots(now)
    if set(live)!=set(old) or any(digest(s)!=digest(old[n]['admission_snapshot']) for n,s in live.items()):return 'Stale'
    cases=active_cases(list(old))
    for name,row in old.items():
        current=cases.get(name);original=row.get('case_snapshot')
        if (current is None)!=(original is None):return 'Stale'
        if current and (current.name!=original['name'] or current.content_digest!=original['content_digest'] or current.source_digest!=original['source_digest']):return 'Stale'
    # Submitted assessment records are immutable by model. Check the linked
    # identities, version/total and archive status in bulk as well as live scope.
    expected={}
    for row in data['rows']:
        for key,s in (row.get('case_snapshot') or {}).get('source',{}).get('assessments',{}).items():expected[key]=s
    names=list(expected)
    for i in range(0,len(names),500):
        tasks=frappe.get_all('Rehab Assessment Task',filters={'name':['in',names[i:i+500]]},fields=['name','patient','company','department','stage','template_digest','total_score','submitted_at','docstatus','status'],limit_page_length=0)
        if len(tasks)!=len(names[i:i+500]):return 'Stale'
        for t in tasks:
            s=expected[t.name]
            if t.docstatus!=1 or t.status!='Completed' or any(t.get(k)!=s.get(k) for k in ('patient','company','department','stage','template_digest')) or t.total_score!=s['score'] or str(t.submitted_at)!=s['submitted_at']:return 'Stale'
    # A linked treatment contributes a recorded clinical time to the frozen
    # case. Recheck both actual session and its admission-linked order in bulk.
    from rehab.quality_event_rules import treatment_snapshot,assessment_snapshot
    interventions={}
    for row in data['rows']:
        value=(row.get('case_snapshot') or {}).get('source',{}).get('intervention')
        if value:
            key=value['session']['name']
            if key in interventions and interventions[key]!=value:return 'Stale'
            interventions[key]=value
    names=list(interventions)
    for i in range(0,len(names),500):
        chunk=names[i:i+500]
        sessions=frappe.get_all('Therapy Session',filters={'name':['in',chunk]},fields=['name','patient','company','therapy_type','rehab_order','start_date','start_time','docstatus'],limit_page_length=0)
        if len(sessions)!=len(chunk):return 'Stale'
        order_names=list({s.rehab_order for s in sessions if s.rehab_order})
        orders=frappe.get_all('Rehab Order',filters={'name':['in',order_names]},fields=['name','patient','company','therapy_type','inpatient_record','care_setting','clinical_department','status'],limit_page_length=0) if order_names else []
        by_order={o.name:o for o in orders}
        for session in sessions:
            try:
                if session.rehab_order not in by_order or treatment_snapshot(session,by_order[session.rehab_order])!=interventions[session.name]:return 'Stale'
            except (ValueError,TypeError,KeyError,OverflowError):return 'Stale'
    event_assessments={}
    for row in data['rows']:
        value=(row.get('case_snapshot') or {}).get('source',{}).get('assessment_intervention')
        if value:
            key=value['name']
            if key in event_assessments and event_assessments[key]!=value:return 'Stale'
            event_assessments[key]=value
    names=list(event_assessments)
    for i in range(0,len(names),50):
        chunk=names[i:i+50]
        tasks=frappe.get_all('Rehab Assessment Task',filters={'name':['in',chunk]},fields=['name','patient','company','department','inpatient_record','patient_encounter','care_setting','status','docstatus','assessed_at','submitted_at','assessment_template','template_name_snapshot','template_description','score_algorithm','scale_min','scale_max','template_digest','total_score'],limit_page_length=0)
        if len(tasks)!=len(chunk):return 'Stale'
        scores=frappe.get_all('Rehab Assessment Score',filters={'parent':['in',chunk],'parenttype':'Rehab Assessment Task','parentfield':'responses'},fields=['parent','idx','parameter','description','minimum_score','maximum_score','answered','score'],order_by='parent asc,idx asc',limit_page_length=25001)
        if len(scores)>25000:return 'Stale'
        by_parent={name:[] for name in chunk}
        for score in scores:by_parent[score.parent].append(score)
        for task in tasks:
            task['responses']=by_parent[task.name]
            try:
                if assessment_snapshot(task)!=event_assessments[task.name]:return 'Stale'
            except (ValueError,TypeError,KeyError,OverflowError):return 'Stale'
    if doc.resource_ledger:
        resource=read(LEDGER,doc.resource_ledger)
        if resource.status!='Verified' or resource.content_digest!=data['resources']['content_digest']:return 'Stale'
    return 'Current'
