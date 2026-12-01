"""Assessment-driven recommendations and atomic selected assessment/treatment orders."""
from rehab.function_access import business_whitelist, business_functions
from datetime import date
import json
import re
import uuid
import frappe
from frappe.utils import now_datetime, today
from rehab.assessment_api import _visible_link, _read_task, _public_task, _check_links, _assignee, assign_assessments
from rehab.assessment_rules import digest, build_snapshot, snapshot_from_task, score_responses
from rehab.care_catalog import check_version
from rehab.knowledge_permissions import staff, reviewer
from rehab.knowledge_rules import confirmation
from rehab.permissions import is_manager
from rehab.protocol_rules import PROTOCOL, USE, EVENT, KINDS, STATES, normalize, canonical, text, selection, matches, protocol_operation, operation
from rehab.protocol_permissions import permission, fields_allowed, ORDER_FIELDS, ASSIGNMENT_FIELDS, SOURCE_FIELDS
from rehab.scheduling_writes import controlled_write

FIELDS = ('name', 'title', 'kind', 'company', 'family', 'version', 'status', 'category', 'impairment', 'review_due_on',
          'created_by', 'last_edited_by', 'reviewer', 'reviewed_by', 'reviewed_at', 'review_note', 'content_digest', 'modified')


def require_fields(doctype, fields):
    # A retained copy must never bypass later field-level restrictions on its source.
    if not fields_allowed(doctype, fields):
        deny('当前账号不能读取原单据的全部来源字段，不能展开或建立该批次快照。')


def deny(message='当前账号没有方案或医嘱分派权限。'):
    frappe.throw(message, frappe.PermissionError)


def checked(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ValueError as error:
        frappe.throw(str(error))
    except (TypeError, KeyError, OverflowError):
        frappe.throw('方案或分派内容无效，请核对输入。')


def access():
    if not staff():
        deny()


def can_write(doc=None):
    return bool(staff() and (is_manager() or set(business_functions()).intersection({
        'Rehab Physician', 'Rehab Therapist', 'Rehab Nurse', 'Rehab Clinical Reviewer'})) and
        (doc is None or doc.created_by == frappe.session.user or is_manager()))


def can_apply():
    return bool(staff() and (is_manager() or 'Rehab Physician' in business_functions()))


def read(dt, name, lock=False):
    access(); name = checked(text, name, '编号', 140)
    if lock:
        frappe.db.sql(f'select name from `tab{dt}` where name=%s for update nowait', (name,))
    doc = frappe.get_doc(dt, name, for_update=lock); doc.check_permission('read')
    if not permission(doc, 'read'):
        deny()
    return doc


def actor_lock():
    rows = frappe.db.sql('select enabled,user_type from tabUser where name=%s for update nowait', (frappe.session.user,), as_dict=True)
    if not rows or not rows[0].enabled or rows[0].user_type != 'System User':
        deny()


def family_lock(doc):
    if not frappe.db.sql(f'select name from `tab{PROTOCOL}` where family=%s and version=1 for update nowait', (doc.family,)):
        frappe.throw('方案原始版本不存在。')


def request_key(action, value):
    if not isinstance(value, str) or not re.fullmatch('[A-Za-z0-9_-]{8,128}', value):
        frappe.throw('请求编号无效。')
    return digest([frappe.session.user, action, value])


def save(doc, action):
    with protocol_operation(action):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc


def event(doc, action, reason):
    save(frappe.get_doc(dict(doctype=EVENT, protocol=doc.name, actor=frappe.session.user, action=action,
                           event_time=now_datetime(), reason=reason, content_digest=doc.content_digest)), 'event')


def version(doc, expected):
    checked(check_version, doc, expected)


def template_info(name):
    if not _visible_link('Patient Assessment Template', name):
        deny('您没有所选量表的读取权限。')
    from rehab.assessment_profile_sources import source,resolved_snapshot
    snapshot = checked(resolved_snapshot, source(name))
    from rehab.assessment_rules import total_bounds
    low, high = total_bounds(snapshot)
    return dict(name=name, template_digest=digest(snapshot), total_min=low, total_max=high)


def treatment_projects(value):
    return {row['therapy_type'] for row in value['items'] if row['kind']=='Treatment'}


def validate_links(value, check_rule=True, lock=False):
    from rehab.project_availability import require_active
    if value['rule'] and check_rule:
        info = template_info(value['rule']['template'])
        if info['template_digest'] != value['rule']['template_digest']:
            frappe.throw('推荐所用量表已更改，须重新核对版本和分数区间。')
        if value['rule']['minimum'] < info['total_min'] or value['rule']['maximum'] > info['total_max']:
            frappe.throw('推荐总分区间超出绑定量表的可计分范围。')
    for row in value['items']:
        if row['kind'] == 'Assessment':
            if template_info(row['template'])['template_digest'] != row['template_digest']:
                frappe.throw('方案评估项目的量表版本已变化，须重新审核方案。')
        elif not _visible_link('Therapy Type', row['therapy_type']):
            deny('您不能使用所选治疗项目。')
    require_active(treatment_projects(value), lock=lock)


def assign_content(doc, content):
    value = checked(normalize, content)
    if doc.kind and doc.kind != value['kind']:
        frappe.throw('同一方案系列不能改变用途，请另建方案。')
    validate_links(value)
    doc.update({key: value[key] for key in ('title', 'kind', 'category', 'impairment', 'review_due_on')})
    doc.content_json = canonical(value); doc.content_digest = digest(value)
    return value


def active(doc):
    return doc.status == 'Published' and str(doc.review_due_on) >= today()


def result(doc):
    from rehab.project_availability import unavailable
    content = json.loads(doc.content_json)
    dispatch_enabled = any(content['assessment_dispatch' if r['kind'] == 'Assessment' else 'treatment_dispatch'] for r in content['items'])
    from rehab.treatment_workstation_api import staff_name
    people={user:staff_name(user) for user in {doc.created_by,doc.last_edited_by,doc.reviewer,doc.reviewed_by} if user}
    return dict(protocol={key: doc.get(key) for key in FIELDS}, content=content,people=people,
                can_edit=doc.status == 'Draft' and can_write(doc),
                can_copy=can_write() and (doc.status not in ('Draft', 'In Review', 'Deleted') or can_write(doc)),
                can_review=doc.status == 'In Review' and reviewer() and doc.reviewer == frappe.session.user and
                           frappe.session.user not in (doc.created_by, doc.last_edited_by),
                can_remove=doc.status in ('Draft', 'Published') and (can_write(doc) or doc.reviewed_by == frappe.session.user),
                can_apply=active(doc) and can_apply() and dispatch_enabled and (doc.kind != 'Recommendation' or content['recommend_enabled'])
                          and not unavailable(treatment_projects(content)),
                review_overdue=str(doc.review_due_on) < today())


@business_whitelist()
def get_options(company=None):
    from rehab.project_availability import active_filters
    access()
    if company and not _visible_link('Company', company):
        deny()
    templates = [];unavailable_templates=[]
    for row in frappe.get_list('Patient Assessment Template', fields=['name'], limit_page_length=500):
        messages=list(getattr(frappe.local,'message_log',None) or [])
        try:
            templates.append(template_info(row.name))
        except frappe.PermissionError:raise
        except frappe.ValidationError as error:
            frappe.local.message_log=messages;unavailable_templates.append(dict(name=row.name,reason=str(error)))
            continue
    reviewers = []
    if company and can_write():
        for row in frappe.get_all('User', filters={'enabled': 1, 'user_type': 'System User'}, fields=['name', 'full_name'], limit_page_length=5000):
            if reviewer(row.name) and _visible_link('Company', company, row.name):
                reviewers.append(row)
    return dict(companies=frappe.get_list('Company', fields=['name'], limit_page_length=500), templates=templates,unavailable_templates=unavailable_templates,
                therapies=frappe.get_list('Therapy Type', filters=active_filters(), fields=['name'], limit_page_length=500),
                reviewers=reviewers, can_create=can_write(), can_apply=can_apply())


@business_whitelist()
def get_catalog(kind=None, company=None, category=None, impairment=None, status=None, search='', page=1,include_deleted=True):
    access(); page = checked(int, page)
    if not 1 <= page <= 10000:
        frappe.throw('页码无效。')
    filters = {}
    for key, value in (('kind', kind), ('company', company), ('category', category), ('impairment', impairment), ('status', status)):
        if value:
            filters[key] = checked(text, value, '检索条件', 140)
    if kind and kind not in KINDS or status and status not in STATES:
        frappe.throw('检索用途或状态无效。')
    if not status and not checked(confirmation,include_deleted,'包括已删除版本'):
        filters['status']=['!=','Deleted']
    if search:
        filters['title'] = ['like', '%' + checked(text, search, '方案检索', 100) + '%']
    rows = frappe.get_list(PROTOCOL, filters=filters, fields=list(FIELDS), order_by='modified desc,name desc', limit_start=(page-1)*20, limit_page_length=21)
    count=frappe.get_list(PROTOCOL,filters=filters,fields=[{'COUNT':'name','as':'total'}])[0].total
    return dict(protocols=rows[:20],total=count,page=page,has_more=len(rows)>20,can_create=can_write())


@business_whitelist()
def get_protocol(name):
    return result(read(PROTOCOL, name))


@business_whitelist()
def get_history(name, page=1):
    doc = read(PROTOCOL, name); page = checked(int, page)
    if not 1 <= page <= 10000:
        frappe.throw('页码无效。')
    rows = frappe.get_list(EVENT, filters={'protocol': doc.name}, fields=['name','actor', 'action', 'event_time', 'reason'],
                           order_by='creation desc,name desc', limit_start=(page-1)*50, limit_page_length=51)
    from rehab.treatment_workstation_api import staff_name
    total=frappe.get_list(EVENT,filters={'protocol':doc.name},fields=[{'COUNT':'name','as':'total'}])[0].total
    return dict(events=[dict(row,actor_name=staff_name(row.actor)) for row in rows[:50]],total=total,page=page,has_more=len(rows)>50)


@business_whitelist(methods=['POST'])
@controlled_write
def create_protocol(company, content, request_id, copy_from=None):
    access()
    if not can_write() or not _visible_link('Company', company):
        deny()
    value = checked(normalize, content); key = request_key('create', request_id); payload = digest([company, value, copy_from]); actor_lock()
    rows = frappe.db.sql(f'select name,request_payload_digest from `tab{PROTOCOL}` where request_key=%s for update', (key,), as_dict=True)
    if rows:
        if rows[0].request_payload_digest != payload:
            frappe.throw('此请求编号已用于不同内容。')
        return {**get_protocol(rows[0].name), 'reused': True}
    family = uuid.uuid4().hex; number = 1
    if copy_from:
        old = read(PROTOCOL, copy_from); family_lock(old)
        if old.company != company or old.kind != value['kind'] or old.status in ('Draft', 'In Review', 'Deleted') and not can_write(old):
            deny()
        family = old.family
        number = max(r[0] for r in frappe.db.sql(f'select version from `tab{PROTOCOL}` where family=%s for update', (family,))) + 1
        if number > 100:
            frappe.throw('每个方案系列最多 100 个版本。')
    doc = frappe.get_doc(dict(doctype=PROTOCOL, company=company, family=family, version=number, version_key=digest([company, family, number]),
                             status='Draft', created_by=frappe.session.user, last_edited_by=frappe.session.user, request_key=key, request_payload_digest=payload))
    assign_content(doc, value); save(doc, 'create'); event(doc, 'created', '建立方案草稿')
    return {**get_protocol(doc.name), 'reused': False}


@business_whitelist(methods=['POST'])
@controlled_write
def update_protocol(name, expected_modified, content):
    doc = read(PROTOCOL, name, True); version(doc, expected_modified)
    if doc.status != 'Draft' or not can_write(doc):
        deny()
    assign_content(doc, content); doc.last_edited_by = frappe.session.user; save(doc, 'edit'); event(doc, 'edited', '编辑方案草稿')
    return get_protocol(name)


def prevent_default_overlap(doc, value):
    if not value['recommend_default']:
        return
    rows = frappe.db.sql(f"select family,content_json from `tab{PROTOCOL}` where company=%s and status='Published' and kind='Recommendation' "
        "and category=%s and impairment=%s and review_due_on>=%s limit 501 for update nowait",
        (doc.company, value['category'], value['impairment'], today()), as_dict=True)
    if len(rows) > 500:
        frappe.throw('同一分类的默认规则过多，请先整理已发布方案。')
    rule = value['rule']
    for row in rows:
        other = json.loads(row.content_json); r = other['rule']
        if row.family != doc.family and other['recommend_enabled'] and other['recommend_default'] and r['template'] == rule['template'] and r['template_digest'] == rule['template_digest'] and max(r['minimum'], rule['minimum']) <= min(r['maximum'], rule['maximum']):
            frappe.throw('同一量表版本、类型及功能障碍的默认推荐总分区间不能重叠。')


@business_whitelist(methods=['POST'])
@controlled_write
def change_protocol(name, expected_modified, action, reason, assigned_reviewer=None, clinical_confirmed=None, rights_confirmed=None):
    doc = read(PROTOCOL, name); family_lock(doc); doc = read(PROTOCOL, name, True); version(doc, expected_modified)
    reason = checked(text, reason, '审核或移除说明', 2000)
    if action == 'submit':
        if doc.status != 'Draft' or not can_write(doc):
            deny()
        if not assigned_reviewer or not reviewer(assigned_reviewer) or assigned_reviewer in (doc.created_by, doc.last_edited_by) or not _visible_link('Company', doc.company, assigned_reviewer):
            frappe.throw('请指定具有机构权限、不同于作者及编辑人的独立临床审核人。')
        validate_links(json.loads(doc.content_json)); doc.status = 'In Review'; doc.reviewer = assigned_reviewer
    elif action in ('return', 'publish'):
        if doc.status != 'In Review' or doc.reviewer != frappe.session.user or not reviewer() or frappe.session.user in (doc.created_by, doc.last_edited_by):
            deny()
        if action == 'return':
            doc.status = 'Draft'
        else:
            if not checked(confirmation, clinical_confirmed, '临床确认') or not checked(confirmation, rights_confirmed, '权属确认'):
                frappe.throw('请明确核对临床适用范围、默认值、来源及使用权属。')
            if str(doc.review_due_on) < today():
                frappe.throw('复审日期已过，不能发布。')
            value = checked(normalize, doc.content_json); validate_links(value)
            # Company row serializes overlapping default rules across separate families.
            frappe.db.sql('select name from tabCompany where name=%s for update nowait', (doc.company,))
            prevent_default_overlap(doc, value)
            for row in frappe.get_all(PROTOCOL, filters={'family': doc.family, 'status': 'Published'}, pluck='name', limit_page_length=0):
                old = read(PROTOCOL, row, True); old.status = 'Superseded'; old.active_key = None; save(old, 'transition'); event(old, 'superseded', '新版本发布：' + doc.name)
            doc.update(dict(status='Published', reviewed_by=frappe.session.user, reviewed_at=now_datetime(), active_key=digest([doc.company, doc.family])))
    elif action in ('delete', 'withdraw'):
        if doc.status not in (('Draft', 'Published') if action == 'delete' else ('Published',)) or not (can_write(doc) or doc.reviewed_by == frappe.session.user):
            deny()
        doc.status = 'Deleted' if action == 'delete' else 'Withdrawn'; doc.active_key = None
    else:
        frappe.throw('方案操作无效。')
    doc.review_note = reason; save(doc, 'transition'); event(doc, action, reason)
    return get_protocol(name)


def source_result(name, patient=None, company=None, lock=False):
    require_fields('Rehab Assessment Task', SOURCE_FIELDS)
    doc = _read_task(name, lock=lock); value = _public_task(doc)
    from rehab.clinical_v8_reports import assert_usable
    assert_usable(doc)
    required = ('name', 'patient', 'company', 'assessment_template', 'template_digest', 'total_score', 'status', 'docstatus', 'submitted_at', 'responses')
    if any(k not in value for k in required) or value['status'] != 'Completed' or value['docstatus'] != 1:
        deny('推荐须使用有权限读取全部计分字段的已归档评估。')
    if patient and value['patient'] != patient or company and value['company'] != company:
        frappe.throw('来源评估的患者或机构不一致。')
    snapshot = snapshot_from_task(value)
    from rehab.assessment_profile_rules import ALGORITHM as OPTIONS,PROFILE
    if snapshot['algorithm']==OPTIONS:
        from rehab.assessment_profile_sources import source
        from rehab.insurance_current import current_sources,read_doc
        source(doc.assessment_template)
        frozen=snapshot['scoring_profile']
        with current_sources():current=read_doc(PROFILE,frozen['definition'])
        if current.status not in ('Published','Superseded') or current.content_digest!=frozen['content_digest']:frappe.throw('来源评估的评分规则已停用或不一致，不能用于新的治疗方案推荐；原始评估仍保留。')
    answers = [{k: r.get(k) for k in ('idx', 'answered', 'score')} for r in value['responses']]
    _, total = checked(score_responses, snapshot, answers, complete=True)
    if digest(snapshot) != value['template_digest'] or total != value['total_score']:
        frappe.throw('来源评估摘要或计分不一致。')
    return {key: (str(value[key]) if key == 'submitted_at' else value[key]) for key in required if key not in ('responses',)}


@business_whitelist(methods=['GET'])
def recommendation_sources(company='',search='',page=1):
    """Only native, currently usable completed assessments enter the picker."""
    access();require_fields('Rehab Assessment Task',SOURCE_FIELDS)
    from rehab.patient_center_api import patient_doc,literal
    if isinstance(page,bool):frappe.throw('页码无效。')
    page=checked(int,page)
    if not 1<=page<=10000:frappe.throw('页码无效。')
    company=checked(text,company,'机构',140,True)
    search=checked(text,search,'评估检索词',100,True)
    if company and not _visible_link('Company',company):deny()
    filters=dict(status='Completed',docstatus=1,**(dict(company=company) if company else {}))
    terms=None
    if search:
        require_fields('Patient',{'patient_name'})
        patients=frappe.get_list('Patient',fields=['name'],or_filters=[['name','like',literal(search)],['patient_name','like',literal(search)]],limit_page_length=1001)
        if len(patients)>1000:frappe.throw('患者检索结果过多，请缩小姓名或编号范围。')
        terms=[['name','like',literal(search)],['patient','in',[p.name for p in patients] or ['__no_visible_patient__']]]
    candidates=frappe.get_list('Rehab Assessment Task',filters=filters,or_filters=terms,fields=['name'],
        order_by='submitted_at desc,name desc',limit_page_length=1001)
    if len(candidates)>1000:frappe.throw('已归档评估超过完整核验范围，请选择机构或输入患者/评估编号。')
    rows=[];unavailable=0
    for row in candidates:
        messages=list(getattr(frappe.local,'message_log',None) or [])
        try:
            source=source_result(row.name)
            person=patient_doc(source['patient'])
        except frappe.PermissionError:
            frappe.local.message_log=messages
            continue
        except frappe.ValidationError:
            frappe.local.message_log=messages
            unavailable+=1
            continue
        rows.append(dict(source,patient_name=person.patient_name))
    start=(page-1)*20
    return dict(rows=rows[start:start+20],total=len(rows),page=page,has_more=len(rows)>start+20,unavailable=unavailable)


@business_whitelist()
def get_recommendations(source_assessment, category, impairment):
    from rehab.project_availability import unavailable
    access(); source = source_result(source_assessment)
    category = checked(text, category, '类型', 100); impairment = checked(text, impairment, '功能障碍', 100)
    rows = frappe.get_list(PROTOCOL, filters={'kind': 'Recommendation', 'company': source['company'], 'category': category,
        'impairment': impairment, 'status': 'Published', 'review_due_on': ['>=', today()]}, fields=['name', 'content_json'], limit_page_length=501)
    if len(rows) > 500:
        frappe.throw('匹配范围超过 500 个方案，请先整理规则。')
    values = [(row, checked(normalize, row.content_json)) for row in rows]
    blocked = unavailable(project for _, value in values for project in treatment_projects(value))
    found = []
    for row, value in values:
        if not blocked.intersection(treatment_projects(value)) and matches(value, source, category, impairment):
            found.append(dict(name=row.name, title=value['title'], default=value['recommend_default'], description=value['description']))
    found.sort(key=lambda r: (not r['default'], r['title'], r['name']))
    return dict(source=source, recommendations=found, default_protocol=next((r['name'] for r in found if r['default']), None))


def iso(value, label):
    try:
        result = date.fromisoformat(value).isoformat()
        if result != value:
            raise ValueError()
        return result
    except (ValueError, TypeError):
        frappe.throw(label + '无效。')


def prepare_use(doc, payload, lock=False):
    if not active(doc) or not can_apply():
        deny('只能由康复管理者或医生使用当前有效发布方案。')
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            frappe.throw('分派内容不是有效 JSON。')
    fields = {'patient', 'care_setting', 'department', 'source_assessment', 'selected', 'overrides', 'reason', 'acknowledged'}
    if not isinstance(payload, dict) or set(payload) != fields:
        frappe.throw('分派字段无效。')
    if not checked(confirmation, payload['acknowledged'], '分派确认'):
        frappe.throw('请逐项核对患者、默认值及派工内容。')
    patient = checked(text, payload['patient'], '患者', 140); _check_links(patient, doc.company)
    if payload['care_setting'] not in ('Outpatient', 'Inpatient', 'Bedside') or not _visible_link('Medical Department', payload['department']):
        deny('就诊场景或科室无效。')
    reason = checked(text, payload['reason'], '本次适用依据', 2000)
    value = checked(normalize, doc.content_json); validate_links(value, check_rule=False, lock=lock)
    selected = checked(selection, value, payload['selected'])
    for kind, dt, fields in (('Treatment', 'Rehab Order', ORDER_FIELDS), ('Assessment', 'Rehab Assessment Task', ASSIGNMENT_FIELDS)):
        if any(item['kind'] == kind for item in selected):
            require_fields(dt, fields)
    source = source_result(payload['source_assessment'], patient, doc.company, lock) if payload['source_assessment'] else None
    if doc.kind == 'Recommendation' and (not source or not matches(value, source, value['category'], value['impairment'])):
        frappe.throw('当前评估结果不匹配本方案，或方案推荐已关闭。')
    overrides = payload['overrides']
    if not isinstance(overrides, list) or len(overrides) != len(selected) or not all(isinstance(r, dict) and isinstance(r.get('key'), str) for r in overrides):
        frappe.throw('请填写每一个所选项目的本次分派内容。')
    mapping = {r['key']: r for r in overrides}
    if len(mapping) != len(overrides) or set(mapping) != {r['key'] for r in selected}:
        frappe.throw('分派内容必须与所选项目逐项对应。')
    prepared = []
    for item in selected:
        over = mapping[item['key']]
        if item['kind'] == 'Assessment':
            if set(over) != {'key', 'assignee', 'due_date'}:
                frappe.throw('评估分派字段无效。')
            _assignee(over['assignee'], item['role'], patient, doc.company)
            prepared.append(dict(key=item['key'], kind='Assessment', template=item['template'], template_digest=item['template_digest'],
                                 stage=item['stage'], role=item['role'], assignee=over['assignee'], due_date=iso(over['due_date'], '评估到期日期')))
        else:
            allowed = {'key', 'clinical_reviewer', 'assigned_therapist', 'start_date', 'end_date', 'sessions_planned', 'frequency', 'clinical_notes', 'order_term', 'inpatient_record', 'prescription_json'}
            if set(over) != allowed:
                frappe.throw('治疗草稿字段无效。')
            row = {k: over[k] if over[k] is not None else item[k] for k in ('sessions_planned', 'frequency', 'clinical_notes', 'order_term')}
            row['sessions_planned'] = checked(int, row['sessions_planned'])
            if isinstance(over['sessions_planned'], bool) or str(row['sessions_planned']) != str(over['sessions_planned'] if over['sessions_planned'] is not None else item['sessions_planned']) or not 1 <= row['sessions_planned'] <= 10000:
                frappe.throw('本次治疗次数须为 1 至 10000 的整数。')
            row['frequency'] = checked(text, row['frequency'], '本次频次说明', 140)
            row['clinical_notes'] = checked(text, row['clinical_notes'], '本次医嘱内容', 2000)
            if row['order_term'] not in ('', 'Long Term', 'Temporary'):
                frappe.throw('本次医嘱期限无效。')
            for user, role in ((over['clinical_reviewer'], 'Rehab Clinical Reviewer'), (over['assigned_therapist'], 'Rehab Therapist')):
                if not user and role == 'Rehab Therapist':
                    continue
                state = frappe.db.get_value('User', user, ['enabled', 'user_type'], as_dict=True)
                if not state or not state.enabled or state.user_type != 'System User' or user != 'Administrator' and role not in business_functions(user):
                    frappe.throw('临床签收医生或治疗师账号无效。')
                _check_links(patient, doc.company, user)
            start = iso(over['start_date'], '治疗开始日期'); end = iso(over['end_date'], '治疗结束日期') if over['end_date'] else None
            if end and end < start:
                frappe.throw('治疗结束日期不能早于开始日期。')
            prepared.append(dict(key=item['key'], kind='Treatment', therapy_type=item['therapy_type'], **row,
                clinical_reviewer=over['clinical_reviewer'], assigned_therapist=over['assigned_therapist'] or None, start_date=start, end_date=end,
                inpatient_record=over['inpatient_record'] or None, prescription_json=over['prescription_json'] or None,
                protocol_defaults_json=canonical(item['defaults'])))
    if any(r['kind'] == 'Treatment' for r in prepared) and not frappe.has_permission('Rehab Order', 'create'):
        deny('当前账号不能开立康复医嘱。')
    for item in prepared:
        if item['kind'] == 'Treatment':
            fields = {k: v for k, v in item.items() if k not in ('kind', 'key', 'protocol_defaults_json')}
            probe = frappe.get_doc(dict(doctype='Rehab Order', patient=patient, company=doc.company,
                care_setting=payload['care_setting'], clinical_department=payload['department'], **fields))
            probe.set('__islocal', 1); probe.status = 'Draft'; probe.docstatus = 0
            # Invoke only our controller's read-only validation, not arbitrary document hooks.
            probe.validate()
    return dict(patient=patient, company=doc.company, care_setting=payload['care_setting'], department=payload['department'],
                source=source, reason=reason, items=prepared, protocol_content=value)


@business_whitelist(methods=['POST'])
def preview_use(name, expected_modified, payload):
    doc = read(PROTOCOL, name); version(doc, expected_modified)
    return dict(preview=prepare_use(doc, payload), writes_performed=False)


@business_whitelist(methods=['POST'])
@controlled_write
def apply_protocol(name, expected_modified, payload, request_id):
    access()
    if not can_apply():
        deny()
    actor_lock(); key = request_key('apply', request_id)
    raw = checked(json.loads, payload) if isinstance(payload, str) else payload
    signature = digest([name, expected_modified, raw])
    existing = frappe.db.sql(f'select name,request_payload_digest from `tab{USE}` where request_key=%s for update', (key,), as_dict=True)
    if existing:
        if existing[0].request_payload_digest != signature:
            frappe.throw('此请求编号已用于不同的分派内容。')
        return {**get_use(existing[0].name), 'reused': True}
    doc = read(PROTOCOL, name); family_lock(doc); doc = read(PROTOCOL, name, True); version(doc, expected_modified)
    data = prepare_use(doc, raw, lock=True)
    frappe.db.sql('select name from tabPatient where name=%s for update nowait', (data['patient'],))
    frappe.db.savepoint('rehab_protocol_apply')
    try:
        receipt = frappe.get_doc(dict(doctype=USE, protocol=doc.name, patient=data['patient'], company=doc.company,
            source_assessment=(data['source'] or {}).get('name'), actor=frappe.session.user, status='Building', content_digest=doc.content_digest,
            input_json=canonical(data), request_key=key, request_payload_digest=signature))
        save(receipt, 'apply'); generated = {'assessments': [], 'orders': []}
        for index, item in enumerate(data['items']):
            if item['kind'] == 'Assessment':
                output = assign_assessments(data['patient'], doc.company, data['care_setting'], data['department'], item['stage'], item['due_date'],
                    [{'template': item['template'], 'assignee': item['assignee'], 'role': item['role']}], remarks=data['reason'],
                    request_id=digest([receipt.name, index]))
                if len(output['tasks']) != 1 or output['tasks'][0].get('template_digest') != item['template_digest']:
                    frappe.throw('实际生成的评估任务版本与方案不一致，整批未保存。')
                generated['assessments'].append(output['tasks'][0]['name'])
            else:
                fields = {k: v for k, v in item.items() if k not in ('kind', 'key')}
                order = frappe.get_doc(dict(doctype='Rehab Order', patient=data['patient'], company=doc.company, care_setting=data['care_setting'],
                    clinical_department=data['department'], protocol_use=receipt.name, protocol_item_key=item['key'], **fields))
                with protocol_operation('apply'):
                    order.insert()
                generated['orders'].append(order.name)
        receipt.status = 'Applied'; receipt.result_json = canonical(generated); save(receipt, 'apply')
        event(doc, 'applied', '分派留痕：' + receipt.name)
        outcome = get_use(receipt.name)
    except Exception:
        try:
            frappe.db.rollback(save_point='rehab_protocol_apply')
        except Exception:
            # MariaDB may already have rolled back the whole transaction after
            # a deadlock. Preserve the original retryable error in that case.
            frappe.db.rollback()
        raise
    return {**outcome, 'reused': False}


@business_whitelist()
def get_use(name):
    doc = read(USE, name)
    if doc.status != 'Applied':
        frappe.throw('此分派尚未完整保存。')
    values = json.loads(doc.result_json)
    if doc.source_assessment:
        source_result(doc.source_assessment, doc.patient, doc.company)
    for dt, names in (('Rehab Order', values['orders']), ('Rehab Assessment Task', values['assessments'])):
        if names:
            require_fields(dt, ORDER_FIELDS if dt == 'Rehab Order' else ASSIGNMENT_FIELDS)
        if any(not _visible_link(dt, name) for name in names):
            deny('您当前不能读取本批次的全部源单据。')
    return dict(use=dict(name=doc.name, protocol=doc.protocol, patient=doc.patient, company=doc.company, source_assessment=doc.source_assessment,
                         actor=doc.actor, status=doc.status, creation=doc.creation), result=values, snapshot=json.loads(doc.input_json))


@business_whitelist()
def get_use_options(name, patient=None, source_assessment=None):
    doc = read(PROTOCOL, name)
    if not active(doc) or not can_apply():
        deny()
    from rehab.project_availability import require_active
    require_active(treatment_projects(json.loads(doc.content_json)))
    source = source_result(source_assessment, company=doc.company) if source_assessment else None
    if source:
        if patient and patient != source['patient']:
            frappe.throw('患者与来源评估不一致。')
        patient = source['patient']
    _check_links(patient, doc.company)
    users = []
    eligible = {'Rehab Physician', 'Rehab Clinical Reviewer', 'Rehab Therapist', 'Rehab Nurse'}
    for row in frappe.get_all('User', filters={'enabled': 1, 'user_type': 'System User'}, fields=['name', 'full_name'], limit_page_length=5000):
        roles = sorted(eligible.intersection(business_functions(row.name)))
        if (roles or row.name == 'Administrator') and _visible_link('Patient', patient, row.name) and _visible_link('Company', doc.company, row.name):
            users.append(dict(name=row.name, full_name=row.full_name, roles=roles))
    return dict(patient=patient, source=source, users=users,
                departments=frappe.get_list('Medical Department', fields=['name'], limit_page_length=500))


def validate_order_provenance(doc, method=None):
    fields = ('protocol_use', 'protocol_item_key', 'protocol_defaults_json'); old = doc.get_doc_before_save()
    if old:
        if any(str(doc.get(k) or '') != str(old.get(k) or '') for k in fields):
            frappe.throw('方案来源和原始默认值不能改写；请在本次临床医嘱字段中记录调整。', frappe.PermissionError)
        if old.get('protocol_use') and any(doc.get(k) != old.get(k) for k in ('patient', 'company', 'therapy_type')):
            frappe.throw('方案生成的草稿不能更换患者、机构或治疗项目，请重新分派。')
        return
    if not any(doc.get(k) for k in fields):
        return
    if operation() != 'apply' or not all(doc.get(k) for k in fields):
        deny('方案来源只能通过工作台分派建立。')
    use = frappe.get_doc(USE, doc.protocol_use)
    rows = json.loads(use.input_json)['items']
    row = next((r for r in rows if r['key'] == doc.protocol_item_key and r['kind'] == 'Treatment'), None)
    if use.status != 'Building' or use.actor != frappe.session.user or use.patient != doc.patient or use.company != doc.company or not row or row['protocol_defaults_json'] != doc.protocol_defaults_json or row['therapy_type'] != doc.therapy_type:
        frappe.throw('治疗草稿与分派来源不一致。')
