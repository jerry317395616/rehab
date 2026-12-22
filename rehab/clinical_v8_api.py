"""V8 six-menu clinical workspace. Every mutation is an actor-bound command."""
from rehab.function_access import business_whitelist
import importlib,json,re
import frappe
from frappe.utils import nowdate,get_system_timezone
from rehab import clinical_v8_store as S
from rehab.clinical_v8_models import controlled
from rehab.clinical_v8_rules import object_value
from rehab.assessment_rules import digest
from rehab.patient_portal_rules import canonical,page as page_rule
from rehab.protocol_api import actor_lock,checked
from rehab.screening_api import atomic
from rehab.patient_v7_policy import request_id

MODULES={'01':'assessment','02':'reports','03':'plans','04':'orders','05':'paths','06':'mdt'}
ACTIONS={
 'assessment_start':'assessment','assessment_save':'assessment','assessment_merge':'assessment','assessment_submit':'assessment','assessment_assign':'assessment','assessment_delegate':'assessment','assessment_cancel':'assessment',
 'report_request_change':'reports','report_update_change':'reports','report_submit_change':'reports','report_review':'reports','report_output':'reports',
 'goal_save':'plans','goal_evaluate':'plans','plan_save':'plans','plan_submit':'plans','plan_review':'plans','plan_copy':'plans','summary_save':'plans','summary_submit':'plans','template_save':'plans','template_submit':'plans','template_review':'plans','template_suspend':'plans',
 'order_save':'orders','order_submit':'orders','order_review':'orders','order_cancel':'orders','order_stop':'orders','order_print':'orders',
 'order_edit_original':'orders','order_revise':'orders',
 'path_setting':'paths','path_enroll':'paths','path_variance':'paths','path_adjust':'paths','path_review':'paths','path_exit':'paths','path_supplement':'paths','path_bind_task':'paths',
 'mdt_save':'mdt','mdt_start':'mdt','mdt_save_minutes':'mdt','mdt_opinion':'mdt','mdt_decide':'mdt','mdt_remind':'mdt','mdt_transfer':'mdt','mdt_accept_transfer':'mdt','mdt_link_evidence':'mdt','mdt_summary':'mdt',
 'external_query':'integrations', 'plan_packet_review':'plans',
}


def module(name):return importlib.import_module('rehab.clinical_v8_'+name)


@business_whitelist(allow_guest=True,methods=['GET'])
def bootstrap():
    result=S.V.bootstrap();available=result['capabilities'].get('patient_modules',[])
    result['capabilities']['clinical_modules']=list(MODULES) if '01' in available else []
    result['version']='v8-clinical-20261105'
    return result


@business_whitelist(methods=['POST'])
def options(patient='',encounter='',episode=''):
    S.access();value=S.V.options()
    value['capabilities']=dict(write=S.can_write(),clinical=S.clinical(),doctor=S.doctor(),manager=S.manager())
    value['date']=nowdate();value['timezone']=get_system_timezone()
    value['assessment_templates']=S.V.options_for('Patient Assessment Template',['assessment_name'])
    if patient and encounter:
        source=S.context(patient,encounter,episode)
        value['context']=dict(patient=patient,patient_name=S.V.P.patient_doc(patient).patient_name,encounter=encounter,episode=episode,company=source.company,department=source.medical_department)
    return value


@business_whitelist(methods=['POST'])
def directory(company,search='',selected=''):
    from itertools import islice

    return list(islice(_directory_rows(company, search, selected), 30))


def _directory_rows(company,search='',selected=''):
    S.access()
    if not S._visible_link('Company',company):S.deny()
    search=S.rule(S.text,search,'姓名检索',False,80)
    users=frappe.get_all('User',filters={'enabled':1,'user_type':'System User'},or_filters=[['full_name','like',S.V.P.literal(search)],['name','like',S.V.P.literal(search)]],fields=['name','full_name'],limit_page_length=501)
    if selected:
        extra=frappe.db.get_value('User',{'name':S.V.ident(selected),'enabled':1,'user_type':'System User'},['name','full_name'],as_dict=True)
        if extra:users=[extra]+[u for u in users if u.name!=extra.name]
    for user in users:
        if not S._visible_link('Company',company,user.name):continue
        roles=S.V.live_roles(user.name)&{'Rehab Physician','Rehab Clinical Reviewer','Rehab Therapist','Rehab Nurse','Rehab Manager'}
        from rehab.function_access import company_function
        if 'Rehab Physician' in roles and company_function('Rehab Clinical Reviewer',company,user.name):
            roles.add('Rehab Clinical Reviewer')
        if roles:
            yield dict(value=user.name,label=user.full_name or '未登记姓名',roles=sorted(roles))


@business_whitelist(methods=['POST'])
def source_options(patient,encounter,episode='',kind=''):
    S.access();S.context(patient,encounter,episode);result=[]
    specs=[('assessments','Rehab Assessment Task'),('orders','Rehab Order'),('treatments','Rehab Treatment Task'),('clinical_records','Rehab Clinical Record'),('nursing','Rehab Nursing Task')]
    for section,doctype in specs:
        if kind and kind!=doctype:continue
        source_rows=[]
        for number in range(1,101):
            value=S.V.record_rows(patient,encounter,section,episode or None,number);source_rows.extend(value.get('rows',[]))
            if not value.get('has_more'):break
        else:frappe.throw('原始业务过多，请按疗程限定证据范围。')
        for row in source_rows:
            if doctype=='Rehab Assessment Task':
                from rehab.clinical_v8_reports import marker
                if row.get('status')!='Completed' or marker(row['name'])['status']!='Current':continue
            result.append(dict(value=doctype+'|'+row['name'],doctype=doctype,name=row['name'],label=(row.get('template_name_snapshot') or row.get('assessment_template') or row.get('therapy_type') or row.get('title') or doctype)+' · '+row['name'],status=row.get('status')))
    native={'rows':[]}
    for number in range(1,101):
        part=records(['Plan','Summary','Goal'],dict(patient=patient,encounter=encounter,patient_episode=episode),number);native['rows'].extend(part['rows'])
        if not part['has_more']:break
    if not kind or kind==S.RECORD:
        result.extend(dict(value=S.RECORD+'|'+r['name'],doctype=S.RECORD,name=r['name'],label=r['title']+' · V'+str(r['revision']),status=r['status']) for r in native['rows'])
    return result


@business_whitelist(methods=['POST'])
def queue(menu,filters=None,page=1):
    S.access()
    if menu not in MODULES:frappe.throw('诊疗菜单无效。')
    filters=checked(object_value,frappe.parse_json(filters) or {});number=checked(page_rule,page)
    return module(MODULES[menu]).queue(filters,number)


@business_whitelist(methods=['POST'])
def detail(menu,name):
    S.access()
    if menu not in MODULES:frappe.throw('诊疗菜单无效。')
    return module(MODULES[menu]).detail(S.V.ident(name))


@business_whitelist(methods=['POST'])
def preview(menu,action,data):
    S.access()
    if menu not in MODULES:frappe.throw('诊疗菜单无效。')
    return module(MODULES[menu]).preview(action,checked(object_value,frappe.parse_json(data)))


@business_whitelist(methods=['POST'])
def history(name):
    doc=S.read(name)
    versions=frappe.get_all(S.RECORD,filters={'root_record':doc.root_record},pluck='name',order_by='revision desc',limit_page_length=101)
    if len(versions)>100:frappe.throw('版本链超过核验范围，请按临床编号查询。')
    result=[]
    for name in versions:
        value=S.public(S.read(name));events=frappe.get_all(S.EVENT,filters={'record':name},fields=['name','actor','action','creation','before_digest','after_digest','note'],order_by='creation,name',limit_page_length=1001)
        if len(events)>1000:frappe.throw('操作链过长，请申请指定时间段审计。')
        for event in events:event['actor_name']=frappe.db.get_value('User',event.actor,'full_name') or event.actor
        value['events']=S.plain(events);result.append(value)
    return dict(versions=result)


def receipt_for(doc):
    S.verify_refs(json.loads(doc.refs_json));result=json.loads(doc.receipt_json)
    return dict(result,request_id=doc.request_id,found=True,operation=doc.name)


@business_whitelist(methods=['POST'])
def receipt(request):
    S.access();request=checked(request_id,request)
    name=frappe.db.get_value(S.OP,{'actor':frappe.session.user,'request_id':request},'name')
    return receipt_for(frappe.get_doc(S.OP,name)) if name else dict(found=False,request_id=request)


@business_whitelist(methods=['POST'])
@atomic
def command(action,request,data):
    S.access()
    if action not in ACTIONS:frappe.throw('诊疗操作无效。')
    if not S.can_write():S.deny('当前只读岗位不能办理临床变更。')
    request=checked(request_id,request);data=checked(object_value,frappe.parse_json(data));actor_lock()
    expected=digest([action,data]);prior=frappe.db.get_value(S.OP,{'actor':frappe.session.user,'request_id':request},['name','request_digest'],as_dict=True)
    if prior:
        if prior.request_digest!=expected:frappe.throw('同一请求号不能提交不同内容。')
        return receipt_for(frappe.get_doc(S.OP,prior.name))
    result,refs,extra=module(ACTIONS[action]).command(action,data,request)
    return record_receipt(action,request,expected,result,refs,extra)


def record_receipt(action, request, expected, result, refs, extra):
    result=S.plain(result);refs=S.plain(refs);extra=S.plain(extra or {})
    if not refs:S.deny('本次办理缺少可复核业务关联。')
    with controlled():
        doc=frappe.get_doc(dict(doctype=S.OP,actor=frappe.session.user,request_id=request,action=action,request_digest=expected,
            target=result.get('name'),patient=extra.get('patient') or None,encounter_key=extra.get('encounter') or None,
            refs_json=canonical(refs),receipt_json=canonical(dict(result,message=result.get('message') or '本次办理已保存，可核对原始记录。')),extra_json=canonical(extra))).insert(ignore_permissions=True)
    return receipt_for(doc)


def records(kinds,filters,page=1):
    criteria={'kind':['in',kinds]}
    for k in ('patient','company','patient_episode','status'):
        if filters.get(k):criteria[k]=S.V.ident(filters[k])
    if filters.get('encounter'):criteria['encounter_key']=S.V.ident(filters['encounter'])
    if filters.get('search'):
        search=S.rule(S.text,filters['search'],'检索词',False,100)
    else:search=''
    names=frappe.get_all(S.RECORD,filters=criteria,pluck='name',order_by='modified desc,name',limit_page_length=2001)
    if len(names)>2000:frappe.throw('请限定患者、机构或状态后查询。')
    values=[]
    templates={}
    for name in names:
        doc=S.V.quietly(lambda:S.read(name))
        if doc is None:continue
        row=S.public(doc,detail=doc.kind=='Goal')
        if doc.kind=='MDTAction':row['due_at']=json.loads(doc.content_json).get('due_at')
        if search and search.casefold() not in ' '.join(str(row.get(k) or '') for k in ('name','title','patient','patient_name')).casefold():continue
        if filters.get('selectable') and doc.kind in ('PlanTemplate','PathTemplate'):
            templates[name]={item['therapy_type'] for item in json.loads(doc.content_json).get('items',[]) if item.get('therapy_type')}
        values.append(row)
    if templates:
        from rehab.project_availability import unavailable
        blocked=unavailable(project for projects in templates.values() for project in projects)
        values=[row for row in values if not blocked.intersection(templates.get(row['name'],()))]
    return dict(rows=values[(page-1)*20:page*20],page=page,total=len(values),has_more=page*20<len(values))
