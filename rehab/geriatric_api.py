"""Encounter-scoped, permission-checked geriatric assessment records."""
from rehab.function_access import business_whitelist, business_functions
import json
import frappe
from frappe.utils import getdate, now_datetime, nowdate
from rehab import assessment_api as A
from rehab.assessment_rules import digest
from rehab.geriatric_models import operation
from rehab.geriatric_rules import DOMAINS, empty, normalize, text
from rehab.inpatient_context import readable_document
from rehab.permissions import is_manager
from rehab.protocol_api import actor_lock, checked, request_key, version
from rehab.protocol_permissions import fields_allowed
from rehab.referral_api import enabled, visit
from rehab.screening_api import atomic

RECORD='Rehab Geriatric Assessment'; EVENT='Rehab Geriatric Assessment Event'; MAX=1000
WRITE={'Rehab Physician','Rehab Clinical Reviewer','Rehab Therapist','Rehab Nurse'}

def access():
    A._require_access()
    if not enabled(frappe.session.user): frappe.throw('当前账号不可使用老年综合评估。',frappe.PermissionError)

def can_edit(): return frappe.session.user=='Administrator' or bool(WRITE.intersection(business_functions()))
def can_finalize(): return frappe.session.user=='Administrator' or 'Rehab Physician' in business_functions()

def source(patient, encounter, company=None):
    access(); doc=visit(patient,encounter,expected_company=company)
    time_fields={'status','admitted_datetime','discharge_datetime'} if encounter.startswith('ip:') else {'encounter_date'}
    if not fields_allowed(doc.doctype,time_fields):frappe.throw('无权核对本次就诊时间范围。',frappe.PermissionError)
    if not fields_allowed('Patient',{'patient_name'}) or not A._visible_link('Medical Department',doc.medical_department):
        frappe.throw('无权读取患者身份或就诊科室。',frappe.PermissionError)
    person=readable_document('Patient',patient)
    if not person or not person.get('patient_name'):frappe.throw('患者身份不可读取。',frappe.PermissionError)
    return doc,person

def references(value, patient, encounter, company):
    found={}
    for key,_ in DOMAINS:
        name=value['domains'][key]['assessment_task']
        if not name or name in found: continue
        fields={'patient','company','status','assessment_template','total_score','assessed_at','inpatient_record','patient_encounter'}
        if not fields_allowed(A.TASK,fields):frappe.throw('无权读取关联评估所需字段。',frappe.PermissionError)
        task=A._read_task(name);A._public_task(task)
        from rehab.clinical_v8_reports import assert_usable
        assert_usable(task)
        actual=('ip:'+str(task.inpatient_record)) if task.inpatient_record else ('pe:'+str(task.patient_encounter)) if task.patient_encounter else ''
        if task.patient!=patient or task.company!=company or actual!=encounter or task.status!='Completed' or task.docstatus!=1:
            frappe.throw('关联量表须是同一患者、机构及就诊的已归档评估。')
        found[name]=dict(name=name,template=task.assessment_template,total_score=task.total_score,assessed_at=str(task.assessed_at or ''))
    return found

def content(doc):
    try:
        value=json.loads(doc.content_json)
        if checked(normalize,value,doc.status=='Final')!=value or digest(value)!=doc.content_digest:raise ValueError()
    except (TypeError,ValueError,KeyError):frappe.throw('评估内容或摘要异常，请联系管理员。')
    return value

def read(name,lock=False):
    access(); name=checked(text,name,'评估编号',140)
    if lock:frappe.db.sql('select name from `tabRehab Geriatric Assessment` where name=%s for update nowait',(name,))
    doc=frappe.get_doc(RECORD,name,for_update=lock);source(doc.patient,doc.encounter_key,doc.company)
    if not A._visible_link('Medical Department',doc.department):frappe.throw('无权读取评估时的来源科室。',frappe.PermissionError)
    value=content(doc);refs=references(value,doc.patient,doc.encounter_key,doc.company)
    return doc,value,refs

def save(doc,action):
    with operation(action):doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)

def log(doc,action,value):
    snapshot=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'))
    save(frappe.get_doc(dict(doctype=EVENT,assessment=doc.name,actor=frappe.session.user,event_time=now_datetime(),action=action,snapshot_json=snapshot,snapshot_digest=digest(value))),'event')

def result(doc,value,refs):
    return dict(name=doc.name,patient=doc.patient,company=doc.company,encounter=doc.encounter_key,department=doc.department,status=doc.status,
        created_by=doc.created_by,modified=str(doc.modified),finalized_by=doc.finalized_by,finalized_at=str(doc.finalized_at or ''),content=value,references=refs,
        can_edit=bool(doc.status=='Draft' and can_edit()),can_finalize=bool(doc.status=='Draft' and can_finalize()))

@business_whitelist(methods=['POST'])
def get_context(patient,encounter):
    doc,person=source(patient,encounter)
    rows=frappe.get_all(RECORD,filters={'patient':patient,'encounter_key':encounter,'company':doc.company},fields=['name'],order_by='modified desc,name desc',limit_page_length=MAX+1)
    if len(rows)>MAX:frappe.throw('本次就诊的评估记录过多，请联系管理员。')
    records=[]
    for row in rows:
        messages=list(getattr(frappe.local,'message_log',None) or [])
        try:d,value,refs=read(row.name)
        except frappe.PermissionError:
            frappe.local.message_log=messages
            continue
        records.append(dict(name=d.name,status=d.status,modified=str(d.modified),assessed_at=value['assessed_at'],created_by=d.created_by,finalized_by=d.finalized_by))
    return dict(patient=patient,patient_name=person.patient_name,company=doc.company,department=doc.medical_department,encounter=encounter,
                records=records,can_create=can_edit(),can_finalize=can_finalize(),domains=[dict(key=k,title=t) for k,t in DOMAINS])

@business_whitelist(methods=['POST'])
def get_record(name):
    doc,value,refs=read(name);return result(doc,value,refs)

@business_whitelist(methods=['POST'])
@atomic
def create(patient,encounter,request_id):
    if not can_edit():frappe.throw('当前岗位不能创建评估。',frappe.PermissionError)
    doc,person=source(patient,encounter)
    if encounter.startswith('ip:'):
        if not fields_allowed('Patient',{'inpatient_record'}) or not fields_allowed('Inpatient Record',{'status'}):frappe.throw('无权核对当前住院状态。',frappe.PermissionError)
        if person.get('inpatient_record')!=doc.name or doc.status not in ('Admitted','Discharge Scheduled'):
            frappe.throw('新评估须关联患者当前有效的住院；既往评估可通过历史查询。')
    else:
        if not fields_allowed('Patient Encounter',{'status'}):frappe.throw('无权核对门诊接诊状态。',frappe.PermissionError)
        if doc.status in ('Cancelled','Canceled') or not doc.encounter_date or getdate(doc.encounter_date)>getdate(nowdate()):
            frappe.throw('新评估须关联未取消且已发生的门诊接诊。')
    actor_lock();key=request_key('geriatric-assessment',request_id);fingerprint=digest([patient,encounter,doc.company])
    previous=frappe.db.get_value(RECORD,{'request_key':key},['name','request_digest'],as_dict=True)
    if previous:
        if previous.request_digest!=fingerprint:frappe.throw('请求编号已用于其他评估。')
        return get_record(previous.name)
    value=empty();record=frappe.get_doc(dict(doctype=RECORD,patient=patient,company=doc.company,department=doc.medical_department,encounter_key=encounter,
        status='Draft',created_by=frappe.session.user,content_json=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')),
        content_digest=digest(value),request_key=key,request_digest=fingerprint))
    save(record,'create');log(record,'create',value);return result(record,value,{})

@business_whitelist(methods=['POST'])
@atomic
def update(name,expected_modified,value,finalize=False):
    doc,old,oldrefs=read(name,True);version(doc,expected_modified)
    if doc.status!='Draft' or not can_edit():frappe.throw('当前记录不可编辑。',frappe.PermissionError)
    if finalize not in (0,1,'0','1',False,True):frappe.throw('归档操作无效。')
    final=frappe.utils.cint(finalize)==1
    if final and not can_finalize():frappe.throw('须由康复医师确认并归档。',frappe.PermissionError)
    if isinstance(value,str):value=checked(json.loads,value)
    value=checked(normalize,value,final)
    from rehab.assessment_context import validate_time
    validate_time(frappe._dict(assessed_at=value['assessed_at'],inpatient_record=doc.encounter_key[3:] if doc.encounter_key.startswith('ip:') else None,
        patient_encounter=doc.encounter_key[3:] if doc.encounter_key.startswith('pe:') else None),require=final)
    refs=references(value,doc.patient,doc.encounter_key,doc.company)
    doc.content_json=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'));doc.content_digest=digest(value)
    if final:doc.status='Final';doc.finalized_by=frappe.session.user;doc.finalized_at=now_datetime()
    action='finalize' if final else 'save';save(doc,action);log(doc,action,value);return result(doc,value,refs)

@business_whitelist(methods=['POST'])
def get_history(name):
    doc,_,_=read(name)
    rows=frappe.get_all(EVENT,filters={'assessment':doc.name},fields=['name','actor','event_time','action','snapshot_json','snapshot_digest'],order_by='creation asc,name asc',limit_page_length=MAX+1)
    if len(rows)>MAX:frappe.throw('评估历史过多，请联系管理员。')
    result=[]
    for r in rows:
        value=json.loads(r.snapshot_json)
        if digest(value)!=r.snapshot_digest or checked(normalize,value,r.action=='finalize')!=value:frappe.throw('评估历史摘要异常。')
        references(value,doc.patient,doc.encounter_key,doc.company)
        result.append(dict(name=r.name,actor=r.actor,event_time=str(r.event_time),action=r.action,content=value))
    return result
