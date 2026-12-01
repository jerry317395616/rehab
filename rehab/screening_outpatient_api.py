"""Outpatient screening scoped to an actual native encounter and explicit rule."""
from rehab.function_access import business_whitelist
import json
import frappe
from frappe.utils import now_datetime,nowdate
from rehab.assessment_api import _visible_link,assign_assessments,_read_task,_public_task
from rehab.assessment_rules import digest
from rehab.knowledge_permissions import staff,reviewer
from rehab.protocol_api import checked,version
from rehab.screening_api import access,active,atomic,can_assign,can_screen,read as read_rule,rules_for
from rehab.screening_cycles import MAX_CYCLES,first_key,next_key,ordered_cases
from rehab.screening_rules import RULE,canonical,evaluate,text
from rehab.screening_outpatient_sources import allowed,encounter_scope,facts
from rehab.screening_outpatient_models import operation

CASE='Rehab Outpatient Screening Case';EVENT='Rehab Outpatient Screening Event'
FIELDS=('name','rule','patient','company','patient_encounter','recipient','status','source_digest','source_vital','reviewed_by','reviewed_at','review_note','review_digest','tasks_json','modified','creation')

def save(doc,action):
    with operation(action):doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc

def rule_for(name,lock=False):
    doc=read_rule(RULE,name,lock);value=json.loads(doc.content_json)
    if value.get('care_setting','Inpatient')!='Outpatient':frappe.throw('住院规则不能用于门诊筛查。')
    return doc,value

def source_authorized(case,user=None):
    user=user or frappe.session.user
    if not staff(user) or not _visible_link(RULE,case.rule,user):return False
    rule=frappe.get_doc(RULE,case.rule);value=json.loads(rule.content_json)
    if value.get('care_setting','Inpatient')!='Outpatient' or not allowed(value,user):return False
    for dt,name in (('Patient Encounter',case.patient_encounter),('Patient',case.patient),('Company',case.company)):
        if not _visible_link(dt,name,user):return False
    visit=frappe.get_doc('Patient Encounter',case.patient_encounter)
    if (visit.patient,visit.company)!=(case.patient,case.company):return False
    if visit.medical_department and not _visible_link('Medical Department',visit.medical_department,user):return False
    if case.source_vital:
        if not _visible_link('Vital Signs',case.source_vital,user):return False
        v=frappe.get_doc('Vital Signs',case.source_vital)
        if (v.patient,v.company,v.encounter)!=(case.patient,case.company,case.patient_encounter):return False
    return True

def read_case(name,lock=False):
    access();name=checked(text,name,'筛查编号',140)
    if lock:frappe.db.sql('select name from `tabRehab Outpatient Screening Case` where name=%s for update nowait',(name,))
    doc=frappe.get_doc(CASE,name,for_update=lock)
    if not source_authorized(doc):frappe.throw('无权读取此门诊筛查及其原始来源。',frappe.PermissionError)
    return doc

def chain(rule,encounter):
    rows=frappe.get_all(CASE,filters={'rule':rule,'patient_encounter':encounter},fields=['name','case_key'],limit_page_length=MAX_CYCLES+1)
    return checked(ordered_cases,rows,rule,encounter)

def inspect(encounter,rule,at=None,source=None):
    value=json.loads(rule.content_json);source=source if source is not None else facts(encounter,value)
    if source['company']!=rule.company:frappe.throw('门诊机构与筛查规则不一致。')
    match=checked(evaluate,value,source,at or now_datetime())
    if not source['current']:match.update(state='Closed',missing=['门诊不属于当前日期或已取消'])
    return dict(source=source,source_digest=digest(source),match=match,active=active(rule,at))

def log(case,rule,action,reason,current):
    source=current['source']
    save(frappe.get_doc(dict(doctype=EVENT,screening_case=case.name,rule=rule.name,actor=frappe.session.user,action=action,reason=reason,
        event_time=now_datetime(),source_json=canonical(source),source_digest=digest(source),source_vital=(source.get('vital') or {}).get('name'))),'event')

def result(case):
    rule,_=rule_for(case.rule);current=inspect(case.patient_encounter,rule);history=chain(case.rule,case.patient_encounter)
    if case.name not in history:frappe.throw('门诊筛查历史不完整。')
    tasks=[]
    for name in json.loads(case.tasks_json or '[]'):
        if _visible_link('Rehab Assessment Task',name):tasks.append(_public_task(_read_task(name)))
    from rehab.screening_notice import counts
    return dict(department_notices=counts(case),case={k:case.get(k) for k in FIELDS if k!='tasks_json'},rule=dict(name=rule.name,title=rule.title,version=rule.version),
        content=json.loads(rule.content_json),current=current,tasks=tasks,
        can_review=reviewer() and case.status!='Assigned',
        can_assign=can_assign() and case.status=='Confirmed' and case.review_digest==current['source_digest'] and current['active'] and current['match']['state']=='Matched')

@business_whitelist(methods=['POST'])
@atomic
def screen_encounter(encounter,rule):
    access()
    if not can_screen():frappe.throw('当前岗位不能建立筛查通知。',frappe.PermissionError)
    doc,value=rule_for(rule,True)
    if not active(doc):frappe.throw('规则当前未生效。')
    current=inspect(encounter,doc)
    if not current['source']['current'] or current['match']['state']!='Matched':frappe.throw('当前门诊未满足规则，不能建立匹配通知。')
    probe=frappe._dict(rule=doc.name,patient=current['source']['patient'],company=doc.company,patient_encounter=encounter,source_vital=(current['source'].get('vital') or {}).get('name'))
    if not source_authorized(probe,doc.recipient):frappe.throw('康复接收人不能读取本次门诊及规则所需来源。',frappe.PermissionError)
    cases=chain(doc.name,encounter);key=first_key(doc.name,encounter)
    if cases:
        case=read_case(cases[-1],True)
        if case.status in ('Confirmed','Dismissed') and case.review_digest!=current['source_digest']:
            case.status='New';save(case,'rematch');log(case,doc,'Rematched','门诊来源变化后重新匹配，须再次复核。',current)
            frappe.publish_realtime('rehab_outpatient_screening_changed',{},user=case.recipient,after_commit=True)
        if case.status=='New':
            last=frappe.db.get_value(EVENT,{'screening_case':case.name},'source_digest',order_by='creation desc,name desc')
            if last!=current['source_digest']:log(case,doc,'Rematched','门诊输入变化后仍匹配，保留本次原始输入。',current)
        if case.status!='Assigned' or case.review_digest==current['source_digest']:
            from rehab.screening_notice import dispatch
            dispatch(case,doc,current);return result(case)
        if len(cases)>=MAX_CYCLES:frappe.throw('门诊筛查周期超过完整核对范围。')
        key=next_key(case.name)
    source=current['source'];case=save(frappe.get_doc(dict(doctype=CASE,rule=doc.name,patient=source['patient'],company=source['company'],
        patient_encounter=encounter,recipient=doc.recipient,status='New',source_digest=current['source_digest'],source_vital=(source.get('vital') or {}).get('name'),case_key=key)),'screen')
    log(case,doc,'Matched','已建立门诊筛查通知，须临床复核。',current)
    from rehab.screening_notice import dispatch
    dispatch(case,doc,current)
    frappe.publish_realtime('rehab_outpatient_screening_changed',{},user=doc.recipient,after_commit=True)
    return result(case)

@business_whitelist(methods=['POST'])
def inbox(company=None,mine=1,page=1):
    access();page=checked(int,page)
    if not 1<=page<=10000:frappe.throw('页码无效。')
    filters={}
    if company:filters['company']=company
    if str(mine) in ('1','true','True'):filters['recipient']=frappe.session.user
    names=frappe.get_all(CASE,filters=filters,pluck='name',order_by='modified desc,name desc',limit_page_length=3001)
    if len(names)>3000:frappe.throw('门诊筛查候选超过完整核验范围，请缩小筛选条件。')
    cases=[]
    for name in names:
        doc=frappe.get_doc(CASE,name)
        if source_authorized(doc):cases.append({k:doc.get(k) for k in FIELDS if k!='tasks_json'})
    return dict(cases=cases[(page-1)*20:page*20],page=page,has_more=len(cases)>page*20)

@business_whitelist(methods=['POST'])
def get_my_attention():
    access();base=dict(age_min=None,age_max=None,vitals=[])
    if not frappe.has_permission('Patient Encounter','read') or not allowed(base):
        return dict(available=False,count=None,cases=[],has_more=False,reason='无权完整读取门诊接诊来源。')
    names=frappe.get_all(CASE,filters={'recipient':frappe.session.user,'status':'New'},pluck='name',order_by='creation desc,name desc',limit_page_length=3001)
    if len(names)>3000:frappe.throw('门诊筛查通知超过安全核验范围。')
    rows=[]
    for name in names:
        doc=frappe.get_doc(CASE,name)
        if source_authorized(doc):rows.append(dict(name=doc.name,creation=str(doc.creation)))
    return dict(available=True,count=len(rows),cases=rows[:12],has_more=len(rows)>12)

@business_whitelist(methods=['POST'])
def events(name):
    case=read_case(name);rows=frappe.get_all(EVENT,filters={'screening_case':case.name},fields=['name','actor','action','reason','event_time','source_digest','source_vital','source_json'],order_by='creation asc,name asc',limit_page_length=1001)
    if len(rows)>1000:frappe.throw('筛查历史超过完整核验范围。')
    output=[]
    for row in rows:
        source=json.loads(row.source_json)
        if digest(source)!=row.source_digest or source.get('encounter')!=case.patient_encounter or source.get('patient')!=case.patient or source.get('company')!=case.company:
            frappe.throw('门诊筛查历史来源摘要不一致。')
        if source.get('department') and not _visible_link('Medical Department',source['department']):continue
        if row.source_vital:
            if not _visible_link('Vital Signs',row.source_vital):continue
            vital=frappe.get_doc('Vital Signs',row.source_vital)
            if (vital.patient,vital.company,vital.encounter)!=(case.patient,case.company,case.patient_encounter):continue
        output.append(dict(actor=row.actor,action=row.action,reason=row.reason,event_time=str(row.event_time),source=source,source_digest=row.source_digest))
    return output

@business_whitelist(methods=['POST'])
def get_case(name):return result(read_case(name))

@business_whitelist(methods=['POST'])
@atomic
def review_case(name,expected_modified,source_digest,decision,reason):
    case=read_case(name,True);version(case,expected_modified)
    if not reviewer() or case.status=='Assigned' or decision not in ('confirm','dismiss'):frappe.throw('仅临床审核医师可复核尚未分派的筛查。',frappe.PermissionError)
    rule,_=rule_for(case.rule);current=inspect(case.patient_encounter,rule)
    if current['source_digest']!=source_digest:frappe.throw('临床来源已变化，请重新复核。',frappe.TimestampMismatchError)
    if decision=='confirm' and (not current['active'] or current['match']['state']!='Matched'):frappe.throw('不再匹配或失效的记录不能确认介入。')
    case.status='Confirmed' if decision=='confirm' else 'Dismissed';case.reviewed_by=frappe.session.user;case.reviewed_at=now_datetime();case.review_note=checked(text,reason,'复核意见',2000);case.review_digest=source_digest
    save(case,'review');log(case,rule,decision,case.review_note,current);frappe.publish_realtime('rehab_outpatient_screening_changed',{},user=case.recipient,after_commit=True);return result(case)

@business_whitelist(methods=['POST'])
@atomic
def assign(name,expected_modified,source_digest,assignments,stage,due_date,remarks,request_id):
    case=read_case(name,True);version(case,expected_modified)
    if not can_assign():frappe.throw('仅康复医生或管理者可分派评估。',frappe.PermissionError)
    rule,_=rule_for(case.rule);current=inspect(case.patient_encounter,rule)
    if case.status!='Confirmed' or case.review_digest!=source_digest or current['source_digest']!=source_digest or not current['active'] or current['match']['state']!='Matched':
        frappe.throw('筛查未复核或临床来源已变化，请重新核对。')
    assigned=assign_assessments(patient=case.patient,company=case.company,care_setting='Outpatient',department=current['source']['department'],stage=stage,due_date=due_date,
        assignments=assignments,remarks=remarks,request_id=request_id,patient_encounter=case.patient_encounter)
    case.status='Assigned';case.tasks_json=canonical([x['name'] for x in assigned['tasks']]);save(case,'assign');log(case,rule,'AssessmentAssigned','按已复核门诊筛查分派评估。',current)
    frappe.publish_realtime('rehab_outpatient_screening_changed',{},user=case.recipient,after_commit=True)
    return result(case)

def projection(company,department,offset,limit,at,rules,unavailable,encounters=None,include_refs=False):
    base=dict(age_min=None,age_max=None,vitals=[]);scope=encounter_scope(base)
    condition="pe.company=%s and pe.encounter_date=%s and (pe.encounter_time is null or pe.encounter_time<=%s) and pe.docstatus!=2 and pe.status in ('Open','Ordered','Completed') and pe.name in ("+scope+")"
    args=[company,str(at.date()),str(at.time())]
    if department:condition+=' and pe.medical_department=%s';args.append(department)
    if encounters is not None:
        if not encounters:return [],False
        condition+=' and pe.name in %s';args.append(tuple(encounters))
    names=frappe.db.sql('select pe.name from `tabPatient Encounter` pe where '+condition+' order by pe.name limit %s offset %s',args+[limit,offset],pluck=True)
    rows=[]
    for name in names:
        source=facts(name,base)
        if not source['current']:continue
        matches=[];sources={(False,()):source};inputs={}
        for rule in rules:
            value=json.loads(rule.content_json);key=(value['age_min'] is not None or value['age_max'] is not None,tuple(r['field'] for r in value['vitals']))
            if key not in sources:sources[key]=facts(name,value)
            item=inspect(name,rule,at,source=sources[key])
            if include_refs:inputs[rule.name]=item['source']
            matches.append(dict(rule=rule.name,title=rule.title,version=rule.version,source_digest=item['source_digest'],risk=value['risk'],region=value['region'],disease_group=value['disease_group'],**item['match']))
        state='Matched' if any(x['state']=='Matched' for x in matches) else 'Unknown' if unavailable or any(x['state']=='Unknown' for x in matches) else 'NotMatched' if matches else 'Unconfigured'
        row=dict(care_setting='Outpatient',encounter=name,patient=source['patient'],patient_name=source['patient_name'],department=source['department'],state=state,matches=matches)
        if include_refs:row['input_snapshots']=inputs;row['source_refs']=dict(encounter=dict(name=name,patient=source['patient'],company=source['company']),vitals=[dict(name=x['vital']['name'],patient=source['patient'],company=source['company'],encounter=name) for x in sources.values() if x.get('vital')])
        rows.append(row)
    return rows,len(names)==limit

@business_whitelist(methods=['POST'])
def radar(company,department=None,page=1):
    from rehab.screening_api import filters
    filters(company,department);page=checked(int,page)
    if not 1<=page<=10000:frappe.throw('页码无效。')
    base=dict(age_min=None,age_max=None,vitals=[])
    if not frappe.has_permission('Patient Encounter','read') or not allowed(base):
        return dict(available=False,rows=[],page=page,has_more=False,as_of=str(now_datetime()),rules=0,unavailable_rules=0,scope='当前账号缺少门诊原始来源权限，不能将空列表理解为没有患者或风险。')
    rules,unavailable=rules_for(company,'Outpatient');at=now_datetime()
    rows,more=projection(company,department,(page-1)*30,31,at,rules,unavailable)
    return dict(available=True,rows=rows[:30],page=page,has_more=more or len(rows)>30,as_of=str(at),rules=len(rules),unavailable_rules=unavailable,scope='当前页授权范围内的当日门诊接诊；未匹配不代表无风险。')


def scan_rule(rule):
    value=json.loads(rule.content_json);scope=encounter_scope(value)
    names=frappe.db.sql("select e.name from `tabPatient Encounter` e where e.company=%s and e.encounter_date=%s and e.docstatus!=2 and e.status in ('Open','Ordered','Completed') and e.name in ("+scope+") and e.name>%s order by e.name limit 30",(rule.company,nowdate(),rule.scan_cursor or ''),pluck=True)
    for name in names:
        current=inspect(name,rule)
        if current['source']['current'] and current['match']['state']=='Matched':screen_encounter(name,rule.name)
    from rehab.screening_api import save as save_rule
    rule.scan_cursor=names[-1] if len(names)==30 else '';save_rule(rule,'transition')
