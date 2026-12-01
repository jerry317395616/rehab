"""Reviewed early rehabilitation screening, inbox, and atomic assessment dispatch."""
from rehab.function_access import business_whitelist, business_functions
import csv
import io
import json
import uuid
from functools import wraps
from datetime import datetime
import frappe
from frappe.exceptions import QueryTimeoutError, QueryDeadlockError
from frappe.utils import now_datetime, today
from rehab.assessment_rules import digest
from rehab.assessment_api import _visible_link, assign_assessments, _read_task, _public_task
from rehab.knowledge_permissions import staff, reviewer
from rehab.permissions import is_manager
from rehab.protocol_api import checked, actor_lock, request_key, version
from rehab.protocol_permissions import fields_allowed, ASSIGNMENT_FIELDS
from rehab.screening_rules import RULE, CASE, EVENT, BATCH, normalize, normalize_screen_batch, canonical, text, evaluate, effective_on, screening_operation
from rehab.screening_sources import facts, allowed, admission_scope
from rehab.screening_permissions import permission
from rehab.screening_cycles import MAX_CYCLES, first_key, next_key, ordered_cases

RFIELDS = ['name','title','company','family','version','status','recipient','created_by','last_edited_by','reviewer','reviewed_by','reviewed_at','review_note','content_digest','modified']
CFIELDS = ['name','rule','patient','company','inpatient_record','recipient','status','source_digest','source_vital','reviewed_by','reviewed_at','review_note','review_digest','batch','modified','creation']


def access():
    if not staff():frappe.throw('当前账号不能访问康复筛查。',frappe.PermissionError)


def can_write():
    return staff() and (is_manager() or reviewer())


def can_assign():
    return staff() and (is_manager() or 'Rehab Physician' in business_functions())


def can_screen():
    return staff() and (is_manager() or bool({'Rehab Physician','Rehab Clinical Reviewer','Rehab Therapist','Rehab Nurse'}.intersection(business_functions())))


def save(doc, action):
    with screening_operation(action):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc


def atomic(fn):
    """Also roll back partial changes when an internal server caller catches errors."""
    @wraps(fn)
    def run(*args,**kwargs):
        point='rehab_screen_'+uuid.uuid4().hex[:16];frappe.db.savepoint(point)
        try:return fn(*args,**kwargs)
        except Exception as error:
            try:frappe.db.rollback(save_point=point)
            except Exception:frappe.db.rollback()
            if isinstance(error,(QueryTimeoutError,QueryDeadlockError)):
                frappe.throw('当前记录正被其他操作处理，本次操作已回滚，请刷新后重试。')
            raise
    return run


def read(dt, name, lock=False):
    access();name=checked(text,name,'编号')
    if lock:frappe.db.sql(f'select name from `tab{dt}` where name=%s for update nowait',(name,))
    doc=frappe.get_doc(dt,name,for_update=lock);doc.check_permission('read')
    if not permission(doc,'read'):frappe.throw('无权读取筛查记录及原始依据。',frappe.PermissionError)
    projected={RULE:set(RFIELDS)|{'content_json'},CASE:set(CFIELDS),EVENT:{'actor','action','reason','event_time','source_digest'}}.get(dt)
    if projected and not fields_allowed(dt,projected-{'name','modified','creation'}):frappe.throw('当前账号不能读取筛查工作台需要的全部记录字段。',frappe.PermissionError)
    return doc


def event(rule,action,reason,case=None,source_digest=None,source=None):
    save(frappe.get_doc(dict(doctype=EVENT,rule=rule.name,screening_case=case.name if case else None,actor=frappe.session.user,
        action=action,reason=reason,event_time=now_datetime(),source_digest=digest(source) if source else source_digest or rule.content_digest,
        source_json=canonical(source) if source else None,source_vital=(source.get('vital') or {}).get('name') if source else None)),'event')


def active(rule, at=None):
    return rule.status=='Published' and effective_on(json.loads(rule.content_json),(at or now_datetime()).date())


def validate_content(content,company):
    value=checked(normalize,content)
    if not _visible_link('Company',company):frappe.throw('无权读取机构。',frappe.PermissionError)
    for name in value['diagnoses']+value.get('excluded_diagnoses',[]):
        if not _visible_link('Diagnosis',name):frappe.throw('无权读取所选诊断，请先核对诊断字典权限。',frappe.PermissionError)
    from rehab.referral_api import clinical_physician
    for route in value.get('department_routes',[]):
        if not _visible_link('Medical Department',route['department']) or not clinical_physician(route['recipient']):
            frappe.throw('临床通知须指定有权读取的实际科室及启用的临床医师账号。')
        if not _visible_link('Company',company,route['recipient']) or not _visible_link('Medical Department',route['department'],route['recipient']) or not allowed(value,route['recipient']):
            frappe.throw('临床通知接收人须具备所选机构、科室及规则原始字段的读取权限。')
    recipient=value['recipient']
    if not staff(recipient) or not _visible_link('Company',company,recipient) or not allowed(value,recipient) or not {'Rehab Physician','Rehab Clinical Reviewer','Rehab Therapist','Rehab Nurse'}.intersection(business_functions(recipient)):
        frappe.throw('收件人须为已启用、可读本机构及所需原始字段的康复医护系统账号。')
    return value


def rule_result(doc):
    return dict(rule={k:doc.get(k) for k in RFIELDS},content=json.loads(doc.content_json),
                can_edit=doc.status=='Draft' and can_write() and (is_manager() or doc.created_by==frappe.session.user),
                can_review=doc.status=='In Review' and doc.reviewer==frappe.session.user and reviewer() and frappe.session.user not in (doc.created_by,doc.last_edited_by),
                can_withdraw=doc.status in ('Published','Scheduled') and can_write(),can_copy=can_write(),active=active(doc))


@business_whitelist()
def get_options(company=None):
    access()
    users=[]
    if company and not _visible_link('Company',company):frappe.throw('无权读取机构。',frappe.PermissionError)
    if company and can_write():
        for user in frappe.get_all('User',filters={'enabled':1,'user_type':'System User'},fields=['name','full_name'],limit_page_length=5000):
            if staff(user.name) and _visible_link('Company',company,user.name):
                user['can_review']=reviewer(user.name);users.append(user)
    return dict(companies=frappe.get_list('Company',fields=['name'],limit_page_length=500),users=users,can_write=can_write(),can_review=reviewer(),can_assign=can_assign(),can_screen=can_screen())


@business_whitelist()
def get_rules(company=None,status=None,page=1):
    access();page=checked(int,page)
    if not 1<=page<=10000:frappe.throw('页码无效。')
    filters={}
    if company:filters['company']=company
    if status:
        if status not in ('Draft','In Review','Scheduled','Published','Superseded','Withdrawn'):frappe.throw('规则状态无效。')
        filters['status']=status
    rows=frappe.get_list(RULE,filters=filters,fields=RFIELDS,order_by='modified desc,name desc',limit_start=(page-1)*20,limit_page_length=21)
    return dict(rules=rows[:20],page=page,has_more=len(rows)>20)


@business_whitelist()
def get_rule(name):return rule_result(read(RULE,name))


@business_whitelist(methods=['POST'])
@atomic
def create_rule(company,content,request_id,copy_from=None):
    access()
    if not can_write():frappe.throw('仅康复管理者或临床审核医师可以维护规则。',frappe.PermissionError)
    actor_lock();value=validate_content(content,company);key=request_key('screening-rule',request_id)
    payload=digest([company,value,copy_from]);old=frappe.db.get_value(RULE,{'request_key':key},['name','request_digest'],as_dict=True)
    if old:
        if old.request_digest!=payload:frappe.throw('请求编号已用于其他规则。')
        return get_rule(old.name)
    family=uuid.uuid4().hex;revision=1
    if copy_from:
        source=read(RULE,copy_from,True)
        if source.company!=company:frappe.throw('规则版本不能跨机构。')
        frappe.db.sql(f'select name from `tab{RULE}` where family=%s and version=1 for update nowait',(source.family,))
        family=source.family
        revision=1+max(frappe.db.sql(f'select version from `tab{RULE}` where family=%s for update',(family,)),default=(0,))[0]
    doc=save(frappe.get_doc(dict(doctype=RULE,title=value['title'],company=company,family=family,version=revision,version_key=digest([company,family,revision]),
        status='Draft',recipient=value['recipient'],content_json=canonical(value),content_digest=digest(value),created_by=frappe.session.user,last_edited_by=frappe.session.user,
        request_key=key,request_digest=payload)),'create')
    event(doc,'Created','建立独立规则草稿。');return rule_result(doc)


@business_whitelist(methods=['POST'])
@atomic
def update_rule(name,expected_modified,content):
    actor_lock();doc=read(RULE,name,True);version(doc,expected_modified)
    if not rule_result(doc)['can_edit']:frappe.throw('当前规则不可编辑。',frappe.PermissionError)
    value=validate_content(content,doc.company);doc.update(dict(title=value['title'],recipient=value['recipient'],content_json=canonical(value),content_digest=digest(value),last_edited_by=frappe.session.user))
    save(doc,'edit');event(doc,'Edited','修改草稿，未发布。');return rule_result(doc)


@business_whitelist(methods=['POST'])
@atomic
def change_rule(name,expected_modified,action,reason,assigned_reviewer=None,confirmed=False):
    from rehab.knowledge_rules import confirmation
    actor_lock();doc=read(RULE,name,True);version(doc,expected_modified);reason=checked(text,reason,'审核说明',2000)
    frappe.db.sql(f'select name from `tab{RULE}` where family=%s and version=1 for update nowait',(doc.family,))
    caps=rule_result(doc)
    if action=='submit' and caps['can_edit']:
        if assigned_reviewer in (doc.created_by,doc.last_edited_by) or not reviewer(assigned_reviewer) or not _visible_link('Company',doc.company,assigned_reviewer):frappe.throw('须指定不同于作者和编辑人的临床审核人。')
        doc.status='In Review';doc.reviewer=assigned_reviewer
    elif action in ('publish','return') and caps['can_review']:
        if action=='publish':
            if not checked(confirmation,confirmed,'临床审核确认'):frappe.throw('须明确确认规则、适用人群和建议已完成院内临床核对。')
            value=validate_content(doc.content_json,doc.company)
            if value['review_due_on']<today():frappe.throw('规则复审日期已过。')
            # Company current-read lock serializes competing publications of the family.
            frappe.db.sql('select name from tabCompany where name=%s for update nowait',(doc.company,))
            scheduled=frappe.db.sql(f'select name from `tab{RULE}` where family=%s and status=%s for update',(doc.family,'Scheduled'),as_dict=True)
            if scheduled:frappe.throw('同系列已有待生效版本，请先撤回或等待其生效。')
            if value.get('valid_from','')>today():
                doc.status='Scheduled';doc.active_key=None
            else:
                supersede_published(doc)
                doc.status='Published';doc.active_key=digest([doc.company,doc.family])
            doc.reviewed_by=frappe.session.user;doc.reviewed_at=now_datetime()
        else:doc.status='Draft';doc.reviewer=None
    elif action=='withdraw' and caps['can_withdraw']:
        doc.status='Withdrawn';doc.active_key=None
    else:frappe.throw('当前账号或状态不允许此规则操作。',frappe.PermissionError)
    doc.review_note=reason;save(doc,'transition');event(doc,action,reason);return rule_result(doc)


def supersede_published(doc):
    for row in frappe.db.sql(f'select name from `tab{RULE}` where family=%s and status=%s for update',(doc.family,'Published'),as_dict=True):
        prior=frappe.get_doc(RULE,row.name,for_update=True)
        prior.status='Superseded';prior.active_key=None;save(prior,'transition');event(prior,'Superseded','同系列新版本生效。')


def activate_scheduled():
    # Future versions never replace the current version before their approved date.
    original=frappe.session.user
    cursor_key='rehab_screening_activation_cursor_v1';cursor=frappe.cache.get_value(cursor_key) or ''
    query=f"select name from `tab{RULE}` where status='Scheduled' and JSON_UNQUOTE(JSON_EXTRACT(content_json,'$.valid_from'))<=%s and JSON_UNQUOTE(JSON_EXTRACT(content_json,'$.review_due_on'))>=%s and name>%s order by name limit 50"
    rows=frappe.db.sql(query,(today(),today(),cursor),as_dict=True)
    if not rows and cursor:rows=frappe.db.sql(query,(today(),today(),''),as_dict=True)
    for row in rows:
        try:
            frappe.set_user('Administrator')
            doc=frappe.get_doc(RULE,row.name,for_update=True)
            frappe.db.sql(f'select name from `tab{RULE}` where family=%s and version=1 for update nowait',(doc.family,))
            frappe.db.sql('select name from tabCompany where name=%s for update nowait',(doc.company,))
            value=validate_content(doc.content_json,doc.company)
            if doc.status!='Scheduled' or not effective_on(value,now_datetime().date()):
                frappe.db.rollback();continue
            supersede_published(doc);doc.status='Published';doc.active_key=digest([doc.company,doc.family]);save(doc,'transition')
            event(doc,'Activated','已审核版本按生效日期启用。');frappe.db.commit()
        except Exception as error:
            frappe.db.rollback();frappe.log_error(title='Rehab scheduled screening rule activation failed',message=type(error).__name__)
        finally:
            frappe.db.rollback();frappe.set_user(original)
            frappe.cache.set_value(cursor_key,row.name,expires_in_sec=86400)


def rules_for(company,care_setting='Inpatient'):
    rows=frappe.get_list(RULE,filters={'company':company,'status':'Published'},fields=['name'],limit_page_length=101)
    if len(rows)>100:frappe.throw('当前机构启用规则超过 100 条，请缩小规则配置后重试。')
    visible=[];unavailable=0
    for row in rows:
        doc=read(RULE,row.name);content=json.loads(doc.content_json)
        if active(doc) and content.get('care_setting','Inpatient')==care_setting:
            if allowed(content):visible.append(doc)
            else:unavailable+=1
    return visible,unavailable


def inspect(admission,doc,at=None,source=None):
    content=json.loads(doc.content_json);source=source if source is not None else facts(admission,content)
    if source['company']!=doc.company:frappe.throw('住院机构与筛查规则机构不一致。')
    match=checked(evaluate,content,source,at or now_datetime())
    if not source['current']:match.update(state='Closed',missing=['当前患者住院关联或状态已变更'])
    return dict(source=source,source_digest=digest(source),match=match,active=active(doc,at))


def recipient_ready(doc,source):
    user=doc.recipient;value=json.loads(doc.content_json)
    links=[('Inpatient Record',source['admission']),('Patient',source['patient']),('Company',source['company']),('Medical Department',source['department'])]
    if source['vital']:links.append(('Vital Signs',source['vital']['name']))
    if not staff(user) or not allowed(value,user) or not {'Rehab Physician','Rehab Clinical Reviewer','Rehab Therapist','Rehab Nurse'}.intersection(business_functions(user)) or any(name and not _visible_link(dt,name,user) for dt,name in links):
        frappe.throw('指定收件人已停用或不能读取本次临床来源，请先由管理者修订规则收件人。')


def projection(company,department,offset,limit,at,rules,unavailable,admissions=None,include_refs=False):
    # Base scope deliberately has no age/vital predicates, so missing evidence is visible.
    base=dict(age_min=None,age_max=None,vitals=[])
    scope=admission_scope(base)
    conditions="si.company=%s and si.docstatus!=2 and si.status in ('Admitted','Discharge Scheduled') and si.name in ("+scope+")"
    values=[company]
    if department:conditions+=' and si.medical_department=%s';values.append(department)
    if admissions is not None:
        if not admissions:return [],False
        conditions+=' and si.name in %s';values.append(tuple(admissions))
    rows=frappe.db.sql('select si.name from `tabInpatient Record` si where '+conditions+' order by si.name limit %s offset %s',values+[limit,offset],as_dict=True)
    results=[]
    for row in rows:
        source=facts(row.name,base)
        if not source['current']:continue
        matches=[];sources={(False,()):source};inputs={}
        for rule in rules:
            value=json.loads(rule.content_json)
            key=(value['age_min'] is not None or value['age_max'] is not None,tuple(r['field'] for r in value['vitals']))
            if key not in sources:sources[key]=facts(row.name,value)
            checked_source=inspect(row.name,rule,at,source=sources[key])
            if include_refs:inputs[rule.name]=checked_source['source']
            matches.append(dict(rule=rule.name,title=rule.title,version=rule.version,source_digest=checked_source['source_digest'],
                                risk=json.loads(rule.content_json)['risk'],region=json.loads(rule.content_json)['region'],disease_group=json.loads(rule.content_json)['disease_group'],**checked_source['match']))
        matched=[m for m in matches if m['state']=='Matched']
        state=('Matched' if matched else 'Unknown' if unavailable or any(m['state']=='Unknown' for m in matches) else 'NotMatched' if matches else 'Unconfigured')
        results.append(dict(admission=row.name,patient=source['patient'],patient_name=source['patient_name'],department=source['department'],
                            state=state,matches=matches,unavailable_rules=unavailable))
        if include_refs:
            results[-1]['input_snapshots']=inputs
            results[-1]['source_refs']=dict(admission=dict(name=row.name,patient=source['patient'],company=source['company']),
                vitals=[dict(name=s['vital']['name'],patient=source['patient'],company=source['company'],inpatient_record=row.name) for s in sources.values() if s.get('vital')])
    return results,len(rows)==limit


def filters(company,department):
    access()
    if not _visible_link('Company',company) or (department and not _visible_link('Medical Department',department)):frappe.throw('无权读取所选机构或科室。',frappe.PermissionError)


def case_chain(rule,admission):
    rows=frappe.get_all(CASE,filters={'rule':rule,'inpatient_record':admission},fields=['name','case_key'],limit_page_length=MAX_CYCLES+1)
    return checked(ordered_cases,rows,rule,admission)


@business_whitelist()
def get_radar(company,department=None,page=1):
    filters(company,department);page=checked(int,page)
    if not 1<=page<=10000:frappe.throw('页码无效。')
    base=dict(age_min=None,age_max=None,vitals=[])
    if not frappe.has_permission('Inpatient Record','read') or not allowed(base):
        return dict(available=False,rows=[],page=page,has_more=False,as_of=str(now_datetime()),rules=0,unavailable_rules=0,scope='当前账号缺少住院原始来源权限，不能将空列表理解为没有患者或风险。',can_assign=False)
    rules,unavailable=rules_for(company);at=now_datetime();rows,more=projection(company,department,(page-1)*30,30,at,rules,unavailable)
    return dict(available=True,rows=rows,page=page,has_more=more,as_of=str(at),rules=len(rules),unavailable_rules=unavailable,scope='当前页的可见在院患者；未匹配不代表低风险。',can_assign=can_assign())


@business_whitelist(methods=['POST'])
def export_ledger(company,department=None):
    filters(company,department)
    if not all(frappe.has_permission(dt,'export') for dt in ('Patient','Inpatient Record')):frappe.throw('导出台账需要患者和住院记录的原生导出权限。',frappe.PermissionError)
    rules,unavailable=rules_for(company);at=now_datetime();rows,more=projection(company,department,0,1001,at,rules,unavailable)
    if more or len(rows)>1000:frappe.throw('导出超过 1000 名患者，请按科室缩小范围。')
    data=io.StringIO(newline='');writer=csv.writer(data);writer.writerow(['筛查时间','患者编号','患者姓名','住院号','科室','筛查状态','规则','规则版本','风险','部位','病种组','规则判断','待核对项'])
    for row in rows:
        for match in row['matches'] or [{}]:
            values=[str(at),row['patient'],row['patient_name'],row['admission'],row['department'],row['state'],match.get('title',''),match.get('version',''),match.get('risk',''),match.get('region',''),match.get('disease_group',''),match.get('state',''),';'.join(match.get('missing',[]))]
            writer.writerow(["'"+str(v) if str(v).lstrip().startswith(('=','+','-','@','\t','\r')) else str(v) for v in values])
    return dict(filename='康复筛查台账-'+str(at.date())+'.csv',content='\ufeff'+data.getvalue(),patients=len(rows),as_of=str(at),unavailable_rules=unavailable)


@business_whitelist(methods=['POST'])
@atomic
def screen_admission(admission,rule):
    access()
    if not can_screen():frappe.throw('仅康复医护或管理者可以手动建立筛查通知；审计账号仅可读取。',frappe.PermissionError)
    doc=read(RULE,rule,True)
    if json.loads(doc.content_json).get('care_setting','Inpatient')!='Inpatient':frappe.throw('门诊规则不能用于住院筛查。')
    if not active(doc):frappe.throw('规则尚未发布、已撤回或需要复审。')
    current=inspect(admission,doc)
    if not current['source']['current'] or current['match']['state']!='Matched':frappe.throw('当前患者未满足本规则，不能建立匹配通知。')
    recipient_ready(doc,current['source'])
    chain=case_chain(doc.name,admission);key=first_key(doc.name,admission)
    if chain:
        case=read(CASE,chain[-1],True)
        # A fresh, still-matching source invalidates an earlier clinical
        # decision. Keep the original snapshot and review event intact.
        if case.status in ('Confirmed','Dismissed') and case.review_digest!=current['source_digest']:
            case.status='New';save(case,'rematch')
            event(doc,'Rematched','临床来源已变化且重新匹配，原复核保留，须再次临床核对。',case,current['source_digest'],current['source'])
        if case.status=='New':
            last=frappe.db.get_value(EVENT,{'screening_case':case.name,'source_json':['is','set']},'source_digest',order_by='creation desc,name desc')
            if last!=current['source_digest']:
                event(doc,'Rematched','临床输入变化后仍匹配，保留本次原始输入。',case,current['source_digest'],current['source'])
        if case.status!='Assigned' or case.review_digest==current['source_digest']:
            from rehab.screening_notice import dispatch
            dispatch(case,doc,current)
            return case_result(case)
        if len(chain)>=MAX_CYCLES:frappe.throw('同次住院的筛查记录超过完整核对范围，请联系管理员。')
        # The completed dispatch stays immutable. A single deterministic
        # successor per case creates a new review cycle without duplicate tasks.
        key=next_key(case.name)
    source=current['source'];case=save(frappe.get_doc(dict(doctype=CASE,rule=doc.name,patient=source['patient'],company=source['company'],
        inpatient_record=admission,recipient=doc.recipient,status='New',source_digest=current['source_digest'],source_vital=(source.get('vital') or {}).get('name'),case_key=key)),'screen')
    action='FollowupMatched' if chain else 'Matched'
    reason='已分派评估后来源变化并重新匹配，须再次临床核对；原评估保留。' if chain else '来源匹配，已进入指定医护的站内筛查收件箱。'
    event(doc,action,reason,case,current['source_digest'],current['source'])
    from rehab.screening_notice import dispatch
    dispatch(case,doc,current);return case_result(case)


@business_whitelist(methods=['POST'])
@atomic
def screen_batch(items):
    access()
    if not can_screen():frappe.throw('仅康复医护或管理者可以建立筛查通知。',frappe.PermissionError)
    selected=checked(normalize_screen_batch,items);actor_lock();cases=[]
    for item in selected:
        result=screen_admission(item['admission'],item['rule'])
        if result['current']['source_digest']!=item['source_digest']:
            frappe.throw('临床来源已变化，整批未处理，请刷新后重新选择。',frappe.TimestampMismatchError)
        cases.append(dict(name=result['case']['name'],status=result['case']['status']))
    return dict(cases=cases,count=len(cases))


def case_result(case):
    doc=read(RULE,case.rule);current=inspect(case.inpatient_record,doc)
    chain=case_chain(case.rule,case.inpatient_record)
    if case.name not in chain:frappe.throw('筛查记录关联不完整，请联系管理员核对。')
    index=chain.index(case.name);previous=chain[index-1] if index else None
    if previous and not _visible_link(CASE,previous):previous=None
    from rehab.screening_notice import counts
    department_notices=counts(case)
    return dict(department_notices=department_notices,case={k:case.get(k) for k in CFIELDS},rule={k:doc.get(k) for k in RFIELDS},content=json.loads(doc.content_json),current=current,
                previous_case=previous,
                review_stale=case.review_digest!=current['source_digest'],can_review=reviewer() and case.status!='Assigned',
                can_assign=can_assign() and case.status=='Confirmed' and case.review_digest==current['source_digest'] and current['active'] and current['match']['state']=='Matched')


@business_whitelist()
def get_case(name):return case_result(read(CASE,name))


@business_whitelist()
def get_inbox(company=None,status=None,mine=1,page=1):
    access();page=checked(int,page)
    if not 1<=page<=10000:frappe.throw('页码无效。')
    fs={}
    if company:fs['company']=company
    if str(mine) in ('1','true','True'):fs['recipient']=frappe.session.user
    if status:
        if status not in ('New','Confirmed','Dismissed','Assigned'):frappe.throw('筛查状态无效。')
        fs['status']=status
    rows=frappe.get_list(CASE,filters=fs,fields=CFIELDS,order_by='creation desc,name desc',limit_start=(page-1)*20,limit_page_length=21)
    return dict(cases=rows[:20],page=page,has_more=len(rows)>20)


@business_whitelist(methods=['POST'])
def get_my_attention():
    """Pending screening notices, subject to the current native source scope."""
    access()
    if not frappe.has_permission(CASE,'read') or not fields_allowed(CASE,{'recipient','status'}):
        frappe.throw('当前账号不能读取筛查通知字段。',frappe.PermissionError)
    # case_query builds a bounded permission expression from all rules. Refuse
    # an incomplete scope rather than reporting an apparently complete count.
    if frappe.db.count(RULE)>10000:
        frappe.throw('筛查规则超过通知入口的完整权限核对范围，请进入筛查工作台。')
    rows=frappe.get_list(CASE,filters={'recipient':frappe.session.user,'status':'New'},
        fields=['name','creation'],order_by='creation desc,name desc',limit_page_length=1001)
    if len(rows)>1000:
        frappe.throw('待复核筛查通知超过入口的完整统计范围，请进入筛查工作台。')
    visible=[]
    for row in rows:
        doc=frappe.get_doc(CASE,row.name)
        if frappe.has_permission(CASE,'read',doc=doc) and permission(doc,'read'):
            visible.append(dict(name=doc.name,creation=str(doc.creation)))
    return dict(cases=visible[:12],count=len(visible),has_more=len(visible)>12,
                as_of=str(now_datetime()),external_delivery_proven=False)


@business_whitelist(methods=['POST'])
@atomic
def review_case(name,expected_modified,source_digest,decision,reason):
    actor_lock();case=read(CASE,name,True);version(case,expected_modified)
    if not reviewer() or case.status=='Assigned' or decision not in ('confirm','dismiss'):frappe.throw('仅临床审核医师可复核尚未分派的筛查记录。',frappe.PermissionError)
    current=case_result(case)['current']
    if current['source_digest']!=source_digest:frappe.throw('临床来源已变化，请刷新后重新复核。',frappe.TimestampMismatchError)
    if decision=='confirm' and (not current['active'] or current['match']['state']!='Matched'):frappe.throw('已关闭住院、已失效规则或不再匹配的病例不能确认介入。')
    case.status='Confirmed' if decision=='confirm' else 'Dismissed';case.reviewed_by=frappe.session.user;case.reviewed_at=now_datetime();case.review_note=checked(text,reason,'复核意见',2000);case.review_digest=source_digest
    save(case,'review');event(read(RULE,case.rule),decision,case.review_note,case,source_digest,current['source']);return case_result(case)


@business_whitelist(methods=['POST'])
@atomic
def assign_batch(cases,assignments,stage,due_date,remarks,request_id):
    access()
    if not can_assign():frappe.throw('仅康复管理者或医生可以分派评估。',frappe.PermissionError)
    if isinstance(cases,str):cases=checked(json.loads,cases)
    if not isinstance(cases,list) or not 1<=len(cases)<=20 or any(not isinstance(x,dict) or set(x)!={'name','modified','source_digest'} for x in cases):frappe.throw('每批须选择 1 至 20 份筛查记录并核对版本。')
    if len({x['name'] for x in cases})!=len(cases):frappe.throw('筛查记录不能重复。')
    if isinstance(assignments,str):assignments=checked(json.loads,assignments)
    actor_lock();key=request_key('screening-batch',request_id);payload=digest([cases,assignments,stage,due_date,remarks])
    old=frappe.db.sql(f'select name,request_digest from `tab{BATCH}` where request_key=%s for update',(key,),as_dict=True)
    if old:
        if old[0].request_digest!=payload:frappe.throw('请求编号已用于不同分派内容。')
        return get_batch(old[0].name)
    prepared=[];patients=set()
    for row in sorted(cases,key=lambda x:x['name']):
        case=read(CASE,row['name'],True);version(case,row['modified']);read(RULE,case.rule,True);data=case_result(case)
        if not data['can_assign'] or data['current']['source_digest']!=row['source_digest']:frappe.throw('筛查未复核、临床来源已变化或已分派，请刷新核对。')
        if case.patient in patients:frappe.throw('同一批次每位患者只能选择一份筛查记录，避免重复派工。')
        patients.add(case.patient);prepared.append((case,data))
    batch=save(frappe.get_doc(dict(doctype=BATCH,actor=frappe.session.user,status='Building',cases_json=canonical(sorted(x['name'] for x in cases)),tasks_json='[]',request_key=key,request_digest=payload)),'batch')
    tasks=[]
    for case,data in prepared:
        source=data['current']['source']
        result=assign_assessments(patient=case.patient,company=case.company,care_setting='Inpatient',department=source['department'],stage=stage,due_date=due_date,
            assignments=assignments,remarks=remarks,request_id=digest([key,case.name]),inpatient_record=case.inpatient_record)
        tasks.extend(t['name'] for t in result['tasks']);case.status='Assigned';case.batch=batch.name;save(case,'assign')
        event(read(RULE,case.rule),'AssessmentAssigned','根据已复核筛查分派实际评估任务；未生成治疗或费用。',case,data['current']['source_digest'],data['current']['source'])
    batch.status='Applied';batch.tasks_json=canonical(tasks);save(batch,'batch')
    return get_batch(batch.name)


@business_whitelist()
def get_batch(name):
    doc=read(BATCH,name)
    return dict(name=doc.name,actor=doc.actor,cases=json.loads(doc.cases_json),tasks=[_public_task(_read_task(n)) for n in json.loads(doc.tasks_json)])


@business_whitelist()
def get_events(rule=None,screening_case=None):
    access()
    if screening_case:doc=read(CASE,screening_case);rule=doc.rule
    read(RULE,rule);fs={'rule':rule}
    if screening_case:fs['screening_case']=screening_case
    if not fields_allowed(EVENT,{'actor','action','reason','event_time','source_digest'}):frappe.throw('无权读取事件字段。',frappe.PermissionError)
    rows=frappe.get_list(EVENT,filters=fs,fields=['name','actor','action','reason','event_time','source_digest'],order_by='creation desc',limit_page_length=100)
    for row in rows:row['has_snapshot']=bool(frappe.db.get_value(EVENT,row.name,'source_json'))
    return rows


@business_whitelist()
def get_event(name):
    doc=read(EVENT,name)
    if not doc.source_json:frappe.throw('本事件没有冻结临床输入；历史摘要不能还原为输入快照。')
    source=json.loads(doc.source_json)
    if digest(source)!=doc.source_digest:frappe.throw('冻结输入摘要校验不一致。')
    return dict(name=doc.name,actor=doc.actor,event_time=doc.event_time,action=doc.action,source_digest=doc.source_digest,source=source)


def tick():
    """Bounded internal inbox scan; no email, WeChat, clinical writes or grants."""
    activate_scheduled()
    original=frappe.session.user
    cursor_key='rehab_screening_rule_cursor_v1';cursor=frappe.cache.get_value(cursor_key) or ''
    query=f"select sr.name,sr.recipient from `tab{RULE}` sr inner join tabUser su on su.name=sr.recipient and su.enabled=1 and su.user_type='System User' where sr.status='Published' and JSON_EXTRACT(sr.content_json,'$.automatic')=true and JSON_UNQUOTE(JSON_EXTRACT(sr.content_json,'$.review_due_on'))>=%s and sr.name>%s order by sr.name limit 10"
    rows=frappe.db.sql(query,(today(),cursor),as_dict=True)
    if not rows and cursor:rows=frappe.db.sql(query,(today(),''),as_dict=True)
    for row in rows:
        try:
            frappe.set_user(row.recipient)
            doc=read(RULE,row.name,True);value=json.loads(doc.content_json)
            if not active(doc) or not value['automatic']:continue
            if value.get('care_setting','Inpatient')=='Outpatient':
                from rehab.screening_outpatient_api import scan_rule
                scan_rule(doc);frappe.db.commit();continue
            scope=admission_scope(value)
            candidates=frappe.db.sql("select name from `tabInpatient Record` where name in ("+scope+") and company=%s and status in ('Admitted','Discharge Scheduled') and docstatus!=2 and name>%s order by name limit 30",(doc.company,doc.scan_cursor or ''),as_dict=True)
            for candidate in candidates:
                current=inspect(candidate.name,doc)
                if current['source']['current'] and current['match']['state']=='Matched':screen_admission(candidate.name,doc.name)
            doc.scan_cursor=candidates[-1].name if len(candidates)==30 else ''
            save(doc,'transition');frappe.db.commit()
        except Exception as error:
            frappe.db.rollback()
            # SDK exceptions and clinical values never enter diagnostics.
            frappe.log_error(title='Rehab screening scan failed',message=type(error).__name__)
        finally:
            frappe.db.rollback();frappe.set_user(original)
            # A revoked recipient/source must not permanently starve later rules.
            frappe.cache.set_value(cursor_key,row.name,expires_in_sec=86400)
