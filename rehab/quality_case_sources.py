"""Real admission identity and complete, archived scale versions; no temporal guessing."""
import frappe
from frappe.utils import get_datetime,now_datetime
from rehab.assessment_api import _visible_link
from rehab.protocol_permissions import fields_allowed,SOURCE_FIELDS

IP_FIELDS={'patient','company','medical_department','admitted_datetime','discharge_datetime','diagnosis','status'}
ASSESSMENT_FIELDS=SOURCE_FIELDS|{'stage','department','care_setting','submitted_by','inpatient_record','patient_encounter','assessed_at','conclusion','recommendations'}

def allowed(user=None):
    return fields_allowed('Inpatient Record',IP_FIELDS,user) and fields_allowed('Patient',{'patient_name'},user) and (user=='Administrator' or (user or frappe.session.user)=='Administrator' or not frappe.get_meta('Patient Encounter Diagnosis').get_field('diagnosis').permlevel)

def assessment_allowed(user=None):
    user=user or frappe.session.user
    if not fields_allowed('Rehab Assessment Task',ASSESSMENT_FIELDS,user):return False
    if user=='Administrator':return True
    levels=set(frappe.get_meta('Rehab Assessment Task').get_permlevel_access(permission_type='read',user=user))
    return all(frappe.get_meta('Rehab Assessment Score').get_field(k).permlevel in levels for k in ('parameter','answered','score','minimum_score','maximum_score','description','allowed_scores_json'))

def episode(name,lock=False):
    if not allowed() or not _visible_link('Inpatient Record',name):frappe.throw('缺少住院来源或其字段的当前读取权限。',frappe.PermissionError)
    doc=frappe.get_doc('Inpatient Record',name,for_update=lock)
    if doc.docstatus==2 or not doc.admitted_datetime or doc.status not in ('Admitted','Discharge Scheduled','Discharged'):frappe.throw('仅支持已实际入院且未作废的住院记录。')
    for dt,key in (('Patient','patient'),('Company','company'),('Medical Department','medical_department')):
        if doc.get(key) and not _visible_link(dt,doc.get(key)):frappe.throw('病例来源超出当前患者、机构或科室权限。',frappe.PermissionError)
    if not doc.medical_department:frappe.throw('住院记录缺少明确科室，不能建立病例证据。')
    return dict(name=doc.name,patient=doc.patient,company=doc.company,department=doc.medical_department,patient_name=frappe.db.get_value('Patient',doc.patient,'patient_name'),
        admitted_at=str(doc.admitted_datetime),discharged_at=str(doc.discharge_datetime or ''),status=doc.status,diagnoses=sorted({r.diagnosis for r in doc.get('diagnosis',[]) if r.diagnosis}))

def capture(ip,content,lock=False):
    current=episode(ip,lock=lock);start=get_datetime(current['admitted_at']);end=get_datetime(current['discharged_at']) if current['discharged_at'] else now_datetime()
    if start>now_datetime() or end<start or current['discharged_at'] and end>now_datetime():frappe.throw('实际入出院时间无效。')
    def within(value):
        if value and not start<=get_datetime(value)<=min(end,now_datetime()):frappe.throw('病例证据发生时间须位于本次实际住院区间内，且不能在未来。')
    # Stability/surgery can precede a transfer admission; never replace those
    # real clocks with admission time merely to improve a reported rate.
    for row in content['times'].values():
        if row['at'] and get_datetime(row['at'])>min(end,now_datetime()):frappe.throw('病情稳定、专科处置或手术时间不能晚于本次住院及当前时间。')
    within(content['first_intervention']['at']);sources={};refs=[]
    for row in content['bindings']:
        name=row['task'];within(row['observed_at'])
        if name in sources:continue
        if not assessment_allowed() or not _visible_link('Rehab Assessment Task',name):frappe.throw('无法读取所绑定的归档评估来源及全部评分字段。',frappe.PermissionError)
        if lock:
            frappe.db.sql('select name from `tabRehab Assessment Task` where name=%s for update nowait',(name,))
            frappe.db.sql("select name from `tabRehab Assessment Score` where parent=%s and parenttype='Rehab Assessment Task' and parentfield='responses' for update nowait",(name,))
        doc=frappe.get_doc('Rehab Assessment Task',name,for_update=lock)
        if doc.patient!=current['patient'] or doc.company!=current['company'] or doc.care_setting not in ('Inpatient','Bedside'):frappe.throw('归档评估患者、机构或场景与本次住院不符。')
        if doc.get('inpatient_record') and doc.inpatient_record!=ip:frappe.throw('归档评估已明确关联另一次住院，不能用于本次住院证据。')
        if doc.get('patient_encounter'):frappe.throw('门诊接诊评估不能作为本次住院证据。')
        if doc.get('assessed_at') and get_datetime(doc.assessed_at)!=get_datetime(row['observed_at']):frappe.throw('证据发生时间须与来源已归档的实际评估时间一致。')
        if doc.department and not _visible_link('Medical Department',doc.department):frappe.throw('缺少评估发生科室的当前读取权限。',frappe.PermissionError)
        if doc.docstatus!=1 or doc.status!='Completed' or not doc.submitted_at or get_datetime(row['observed_at'])>get_datetime(doc.submitted_at):frappe.throw('须绑定已冻结归档的实际评估，发生时间不能晚于归档时间。')
        from rehab.quality_event_rules import metric_assessment_snapshot
        try:sources[name]=metric_assessment_snapshot(doc)
        except ValueError as error:frappe.throw(str(error))
        refs.append(dict(name=name,patient=doc.patient,company=doc.company,department=doc.department or ''))
    # Validate every purpose's occurrence time, including multiple uses of one task.
    for row in content['bindings']:
        if get_datetime(row['observed_at'])>get_datetime(sources[row['task']]['submitted_at']):frappe.throw('实际评估时间不能晚于该评估归档时间。')
        actual=sources[row['task']].get('assessed_at')
        if actual and get_datetime(row['observed_at'])!=get_datetime(actual):frappe.throw('每项证据用途的发生时间均须与来源实际评估时间一致。')
    source=dict(admission=current,assessments=sources);index=dict(assessments=sorted(refs,key=lambda r:r['name']))
    selected=content['first_intervention'].get('therapy_session')
    if selected:
        from rehab.quality_event_sources import bound_treatment
        observed=bound_treatment(current,selected,content['first_intervention']['at'],lock=lock);source['intervention']=observed
        index['interventions']=[dict(session=observed['session']['name'],order=observed['order']['name'],patient=observed['session']['patient'],
                                     company=observed['session']['company'],department=observed['order']['clinical_department'] or '')]
    selected_assessment=content['first_intervention'].get('assessment_task')
    if selected_assessment:
        from rehab.quality_event_sources import bound_assessment
        observed=bound_assessment(current,selected_assessment,content['first_intervention']['at'],lock=lock);source['assessment_intervention']=observed
        index['intervention_assessments']=[dict(name=observed['name'],patient=observed['patient'],company=observed['company'],department=observed['department'])]
    mapping=content.get('diagnosis_map')
    if mapping:
        from rehab.quality_diagnosis_api import bound
        found=bound(current,mapping,lock=lock)
        if any(content['classification'][row['group']]['state']!='Yes' for row in found['matches']):frappe.throw('已绑定映射匹配的病种须标为是；需要人工改判时先取消映射绑定。')
        source['diagnosis_mapping']=found;index['diagnosis_maps']=[dict(name=found['name'],company=found['company'])]
    scale_maps={}
    for row in content['bindings']:
        if not row.get('scale_map'):continue
        from rehab.quality_scale_api import bound as bound_scale
        observed=bound_scale(current,row['scale_map'],sources[row['task']],row['purpose'],content['adl'],lock=lock)
        scale_maps[observed['name']]=observed
    if scale_maps:
        source['scale_mappings']=scale_maps
        index['scale_maps']=[dict(name=name,company=value['company'],template=value['definition']['template']) for name,value in sorted(scale_maps.items())]
    return source,index
