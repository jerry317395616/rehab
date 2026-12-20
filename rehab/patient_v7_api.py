"""V7 patient workspace: reuse clinical sources, never copy or rebind history."""
from rehab.function_access import business_whitelist
import csv
import io
import json
from uuid import uuid4
import frappe
from frappe.utils import getdate, get_datetime, nowdate, now_datetime, get_system_timezone
from rehab import patient_center_api as P
from rehab import patient_episode_api as E
from rehab import treatment_hold_api as H
from rehab import referral_api as R
from rehab import screening_api as S
from rehab import screening_outpatient_api as O
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.protocol_api import actor_lock, checked, version
from rehab.patient_portal_rules import canonical
from rehab.patient_v7_policy import identifier, mapping, request_id, pause_scope
from rehab.patient_v7_models import controlled

OPERATION = 'Rehab Patient Operation'
MENUS = {'01': '患者列表', '02': '全景档案', '03': '疗程管理', '04': '风险筛查', '05': '临床转介'}


def ident(value, label='业务编号', optional=False): return checked(identifier, value, label, optional)


def serial(value):return json.loads(frappe.as_json(value))


def live_roles(user=None):
    from rehab.function_access import individual_functions
    roles=set(frappe.get_all('Has Role',filters={'parent':user or frappe.session.user,'parenttype':'User'},pluck='role'))
    if roles:
        roles -= set(frappe.get_all('Role',filters={'name':['in',list(roles)],'disabled':1},pluck='name'))
    return roles | individual_functions(user or frappe.session.user)


def guard(menu='01'):
    user = frappe.session.user
    if user == 'Guest': frappe.throw('请先使用医院账号登录。', frappe.AuthenticationError)
    if not R.enabled(user): frappe.throw('当前医院账号已停用或不是工作人员账号。', frappe.PermissionError)
    roles=live_roles()
    clinical_roles={'Rehab Manager','Rehab Physician','Rehab Clinical Reviewer','Rehab Therapist','Rehab Nurse','Rehab Auditor'}
    if user!='Administrator' and not ((clinical_roles|({'Physician'} if menu=='05' else set()))&roles):
        frappe.throw('当前实际岗位没有患者中心授权。',frappe.PermissionError)
    if menu == '05' and (R.clinical_physician() or R.rehab_clinician()): return
    P.access()


def quietly(fn, default=None):
    messages = list(getattr(frappe.local, 'message_log', []) or [])
    try: return fn()
    except frappe.PermissionError: return default
    finally: frappe.local.message_log = messages


def has_app_permission():
    from rehab.permissions import has_app_permission as original
    return original() or bool(R.enabled(frappe.session.user) and R.clinical_physician())


@business_whitelist(allow_guest=True, methods=['GET'])
def bootstrap():
    from rehab.admin_api import bootstrap as admin_bootstrap
    result = admin_bootstrap()
    clinical = bool(quietly(lambda: (guard('01'), P.allowed('Patient', {'patient_name'}))[1], False))
    referral = bool(quietly(lambda: (guard('05'), R.clinical_physician() or R.rehab_clinician())[1], False))
    result['capabilities']['patient_modules'] = list(MENUS) if clinical else ['05'] if referral else []
    result['version'] = 'v7-patient-20261105'
    result['date'] = nowdate(); result['timezone'] = get_system_timezone()
    return result


def options_for(dt, fields, filters=None, limit=1000):
    if not P.allowed(dt, set(fields)): return []
    rows = frappe.get_list(dt, fields=['name', *fields], filters=filters or {}, limit_page_length=limit+1, order_by='name')
    if len(rows) > limit: frappe.throw('可见目录超过完整核对范围，请进一步限定查询。')
    return rows


@business_whitelist(methods=['POST'])
def options():
    guard('05')
    return dict(companies=options_for('Company', []), departments=options_for('Medical Department', ['department']),
                teams=options_for('Rehab Therapy Team', ['team_name', 'company', 'department', 'enabled'], {'enabled': 1}),
                date=nowdate(), now=str(now_datetime()), timezone=get_system_timezone(),can_assign=frappe.session.user=='Administrator' or bool(live_roles()&{'Rehab Manager','Rehab Physician'}),referral_caps=dict(can_submit=R.clinical_physician(),can_receive=R.rehab_clinician()))


@business_whitelist(methods=['POST'])
def visits(patient):
    guard('05');person=P.patient_doc(ident(patient));rows,selected=P.encounter_context(person,'current')
    return dict(patient=dict(name=person.name,patient_name=person.patient_name),visits=rows,selected=selected)


@business_whitelist(methods=['POST'])
def preferences(mode='current'):
    guard()
    from rehab import patient_list_api as L
    result=L.get_preferences(mode);defaults=L._load_default('rehab_patient_v7_defaults')
    selected=defaults.get(mode) if isinstance(defaults,dict) else None
    result['default_view']=selected if selected in result['views'] else None
    return result


@business_whitelist(methods=['POST'])
@S.atomic
def save_view(name, values, mode='current', column_ids=None, make_default=False):
    guard()
    from rehab import patient_list_api as L
    actor_lock();original=L._load_default(L.ACTIVE_PREFERENCE)
    L.save_view(name,values,mode,column_ids)
    defaults=L._load_default('rehab_patient_v7_defaults')
    if make_default in (True,1,'1'):
        defaults[mode]=name;L._save_default('rehab_patient_v7_defaults',defaults)
    else:L._save_default(L.ACTIVE_PREFERENCE,original)
    return preferences(mode)


@business_whitelist(methods=['POST'])
def lookup(kind, search='', patient='', encounter=''):
    guard('05'); search = P._text(search, '检索词', 80)
    if kind == 'patients':
        if not P.allowed('Patient', {'patient_name'}): frappe.throw('未获患者身份读取权限。', frappe.PermissionError)
        return [dict(value=r.name, label=r.patient_name+' · '+r.name) for r in frappe.get_list('Patient',
            fields=['name', 'patient_name'], or_filters=[['name', 'like', P.literal(search)], ['patient_name', 'like', P.literal(search)]], limit_page_length=30)]
    if kind not in ('clinicians', 'physicians'): frappe.throw('人员目录类型无效。')
    patient = ident(patient, '患者'); encounter = ident(encounter, '就诊')
    R.visit(patient, encounter)
    rows = frappe.get_all('User', filters={'enabled': 1, 'user_type': 'System User'},
        or_filters=[['full_name', 'like', P.literal(search)], ['name', 'like', P.literal(search)]],
        fields=['name', 'full_name'], limit_page_length=1001)
    if len(rows) > 1000: frappe.throw('请填写更具体的工作人员姓名。')
    result = []
    for row in rows:
        if not (R.clinical_physician(row.name) if kind == 'physicians' else R.rehab_clinician(row.name)): continue
        if not quietly(lambda: R.visit(patient, encounter, row.name)): continue
        result.append(dict(value=row.name, label=row.full_name or '未登记姓名'))
        if len(result) == 30: break
    return result


def labels(row):
    for key in ('assigned_to', 'opened_by', 'closed_by', 'paused_by', 'resumed_by', 'therapist', 'requester',
                'recipient', 'feedback_recipient', 'reviewed_by', 'responsible', 'responsible_physician', 'actor'):
        if row.get(key): row[key+'_name'] = frappe.db.get_value('User', row[key], 'full_name') or '未登记姓名'
    if row.get('responsible_team'):
        row['responsible_team_name'] = frappe.db.get_value('Rehab Therapy Team', row['responsible_team'], 'team_name') or row['responsible_team']
    return row


def task_summary(row):
    return labels({k:row.get(k) for k in ('name','patient','company','assessment_template','stage','status','assigned_to','assigned_role','modified','template_digest')})


@business_whitelist(methods=['POST'])
def patients(mode='current', values=None, page=1):
    guard()
    from rehab.patient_list_api import get_list
    result = get_list(mode, values, page)
    for row in result['rows']:
        row['patient'] = row['name']
        from rehab.patient_list_clinical import summary
        row.update(summary(row['name'],row.get('encounter')))
        key = row.get('encounter_key')
        row['episodes'] = E.list_episodes(row['name'], key)['episodes'] if key else []
        for episode in row['episodes']: labels(episode)
        row['current_episode'] = next((e for e in row['episodes'] if e['status']=='Active'), None)
    return result


def context(patient, encounter='current', episode=None):
    person = P.patient_doc(ident(patient, '患者'))
    visits, selected, process = P.episode_context(person, ident(encounter, '就诊'), episode)
    return person, visits, selected, process


def record_rows(patient, encounter, section, episode=None, page=1):
    return P.get_records(patient, section, encounter, page, episode)


@business_whitelist(methods=['POST'])
def archive(patient, encounter='current', episode=None, tab='overview', page=1):
    guard('02'); person, visits, selected, process = context(patient, encounter, episode)
    workspace = P.get_workspace(patient, encounter, episode)
    workspace['capabilities']=dict(can_stop=frappe.session.user=='Administrator' or bool(live_roles()&{'Rehab Physician','Rehab Clinical Reviewer'} and H.can_stop()),can_manage=frappe.session.user=='Administrator' or bool(live_roles() & {'Rehab Manager','Rehab Physician','Rehab Clinical Reviewer'}))
    for row in workspace['todo'] + workspace['recent']: labels(row)
    if workspace.get('episode'): labels(workspace['episode'])
    workspace['episodes'] = E.list_episodes(patient, selected['key'] if selected else 'all')['episodes']
    for row in workspace['episodes']: labels(row)
    workspace['historical'] = bool(selected and selected['kind']=='Inpatient Record' and selected.get('status')=='Discharged')
    profile=P.get_profile(patient);names={'identity':'基本身份','contact':'联系信息','clinical':'临床基本资料'}
    fields={'patient_name':'姓名','sex':'性别','dob':'出生日期','blood_group':'血型','status':'档案状态','mobile':'手机','phone':'联系电话','email':'电子邮箱',
        'allergies':'过敏信息','medical_history':'既往史','surgical_history':'手术史','medication':'用药信息'}
    profile['groups']=[dict(title=names[key],fields=[dict(fieldname=k,label=fields[k],value=v) for k,v in values.items()]) for key,values in profile['groups'].items()]
    workspace['profile'] = profile
    if not selected:
        return dict(patient=workspace['patient'],identity=workspace.get('identity'),encounters=visits,encounter=None,encounter_key='all',
            episode=None,episodes=[],profile=profile,historical=False,context_required=True,capabilities=dict(can_manage=False,can_stop=False))
    if tab == 'overview':
        workspace['orders'] = record_rows(patient, encounter, 'orders', episode)
        workspace['plans'] = record_rows(patient, encounter, 'plans', episode)
    elif tab == 'risks':
        from rehab.patient_risk_api import get_risk
        workspace['risk'] = get_risk(patient, encounter, episode, page)
    elif tab == 'reports':
        workspace['reports'] = record_rows(patient, encounter, 'assessments', episode, page)
    elif tab == 'orders':
        from rehab.patient_history_api import get_financial_history
        workspace['orders'] = record_rows(patient, encounter, 'orders', episode, page)
        workspace['treatments'] = record_rows(patient, encounter, 'treatments', episode, page)
        workspace['financial'] = get_financial_history(patient, encounter, page, episode)
    elif tab == 'documents':
        from rehab.patient_history_api import get_signature_history, get_order_signatures
        workspace['signatures'] = get_signature_history(patient, encounter, page, episode)
        workspace['order_signatures'] = get_order_signatures(patient, encounter, page, episode)
    elif tab == 'aftercare':
        from rehab.patient_home_api import list_plans
        workspace['followups'] = record_rows(patient, encounter, 'followups', episode, page)
        workspace['home'] = list_plans(patient, encounter, page)
    elif tab == 'timeline': workspace['timeline'] = P.get_timeline(patient, encounter, page, episode)
    elif tab == 'notes':
        from rehab.case_note_api import get_notes
        workspace['notes']=get_notes(patient,encounter,page,episode)
        for row in workspace['notes']['rows']:row['author_name']=frappe.db.get_value('User',row['author'],'full_name') or '未登记姓名'
    else: frappe.throw('档案分区无效。')
    return workspace


@business_whitelist(methods=['POST'])
def assessment_history(name,episode=None):
    guard('02')
    from rehab.assessment_history_api import get_history
    result=get_history(ident(name), scope='episode', detail='summary', version='all')
    if episode:
        doc,person,visit=E.read_episode(ident(episode));sources=E.selected_sources(doc.name,person.name,visit['key'])
        allowed=set(sources['sources'].get('assessments',[]))
        if name not in allowed:frappe.throw('评估不属于当前明确关联疗程。',frappe.PermissionError)
        for group in result['groups']:group['records']=[r for r in group['records'] if r['name'] in allowed]
    return result


@business_whitelist(methods=['POST'])
def episodes(patient, encounter='all'):
    guard('03'); result = E.list_episodes(ident(patient), ident(encounter))
    for row in result['episodes']: labels(row)
    return result


@business_whitelist(methods=['POST'])
def episode_detail(name):
    guard('03'); result = E.get_episode(ident(name)); labels(result['episode'])
    for row in result['links']: labels(row)
    result['history'] = E.get_history(name)['rows']
    result['closure']=latest_extra(name,'episode_close')
    for row in result['history']: labels(row)
    doc = result['episode']
    result['holds'] = H.list_holds(doc['patient'], doc['encounter_key'])
    for row in result['holds']['rows']: labels(row)
    doc,person,visit=E.read_episode(name);resolved=E.selected_sources(name,person.name,visit['key'])
    assessments,accessible=P.rows_for(person,visit,'assessments',limit=1001,view=True,episode=resolved)
    result['progress']=dict(initial=any(r.stage=='Initial' and r.status=='Completed' and r.docstatus==1 for r in assessments),
        final=any(r.stage=='Final' and r.status=='Completed' and r.docstatus==1 for r in assessments),
        completed=P.count_for(person,visit,'treatments',{'status':'Completed'},view=True,episode=resolved))
    return result


@business_whitelist(methods=['POST'])
def episode_sources(name, section, page=1):
    guard('03'); return E.list_candidates(ident(name), ident(section), 'visit', page)


@business_whitelist(methods=['POST'])
def episode_assignment_preview(name,assignments,due_date):
    guard('03');doc,person,visit=E.read_episode(ident(name))
    if doc.status!='Active':frappe.throw('已结束疗程不能分派新的初期评估。')
    result=assignment_plan(person.name,visit['key'],frappe.parse_json(assignments),'Initial',due_date)
    result['episode_modified']=str(doc.modified)
    result['token']=digest([result['token'],doc.name,str(doc.modified)])
    return result


@business_whitelist(methods=['POST'])
def episode_consent_sources(name):
    guard('03');from rehab import consent_api as C
    doc,person,visit=E.read_episode(ident(name));linked=E.selected_sources(doc.name,person.name,visit['key'])['sources'];rows=[]
    for section in ('assessments','orders'):
        for source_name in linked.get(section,[]):
            source,_=E.source(section,source_name)
            if section=='assessments' and (source.status!='Completed' or source.docstatus!=1):continue
            if section=='orders' and source.status not in ('Awaiting Signature','Authorized'):continue
            try:
                actual,_=C.source(source.doctype,source.name,frappe.session.user)
                if C.can_issue(source.doctype,actual):rows.append(dict(name=actual.name,doctype=actual.doctype,label='归档评估报告' if section=='assessments' else '已审核医嘱'))
            except (frappe.PermissionError,frappe.ValidationError):frappe.clear_messages()
    return dict(rows=rows,notice='签署文书必须引用本疗程已明确关联、符合原文书流程条件的来源；尚无来源时先完成初评或医嘱审核。')


@business_whitelist(methods=['POST'])
def close_preview(name):
    guard('03'); doc, person, visit = E.read_episode(ident(name))
    result = dict(episode=labels(E.public(doc, E.PUBLIC_EPISODE)), checks=[], can_close=False)
    if doc.status != 'Active': return result
    def check(item, good, failure):
        result['checks'].append(dict(item=item, state='通过' if good else failure, blocking=not good))
    names=frappe.get_all(E.LINK, filters={'episode':doc.name,'status':['in',['Pending','Active']]},pluck='name',limit_page_length=1001)
    if len(names)>1000:frappe.throw('来源关联超过完整核对范围。')
    final=False;summary=False;completed=False;versions=[]
    for name in names:
        link,_,current=E.read_link(name,doc,allow_stale=True)
        check('来源 '+link.name,link.status=='Active' and current,'存在待复核或已变化来源')
        if not current:continue
        source,_=E.source(link.section,link.source_name);versions.append([source.name,str(source.modified)])
        if link.section=='assessments':
            final=final or (source.stage=='Final' and source.status=='Completed' and source.docstatus==1)
            check('评估任务 '+source.name,source.status not in ('Assigned','In Progress'),'仍有未完成评估')
        elif link.section=='cases':summary=summary or (source.kind=='Summary' and source.status=='Archived')
        elif link.section=='orders':
            pending=frappe.db.exists('Rehab Treatment Task',{'rehab_order':source.name,'status':['in',['Scheduled','Accepted']]})
            nursing=frappe.db.exists('Rehab Nursing Task',{'rehab_order':source.name,'status':['in',['Assigned','Verified','Mismatch']]})
            done=frappe.db.count('Rehab Treatment Task',{'rehab_order':source.name,'status':'Completed'});completed=completed or bool(done)
            check('治疗与护理 '+source.name,not pending and not nursing,'仍有未完成治疗或护理任务')
            check('医嘱 '+source.name, E.order_closeable(source,done,nowdate()) or H.order_stopped(source),'医嘱仍允许继续治疗，须先按医嘱流程结束')
            check('暂停范围 '+source.name, not any(h.status=='Active' for h in H.active_for(source)),'仍有未解除的暂停')
    if completed:
        check('末期评估',final,'须关联已归档末期评估')
        check('康复小结',summary,'须关联已归档康复小结')
    result['can_close']=bool((frappe.session.user=='Administrator' or live_roles()&{'Rehab Manager','Rehab Physician','Rehab Clinical Reviewer'}) and E.manage() and not any(c['blocking'] for c in result['checks']))
    result['token'] = digest([doc.name, str(doc.modified), result['checks'],versions])
    result['notice'] = '费用、签署回执与随访继续按原业务责任独立处理，结束疗程不会删除历史。'
    return result


def hold_candidates(patient, encounter):
    result = H.candidates(patient, encounter)
    for row in result['tasks']: labels(row)
    return result


@business_whitelist(methods=['POST'])
def hold_options(patient, encounter):
    guard('03'); return hold_candidates(ident(patient), ident(encounter))


@business_whitelist(methods=['POST'])
def hold_list(patient,encounter):
    guard('03');result=H.list_holds(ident(patient),ident(encounter))
    result['replans']=[];seen=set()
    from rehab import scheduling_api as schedule
    for row in result['rows']:
        labels(row)
        if row['status']!='Resumed':continue
        event=latest_extra(row['name'],'resume') or {}
        for original in event.get('preview',{}).get('affected',[]):
            if original['name'] in seen or not original.get('resource_check','').startswith('需重新排程'):continue
            task=quietly(lambda:schedule._read(original['name']))
            if not task or task.status not in ('Scheduled','Accepted') or task.patient!=patient:continue
            # A real changed/cancelled arrangement resolves the pending work.
            # Editing a note or merely claiming the task does not resolve it.
            if (str(task.starts_at),str(task.ends_at),task.assigned_to)!=(original['starts_at'],original['ends_at'],original['assigned_to']):continue
            seen.add(task.name);result['replans'].append(dict(original,hold=row['name'],queue_state='待重新排程 / 临床复核',original_status=task.status))
    return result


@business_whitelist(methods=['POST'])
def hold_preview(patient, encounter, values, name=None):
    guard('03'); values = checked(mapping, frappe.parse_json(values))
    person, visit = H._visit(ident(patient), ident(encounter))
    if name:
        hold = frappe.get_doc(H.HOLD, ident(name))
        if hold.patient != person.name or hold.encounter_key != visit['key'] or not H._can_show(hold): H._deny()
        probe = {**hold.as_dict(), 'status': 'Active'}
    else:
        from rehab.patient_v7_policy import period
        checked(pause_scope,values)
        if visit['kind']=='Inpatient Record' and visit.get('status')=='Discharged':frappe.throw('已出院就诊不能新增在治暂停，未结事项须按历史结案流程核对。')
        order=H._order(values['rehab_order'],person,visit) if values.get('rehab_order') else None
        if values.get('treatment_task'):
            if not order:frappe.throw('单次任务必须选择对应的原医嘱。')
            H._task(values['treatment_task'],order)
        if order and values.get('therapy_type') and order.therapy_type!=values['therapy_type']:frappe.throw('限定项目与原医嘱不一致。')
        start, end = checked(period, values.get('scope_starts_at'), values.get('scope_ends_at'))
        probe = dict(patient=person.name, company=visit['company'], encounter_key=visit['key'], status='Active',
            paused_at=now_datetime(), scope_starts_at=start, scope_ends_at=end,
            rehab_order=values.get('rehab_order'), treatment_task=values.get('treatment_task'),
            therapy_type=values.get('therapy_type'), therapist=values.get('therapist'))
    from rehab.treatment_hold_rules import applies, covers_time
    candidates = hold_candidates(patient, encounter); affected = []; continuing = []
    orders = {r['name']: r for r in candidates['orders']}
    for task in candidates['tasks']:
        order = orders.get(task['rehab_order'])
        if not order: continue
        subject = dict(patient=person.name, company=visit['company'], name=order['name'],
                       inpatient_record=visit['name'] if visit['kind']=='Inpatient Record' else None,
                       patient_encounter=visit['name'] if visit['kind']=='Patient Encounter' else None,
                       care_setting='Inpatient' if visit['kind']=='Inpatient Record' else 'Outpatient', therapy_type=order['therapy_type'])
        target = applies(probe, subject, task['assigned_to'], task['name']) and covers_time(probe, task['starts_at'], task['ends_at'])
        row = dict(task)
        row['order_check'] = '须重新核验'
        row['resource_check'] = '待重新排程' if get_datetime(task['ends_at']) <= now_datetime() else '恢复后由排程重新核验'
        if name and target:
            from rehab import scheduling_api as schedule
            try:
                current=schedule._read(task['name']);source=schedule._order(task['rehab_order'],planning=True)
                row['order_check']='当前医嘱条件通过'
                schedule._slot(source,current.assigned_to,current.starts_at,current.ends_at,current.room,current.equipment,
                    exclude=current.name,lock=False,therapy_team=current.get('therapy_team'),native_appointment=current.get('native_appointment'),preview_released_hold=hold.name)
                row['resource_check']='当前资源核验通过，排程提交时再次核验'
            except (frappe.ValidationError,frappe.PermissionError) as error:
                row['resource_check']='需重新排程 / 复核：'+str(error);frappe.clear_messages()
        (affected if target else continuing).append(row)
    orders_version=[]
    for row in candidates['orders']:
        current=H._order(row['name'],person,visit);orders_version.append([current.name,str(current.modified)])
    token = digest([person.name, visit['key'], values, name, [(r['name'], str(r.get('modified'))) for r in candidates['tasks']],orders_version])
    return dict(affected=affected, continuing=continuing, token=token, hold=labels(H._public(hold)) if name else None,
        notice='仅影响所列范围；恢复不自动占用原资源或开始执行，过期时段和冲突须重新安排。')


def case_api(kind):
    if kind not in ('inpatient', 'outpatient'): frappe.throw('筛查来源类型无效。')
    return S if kind == 'inpatient' else O


def case_read(kind, name): return case_api(kind).get_case(ident(name))


@business_whitelist(methods=['POST'])
def screening_evidence(kind, name):
    guard('04'); value = case_read(kind, name)
    labels(value['case']); value['kind'] = kind
    extra = latest_extra(name, 'screen_defer')
    value['deferred'] = extra if extra and extra.get('version')==str(value['case']['modified']) else None
    if value['deferred']:labels(value['deferred'])
    person=P.patient_doc(value['case']['patient']);value['patient']=dict(name=person.name,patient_name=person.patient_name)
    if kind=='inpatient':
        value['history']=S.get_events(screening_case=name)
        value['snapshots']=[snapshot for event in value['history'][:20] if event.get('has_snapshot')
            for snapshot in [quietly(lambda:S.get_event(event['name']))] if snapshot]
    else:
        value['history']=O.events(name);value['snapshots']=[h for h in value['history'][:20] if h.get('source')]
    for event in value['history']:labels(event)
    return value


@business_whitelist(methods=['POST'])
def screening_queue(company='', department='', kind='inpatient', page=1, status='', starts_on='', ends_on='',dimension='risk',region='',disease_group='',risk='',search=''):
    return _screening_queue(company,department,kind,page,status,starts_on,ends_on,dimension,region,disease_group,risk,search)


def _screening_queue(company, department='', kind='inpatient', page=1, status='', starts_on='', ends_on='',dimension='risk',region='',disease_group='',risk='',search='',all_rows=False):
    guard('04'); company = ident(company, '机构', True); department = ident(department, '科室', True)
    if company and not _visible_link('Company', company) or department and not _visible_link('Medical Department', department): P.access(); frappe.throw('未获当前机构或科室授权。', frappe.PermissionError)
    api = case_api(kind);page=P._page(page)
    if dimension not in ('risk','region','disease_group'):frappe.throw('筛查统计维度无效。')
    filters={'company':company} if company else {}
    if starts_on and ends_on:
        if getdate(starts_on)>getdate(ends_on):frappe.throw('筛查开始日期不得晚于结束日期。')
        filters['creation']=['between',[str(getdate(starts_on))+' 00:00:00',str(getdate(ends_on))+' 23:59:59.999999']]
    elif starts_on:filters['creation']=['>=',str(getdate(starts_on))+' 00:00:00']
    elif ends_on:filters['creation']=['<=',str(getdate(ends_on))+' 23:59:59.999999']
    rows = []; dimensions = {};by_department={}
    entries=frappe.get_list(S.CASE,filters=filters,fields=['name'],order_by='creation desc,name',limit_page_length=3001) if kind=='inpatient' else frappe.get_all(O.CASE,filters=filters,fields=['name'],order_by='creation desc,name',limit_page_length=3001)
    if len(entries)>3000:frappe.throw('筛查来源超过本次完整核验范围，请先限定日期或科室。')
    for entry in entries:
        value = quietly(lambda: case_read(kind, entry['name']))
        if value is None: continue
        case = value['case']; current = value['current']; source = current['source']
        if department and source.get('department')!=department: continue
        if status and case['status']!=status: continue
        person = P.patient_doc(case['patient'])
        definition=value.get('content') or {}
        if kind=='outpatient':_,definition=O.rule_for(case['rule'])
        risk_value = current['match'].get('risk') or definition.get('risk') or value['rule'].get('title') or '待核实线索'
        region_value=current['match'].get('region') or definition.get('region') or '未登记部位'
        disease_value=current['match'].get('disease_group') or definition.get('disease_group') or '未登记病种组'
        if risk and str(risk_value)!=risk or region and str(region_value)!=region or disease_group and str(disease_value)!=disease_group:continue
        if search and str(search).casefold() not in (person.name+' '+person.patient_name).casefold():continue
        axis={'risk':risk_value,'region':region_value,'disease_group':disease_value}[dimension]
        dimensions.setdefault(str(axis), set()).add(person.name)
        by_department.setdefault(source.get('department') or '未登记科室',set()).add(person.name)
        deferred=latest_extra(case['name'],'screen_defer')
        if deferred and deferred.get('version')!=str(case['modified']):deferred=None
        if deferred:labels(deferred)
        rows.append(dict(name=case['name'], kind=kind, company=case['company'], patient=person.name, patient_name=person.patient_name,
            encounter_key=('ip:'+case['inpatient_record']) if kind=='inpatient' else ('pe:'+case['patient_encounter']),
            department=source.get('department'), risk=risk_value,region=region_value,disease_group=disease_value,
            deferred=deferred,needs_review=case['status']=='New' or value.get('review_stale',False),status=case['status'], modified=str(case['modified']),
            rule=case['rule'], rule_title=value['rule'].get('title'), rule_version=value['rule'].get('version'),
            can_review=value.get('can_review'), can_assign=value.get('can_assign'), source_digest=current['source_digest']))
    radar = ({} if all_rows else
             dict(available=False,rows=[],scope='请选择机构后读取实时原始来源；当前已登记线索仍按原记录权限展示。') if not company else
             S.get_radar(company, department or None, page) if kind=='inpatient' else O.radar(company, department or None, page))
    total=len(rows);patients=len({r['patient'] for r in rows});pending=sum(r['needs_review'] for r in rows)
    return dict(rows=rows if all_rows else rows[(page-1)*20:page*20],total=total,patients=patients,pending=pending,has_more=page*20<total, page=int(page), radar=radar,
                dimensions=[dict(label=k, count=len(v)) for k,v in dimensions.items()],
                departments=[dict(label=k,count=len(v)) for k,v in by_department.items()],
                notice='按当前筛选范围完整核验已登记线索，人数按患者去重；风险维度可交叉，不能相加作为全院人数。实时来源线索单独查阅，筛查不作为诊断。', as_of=str(now_datetime()))


def latest_extra(target, action, actor=None):
    filters = dict(target=target, action=action)
    if actor: filters['actor'] = actor
    rows = frappe.get_all(OPERATION, filters=filters, fields=['extra_json'], order_by='creation desc, name desc', limit_page_length=1)
    return json.loads(rows[0].extra_json or '{}') if rows else None


@business_whitelist(methods=['POST'])
def referrals(box='received', status='', search='', page=1):
    guard('05');page=P._page(page)
    if box not in ('received','sent'):frappe.throw('转介视图无效。')
    from rehab.permissions import is_manager
    filters={} if is_manager() and box=='received' else {('recipient' if box=='received' else 'requester'):frappe.session.user}
    if status:filters['status']=status
    names=frappe.get_all(R.REFERRAL,filters=filters,pluck='name',order_by='modified desc,name',limit_page_length=1001)
    if len(names)>1000:frappe.throw('当前转介范围过大，请限定处理状态。')
    visible=[]
    for name in names:
        doc=quietly(lambda:R.read(name))
        if doc is None:continue
        detail=R.snapshot(doc);row=dict(name=doc.name,modified=str(doc.modified),**detail);person = P.patient_doc(row['patient'])
        if status and row['status'] != status: continue
        if search and str(search).casefold() not in (person.name+' '+person.patient_name+' '+row['name']).casefold(): continue
        row.update(patient_name=person.patient_name, encounter_key=detail['encounter_key'], application=detail['application'])
        labels(row); visible.append(row)
    return dict(rows=visible[(page-1)*20:page*20],total=len(visible),page=page,has_more=page*20<len(visible),notice='仅显示本人当前参与范围或当前康复管理范围内的真实转介。')


@business_whitelist(methods=['POST'])
def referral_detail(name):
    guard('05'); result = R.get_referral(ident(name)); labels(result)
    result['patient_name'] = P.patient_doc(result['patient']).patient_name
    native=R.visit(result['patient'],result['encounter_key'])
    from rehab.patient_list_clinical import summary
    result['clinical_source']=dict(**summary(result['patient'],dict(kind=native.doctype,name=native.name,company=native.company,source_access=True)),
        name=native.name,kind=native.doctype,modified=str(native.modified),href='/desk/'+('inpatient-record/' if native.doctype=='Inpatient Record' else 'patient-encounter/')+native.name,
        notice='诊断与风险仅展示本次来源；未取得完整记录不能视为无风险。生命体征和临床完整性须核对原病历，不自动判定。')
    for row in result['history']: labels(row)
    result['draft'] = latest_extra(name, 'referral_feedback_draft', frappe.session.user)
    result['feedback_evidence'] = latest_extra(name, 'referral_feedback')
    result['return_requirements'] = latest_extra(name,'referral_return')
    result['read_receipts'] = []
    for row in frappe.get_all(OPERATION, filters={'target':name, 'action':'referral_read'}, fields=['actor','creation'], order_by='creation'):
        if row.actor in {result['requester'], result['feedback_recipient']}: result['read_receipts'].append(labels(dict(row)))
    result['assessment_options'] = quietly(lambda: __import__('rehab.assessment_api', fromlist=['get_assignment_options']).get_assignment_options(result['patient']))
    result['responsibility']=latest_extra(name,'referral_assign') or latest_extra(name,'referral_accept')
    if result['responsibility']:labels(result['responsibility'])
    result['delivery'] = '站内反馈已保存，可由获授权接收人调阅' if result['status']=='Feedback' else '尚未发送正式反馈'
    return result


@business_whitelist(methods=['POST'])
def followup_context(patient, encounter):
    guard(); from rehab.patient_list_api import followup_handoff
    from rehab.followup_api import get_options
    result = followup_handoff(ident(patient), ident(encounter))
    result['options'] = get_options(result['source']['inpatient_record'])
    return result


@business_whitelist(methods=['POST'])
def assignment_options(patient):
    guard('05')
    from rehab.assessment_api import get_assignment_options
    return get_assignment_options(ident(patient))


def assignment_plan(patient, encounter, assignments, stage, due_date):
    from rehab import assessment_api as A
    from rehab.assessment_context import validate_binding
    from rehab.assessment_profile_sources import source, resolved_snapshot
    native = R.visit(patient, encounter); setting = 'Inpatient' if encounter.startswith('ip:') else 'Outpatient'
    if not A._can_assign(): A._deny('当前岗位不能分派评估任务。')
    if stage not in A.STAGES or not due_date: frappe.throw('请填写评估阶段和期限。')
    assignments = A._json_list(assignments, '评估任务')
    if not 1<=len(assignments)<=10: frappe.throw('每人须配置1至10项评估。')
    validate_binding(patient, native.company, setting, native.name if setting=='Inpatient' else None,
                     native.name if setting=='Outpatient' else None, assigning=True)
    from rehab.assessment_context import require_initial_date
    require_initial_date(native.name if setting=='Outpatient' else None, stage, due_date)
    existing=[]; missing=[]; seen=set(); versions=[]
    for item in assignments:
        if not isinstance(item,dict) or set(item)!={'template','assignee','role'}:frappe.throw('评估配置字段不完整。')
        for k in item:ident(item[k],k)
        key=(item['template'],item['assignee'])
        if key in seen:frappe.throw('同一量表和执行人不能重复。')
        seen.add(key)
        A._eligible_role(item['assignee'], item['role'], patient, native.company, setting,
                         native.name if setting == 'Inpatient' else None,
                         native.name if setting == 'Outpatient' else None)
        template=source(item['template']); snapshot=resolved_snapshot(template); template_digest=digest(snapshot)
        filters=dict(patient=patient,company=native.company,assessment_template=template.name,assigned_to=item['assignee'],
            assigned_role=item['role'],stage=stage,status=['in',['Assigned','In Progress']],docstatus=0,
            **({'inpatient_record':native.name,'patient_encounter':['is','not set']} if setting=='Inpatient' else {'patient_encounter':native.name,'inpatient_record':['is','not set']}))
        rows=frappe.get_list(A.TASK,filters=filters,fields=['name'],limit_page_length=3)
        if len(rows)>1:frappe.throw('同一就诊存在多份重复评估，须先由临床核对。')
        if rows:
            task=A._read_task(rows[0].name)
            if task.template_digest!=template_digest:frappe.throw('既有待评估任务使用不同量表版本，须先核对，不能覆盖。')
            existing.append(task_summary(A._public_task(task)));versions.append([task.name,str(task.modified)])
        else:
            from rehab.assessment_runtime import assignment_context
            context=A._rule(assignment_context,snapshot,patient,setting,stage)
            if context:
                if not A._rule_fields_allowed() or not A._rule_fields_allowed(item['assignee']):
                    A._deny('派工人及执行人须有权读取量表规则结果。')
                versions.append([template.name,digest(context)])
            missing.append(item)
        versions.append([template.name,template_digest])
    existing=serial(existing)
    return dict(patient=patient,encounter=encounter,company=native.company,department=native.medical_department,
        setting=setting,existing=existing,missing=missing,versions=versions,
        token=digest([patient,encounter,assignments,stage,str(getdate(due_date)),versions]))


def assign_plan(plan, stage, due_date, remarks, key):
    from rehab.assessment_api import assign_assessments,_read_task
    for row in plan['existing']:
        current=_read_task(row['name'],lock=True);version(current,row['modified'])
        if current.status not in ('Assigned','In Progress') or current.docstatus:frappe.throw('既有评估任务已关闭，请重新核对派工去向。')
    result=list(plan['existing'])
    if plan['missing']:
        value=assign_assessments(patient=plan['patient'],company=plan['company'],care_setting=plan['setting'],
            department=plan['department'],stage=stage,due_date=due_date,assignments=plan['missing'],remarks=remarks,
            request_id=key,inpatient_record=plan['encounter'][3:] if plan['setting']=='Inpatient' else None,
            patient_encounter=plan['encounter'][3:] if plan['setting']=='Outpatient' else None)
        result.extend(task_summary(t) for t in value['tasks'])
    return result


@business_whitelist(methods=['POST'])
def screening_assign_preview(items, assignments, stage, due_date,responsible_team):
    guard('04');items=frappe.parse_json(items);assignments=frappe.parse_json(assignments)
    if not isinstance(items,list) or not 1<=len(items)<=20:frappe.throw('请选择1至20条线索。')
    result=[];tokens=[];seen=set();subjects={}
    for item in items:
        if not isinstance(item,dict) or set(item)!={'kind','name'}:frappe.throw('筛查选择内容无效。')
        subject=(item['kind'],item['name'])
        if subject in seen:frappe.throw('不能重复选择同一筛查记录。')
        seen.add(subject)
        value=case_read(item['kind'],item['name']);case=value['case']
        encounter=('ip:'+case['inpatient_record']) if item['kind']=='inpatient' else ('pe:'+case['patient_encounter'])
        row=dict(name=case['name'],kind=item['kind'],patient=case['patient'],patient_name=P.patient_doc(case['patient']).patient_name,encounter_key=encounter)
        subject=(case['patient'],encounter)
        if not value.get('can_assign'):row.update(valid=False,reason='须先专业核实且保持当前来源版本一致')
        else:
            try:
                team=team_metadata(responsible_team,case['company'])
                row.update(team)
                plan=assignment_plan(case['patient'],encounter,assignments,stage,due_date)
                row.update(valid=True,existing=plan['existing'],new_count=len(plan['missing']),token=plan['token'],
                    modified=str(case['modified']),source_digest=value['current']['source_digest'])
                if subject in subjects:row.update(duplicate_of=subjects[subject],new_count=0)
                else:subjects[subject]=case['name']
            except (frappe.ValidationError,frappe.PermissionError) as error:row.update(valid=False,reason=str(error));frappe.clear_messages()
        result.append(serial(row));tokens.append(serial(row))
    return dict(rows=result,token=digest(tokens),notice='重复的同就诊、同版本、同量表及执行人任务将引用原任务；部分失败逐人返回，不改写已有任务。')


@business_whitelist(methods=['POST'])
def feedback_preview(name, content, report=None):
    guard('05');detail=R.get_referral(ident(name));content=checked(R.feedback,frappe.parse_json(content))
    if not detail['is_recipient'] or detail['status'] not in ('Accepted','Feedback'):frappe.throw('当前接收人或状态不允许反馈。',frappe.PermissionError)
    evidence=None
    if report:
        from rehab.assessment_history_sources import read
        task,value,_,_=read(ident(report))
        from rehab.clinical_v8_reports import assert_usable
        assert_usable(task)
        key=('ip:'+task.inpatient_record) if task.inpatient_record else ('pe:'+task.patient_encounter) if task.patient_encounter else ''
        if (task.patient,task.company,key)!=(detail['patient'],detail['company'],detail['encounter_key']):frappe.throw('评估报告不属于当前患者和本次就诊。')
        evidence=dict(name=task.name,template_digest=task.template_digest,record_digest=value['record_digest'],submitted_by=task.submitted_by,
            submitted_by_name=frappe.db.get_value('User',task.submitted_by,'full_name'),submitted_at=str(task.submitted_at),ca_verified=bool(task.get('signature_verified')),
            signature_status=task.get('signature_status') or 'Not Connected',status='已归档')
    elif content['outcome']=='Suitable':frappe.throw('适宜介入反馈须引用本次就诊已归档的完整评估版本。')
    return dict(referral=labels(detail),content=content,report=evidence,
        token=digest([detail['name'],detail['modified'],content,evidence,detail['feedback_recipient']]),
        notice='正式反馈保存、站内通知、接收人已读分别记录；归档评估与CA验签状态分别显示。')


def verify_refs(refs):
    for ref in refs:
        kind=ref['kind'];name=ident(ref['name'])
        if kind=='episode':E.read_episode(name)
        elif kind=='hold':
            doc=frappe.get_doc(H.HOLD,name);H._visit(doc.patient,doc.encounter_key)
            if not H._can_show(doc):H._deny()
        elif kind=='referral':R.read(name)
        elif kind in ('inpatient','outpatient'):case_read(kind,name)
        elif kind=='visit':R.visit(ident(ref['patient']),name)
        elif kind=='patient_context':
            person=P.patient_doc(ident(ref['patient']));P.encounter_context(person,name)
        elif kind=='assessment':
            from rehab.assessment_api import _read_task
            _read_task(name)
        elif kind=='document_workspace':
            from rehab.document_v10_store import read
            read(name)
        elif kind=='followup':
            from rehab.followup_api import read,PLAN
            read(PLAN,name)
        elif kind=='company':
            if not _visible_link('Company',name):frappe.throw('当前机构授权已变化。',frappe.PermissionError)
        else:frappe.throw('回执授权来源无效。',frappe.PermissionError)


def operation_receipt(doc):
    if doc.actor!=frappe.session.user:frappe.throw('仅原操作者可查询本次回执。',frappe.PermissionError)
    verify_refs(json.loads(doc.refs_json))
    result=json.loads(doc.receipt_json);result.update(operation=doc.name,request_id=doc.request_id,found=True)
    if doc.action=='screen_export':result['download_url']='/api/method/rehab.patient_v7_api.download_export?name='+doc.name
    return result


@business_whitelist(methods=['POST'])
def receipt(request):
    guard('05');request=checked(request_id,request);actor_lock()
    name=frappe.db.get_value(OPERATION,{'actor':frappe.session.user,'request_id':request},'name')
    return operation_receipt(frappe.get_doc(OPERATION,name)) if name else dict(found=False,request_id=request)


def add_operation(action, request, payload_digest, result, refs, patient='', encounter='', target='', extra=None):
    result,refs,extra=serial(result),serial(refs),serial(extra or {})
    with controlled():
        doc=frappe.get_doc(dict(doctype=OPERATION,actor=frappe.session.user,request_id=request,action=action,
            request_digest=payload_digest,patient=patient or None,encounter_key=encounter or None,target=target or None,
            refs_json=canonical(refs),receipt_json=canonical(result),extra_json=canonical(extra or {}))).insert(ignore_permissions=True)
    return operation_receipt(doc)


def validate_token(actual, expected):
    if not isinstance(expected,str) or actual!=expected:frappe.throw('对象、来源、办理范围或版本已变化，请重新预览。',frappe.TimestampMismatchError)


def screen_assign_one(item, assignments, stage, due_date, remarks, key, shared_tasks=None):
    api=case_api(item['kind'])
    if item['kind']=='inpatient':S.read(S.CASE,ident(item['name']),True)
    else:O.read_case(ident(item['name']),True)
    value=case_read(item['kind'],item['name']);case=value['case']
    version(frappe._dict(modified=case['modified']),item['modified'])
    if not value.get('can_assign') or item['source_digest']!=value['current']['source_digest']:frappe.throw('筛查复核或原始来源已变化。')
    encounter=('ip:'+case['inpatient_record']) if item['kind']=='inpatient' else ('pe:'+case['patient_encounter'])
    plan=assignment_plan(case['patient'],encounter,assignments,stage,due_date)
    if shared_tasks is not None:
        if plan['missing'] or {t['name'] for t in plan['existing']}!={t['name'] for t in shared_tasks}:frappe.throw('本批共用评估去向已变化，请重新核对。')
    else:validate_token(plan['token'],item['token'])
    tasks=assign_plan(plan,stage,due_date,remarks,key)
    if item['kind']=='inpatient':
        from rehab.screening_rules import BATCH
        source=S.read(S.CASE,case['name'],True);version(source,item['modified'])
        batch=S.save(frappe.get_doc(dict(doctype=BATCH,actor=frappe.session.user,status='Building',cases_json=canonical([source.name]),
            tasks_json='[]',request_key='v7-screen-'+key,request_digest=digest([item,assignments,stage,due_date,remarks]))),'batch')
        batch.status='Applied';batch.tasks_json=canonical([t['name'] for t in tasks]);S.save(batch,'batch')
        source.status='Assigned';source.batch=batch.name;S.save(source,'assign')
        S.event(S.read(S.RULE,source.rule),'AssessmentAssigned','按已核实来源创建或引用实际评估任务。',source,value['current']['source_digest'],value['current']['source'])
    else:
        source=O.read_case(case['name'],True);version(source,item['modified'])
        rule,_=O.rule_for(source.rule);source.status='Assigned';source.tasks_json=canonical([t['name'] for t in tasks]);O.save(source,'assign')
        O.log(source,rule,'AssessmentAssigned','按已核实来源创建或引用实际评估任务。',value['current'])
    return dict(name=case['name'],kind=item['kind'],patient=case['patient'],success=True,
        tasks=tasks,reused=[t['name'] for t in plan['existing']],created=[t['name'] for t in tasks if t['name'] not in {x['name'] for x in plan['existing']}])


ACTION_MENU={
    'episode_create':'03','episode_close':'03','episode_link':'03','pause':'03','resume':'03',
    'screen_record':'04','screen_confirm':'04','screen_defer':'04','screen_assign':'04','screen_export':'04',
    'referral_submit':'05','referral_accept':'05','referral_return':'05','referral_resubmit':'05','referral_assign':'05',
    'referral_feedback':'05','referral_read':'05','referral_draft':'05','referral_feedback_draft':'05','followup_create':'01',
    'workspace_draft':'03','access_request':'01','referral_transfer':'05','stop_order':'03',
    'episode_assessment_assign':'03',
}
ACTION_FIELDS={
    'episode_assessment_assign':{'name','assignments','due_date','remarks','token'},
    'episode_create':{'patient','encounter_key','title','predecessor','responsible_team','responsible_physician','starts_on','ends_on','indication'},
    'episode_close':{'name','expected_modified','reason','token','closed_on','goal_evaluation','future_disposition'},'episode_link':{'episode','section','source_name','evidence'},
    'pause':{'patient','encounter','values','token'},'resume':{'patient','encounter','values','token','name','expected_modified','reason'},
    'stop_order':{'patient','encounter','rehab_order','token','reason','clinical_reference'},
    'screen_record':{'kind','source','rule'},'screen_confirm':{'kind','name','expected_modified','source_digest','reason'},
    'screen_defer':{'kind','name','expected_modified','source_digest','reason','condition','responsible','review_due','reason_category'},
    'screen_assign':{'items','assignments','stage','due_date','remarks','token','responsible_team'},
    'screen_export':{'kind','company','department','starts_on','ends_on','fields','mask','purpose','risk','region','disease_group','status','search'},
    'referral_submit':{'patient','encounter','recipient','target_department','content','feedback_recipient','draft_operation'},
    'referral_draft':{'patient','encounter','recipient','target_department','content','draft_operation','referral_name','expected_modified'},
    'referral_feedback_draft':{'name','expected_modified','content','report'},
    'referral_accept':{'name','expected_modified','responsible_team','responsible_physician','expected_receive_at'},'referral_return':{'name','expected_modified','reason','required_items','due_on'},
    'referral_resubmit':{'name','expected_modified','content','reason','draft_operation'},
    'referral_assign':{'name','expected_modified','assignments','stage','due_date','remarks','token','responsible_team','responsible_physician','expected_receive_at'},
    'referral_transfer':{'name','expected_modified','recipient','target_department','reason'},
    'referral_feedback':{'name','expected_modified','content','report','token','review_due','responsible','reason'},
    'referral_read':{'name'},'workspace_draft':{'patient','encounter','menu','kind','values'},'access_request':{'reason','search'},
    'followup_create':{'patient','encounter','title','template','starts_on','assigned_to','assigned_role','contact_basis'},
}


@business_whitelist(methods=['POST'])
@S.atomic
def command(action, request, data):
    if action not in ACTION_MENU:frappe.throw('患者中心办理类型无效。')
    guard(ACTION_MENU[action]);request=checked(request_id,request);data=checked(mapping,frappe.parse_json(data))
    if set(data)-ACTION_FIELDS[action]:frappe.throw('办理内容包含不属于本次动作的字段。')
    if action=='pause':
        values=checked(mapping,data.get('values'))
        if set(values)-{'rehab_order','treatment_task','therapy_type','therapist','reason','clinical_reference','review_due','scope_starts_at','scope_ends_at','scope_dimension','reason_category'}:
            frappe.throw('暂停范围包含无效字段。')
    if len(canonical(data).encode('utf-8'))>200000:frappe.throw('办理内容超过允许范围。')
    required={
        'episode_assessment_assign':{'name','assignments','due_date','token'},
        'episode_create':{'patient','encounter_key','title','responsible_team','responsible_physician','starts_on','ends_on','indication'},
        'episode_close':{'name','expected_modified','reason','token'},'episode_link':{'episode','section','source_name'},
        'pause':{'patient','encounter','values','token'},'resume':{'patient','encounter','name','expected_modified','reason','token'},
        'stop_order':{'patient','encounter','rehab_order','token','reason','clinical_reference'},
        'screen_record':{'kind','source','rule'},'screen_confirm':{'kind','name','expected_modified','source_digest','reason'},
        'screen_defer':{'kind','name','expected_modified','source_digest','reason','condition','responsible','review_due'},
        'screen_assign':{'items','assignments','stage','due_date','token','responsible_team'},'screen_export':{'company','kind','fields','mask','purpose','starts_on','ends_on'},
        'referral_submit':{'patient','encounter','recipient','target_department','content'},'referral_draft':{'patient','encounter','content'},
        'referral_feedback_draft':{'name','expected_modified','content'},'referral_feedback':{'name','expected_modified','content','token'},
        'referral_accept':{'name','expected_modified'},'referral_return':{'name','expected_modified','reason','required_items','due_on'},
        'referral_resubmit':{'name','expected_modified','reason','content'},'referral_transfer':{'name','expected_modified','recipient','target_department','reason'},
        'referral_assign':{'name','expected_modified','assignments','stage','due_date','token'},'referral_read':{'name'},
        'workspace_draft':{'patient','encounter','menu','kind','values'},'access_request':{'reason'},
        'followup_create':{'patient','encounter','title','template','starts_on','assigned_to','assigned_role','contact_basis'},
    }[action]
    if required-set(data):frappe.throw('办理资料不完整，请按表单补齐必填项目。')
    if action=='pause':checked(pause_scope,data['values'])
    if action=='pause' and not data['values'].get('reason'):frappe.throw('请填写暂停的实际原因。')
    if action=='workspace_draft':checked(mapping,data['values'])
    actor_lock();fingerprint=digest([action,data])
    existing=frappe.db.get_value(OPERATION,{'actor':frappe.session.user,'request_id':request},['name','request_digest'],as_dict=True)
    if existing:
        if existing.request_digest!=fingerprint:frappe.throw('原请求编号不能用于其他办理内容。')
        return operation_receipt(frappe.get_doc(OPERATION,existing.name))
    roles=live_roles()
    if frappe.session.user!='Administrator':
        clinical_managers={'Rehab Manager','Rehab Physician','Rehab Clinical Reviewer'}
        if action in ('episode_create','episode_close','episode_link','episode_assessment_assign','resume','screen_assign','screen_confirm','screen_defer') and not roles & clinical_managers:
            frappe.throw('当前启用的临床岗位不能办理此动作。',frappe.PermissionError)
        if action=='stop_order' and not roles & {'Rehab Physician','Rehab Clinical Reviewer'}:
            frappe.throw('停止医嘱治疗须由启用的临床医师岗位核对。',frappe.PermissionError)
        if action=='pause' and not roles & clinical_managers:
            values=data['values']
            if not ('Rehab Therapist' in roles and values.get('treatment_task') and values.get('rehab_order') and values.get('therapist')==frappe.session.user):
                frappe.throw('治疗师仅能暂停本人实际负责的具体任务。',frappe.PermissionError)
        if action in ('referral_submit','referral_draft') and not ('Rehab Physician' in roles or ('Physician' in roles and R.clinical_physician())):
            frappe.throw('临床转介申请须由启用的医师岗位登记。',frappe.PermissionError)
    result,refs,patient,encounter,target,extra=dispatch(action,data,request)
    return add_operation(action,request,fingerprint,result,refs,patient,encounter,target,extra)


def dispatch(action,d,key):
    refs=[];extra={};patient='';encounter='';target=''
    if action=='episode_assessment_assign':
        row,person,visit=E.read_episode(ident(d['name']),lock=True)
        preview=episode_assignment_preview(row.name,d['assignments'],d['due_date']);validate_token(preview['token'],d['token'])
        tasks=assign_plan(preview,'Initial',d['due_date'],d.get('remarks',''),key)
        linked=set(E.selected_sources(row.name,person.name,visit['key'])['sources'].get('assessments',[]))
        for task in tasks:
            if task['name'] not in linked:E.add_source(row.name,'assessments',task['name'],digest([key,task['name']]),confirmed=True)
        refs=[dict(kind='episode',name=row.name)]+[dict(kind='assessment',name=t['name']) for t in tasks]
        patient=person.name;encounter=visit['key'];target=row.name
        result=dict(name=row.name,status='Assigned',tasks=tasks,message='已分派或引用本次就诊初评，并明确关联当前疗程，未重复创建疗程。')
    elif action=='workspace_draft':
        if d.get('menu')!='03' or d.get('kind') not in ('create','pause'):frappe.throw('草稿工作区无效。')
        patient=ident(d['patient']);encounter=ident(d['encounter']);person=P.patient_doc(patient);P.encounter_context(person,encounter)
        target=digest([patient,encounter,d['kind']]);extra=dict(values=d['values'],kind=d['kind'])
        refs=[dict(kind='patient_context',name=encounter,patient=patient)]
        result=dict(status='Draft',message='已保存本人工作区草稿，未改变临床业务。')
    elif action=='access_request':
        from rehab.patient_list_api import request_access
        result=request_access(d['reason'],d.get('search',''),key);result['message']='调阅申请已登记，未授予患者访问权限。'
    elif action=='stop_order':
        preview=stop_preview(d['patient'],d['encounter'],d['rehab_order']);validate_token(preview['token'],d['token'])
        value=H.create_hold(d['patient'],d['encounter'],d['reason'],key,rehab_order=d['rehab_order'],clinical_reference=d['clinical_reference'],stop=1)
        row=value['hold'];target=row['name'];patient=row['patient'];encounter=row['encounter_key'];refs=[dict(kind='hold',name=target)]
        result=dict(name=target,status='Stopped',message='已停止该医嘱的后续治疗，已执行、签署和费用原事实保留。',affected=preview['affected'])
    elif action=='episode_create':
        value=E.create_episode(request_id=key,**d);row=value['episode'];target=row['name'];patient=row['patient'];encounter=row['encounter_key']
        result=dict(name=target,status=row['status'],version=str(row['modified']),message='康复疗程已建立，尚未生成治疗或费用。')
        refs=[dict(kind='episode',name=target)]
    elif action=='episode_close':
        if str(getdate(d.get('closed_on')))!=nowdate():frappe.throw('本次结束日期须为实际办理日期，不得回填或预先结束。')
        checked(R.text,d.get('goal_evaluation'),'康复目标评价',2000)
        checked(R.text,d.get('future_disposition'),'未来预约处理依据',2000)
        preview=close_preview(d['name']);validate_token(preview['token'],d['token'])
        if not preview['can_close']:frappe.throw('结束前仍有未完成或未授权核对的业务。')
        value=E.close_episode(d['name'],d['expected_modified'],d['reason'],confirmed=True);row=value['episode']
        target=row['name'];patient=row['patient'];encounter=row['encounter_key'];refs=[dict(kind='episode',name=target)]
        result=dict(name=target,status=row['status'],message='疗程已结束；历史、费用回执与随访保留并独立追踪。')
        result['retained']=retained_rows(patient,encounter,target)
        extra=dict(closed_on=nowdate(),goal_evaluation=d.get('goal_evaluation'),future_disposition=d.get('future_disposition'))
    elif action=='episode_link':
        value=E.add_source(d['episode'],d['section'],d['source_name'],key,evidence=d.get('evidence',''),confirmed=True)
        row,person,visit=E.read_episode(d['episode']);target=row.name;patient=person.name;encounter=visit['key'];refs=[dict(kind='episode',name=target)]
        result=dict(name=target,status='Linked',link=value['link'],message='已保留原始业务编号并登记疗程关联。')
    elif action in ('pause','resume'):
        patient=ident(d['patient']);encounter=ident(d['encounter']);values=d.get('values') or {}
        frappe.db.sql('select name from tabPatient where name=%s for update nowait',(patient,))
        preview=hold_preview(patient,encounter,values,d.get('name'));validate_token(preview['token'],d['token'])
        if action=='pause':
            value=H.create_hold(patient,encounter,request_id=key,**values)
        else:value=H.resume_hold(d['name'],d['expected_modified'],d['reason'])
        row=value['hold'];target=row['name'];refs=[dict(kind='hold',name=target)]
        result=dict(name=target,status=row['status'],affected=preview['affected'],continuing=preview['continuing'],
            message='指定范围已登记暂停。' if action=='pause' else '已解除本条暂停，须重新核对原安排，未自动执行或占用资源。')
        notices=[]
        users=sorted({t['assigned_to'] for t in preview['affected'] if t.get('assigned_to')})
        from urllib.parse import urlencode
        for user in users:
            notices.append(notify_user(user,'治疗范围已登记暂停，请核对本人安排' if action=='pause' else '治疗范围已恢复，请重新核对排程',
                '/rehab/02/03?'+urlencode({'p':patient,'enc':encounter}),H.HOLD,target))
        result['notifications']=notices
        extra=dict(preview=preview,notifications=notices,external_delivery_proven=False)
    elif action=='screen_record':
        api=case_api(d['kind']);value=S.screen_admission(d['source'],d['rule']) if d['kind']=='inpatient' else O.screen_encounter(d['source'],d['rule'])
        row=value['case'];target=row['name'];patient=row['patient'];refs=[dict(kind=d['kind'],name=target)]
        result=dict(name=target,status=row['status'],message='已按实际规则和来源登记筛查线索，尚需专业核实。')
    elif action in ('screen_confirm','screen_defer'):
        api=case_api(d['kind']);value=case_read(d['kind'],d['name']);row=value['case'];patient=row['patient'];target=row['name']
        if action=='screen_defer':
            checked(R.text,d.get('condition'),'重新评估条件',2000)
            for field in ('responsible','review_due'):ident(d.get(field),field)
            checked(R.text,d.get('reason_category'),'暂缓原因类别',140)
            if getdate(d['review_due'])<getdate(nowdate()):frappe.throw('复核日期不得早于今天。')
            if not R.rehab_clinician(d['responsible']):frappe.throw('复核责任人须为启用的康复医护人员。')
            original=frappe.get_doc(S.CASE if d['kind']=='inpatient' else O.CASE,target)
            eligible=S.permission(original,'read',user=d['responsible']) if d['kind']=='inpatient' else O.source_authorized(original,d['responsible'])
            if not eligible:frappe.throw('复核责任人缺少该筛查及其来源授权。',frappe.PermissionError)
        saved=api.review_case(target,d['expected_modified'],d['source_digest'],'confirm' if action=='screen_confirm' else 'dismiss',d['reason'])
        refs=[dict(kind=d['kind'],name=target)]
        extra={k:d[k] for k in ('condition','responsible','review_due','reason_category') if k in d};extra.update(version=str(saved['case']['modified']),reason=d['reason'])
        if action=='screen_defer':
            extra['notification']=notify_user(d['responsible'],'康复筛查已登记复核期限，请按期核实',
                '/rehab/02/04?case='+target+'&kind='+d['kind'],S.CASE if d['kind']=='inpatient' else O.CASE,target)
        result=dict(name=target,status=saved['case']['status'],message='已专业核实。' if action=='screen_confirm' else '已记录暂缓原因、重新筛查条件、复核期限与责任人。')
    elif action=='screen_assign':
        preview=screening_assign_preview(d['items'],d['assignments'],d['stage'],d['due_date'],d['responsible_team']);validate_token(preview['token'],d['token'])
        rows=[];shared={}
        for item in preview['rows']:
            point='v7_row_'+uuid4().hex[:12];frappe.db.savepoint(point)
            from rehab.patient_v7_effects import snapshot,restore
            effects=snapshot(frappe.db,frappe.local)
            try:
                if not item.get('valid'):frappe.throw(item.get('reason') or '该线索未通过核验。')
                team_metadata(d['responsible_team'],case_read(item['kind'],item['name'])['case']['company'])
                subject=(item['patient'],item['encounter_key'])
                result=screen_assign_one(item,d['assignments'],d['stage'],d['due_date'],d.get('remarks',''),digest([key,item['kind'],item['name']]),shared.get(subject))
                shared[subject]=result['tasks']
                result.update(responsible_team=item['responsible_team'],responsible_team_name=item['responsible_team_name']);rows.append(result)
            except (frappe.ValidationError,frappe.PermissionError) as error:
                frappe.db.rollback(save_point=point);restore(effects,frappe.local)
                rows.append(dict(name=item['name'],kind=item['kind'],patient=item['patient'],success=False,reason=str(error)));frappe.clear_messages()
            refs.append(dict(kind=item['kind'],name=item['name']))
            if rows[-1].get('success'):refs.extend(dict(kind='assessment',name=t['name']) for t in rows[-1]['tasks'])
        result=dict(rows=rows,status='Applied' if all(r['success'] for r in rows) else 'Partial',message='已逐人返回处理结果；未生成治疗或费用。')
    elif action.startswith('referral_'):
        result,refs,patient,encounter,target,extra=referral_command(action,d,key)
    elif action=='followup_create':
        from rehab import followup_api as F
        patient=ident(d['patient']);encounter=ident(d['encounter']);handoff=followup_context(patient,encounter)
        admission=handoff['source']['inpatient_record'];frappe.db.sql('select name from `tabInpatient Record` where name=%s for update nowait',(admission,))
        handoff=followup_context(patient,encounter)
        if handoff['plans']:target=handoff['plans'][0]['name'];created=False;plan_status=handoff['plans'][0]['status']
        else:
            template=F.get_template(ident(d['template']));meta=template['template']
            if meta['status']!='Published' or meta['company']!=handoff['source']['company']:frappe.throw('随访模板不在当前就诊机构有效范围。')
            value=F.create_plan(admission,d['title'],meta['followup_type'],d['starts_on'],d['assigned_to'],d['assigned_role'],template['rules'],meta['reference'],
                contact_basis=d['contact_basis'],template=meta['name'],request_id=key)
            target=value['plan']['name'];created=True;plan_status=value['plan']['status']
        refs=[dict(kind='followup',name=target)];result=dict(name=target,status=plan_status,created=created,
            message='已建立随访草稿，须在随访管理完善并发布；尚未授权联系。' if created else '本次出院已有有效随访计划，已引用原计划。')
    elif action=='screen_export':return export_command(d,key)
    else:frappe.throw('办理类型尚未实现。')
    return result,refs,patient,encounter,target,extra


def team_metadata(name,company):
    name=ident(name,'责任团队')
    if not _visible_link('Rehab Therapy Team',name):frappe.throw('当前责任团队不可读取。',frappe.PermissionError)
    team=frappe.get_doc('Rehab Therapy Team',name)
    if not team.enabled or team.company!=company:frappe.throw('责任团队须启用并属于本次就诊机构。')
    return dict(responsible_team=team.name,responsible_team_name=team.team_name,team_modified=str(team.modified))


def care_responsibility(values,patient,encounter,company):
    team=ident(values.get('responsible_team'),'责任团队');physician=ident(values.get('responsible_physician'),'负责医师')
    if not _visible_link('Rehab Therapy Team',team):frappe.throw('当前责任团队不可读取。',frappe.PermissionError)
    native=frappe.get_doc('Rehab Therapy Team',team)
    if not native.enabled or native.company!=company:frappe.throw('责任团队须启用且属于本次就诊机构。')
    if not R.clinical_physician(physician) or not (physician=='Administrator' or live_roles(physician)&{'Rehab Physician','Physician'}):frappe.throw('负责医师岗位已失效。')
    R.visit(patient,encounter,physician,company)
    expected=get_datetime(values.get('expected_receive_at')) if values.get('expected_receive_at') else None
    if not expected or expected<now_datetime():frappe.throw('请填写有效的预计接诊时间。')
    return dict(responsible_team=team,responsible_physician=physician,expected_receive_at=str(expected))


def consumed_draft_roots(roots):
    if not roots:return set()
    rows=frappe.db.sql("""select distinct JSON_UNQUOTE(JSON_EXTRACT(extra_json,'$.draft_root')) root
        from `tabRehab Patient Operation` where actor=%(actor)s and action in ('referral_submit','referral_resubmit')
        and JSON_UNQUOTE(JSON_EXTRACT(extra_json,'$.draft_root')) in %(roots)s""",dict(actor=frappe.session.user,roots=tuple(roots)),as_dict=True)
    return {row.root for row in rows}


def own_draft(name,patient,encounter):
    name=ident(name,'原草稿')
    if not frappe.db.exists(OPERATION,{'name':name,'actor':frappe.session.user,'action':'referral_draft','patient':patient,'encounter_key':encounter}):frappe.throw('原草稿与本人、患者或就诊不一致。',frappe.PermissionError)
    previous=frappe.get_doc(OPERATION,name);values=json.loads(previous.extra_json)
    root=values.get('draft_root') or digest([patient,encounter])
    if root in consumed_draft_roots([root]):frappe.throw('该草稿已提交，请从原转介继续办理。')
    return root,values


def referral_command(action,d,key):
    extra={};patient='';encounter=''
    if action in ('referral_submit','referral_draft'):
        patient=ident(d['patient']);encounter=ident(d['encounter']);native=R.visit(patient,encounter)
        if not R.clinical_physician():frappe.throw('仅临床医师可登记转介。',frappe.PermissionError)
        if native.doctype=='Inpatient Record' and native.status=='Discharged':frappe.throw('已出院就诊不能发起新的在院转介。')
        root=None
        if d.get('draft_operation'):
            root,prior=own_draft(d['draft_operation'],patient,encounter)
            if prior.get('referral_name')!=d.get('referral_name'):frappe.throw('草稿不能改绑另一份原申请或改为新的转介。')
            extra.update(draft_operation=d['draft_operation'],draft_root=root)
        if action=='referral_draft':
            if d.get('referral_name'):
                original=R.get_referral(ident(d['referral_name']))
                if (original['patient'],original['encounter_key'],original['status'],original['is_requester'])!=(patient,encounter,'Returned',True):frappe.throw('仅本人的退回申请可以保存补充草稿。',frappe.PermissionError)
                version(frappe._dict(modified=original['modified']),d.get('expected_modified'))
            extra=dict(d,draft_root=root or key)
            refs=[dict(kind='referral',name=d['referral_name'])] if d.get('referral_name') else [dict(kind='visit',name=encounter,patient=patient)]
            return dict(status='Draft',message='已保存本人转介草稿，尚未提交接收方。'),refs,patient,encounter,patient,extra
        content=checked(R.application,d['content'])
        if get_datetime(content['expected_at'])<now_datetime():frappe.throw('期望完成时间不能早于提交时间。')
        frappe.db.sql('select name from tabPatient where name=%s for update nowait',(patient,))
        names=frappe.get_all(R.REFERRAL,filters={'patient':patient,'company':native.company,'encounter_key':encounter,'status':['in',['Submitted','Accepted','Returned']]},pluck='name',limit_page_length=1001)
        if len(names)>1000:frappe.throw('本次就诊未结转介过多，须先核对。')
        question=lambda v:' '.join(v.strip().casefold().split())
        for name in names:
            original=frappe.get_doc(R.REFERRAL,name)
            if question(json.loads(original.application_json)['clinical_question'])!=question(content['clinical_question']):continue
            row=R.get_referral(name)
            return dict(name=name,status=row['status'],reused=True,message='本次就诊相同临床问题已有未结转介，已引用原申请，未重复派工。'),[dict(kind='referral',name=name)],patient,encounter,name,dict(extra,reused=True)
        row=R.submit(patient,encounter,d['recipient'],d['target_department'],content,key,d.get('feedback_recipient',''))
    else:
        row=R.get_referral(ident(d['name']));patient=row['patient'];encounter=row['encounter_key']
        if action in ('referral_accept','referral_assign'):extra.update(care_responsibility(d,patient,encounter,row['company']))
        if action=='referral_read':
            if row['status']!='Feedback' or frappe.session.user not in {row['requester'],row['feedback_recipient']}:frappe.throw('仅正式反馈的获授权接收人可确认已阅。',frappe.PermissionError)
            return dict(name=row['name'],status='Read',message='已记录本人实际阅读确认。'),[dict(kind='referral',name=row['name'])],patient,encounter,row['name'],{}
        if action=='referral_feedback_draft':
            if not row['is_recipient'] or row['status'] not in ('Accepted','Feedback'):frappe.throw('当前状态不能保存接诊反馈草稿。',frappe.PermissionError)
            version(frappe._dict(modified=row['modified']),d['expected_modified']);extra=dict(d)
        elif action=='referral_feedback':
            preview=feedback_preview(row['name'],d['content'],d.get('report'));validate_token(preview['token'],d['token'])
            if d['content']['outcome']!='Suitable':
                if not d.get('review_due') or not d.get('responsible'):frappe.throw('不适宜或暂缓反馈须指定复核日期及责任人。')
                if getdate(d['review_due'])<getdate(nowdate()) or not R.rehab_clinician(d['responsible']):frappe.throw('请填写有效复核日期与康复复核责任人。')
                R.visit(patient,encounter,d['responsible'],row['company'])
            if row['status']=='Feedback':checked(R.text,d.get('reason'),'正式反馈修订原因',2000)
            row=R.act(row['name'],d['expected_modified'],'correct_feedback' if row['status']=='Feedback' else 'feedback',reason=d.get('reason','实际接诊反馈'),content=d['content'])
            extra=dict(report=preview['report'],review_due=d.get('review_due'),responsible=d.get('responsible'),
                recipients=[row['requester'],row['feedback_recipient']],external_delivery_proven=False)
            extra['notifications']=[notify_user(user,'已保存康复接诊反馈，请核对本次转介',
                '/rehab/02/05?referral='+row['name'],R.REFERRAL,row['name']) for user in set(extra['recipients'])]
            if d.get('responsible'):
                extra['notifications'].append(notify_user(d['responsible'],'康复接诊反馈含复核安排，请按期核实',
                    '/rehab/02/05?referral='+row['name'],R.REFERRAL,row['name']))
        elif action=='referral_transfer':
            old=row
            row=R.act(old['name'],d['expected_modified'],'transfer',reason=d['reason'],recipient=d['recipient'],target_department=d['target_department'])
            result=dict(name=old['name'],status='Submitted',transferred=True,message='已转给新的康复接收人，原转介号与历史持续保留。')
            notices=[notify_user(d['recipient'],'临床转介已转交，请核对原申请资料','/rehab/02/05?referral='+row['name'],R.REFERRAL,row['name'])]
            result['notifications']=notices
            return result,[dict(kind='visit',name=encounter,patient=patient)],patient,encounter,old['name'],dict(notifications=notices)
        elif action=='referral_assign':
            if not row['is_recipient'] or row['status']!='Accepted':frappe.throw('须由实际接收人在接收后分派。',frappe.PermissionError)
            version(frappe._dict(modified=row['modified']),d['expected_modified'])
            plan=assignment_plan(patient,encounter,d['assignments'],d['stage'],d['due_date'])
            validate_token(plan['token'],d['token']);tasks=assign_plan(plan,d['stage'],d['due_date'],d.get('remarks',''),key)
            extra.update(tasks=[t['name'] for t in tasks],reused=[t['name'] for t in plan['existing']])
        else:
            operation={'referral_accept':'accept','referral_return':'return','referral_resubmit':'resubmit'}.get(action)
            if not operation:frappe.throw('转介操作无效。')
            if action=='referral_resubmit':
                if get_datetime(checked(R.application,d['content'])['expected_at'])<now_datetime():frappe.throw('再次提交须核对并更新期望完成时间。')
                if d.get('draft_operation'):
                    root,draft=own_draft(d['draft_operation'],patient,encounter)
                    if draft.get('referral_name')!=row['name']:frappe.throw('补充草稿不属于原转介。',frappe.PermissionError)
                    if draft.get('expected_modified')!=row['modified']:frappe.throw('草稿形成后原申请已有更新，请核对最新申请再补充。',frappe.TimestampMismatchError)
                    extra.update(draft_operation=d['draft_operation'],draft_root=root)
            row=R.act(row['name'],d['expected_modified'],operation,reason=d.get('reason',''),content=d.get('content'))
            if action=='referral_return':
                checked(R.text,d.get('required_items'),'具体补充项目',4000)
                if not d.get('due_on') or get_datetime(d['due_on'])<now_datetime():frappe.throw('补充期限不得早于实际退回时间。')
                if not d.get('required_items') or not d.get('due_on'):frappe.throw('退回须填写补充项目和期限。')
                extra=dict(required_items=d['required_items'],due_on=str(get_datetime(d['due_on'])),reason=d['reason'])
    result=dict(name=row['name'],status='Draft' if action=='referral_feedback_draft' else row['status'],message='已保存本人反馈草稿。' if action=='referral_feedback_draft' else '已按当前转介状态完成办理。')
    if action in ('referral_return','referral_accept','referral_resubmit'):
        receiver=row['requester'] if action!='referral_resubmit' else row['recipient']
        extra['notifications']=[notify_user(receiver,'临床转介处理状态已更新，请核对原申请','/rehab/02/05?referral='+row['name'],R.REFERRAL,row['name'])]
    if action=='referral_submit':
        extra['notifications']=[notify_user(row['recipient'],'收到新的临床转介，请核对原申请资料','/rehab/02/05?referral='+row['name'],R.REFERRAL,row['name'])]
    if extra.get('notifications'):result['notifications']=extra['notifications']
    if extra.get('tasks'):result['tasks']=extra['tasks']
    refs=[dict(kind='referral',name=row['name'])]
    if action=='referral_assign':refs.extend(dict(kind='assessment',name=name) for name in extra.get('tasks',[]))
    return result,refs,patient,encounter,row['name'],extra


@business_whitelist(methods=['POST'])
def referral_assignment_preview(name, assignments, stage, due_date):
    guard('05');row=R.get_referral(ident(name))
    return assignment_plan(row['patient'],row['encounter_key'],frappe.parse_json(assignments),stage,due_date)


@business_whitelist(methods=['POST'])
def referral_reports(name):
    guard('05');doc=R.read(ident(name));from rehab import assessment_api as A
    from rehab.assessment_history_sources import read
    filters=dict(patient=doc.patient,company=doc.company,status='Completed',docstatus=1,
        **({'inpatient_record':doc.encounter_key[3:],'patient_encounter':['is','not set']} if doc.encounter_key.startswith('ip:') else {'patient_encounter':doc.encounter_key[3:],'inpatient_record':['is','not set']}))
    if not P.allowed(A.TASK,{'patient','company','status','docstatus','assessment_template'}):return dict(rows=[],available=False)
    rows=[]
    for item in frappe.get_list(A.TASK,filters=filters,fields=['name'],order_by='submitted_at desc,name',limit_page_length=201):
        value=quietly(lambda:read(item.name))
        if value is None:continue
        task,record,_,_=value
        rows.append(dict(name=task.name,title=task.template_name_snapshot or task.assessment_template,template_digest=task.template_digest,submitted_at=str(task.submitted_at),record_digest=record['record_digest']))
    if len(rows)>200:frappe.throw('报告超过完整核对范围，请从评估报告页选择具体版本。')
    return dict(rows=rows,available=True)


@business_whitelist(methods=['POST'])
def workspace_draft(patient,encounter,kind):
    guard('03');person=P.patient_doc(ident(patient));P.encounter_context(person,ident(encounter))
    if kind not in ('create','pause'):frappe.throw('工作区草稿类型无效。')
    return latest_extra(digest([patient,encounter,kind]),'workspace_draft',frappe.session.user)


def retained_rows(patient,encounter,episode=None):
    person,_,visit,process=context(patient,encounter,episode)
    source=process['episode'] if process else None
    role=labels(source or {}).get('responsible_physician_name') or '按原业务责任队列核对'
    values=[]
    for section,label,next_page in [('treatments','既有排程与执行','rehab-schedule'),('assessments','评估报告','rehab-assessments'),('followups','随访计划','rehab-followups')]:
        count=P.count_for(person,visit,section,{},view=True,episode=process)
        values.append(dict(name=section,label=label,state=(str(count)+' 条已保留') if count is not None else '当前岗位不能完整核对',
            next='按原业务状态继续追踪',responsible=role,href='/desk/'+next_page+'?patient='+patient))
    values.extend([dict(name='documents',label='临床文书与签名',state='按原版本保留',next='待签、验签与归档回执独立处理',responsible=role,href='/desk/rehab-patients/'+patient),
        dict(name='finance',label='费用与入账回执',state='不随疗程结束或出院删除',next='由费用业务继续核实，不视为已入账',responsible='原费用责任队列',href='/desk/rehab-charge-queue?patient='+patient)])
    return values


@business_whitelist(methods=['POST'])
def discharge_details(patient,encounter):
    guard();person,_,visit,_=context(patient,encounter)
    if not visit or visit['kind']!='Inpatient Record' or visit.get('status')!='Discharged':frappe.throw('请选择明确已出院的住院就诊。')
    return dict(source=visit,rows=retained_rows(patient,encounter),notice='出院只改变当前就诊的在治筛选；历史和未结事项继续保留。')


@business_whitelist(methods=['POST'])
def stop_preview(patient,encounter,rehab_order):
    guard('03');person,visit=H._visit(ident(patient),ident(encounter));order=H._order(ident(rehab_order),person,visit)
    if not H.can_stop():H._deny()
    candidates=hold_candidates(patient,encounter);rows=[r for r in candidates['tasks'] if r['rehab_order']==order.name]
    return dict(affected=rows,order=dict(name=order.name,therapy_type=order.therapy_type,status=order.status),
        token=digest([order.name,str(order.modified),serial(rows)]),notice='停止本医嘱后续治疗，不回退既有执行、签署和费用；不可通过恢复暂停重新启用已停止治疗。')


@business_whitelist(methods=['POST'])
def identity(patient):
    guard('02');from rehab.patient_mpi_api import get_identity,get_history
    return dict(index=get_identity(ident(patient)),history=quietly(lambda:get_history(patient)))


def check_notice_source(kind,name):
    if kind=='Rehab Document Workspace':
        from rehab.document_v10_store import read
        read(name)
    elif kind==H.HOLD:
        doc=frappe.get_doc(kind,name);H._visit(doc.patient,doc.encounter_key)
        if not H._can_show(doc):H._deny()
    elif kind==R.REFERRAL:R.read(name)
    elif kind in (S.CASE,O.CASE):case_read('inpatient' if kind==S.CASE else 'outpatient',name)
    else:frappe.throw('该提醒不属于患者中心。',frappe.PermissionError)


def notify_user(user,title,link,kind,name):
    from rehab.patient_v7_install import NOTICE_TYPE
    if not R.enabled(user) or not frappe.db.get_value('Notification Type',NOTICE_TYPE,'enabled'):
        return dict(user_name=frappe.db.get_value('User',user,'full_name') or '待核对',state='未登记',reason='人员或提醒类型不可用')
    point='v7_notice_'+uuid4().hex[:12];frappe.db.savepoint(point)
    try:
        # The title carries no patient identity. The protected business link
        # repeats the original clinical authority checks when opened.
        doc=frappe.get_doc(dict(doctype='Notification Log',type=NOTICE_TYPE,title=title,subject=title,
            for_user=user,from_user=frappe.session.user,link=link,document_type=kind,document_name=name,app='rehab')).insert(ignore_permissions=True)
        return dict(name=doc.name,recipient=user,user_name=frappe.db.get_value('User',user,'full_name') or '未登记姓名',state='站内提醒已登记',delivery='未证明外部送达',source_doctype=kind,source_name=name)
    except (frappe.ValidationError,frappe.PermissionError) as error:
        frappe.db.rollback(save_point=point);frappe.clear_messages()
        return dict(user_name=frappe.db.get_value('User',user,'full_name') or '未登记姓名',state='未登记',reason=str(error))


@business_whitelist(methods=['POST'])
def my_notices():
    from rehab.document_v10_store import queue_cache
    with queue_cache():return _my_notices()


def _my_notices():
    guard('05');from rehab.patient_v7_install import NOTICE_TYPE
    rows=frappe.get_list('Notification Log',filters={'for_user':frappe.session.user,'type':NOTICE_TYPE},fields=['name','title','link','read','creation','document_type','document_name'],order_by='creation desc,name',limit_page_length=101)
    result=[]
    for row in rows[:100]:
        if not quietly(lambda:(check_notice_source(row.document_type,row.document_name),True)[1],False):continue
        result.append(dict(name=row.name,title=row.title,link=row.link,read=bool(row.read),creation=str(row.creation)))
    return dict(rows=result,unread=sum(not row['read'] for row in result),notice='站内消息阅读与临床反馈确认分别记录；不代表外部渠道送达。')


@business_whitelist(methods=['POST'])
def read_notice(name):
    guard('05');doc=frappe.get_doc('Notification Log',ident(name));doc.check_permission('read')
    if doc.for_user!=frappe.session.user:frappe.throw('不能代替其他人员阅读提醒。',frappe.PermissionError)
    check_notice_source(doc.document_type,doc.document_name)
    frappe.db.set_value('Notification Log',doc.name,'read',1,update_modified=False)
    if not frappe.db.exists(OPERATION,{'actor':frappe.session.user,'action':'notice_read','target':doc.name}):
        ref_kind='document_workspace' if doc.document_type=='Rehab Document Workspace' else 'hold' if doc.document_type==H.HOLD else 'referral' if doc.document_type==R.REFERRAL else 'inpatient' if doc.document_type==S.CASE else 'outpatient'
        with controlled():
            frappe.get_doc(dict(doctype=OPERATION,actor=frappe.session.user,request_id=str(uuid4()),action='notice_read',target=doc.name,
                request_digest=digest([doc.name,frappe.session.user]),refs_json=canonical([dict(kind=ref_kind,name=doc.document_name)]),
                receipt_json=canonical(dict(status='Read',message='本人已阅读站内业务提醒，未改变临床办理状态。')),extra_json='{}')).insert(ignore_permissions=True)
    return dict(name=doc.name,read=True,clinical_status_changed=False)


@business_whitelist(methods=['POST'])
def hold_notifications(name):
    guard('03');check_notice_source(H.HOLD,ident(name))
    values=[];hold=frappe.get_doc(H.HOLD,name)
    for op in frappe.get_all(OPERATION,filters={'target':name,'action':['in',['pause','resume']]},fields=['extra_json','creation'],order_by='creation desc',limit_page_length=100):
        for item in json.loads(op.extra_json).get('notifications',[]):
            if not H.clinical_manager() and hold.paused_by!=frappe.session.user and item.get('recipient')!=frappe.session.user:continue
            result=dict(item,created_at=str(op.creation),read_state='阅读状态未获当前岗位授权')
            if item.get('name'):
                observed=frappe.get_all(OPERATION,filters={'target':item['name'],'action':'notice_read','actor':item.get('recipient')},fields=['creation'],limit_page_length=1)
                if observed:result['read_state']='本人已阅读（业务回执已留存）'
                elif frappe.db.exists('Notification Log',item['name']):
                    log=frappe.get_doc('Notification Log',item['name'])
                    if log.has_permission('read'):result['read_state']='消息已读' if log.read else '未取得已读确认'
                else:result['read_state']='原生消息已过保留期，无可调阅阅读回执'
            values.append(result)
    return dict(rows=values,notice='站内登记、消息已读与外部送达分别展示，不代替实际治疗恢复。')


@business_whitelist(methods=['POST'])
def drafts(patient='', encounter=''):
    guard('05');filters={'actor':frappe.session.user,'action':'referral_draft'}
    if patient:filters['patient']=ident(patient)
    if encounter:filters['encounter_key']=ident(encounter)
    result=[];seen=set()
    candidates=frappe.get_all(OPERATION,filters=filters,fields=['name','patient','encounter_key','extra_json','creation'],order_by='creation desc,name desc',limit_page_length=101)
    consumed=consumed_draft_roots({json.loads(row.extra_json).get('draft_root') or digest([row.patient,row.encounter_key]) for row in candidates})
    for row in candidates:
        values=json.loads(row.extra_json);subject=values.get('draft_root') or digest([row.patient,row.encounter_key])
        if subject in seen:continue
        seen.add(subject)
        if subject in consumed:continue
        if quietly(lambda:R.visit(row.patient,row.encounter_key)) is None:continue
        if values.get('referral_name') and quietly(lambda:R.read(values['referral_name'])) is None:continue
        result.append(dict(name=row.name,patient=row.patient,patient_name=P.patient_doc(row.patient).patient_name,
            encounter=row.encounter_key,values=values,saved_at=str(row.creation)))
    return result


def export_rights(kind, rows):
    if not P.allowed('Patient',{'patient_name'}):frappe.throw('患者身份字段授权已变化。',frappe.PermissionError)
    dt='Inpatient Record' if kind=='inpatient' else 'Patient Encounter'
    for row in rows:
        if not frappe.has_permission('Patient','export',doc=row['patient']) or not frappe.has_permission(dt,'export',doc=row['encounter_key'][3:]):
            frappe.throw('导出需同时具备患者和对应就诊的原生导出权限。',frappe.PermissionError)


def export_command(d,key):
    kind=d.get('kind','inpatient');case_api(kind)
    fields=d.get('fields')
    titles={'patient':'患者编码','patient_name':'患者姓名','risk':'风险维度','rule_version':'规则版本','status':'处理状态','department':'来源科室'}
    if not isinstance(fields,list) or not fields or len(set(fields))!=len(fields) or any(k not in titles for k in fields):frappe.throw('请选择有效且不重复的导出字段。')
    purpose=checked(R.text,d.get('purpose'),'导出用途',2000)
    if d.get('mask') not in ('code_only','full'):frappe.throw('请选择脱敏方式。')
    if d['mask']=='code_only' and 'patient_name' in fields:frappe.throw('患者编码模式不能导出姓名。')
    company=ident(d['company']);department=ident(d.get('department'),'科室',True)
    start,end=getdate(d['starts_on']),getdate(d['ends_on'])
    if start>end or (end-start).days>366:frappe.throw('导出日期须有效且不超过366天。')
    rows=_screening_queue(company,department,kind,starts_on=str(start),ends_on=str(end),all_rows=True,**{k:d.get(k,'') for k in ('risk','region','disease_group','status','search')})['rows']
    if len(rows)>500:frappe.throw('导出超过500条，请按科室或日期缩小范围。')
    export_rights(kind,rows)
    buffer=io.StringIO(newline='');writer=csv.writer(buffer);writer.writerow([titles[k] for k in fields])
    def cell(value):
        value=str(value or '')
        return "'"+value if value.lstrip().startswith(('=','+','-','@','\t','\r')) else value
    for row in rows:writer.writerow([cell(row.get(k)) for k in fields])
    refs=[dict(kind=kind,name=r['name']) for r in rows]
    # A valid empty report still remains bound to the requested current company.
    refs.append(dict(kind='company',name=company))
    extra=dict(filename='康复风险筛查台账-'+nowdate()+'.csv',content='\ufeff'+buffer.getvalue(),rows=rows,
        purpose=purpose,fields=fields,mask=d['mask'],kind=kind,company=company,department=department,as_of=str(now_datetime()),filters={k:d.get(k,'') for k in ('risk','region','disease_group','status','search')},grain='每条已登记筛查线索')
    return dict(status='Ready',count=len(rows),message='授权台账已生成；下载时重新校验权限。'),refs,'','','',extra


@business_whitelist(methods=['POST'])
def export_jobs():
    guard('04');result=[]
    for row in frappe.get_all(OPERATION,filters={'actor':frappe.session.user,'action':'screen_export'},fields=['name','creation'],order_by='creation desc,name',limit_page_length=30):
        doc=frappe.get_doc(OPERATION,row.name)
        receipt=quietly(lambda:operation_receipt(doc))
        if receipt is None:continue
        extra=json.loads(doc.extra_json)
        result.append(dict(name=row.name,title=extra['filename'],created_at=str(row.creation),status=receipt['status'],count=receipt['count'],
            company=extra['company'],department=extra.get('department'),purpose=extra['purpose'],download_url=receipt['download_url']))
    return dict(rows=result,notice='仅显示本人且仍可读取原始范围的报表；下载时再次核验原生导出权限，保留成功与拒绝审计。')


@business_whitelist(methods=['GET'])
def download_export(name):
    guard('04');doc=frappe.get_doc(OPERATION,ident(name))
    if doc.actor!=frappe.session.user or doc.action!='screen_export':frappe.throw('不能调阅其他人员的导出任务。',frappe.PermissionError)
    extra=json.loads(doc.extra_json)
    try:
        operation_receipt(doc);export_rights(extra['kind'],extra['rows'])
    except frappe.PermissionError:
        # A standalone GET has no clinical mutations to commit. Preserve only
        # the denied download audit before the rejected request rolls back.
        with controlled():
            frappe.get_doc(dict(doctype=OPERATION,actor=frappe.session.user,request_id=str(uuid4()),action='screen_download_denied',target=doc.name,
                request_digest=digest([doc.name,frappe.session.user,str(now_datetime())]),refs_json='[]',receipt_json=canonical(dict(status='Denied')),
                extra_json=canonical(dict(reason='当前来源或原生导出授权已变化')))).insert(ignore_permissions=True)
        frappe.db.commit()
        raise
    with controlled():
        frappe.get_doc(dict(doctype=OPERATION,actor=frappe.session.user,request_id=str(uuid4()),action='screen_download',
            request_digest=digest([doc.name,str(now_datetime())]),target=doc.name,refs_json=doc.refs_json,
            receipt_json=canonical({'status':'Downloaded'}),extra_json=canonical({'purpose':extra['purpose'],'fields':extra['fields'],'mask':extra['mask']}))).insert(ignore_permissions=True)
    # GET normally rolls back writes; retain only the authorized download audit.
    frappe.db.commit()
    frappe.local.response.filename=extra['filename'];frappe.local.response.filecontent=extra['content'].encode('utf-8')
    frappe.local.response.type='download';frappe.local.response.display_content_as='attachment'
