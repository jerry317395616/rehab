"""Versioned department question bank and composable questionnaire snapshots."""
from rehab.function_access import business_whitelist
import copy
import json
import uuid

import frappe
from frappe.model import get_permitted_fields
from frappe.utils import now_datetime
from rehab import followup_api as F
from rehab.assessment_rules import digest
from rehab.care_catalog import check_version
from rehab.followup_bank_permissions import QUESTION, QUESTIONNAIRE, EVENT, ITEM, reader, roles, manager
from rehab.followup_rules import (SCHEMA_V2, bank_question_key, canonical, followup_operation,
                                 number, parsed, questions, text)

PARENTS = (QUESTION, QUESTIONNAIRE)
FIELDS = ('name', 'title', 'company', 'department', 'created_by', 'family', 'version', 'status',
          'reference', 'content_digest', 'copied_from', 'published_by', 'published_at', 'review_note',
          'retired_by', 'retired_at', 'retirement_reason', 'modified')


def access():
    if frappe.session.user == 'Guest':frappe.throw('请先使用医院账号登录。', frappe.AuthenticationError)
    if not reader():F.deny('当前系统账号没有随访题库读取权限。')


def can_author():
    return manager() or bool(set(F.ROLES + F.CLINICAL_ROLES).intersection(roles()))


def can_publish():
    return frappe.session.user == 'Administrator' or bool(set(F.CLINICAL_ROLES).intersection(roles()))


def editable(doc):
    return can_author() and doc.status == 'Draft' and (manager() or doc.created_by == frappe.session.user)


def changeable(doc):
    return can_author() and (manager() or doc.created_by == frappe.session.user or 'Rehab Clinical Reviewer' in roles())


def history_allowed(doc):
    return bool(manager() or doc.created_by == frappe.session.user or {'Rehab Clinical Reviewer', 'Rehab Auditor'}.intersection(roles()))


def scope(company, department, lock=False):
    access()
    if not F._visible_link('Company', company) or not F._visible_link('Medical Department', department):F.deny()
    if lock:frappe.db.sql('select name from tabCompany where name=%s for update', (company,))


def read(doctype, name, lock=False):
    access()
    if doctype not in (*PARENTS, EVENT):F.deny()
    doc = frappe.get_doc(doctype, F.rule(text, name, '题库版本', 140), for_update=lock)
    doc.check_permission('read')
    required = {'company', 'department', 'created_by', 'status'} | (
        {'before_json', 'after_json', 'target_doctype', 'target_name', 'actor', 'reason', 'event_time'}
        if doctype == EVENT else set(FIELDS)-{'name', 'modified'} | ({'definition_json'} if doctype == QUESTION else set()))
    if not required.issubset(set(get_permitted_fields(doctype, user=frappe.session.user, permission_type='read'))):
        F.deny('当前岗位无权读取题库版本所需字段。')
    table_fields = ('diagnoses','items') if doctype == QUESTIONNAIRE else ('diagnoses',)
    levels = set(doc.meta.get_permlevel_access(permission_type='read',user=frappe.session.user))
    if frappe.session.user != 'Administrator' and any((doc.meta.get_field(field).permlevel or 0) not in levels for field in table_fields):
        F.deny('当前岗位无权读取题库子表字段。')
    if 'diagnosis' not in set(get_permitted_fields('Rehab Followup Disease',parenttype=doctype,user=frappe.session.user,permission_type='read')):
        F.deny('当前岗位无权读取题库关联病种字段。')
    if doctype == QUESTIONNAIRE and not {'question','question_digest','required','snapshot_json'}.issubset(
            set(get_permitted_fields(ITEM,parenttype=doctype,user=frappe.session.user,permission_type='read'))):
        F.deny('当前岗位无权读取问卷题目字段。')
    if doctype in PARENTS and (doc.content_digest != digest(body(doc)) or doc.version_key != digest([doc.company,doc.department,doc.family,doc.version])):
        frappe.throw('题库原始内容或版本摘要无效，请核对来源。')
    if doctype == EVENT:validate_event(doc)
    return doc


def locked(doctype, name, expected_modified):
    original = read(doctype, name);scope(original.company, original.department, True)
    doc = read(doctype, name, True);check_version(doc, expected_modified)
    return doc


def diseases(value):
    value = F.rule(parsed, value)
    if not isinstance(value, list) or len(value) > 50 or any(not isinstance(v, str) for v in value) or len(set(value)) != len(value):
        frappe.throw('关联病种须为不重复的病种清单，最多50项。')
    for name in value:
        if not F._visible_link('Diagnosis', name):F.deny('关联病种不在当前字典读取范围。')
    return sorted(value)


def diagnosis_names(doc):return sorted(r.diagnosis for r in doc.get('diagnoses', []))


def body(doc):
    value = dict(company=doc.company, department=doc.department, title=doc.title,
                 diagnoses=diagnosis_names(doc), reference=doc.reference)
    if doc.doctype == QUESTION:value['definition'] = json.loads(doc.definition_json)
    elif doc.doctype == QUESTIONNAIRE:
        value['items'] = [dict(question=r.question, question_digest=r.question_digest,
                              required=bool(r.required), snapshot=json.loads(r.snapshot_json)) for r in doc.items]
    else:frappe.throw('未知题库对象。')
    return value


def validate_document(doc):
    scope(doc.company, doc.department)
    if doc.status not in ('Draft', 'Published', 'Retired') or doc.version_key != digest([doc.company, doc.department, doc.family, doc.version]):
        frappe.throw('题库状态或版本标识无效。')
    if len(set(diagnosis_names(doc))) != len(doc.diagnoses):frappe.throw('关联病种不能重复。')
    diseases(diagnosis_names(doc))
    if doc.doctype == QUESTION:
        value = F.rule(questions, [json.loads(doc.definition_json)], SCHEMA_V2)[0]
        if 'source' in value or value['key'] != 'q'+doc.family or value['label'] != doc.title or value['kind'] != doc.kind or canonical(value) != doc.definition_json:
            frappe.throw('题库题目内容与版本不一致。')
    else:
        if not 1 <= len(doc.items) <= 40 or len({r.question for r in doc.items}) != len(doc.items):
            frappe.throw('每份问卷须选择1至40个不重复的题目版本。')
        union = set()
        for row in doc.items:
            original = read(QUESTION, row.question)
            if original.company != doc.company or original.department != doc.department or original.content_digest != row.question_digest:
                frappe.throw('问卷题目须来自同一机构及科室，且原始版本摘要须一致。')
            expected = json.loads(original.definition_json);expected['required'] = bool(row.required)
            if row.snapshot_json != canonical(expected):frappe.throw('问卷题目快照不一致。')
            if operation_is_publish() and original.status != 'Published':frappe.throw('问卷包含未发布或已停用的题目，请替换后发布。')
            union.update(diagnosis_names(original))
        if not union.issubset(set(diagnosis_names(doc))):frappe.throw('问卷关联病种须包含所选题目的病种范围。')
    if doc.content_digest != digest(body(doc)):frappe.throw('题库内容摘要不一致。')


def operation_is_publish():
    from rehab.followup_rules import operation
    return operation() == 'bank_publish'


def validate_event(doc):
    scope(doc.company, doc.department)
    if doc.target_doctype not in PARENTS or not doc.target_name or not doc.created_by or not doc.event_time:
        frappe.throw('题库事件来源不完整。')
    for field in ('before_json', 'after_json'):
        value = json.loads(doc.get(field))
        if canonical(value) != doc.get(field):frappe.throw('题库事件内容格式无效。')
    linked=set(json.loads(doc.before_json).get('diagnoses',[])) | set(json.loads(doc.after_json).get('diagnoses',[]))
    if not linked.issubset(set(diagnosis_names(doc))):frappe.throw('题库历史须保留操作前后的全部病种读取范围。')
    if doc.event_digest != digest(dict(target=[doc.target_doctype, doc.target_name], action=doc.action,
        actor=doc.actor, before=json.loads(doc.before_json), after=json.loads(doc.after_json), reason=doc.reason)):
        frappe.throw('题库事件摘要不一致。')


def save(doc, action):
    with followup_operation(action):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)


def snapshot(doc):return dict(status=doc.status, version=doc.version, **body(doc))


def event(doc, action, before=None, reason='', deleted=False):
    after = dict(deleted=True, title=doc.title) if deleted else snapshot(doc)
    value = frappe.get_doc(dict(doctype=EVENT, company=doc.company, department=doc.department,
        diagnoses=[dict(diagnosis=name) for name in sorted(set(diagnosis_names(doc)) | set((before or {}).get('diagnoses',[])))], status=doc.status,
        title=doc.title, target_doctype=doc.doctype, target_name=doc.name, created_by=doc.created_by,
        action=action, actor=frappe.session.user, reason=reason, event_time=now_datetime(),
        before_json=canonical(before or {}), after_json=canonical(after)))
    value.event_digest = digest(dict(target=[doc.doctype, doc.name], action=action, actor=value.actor,
        before=before or {}, after=after, reason=reason))
    save(value, 'bank_event')
    return value


def public(doc):
    value = {field:doc.get(field) for field in FIELDS}
    value['diagnoses'] = diagnosis_names(doc)
    result = dict(**{('question' if doc.doctype == QUESTION else 'questionnaire'):value},
                  can_edit=editable(doc), can_change=changeable(doc) and doc.status in ('Draft', 'Published'),
                  can_publish=changeable(doc) and can_publish() and doc.status == 'Draft', can_history=history_allowed(doc))
    if doc.doctype == QUESTION:result['definition'] = json.loads(doc.definition_json)
    else:result['items'] = [dict(question=r.question, required=bool(r.required), definition=json.loads(r.snapshot_json)) for r in doc.items]
    return result


def get_question(name):return public(read(QUESTION, name))
def get_questionnaire(name):return public(read(QUESTIONNAIRE, name))


def get_event(name):
    doc = read(EVENT, name)
    return dict(event={k:doc.get(k) for k in ('name','title','company','department','target_doctype','target_name','action','actor','reason','event_time','modified')},
                before=json.loads(doc.before_json), after=json.loads(doc.after_json))


def deletion_proof(doctype,name):
    access()
    if doctype not in PARENTS:F.deny()
    rows=frappe.get_list(EVENT,filters=dict(target_doctype=doctype,target_name=name,action='Deleted'),
        fields=['name'],order_by='event_time desc,name',limit_page_length=1)
    if not rows:F.deny('原题库草稿已删除，当前账号无权读取其删除凭据。')
    return rows[0].name


def create_version(doctype, company, department, copy_from=None):
    scope(company, department, True)
    if not can_author():F.deny()
    family, version = uuid.uuid4().hex, 1
    if copy_from:
        source = read(doctype, copy_from, True)
        if source.company != company or source.department != department:frappe.throw('复制版本须保留原机构与科室。')
        family = source.family
        version = 1 + int(frappe.db.sql(f'select coalesce(max(version),0) from `tab{doctype}` where company=%s and department=%s and family=%s',
                                     (company, department, family))[0][0])
    return frappe.get_doc(dict(doctype=doctype, company=company, department=department, created_by=frappe.session.user,
        family=family, version=version, version_key=digest([company, department, family, version]), status='Draft', copied_from=copy_from))


def configure_question(doc, definition, diagnoses, reference):
    value = F.rule(parsed, definition)
    if not isinstance(value, dict) or 'source' in value or 'key' in value:frappe.throw('题库题目字段无效。')
    value = F.rule(questions, [dict(value, key='q'+doc.family)], SCHEMA_V2)[0]
    doc.update(dict(title=value['label'], kind=value['kind'], definition_json=canonical(value), reference=F.rule(text, reference, '题目依据', 4000),
                    diagnoses=[dict(diagnosis=name) for name in diseases(diagnoses)]))
    doc.content_digest = digest(body(doc))


def configure_questionnaire(doc, title, items, diagnoses, reference):
    rows = F.rule(parsed, items)
    if not isinstance(rows, list) or not 1 <= len(rows) <= 40:frappe.throw('请选择1至40个题目。')
    compiled, seen, linked = [], set(), set(diseases(diagnoses))
    for row in rows:
        if not isinstance(row, dict) or set(row) != {'question', 'required'} or not isinstance(row['required'], bool) or row['question'] in seen:
            frappe.throw('问卷题目版本或必答标记无效，不能重复选择。')
        seen.add(row['question']);source = read(QUESTION, row['question'])
        if source.company != doc.company or source.department != doc.department or source.status != 'Published':
            frappe.throw('请选择同一机构和科室已发布的题目版本。')
        value = json.loads(source.definition_json);value['required'] = row['required']
        compiled.append(dict(question=source.name, question_digest=source.content_digest,
                             required=int(row['required']), snapshot_json=canonical(value)))
        linked.update(diagnosis_names(source))
    doc.update(dict(title=F.rule(text, title, '问卷名称', 140), items=compiled,
        diagnoses=[dict(diagnosis=name) for name in sorted(linked)], reference=F.rule(text, reference, '问卷依据', 4000)))
    doc.content_digest = digest(body(doc))


def create_question(company, department, definition, diagnoses, reference, copy_from=None):
    doc = create_version(QUESTION, company, department, copy_from)
    configure_question(doc, definition, diagnoses, reference);save(doc, 'bank_create');event(doc, 'Created')
    return public(doc)


def update_question(name, expected_modified, definition, diagnoses, reference):
    doc = locked(QUESTION, name, expected_modified)
    if not editable(doc):F.deny()
    before = snapshot(doc);configure_question(doc, definition, diagnoses, reference);save(doc, 'bank_save');event(doc, 'Updated', before)
    return public(doc)


def create_questionnaire(company, department, title, items, diagnoses, reference, copy_from=None):
    doc = create_version(QUESTIONNAIRE, company, department, copy_from)
    configure_questionnaire(doc, title, items, diagnoses, reference);save(doc, 'bank_create');event(doc, 'Created')
    return public(doc)


def update_questionnaire(name, expected_modified, title, items, diagnoses, reference):
    doc = locked(QUESTIONNAIRE, name, expected_modified)
    if not editable(doc):F.deny()
    before = snapshot(doc);configure_questionnaire(doc, title, items, diagnoses, reference);save(doc, 'bank_save');event(doc, 'Updated', before)
    return public(doc)


def change(doctype, name, expected_modified, action, reason):
    doc = locked(doctype, name, expected_modified)
    if not changeable(doc):F.deny()
    reason = F.rule(text, reason, '发布或停用原因', 2000);before = snapshot(doc)
    if action == 'publish':
        if not can_publish() or doc.status != 'Draft':F.deny()
        doc.update(dict(status='Published', published_by=frappe.session.user, published_at=now_datetime(), review_note=reason))
        save(doc, 'bank_publish')
    elif action == 'retire':
        if doc.status not in ('Draft', 'Published'):frappe.throw('该版本已经停用。')
        doc.update(dict(status='Retired', retired_by=frappe.session.user, retired_at=now_datetime(), retirement_reason=reason))
        save(doc, 'bank_retire')
    else:frappe.throw('不支持的题库状态变更。')
    event(doc, 'Published' if action == 'publish' else 'Retired', before, reason)
    return public(doc)


def change_question(name, expected_modified, action, reason):return change(QUESTION, name, expected_modified, action, reason)
def change_questionnaire(name, expected_modified, action, reason):return change(QUESTIONNAIRE, name, expected_modified, action, reason)


def delete(doctype, name, expected_modified, reason):
    doc = locked(doctype, name, expected_modified)
    if not editable(doc):F.deny('只能删除本人或管理岗位获准维护且未被引用的草稿；发布版本请停用。')
    reason = F.rule(text, reason, '删除草稿原因', 2000);before = snapshot(doc)
    proof = event(doc, 'Deleted', before, reason, deleted=True)
    with followup_operation('bank_delete'):frappe.delete_doc(doctype, doc.name, ignore_permissions=True)
    return get_event(proof.name)


def delete_question(name, expected_modified, reason):return delete(QUESTION, name, expected_modified, reason)
def delete_questionnaire(name, expected_modified, reason):return delete(QUESTIONNAIRE, name, expected_modified, reason)


def compiled_question(doc, required=None, questionnaire=None):
    value = copy.deepcopy(json.loads(doc.definition_json));value['key'] = bank_question_key(doc.name)
    if required is not None:value['required'] = required
    value['source'] = dict(question=doc.name, digest=doc.content_digest, direct=questionnaire is None, questionnaires=[] if questionnaire is None else [
        dict(name=questionnaire.name, digest=questionnaire.content_digest)])
    return value


@business_whitelist(methods=['POST'])
def compose(company, question_names=None, questionnaire_names=None):
    access()
    if not F._visible_link('Company', company):F.deny()
    names = F.rule(parsed, question_names or []);forms = F.rule(parsed, questionnaire_names or [])
    if any(not isinstance(v, list) or len(v) > limit or any(not isinstance(n, str) for n in v) or len(set(v)) != len(v)
           for v, limit in ((names,40),(forms,10))):frappe.throw('请选择最多40个题目或10份问卷，不能重复。')
    if not names and not forms:frappe.throw('请先选择题目或问卷。')
    output = {}
    def add(doc, required=None, questionnaire=None):
        if doc.company != company or doc.status != 'Published':frappe.throw('只能加入本机构已发布且未停用的题目。')
        value = compiled_question(doc, required, questionnaire)
        if value['key'] in output:
            existing = output[value['key']];existing['required'] |= value['required']
            existing['source']['direct'] |= value['source']['direct']
            refs = {r['name']:r for r in existing['source']['questionnaires'] + value['source']['questionnaires']}
            existing['source']['questionnaires'] = sorted(refs.values(), key=lambda r:r['name'])
        else:output[value['key']] = value
    for name in names:add(read(QUESTION,name))
    for name in forms:
        form = read(QUESTIONNAIRE,name)
        if form.company != company or form.status != 'Published':frappe.throw('请选择本机构已发布的问卷。')
        for row in form.items:add(read(QUESTION,row.question), bool(row.required), form)
    return dict(schema=SCHEMA_V2, questions=F.rule(questions,list(output.values()),SCHEMA_V2),
                notice='同一题目版本合并一次；任一来源设为必答，则合并后为必答。')


def validate_sources(rules, company, previous=None):
    before = {q['key']:q for q in (previous or {}).get('questions', [])}
    if previous and previous.get('schema') == SCHEMA_V2 and rules.get('schema') != SCHEMA_V2:
        frappe.throw('新版问卷不能通过旧版界面降级保存，请使用原生随访工作台。')
    for value in rules['questions']:
        ref = value.get('source')
        if not ref:continue
        original = read(QUESTION, ref['question'])
        retained = before.get(value['key']) == value
        if original.company != company or original.content_digest != ref['digest'] or (original.status != 'Published' and not retained):
            frappe.throw('题库来源须为本机构已发布版本；停用版本只能保留原计划中的原始内容。')
        required = []
        for source in ref['questionnaires']:
            form = read(QUESTIONNAIRE,source['name'])
            if form.company != company or form.content_digest != source['digest'] or (form.status != 'Published' and not retained):
                frappe.throw('问卷来源无效或已停用，不能用于新的绑定。')
            item = next((r for r in form.items if r.question == original.name),None)
            if not item:frappe.throw('所选问卷不包含该题目版本。')
            required.append(bool(item.required))
        if ref['direct']:required.append(bool(json.loads(original.definition_json)['required']))
        expected = compiled_question(original, any(required))
        expected['source'] = ref
        if value != expected:frappe.throw('题库来源内容不能改写；如需个别调整，请先在表单中转为自定义问题。')


@business_whitelist()
def queue(view='questions', values=None, page=1):
    access();values=F.rule(parsed, values or {})
    if view not in ('questions','questionnaires','events') or not isinstance(values,dict) or set(values)-{'company','department','diagnosis','status','kind','search','action'}:
        frappe.throw('题库查询条件无效。')
    dt = QUESTION if view=='questions' else QUESTIONNAIRE if view=='questionnaires' else EVENT
    page=F.rule(number,page,'页码',1,10000);filters={}
    for field in ('company','department'):
        if values.get(field):
            if not F._visible_link('Company' if field=='company' else 'Medical Department',values[field]):F.deny()
            filters[field]=values[field]
    if values.get('status'):
        if values['status'] not in ('Draft','Published','Retired'):frappe.throw('题库状态无效。')
        filters['status']=values['status']
    if values.get('diagnosis') and not F._visible_link('Diagnosis',values['diagnosis']):F.deny()
    if values.get('kind') and (dt!=QUESTION or values['kind'] not in ('Text','Choice','YesNo','MultiChoice','Scale')):frappe.throw('题型无效。')
    if values.get('kind'):filters['kind']=values['kind']
    if values.get('action'):
        if dt!=EVENT or values['action'] not in ('Created','Updated','Published','Retired','Deleted'):frappe.throw('操作类型无效。')
        filters['action']=values['action']
    table=frappe.qb.DocType(dt)
    def query(fields,start=0,length=0):
        q=frappe.get_list(dt,fields=fields,filters=filters,order_by='modified desc,name',start=start,limit_page_length=length,run=False)
        if values.get('search'):
            condition=table.title.like(F.literal(values['search'])) | table.name.like(F.literal(values['search']))
            if dt==EVENT:condition=condition|table.target_name.like(F.literal(values['search']))
            q=q.where(condition)
        if values.get('diagnosis'):
            linked=frappe.qb.DocType('Rehab Followup Disease')
            q=q.where(table.name.isin(frappe.qb.from_(linked).select(linked.parent).where((linked.parenttype==dt)&(linked.parentfield=='diagnoses')&(linked.diagnosis==values['diagnosis']))))
        return q.run(as_dict=True)
    columns=['name','title','company','department','status','created_by','modified']+(
        ['action','actor','event_time','target_name','target_doctype'] if dt==EVENT else ['version'])
    rows=query(columns,(page-1)*30,30)
    for row in rows:
        doc=read(dt,row.name);row['diagnoses']=diagnosis_names(doc)
        if dt==QUESTION:row['kind']=json.loads(doc.definition_json)['kind']
        elif dt==QUESTIONNAIRE:row['question_count']=len(doc.items)
    total=query([{'COUNT':'name','as':'total'}])[0].total
    return dict(rows=rows,total=int(total),page=page,page_size=30)


@business_whitelist()
def options(company=None, department=None, entity=None, search='', diagnosis=None):
    access()
    if company and not F._visible_link('Company',company):F.deny()
    if department and not F._visible_link('Medical Department',department):F.deny()
    if entity in ('question','questionnaire'):
        if not company:return dict(options=[])
        value=queue('questions' if entity=='question' else 'questionnaires',dict(company=company,department=department,diagnosis=diagnosis,status='Published',search=search))
        return dict(options=[dict(value=r['name'],label=f"{r['title']} · 第{r['version']}版 · {r['department']}") for r in value['rows']],total=value['total'])
    if entity=='diagnosis':
        if not frappe.has_permission('Diagnosis','read') or 'diagnosis' not in get_permitted_fields('Diagnosis',permission_type='read'):
            return dict(options=[],available=False)
        rows=frappe.get_list('Diagnosis',fields=['name','diagnosis'],filters={'diagnosis':['like',F.literal(search)]},limit_page_length=50,order_by='diagnosis')
        return dict(options=[dict(value=r.name,label=r.diagnosis or r.name) for r in rows])
    return dict(actor=frappe.session.user,can_author=can_author(),can_publish=can_publish(),
        diagnosis_available=bool(frappe.has_permission('Diagnosis','read') and 'diagnosis' in get_permitted_fields('Diagnosis',permission_type='read')),
        companies=frappe.get_list('Company',fields=['name'],limit_page_length=500,order_by='name'),
        departments=frappe.get_list('Medical Department',fields=['name'],limit_page_length=500,order_by='name'))


@business_whitelist()
def history(doctype, name, page=1):
    doc=read(doctype,name)
    if doctype not in PARENTS or not history_allowed(doc):F.deny()
    page=F.rule(number,page,'页码',1,10000);filters=dict(target_doctype=doctype,target_name=name)
    rows=frappe.get_list(EVENT,fields=['name','title','action','actor','reason','event_time'],filters=filters,
        order_by='event_time desc,name',start=(page-1)*30,limit_page_length=30)
    count=frappe.get_list(EVENT,fields=[{'COUNT':'name','as':'total'}],filters=filters)[0].total
    return dict(rows=rows,total=int(count),page=page,page_size=30)
