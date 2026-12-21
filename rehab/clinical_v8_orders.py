"""Ant Design order workflow over the original clinical and CA guards."""
import json
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import uuid5,NAMESPACE_URL
import frappe
from frappe.utils import getdate,get_datetime,now_datetime
from rehab import clinical_v8_store as S
from rehab import workflow as W
from rehab import treatment_hold_api as H
from rehab.assessment_rules import digest
from rehab.prescription_rules import normalize,safety_error
from rehab.protocol_api import version
from rehab.clinical_v8_rules import rows,stamp
from rehab.patient_portal_rules import canonical
from rehab.clinical_v8_assessment import assignment_plan
from rehab.project_availability import active_filters, require_active

_workstation_issue = ContextVar("rehab_workstation_issue", default=False)


@contextmanager
def workstation_issuance():
    # Only the encounter-scoped physician console opts into single-action issuing.
    # Older callers keep their explicit hand-off, never an implicit authorization.
    token = _workstation_issue.set(True)
    try:
        yield
    finally:
        _workstation_issue.reset(token)


def review_for_item(item, company, lock=False):
    from rehab.order_review_policy import review_requirement
    return review_requirement(company, item, issuer=frappe.session.user, lock=lock)


def set_authorizing_doctor(item, doc, requirement):
    from rehab.medical_staff import doctor_account
    direct = _workstation_issue.get() and not requirement["required"]
    reviewer = doc.author if direct else item.get("clinical_reviewer")
    if requirement["required"] and (not reviewer or reviewer == doc.author):
        frappe.throw("院内规则要求另一位具备权限的医师复核，请选择复核医师并重新预览。" + requirement["reason"])
    if not reviewer:
        frappe.throw("请选择确认医生。")
    if direct and (frappe.session.user != doc.author or not S.doctor()):
        S.deny("医嘱须由开立医师本人下达。")
    S.staff(reviewer, doc.patient, doc.encounter_key, doc.company, professional=True)
    if (_workstation_issue.get() or requirement["required"]) and not doctor_account(reviewer, doc.company):
        S.deny("医师须关联本机构启用的医务人员档案。")
    from rehab.function_access import company_function
    if not direct and reviewer != "Administrator" and "Rehab Clinical Reviewer" not in S.V.live_roles(reviewer) and not company_function("Rehab Clinical Reviewer", doc.company, reviewer):
        S.deny("所选医生缺少临床复核岗位授权。")
    if item["kind"] == "Assessment":
        from rehab.assessment_api import _can_assign
        if not _can_assign(reviewer):
            S.deny("评估医嘱的下达或复核医师须有评估派工权限。")
    item["clinical_reviewer"] = reviewer

FIELDS=['patient','patient_name','company','therapy_type','clinical_department','care_setting','inpatient_record','patient_encounter','status','requested_by','clinical_reviewer','assigned_therapist','sessions_planned','start_date','end_date','clinical_notes','frequency','order_term','prescription_json','order_digest','content_schema','signature_verified','signature_provider','signature_reference','review_comment','reviewed_by','reviewed_at']


def native(name,lock=False):
    name=S.V.ident(name);doc=frappe.get_doc('Rehab Order',name,for_update=lock);doc.check_permission('read')
    if not S.V.P.allowed('Rehab Order',set(FIELDS)):S.deny('当前医嘱临床字段授权不完整。')
    key='ip:'+doc.inpatient_record if doc.inpatient_record else 'pe:'+doc.patient_encounter if doc.patient_encounter else ''
    if key:S.context(doc.patient,key)
    elif not S._visible_link('Patient',doc.patient):S.deny()
    return doc,key


def queue(filters,page):
    from rehab.clinical_v8_api import records
    if filters.get('view')=='workspace_drafts':return records(['OrderDraft'],dict(filters,status='Draft'),page)
    if filters.get('view')=='assessments':return records(['AssessmentOrder'],filters,page)
    criteria={}
    for key in ('patient','company','status','therapy_type'):
        if filters.get(key):criteria[key]=S.V.ident(filters[key])
    if filters.get('view')=='pending':criteria['status']='Pending Review'
    elif filters.get('view')=='drafts':criteria['status']='Draft'
    if filters.get('encounter'):
        key=filters['encounter'];S.context(filters['patient'],key,filters.get('patient_episode',''))
        criteria['inpatient_record' if key.startswith('ip:') else 'patient_encounter']=key[3:]
    if filters.get('patient_episode'):
        data=S.E.get_episode(filters['patient_episode'])
        criteria['name']=['in',[r['source_name'] for r in data['links'] if r['section']=='orders' and r['status']=='Active'] or ['__none__']]
    search=S.rule(S.text,filters.get('search',''),'检索词',False,100)
    ors=None
    if search:
        search=search.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')
        ors=[['Rehab Order',field,'like','%'+search+'%'] for field in ('name','patient_name','therapy_type')]
    result=frappe.get_list('Rehab Order',filters=criteria,or_filters=ors,fields=['name'],order_by='modified desc,name',limit_start=(page-1)*20,limit_page_length=21)
    values=[]
    for row in result[:20]:
        doc,key=native(row.name);value=S.plain({k:doc.get(k) for k in ['name','modified','patient','patient_name','therapy_type','company','status','order_term','start_date','end_date','requested_by','signature_status','signature_verified']})
        value.update(encounter_key=key,requested_by_name=frappe.db.get_value('User',doc.requested_by,'full_name'),signature_status='Verified' if doc.signature_verified else 'Not Configured',stopped=H.order_stopped(doc))
        values.append(value)
    return dict(rows=values,page=page,has_more=len(result)>20,total=None,can_create=S.doctor())


def detail(name):
    if frappe.db.exists(S.RECORD,name):
        doc=S.read(name)
        if doc.kind not in ('OrderDraft','AssessmentOrder'):frappe.throw('所选记录不属于医嘱申请。')
        return dict(draft=S.public(doc),can_edit=doc.status in ('Draft','Returned') and doc.author==frappe.session.user,can_review=doc.kind=='AssessmentOrder' and doc.status=='Pending Review' and doc.reviewer==frappe.session.user and S.clinical())
    doc,key=native(name);value=S.plain({k:doc.get(k) for k in ['name','modified',*FIELDS]});value.pop('prescription_json',None)
    if doc.get('rehab_order_item') and S.V.P.allowed('Rehab Order',{'rehab_order_item'}):
        value['order_item']=doc.rehab_order_item
    value.update(encounter_key=key,notes=doc.clinical_notes,signature_status='Verified' if doc.signature_verified else 'Not Configured',requested_by_name=frappe.db.get_value('User',doc.requested_by,'full_name'),clinical_reviewer_name=frappe.db.get_value('User',doc.clinical_reviewer,'full_name'),
        prescription=json.loads(doc.prescription_json) if doc.prescription_json else None)
    value['events']=S.plain(frappe.get_list('Rehab Order Event',filters={'rehab_order':doc.name},fields=['name','actor','event_time','action','from_status','to_status','comment','order_digest'],order_by='event_time,name',limit_page_length=1000))
    value['tasks']=S.plain(frappe.get_list('Rehab Treatment Task',filters={'rehab_order':doc.name},fields=['name','modified','status','assigned_to','starts_at','ends_at','therapy_session'],order_by='starts_at,name',limit_page_length=501))
    if len(value['tasks'])>500:frappe.throw('任务超过完整核验范围，请限定医嘱有效期。')
    value['execution_gate']=dict(clinical_confirmed=bool(doc.reviewed_at and doc.status in ('Awaiting Signature','Authorized')),ca_verified=bool(doc.signature_verified),
        provider_ready=False,execution_allowed=False,billing_allowed=False,notice='CA验签服务尚未接通；临床确认、设备回传和签到均不解除执行及计费校验。')
    value['integrations']=dict(his=dict(status='Not Configured',request=None),ca=dict(status='Verified' if doc.signature_verified else 'Not Configured',verified=bool(doc.signature_verified)))
    value['can_review']=doc.status=='Pending Review' and doc.clinical_reviewer==frappe.session.user and S.clinical()
    value['can_cancel']=doc.status=='Draft' and (doc.requested_by==frappe.session.user or S.manager())
    value['can_stop']=bool(key and H.can_stop() and doc.status in ('Pending Review','Awaiting Signature','Authorized'))
    return value


def _assessment_plan(patient,key,item,lock=False):
    if item.get("route_department"):
        from rehab.assessment_routing import plan
        return plan(patient,key,item,lock)
    return assignment_plan(patient,key,[dict(template=item['template'],assignee=item['assignee'],role=item['role'])],item['stage'],item['due_date'])


def validate_item(item,patient,encounter,company,complete,*,lock=False):
    if item.get('kind')=='Assessment':
        keys={'kind','template','assignee','role','stage','due_date','clinical_reviewer','notes','reuse_assessment','route_department','package_id','package_version'}
        if set(item)-keys:frappe.throw('评估医嘱字段无效。')
        if encounter.startswith('pe:') and item.get("stage")=="Initial" and item.get("due_date"):
            from rehab.assessment_context import require_initial_date
            require_initial_date(encounter[3:],item["stage"],item["due_date"])
        if complete:
            for key in (('template','stage','due_date') if item.get('route_department') else ('template','assignee','role','stage','due_date')):S.V.ident(item.get(key),key)
            _assessment_plan(patient,encounter,item,lock)
            S.rule(S.text,item.get('notes',''),'评估临床目的')
        return dict(item)
    if set(item)-{'kind','care_setting','therapy_type','order_item','sessions','start_date','end_date','order_term','team','assigned_therapist','clinical_reviewer','notes','prescription','reuse_order','overlap_reason','execution_role','frequency_label','plan_ref','continuation'}:frappe.throw('医嘱项目包含不可编辑字段。')
    value=dict(item)
    if value.get('team') not in (None, ''):
        S.rule(S.text, value['team'], '原建议接收组', False, 140)
    if complete:
        from rehab.charge_order_item import validate_legacy_selection
        from rehab.therapy_properties import assert_care_setting
        assert_care_setting(value.get('therapy_type'), value.get('care_setting'))
        validate_legacy_selection(value.get('order_item'),value.get('therapy_type'),company)
        for key,label in [('therapy_type','治疗项目'),('notes','临床目的与注意事项')]:S.rule(S.text,value.get(key,''),label,True,4000)
        if value.get('order_term') not in ('Long Term','Temporary'):frappe.throw('请选择长期或临时医嘱。')
        if value.get('care_setting') not in (('Inpatient','Bedside') if encounter.startswith('ip:') else ('Outpatient',)):frappe.throw('医嘱执行场景须与本次门诊或住院一致。')
        if type(value.get('sessions')) is not int or not 1<=value['sessions']<=10000:frappe.throw('计划量须为1至10000的整数。')
        if not value.get('start_date') or not value.get('end_date') or getdate(value['start_date'])>getdate(value['end_date']):frappe.throw('请填写有效的医嘱起止日期。')
        prescription=S.rule(normalize,value.get('prescription'));error=safety_error(prescription,now_datetime())
        if error:frappe.throw(error)
        from rehab.treatment_execution_role import freeze, project_role
        value['execution_role'] = project_role(value['therapy_type'], lock)
        value['prescription'] = freeze(prescription, value['execution_role'])
    if value.get('therapy_type'):
        if not S._visible_link('Therapy Type',value['therapy_type']):S.deny()
        require_active([value['therapy_type']])
    if value.get('assigned_therapist'):
        S.staff(value['assigned_therapist'],patient,encounter,company)
        if 'Rehab Therapist' not in S.V.live_roles(value['assigned_therapist']):S.deny('指定人员须为有效康复治疗师。')
    if 'continuation' in value and not complete:
        from rehab.order_continuity import check
        check(value, patient, encounter, company, False, lock)
    if 'plan_ref' in value:
        from rehab.plan_execution import source
        source(value,patient,encounter,company,complete,lock)
    return value


def duplicate_preview(data, *, lock=False):
    doc=S.read(data['name'],kind='OrderDraft');version(doc,data['expected_modified']);content=json.loads(doc.content_json)
    visit = S.context(doc.patient,doc.encounter_key,doc.patient_episode,True)
    from rehab.order_batch_rules import check_batch
    result=[]
    continued = set()
    from rehab.assessment_packages import check_order
    check_order(visit, content.get('items'),lock)
    for i,item in enumerate(S.rule(rows,content.get('items'),'医嘱项目',30)):
        item=validate_item(item,doc.patient,doc.encounter_key,doc.company,True,lock=lock)
        if item.get('kind')=='Assessment':
            plan=_assessment_plan(doc.patient,doc.encounter_key,item,lock)
            if plan['existing'] and not item.get('reuse_assessment'):frappe.throw('已有相同评估责任任务，请明确选择引用，不能重复派工。')
            result.append(dict(index=i,item=item,action='Reuse Assessment' if plan['existing'] else 'New Assessment Order',plan=plan,candidates=plan['existing']))
            continue
        candidates=[]
        baseline = None
        if 'continuation' in item:
            from rehab.order_continuity import check
            if any(content.get(k) for k in ('native_draft','previous_order','previous_assessment_order')):
                frappe.throw('原始医嘱修订草稿不能混入续开或调整单。')
            baseline = check(item, doc.patient, doc.encounter_key, doc.company, True, lock)
            if baseline['name'] in continued:
                frappe.throw(f'第 {i + 1} 项重复引用同一原医嘱，请保留一项。')
            continued.add(baseline['name'])
        query={'patient':doc.patient,'company':doc.company,'therapy_type':item['therapy_type'],'status':['in',['Pending Review','Awaiting Signature','Authorized']],
            'start_date':['<=',item['end_date']],'end_date':['>=',item['start_date']]}
        query['inpatient_record' if doc.encounter_key.startswith('ip:') else 'patient_encounter']=doc.encounter_key[3:]
        for row in frappe.get_list('Rehab Order',filters=query,fields=['name'],limit_page_length=101):
            if baseline and row.name == baseline['name']:
                continue
            original,_=native(row.name);candidates.append(dict(name=original.name,modified=str(original.modified),status=original.status,order_digest=original.order_digest))
        if len(candidates)>100:frappe.throw('同项目未结医嘱过多，须先由临床核对。')
        if item.get('reuse_order'):
            if item['reuse_order'] not in {c['name'] for c in candidates}:frappe.throw('所选复用医嘱不属于本次同项目有效区间。')
            original,_=native(item['reuse_order']);old=S.rule(normalize,original.prescription_json)
            if original.get('rehab_order_item') != item.get('order_item'):frappe.throw('复用医嘱须属于相同的医嘱项目及收费关联来源。')
            if (original.start_date and getdate(original.start_date)>getdate(item['start_date'])) or not original.end_date or getdate(original.end_date)<getdate(item['end_date']):frappe.throw('复用区间不能超出原医嘱有效期。')
            if any(old[k]!=item['prescription'][k] for k in ('duration_min','duration_max','period_kind','period_days','period_limit','gap_minutes','weekdays','equipment')):frappe.throw('复用医嘱的频次、时长或资源要求不同，请核对临床方案。')
            from rehab.treatment_execution_role import from_order
            if from_order(original) != item['execution_role']:
                frappe.throw('复用医嘱的执行岗位要求不同，请核对后开立。')
            if ('planned_duration' in old and 'planned_duration' in item['prescription']
                    and old['planned_duration'] != item['prescription']['planned_duration']):
                frappe.throw('复用医嘱的单次预约时长不同，请核对临床方案。')
            action='Reuse'
        else:
            if candidates:S.rule(S.text,item.get('overlap_reason',''),'重复项目仍新开立的临床依据',True,2000)
            action='New'
        result.append(dict(index=i,item=item,candidates=candidates,action=action))
        if baseline:
            result[-1]["baseline"] = baseline
    overlaps = S.rule(check_batch, [row["item"] for row in result])
    for row in result:
        if row["index"] + 1 in overlaps:
            row["batch_overlaps"] = overlaps[row["index"] + 1]
        if row["action"] not in ("New", "New Assessment Order"):
            continue
        requirement = review_for_item(row["item"], doc.company, lock)
        set_authorizing_doctor(row["item"], doc, requirement)
        if row["action"] == "New":
            from rehab.therapy_catalog import execution_department
            row["execution_department"] = execution_department(
                row["item"]["therapy_type"], doc.company, visit.medical_department, lock
            )
        row["review_required"] = requirement["required"] or not _workstation_issue.get()
        row["review_reason"] = requirement["reason"]
    return dict(rows=result,token=digest([doc.name,str(doc.modified),result]),new_count=sum(r['action'] in ('New','New Assessment Order') for r in result),notice='请核对每条新医嘱的下达方式及已有记录的复用情况。')


def preview(action,data):
    if action=='assessment_confirmation':
        doc=S.read(data['name'],kind='AssessmentOrder');value=json.loads(doc.content_json);item=value['item']
        plan=_assessment_plan(doc.patient,doc.encounter_key,item)
        return dict(order=S.public(doc),plan=plan,token=digest([doc.name,str(doc.modified),plan]))
    if action=='duplicates':return duplicate_preview(data)
    if action=='stop':
        value=detail(data['name']);effective=S.rule(stamp,data['effective_at'],'拟停止时间')
        if effective<now_datetime().replace(second=0,microsecond=0):frappe.throw('拟停止时间不得早于当前医院分钟。')
        affected=[r for r in value['tasks'] if r['status'] not in ('Completed','Cancelled') and get_datetime(r['ends_at'])>effective]
        executions=[]
        for row in affected:
            names=frappe.get_list('Rehab Treatment Execution',filters={'treatment_task':row['name'],'status':['in',['Running','Started']]},fields=['name','status'],limit_page_length=2)
            if names:executions.append(dict(task=row['name'],executions=names))
        return dict(order=value,affected=affected,in_progress=S.plain(executions),token=digest([value['name'],value['modified'],data['effective_at'],affected,S.plain(executions)]),notice='执行中任务须先完成安全交接；停止不会改写已完成执行或费用。')
    if action=='catalog':
        from rehab.admin_project_api import enabled_templates,settings_rows
        projects=S.V.options_for('Therapy Type',['therapy_type','disabled'],active_filters())
        settings=settings_rows()
        for row in projects:
            row['therapy_type']=settings.get(row['name'],{}).get('display_label') or row['therapy_type']
        return dict(projects=projects,order_items=enabled_templates({row['name'] for row in projects}),teams=S.V.options()['teams'])
    frappe.throw('医嘱预览操作无效。')


def dispatch_assessment(doc, item, plan, request, *, direct=False, note=""):
    if item.get("route_department"):
        from rehab.assessment_routing import queue_request
        queue_request(doc,item,plan,request)
        doc.status="Effective"
        S.save(doc,"Assessment Awaiting Department",note)
        return []
    tasks = S.V.assign_plan(plan, item["stage"], item["due_date"], item["notes"], request)
    if doc.patient_episode:
        for task in tasks:
            S.E.add_source(doc.patient_episode, "assessments", task["name"],
                str(uuid5(NAMESPACE_URL, request + ":" + task["name"])),
                evidence="医师确认下达评估医嘱后派工", confirmed=True)
    doc.status = "Effective"
    S.save(doc, "Assessment Order Issued" if direct else "Assessment Order Clinically Confirmed", note)
    if direct:
        # Keep per-order task provenance even when the physician issues a mixed batch.
        from rehab.clinical_v8_api import record_receipt
        refs = S.refs_for(doc) + [dict(kind="assessment", name=t["name"]) for t in tasks]
        result = dict(name=doc.name, status=doc.status, tasks=tasks)
        record_receipt("order_issue", request, digest(["order_issue", doc.name]), result, refs,
            dict(patient=doc.patient, encounter=doc.encounter_key))
    return tasks


def command(action,data,request):
    if action in ('order_edit_original','order_revise'):
        if not S.doctor():S.deny()
        if action=='order_revise':
            old=S.read(data['name'],True,'AssessmentOrder');version(old,data['expected_modified'])
            if old.author!=frappe.session.user or old.status!='Returned':S.deny()
            value=dict(title='退回评估医嘱补充版本',items=[json.loads(old.content_json)['item']],previous_assessment_order=old.name)
            patient,key,episode,company=old.patient,old.encounter_key,old.patient_episode,old.company
        else:
            old,key=native(data['name'],True);version(old,data['expected_modified'])
            if old.status!='Draft' or old.requested_by!=frappe.session.user:S.deny()
            patient,episode,company=old.patient,data.get('episode',''),old.company
            item=dict(kind='Treatment',care_setting=old.care_setting,therapy_type=old.therapy_type,order_item=old.get('rehab_order_item'),sessions=old.sessions_planned,start_date=str(old.start_date or ''),end_date=str(old.end_date or ''),order_term=old.order_term,team='',assigned_therapist=old.assigned_therapist,clinical_reviewer=old.clinical_reviewer,notes=old.clinical_notes or '',prescription=json.loads(old.prescription_json) if old.prescription_json else {},execution_role='Rehab Therapist')
            value=dict(title='原生医嘱草稿编辑',items=[item],native_draft=old.name,native_draft_modified=str(old.modified))
        S.context(patient,key,episode,True)
        doc=S.create('OrderDraft',value['title'],value,company,patient,key,episode,source_doctype=S.RECORD if action=='order_revise' else 'Rehab Order',source_name=old.name)
        return dict(name=doc.name,status=doc.status),S.refs_for(doc),dict(patient=patient,encounter=key)
    if action=='order_cancel' and frappe.db.exists(S.RECORD,data['name']):
        doc=S.read(data['name'],True,'OrderDraft');version(doc,data['expected_modified'])
        if doc.author!=frappe.session.user or doc.status!='Draft':S.deny()
        doc.status='Cancelled';S.save(doc,'Draft Cancelled',S.rule(S.text,data.get('reason',''),'撤销原因'))
        return dict(name=doc.name,status=doc.status),S.refs_for(doc),dict(patient=doc.patient,encounter=doc.encounter_key)
    if action in ('order_save','order_submit'):
        if not S.doctor():S.deny('医嘱开立须由具有实际临床职责的康复医师操作。')
        if action=='order_save':
            if data.get('name'):
                doc=S.read(data['name'],True,'OrderDraft');patient,key,episode=doc.patient,doc.encounter_key,doc.patient_episode or ''
                if doc.author!=frappe.session.user:S.deny()
            else:doc=None;patient,key,episode=data['patient'],data['encounter'],data.get('episode','')
            visit=S.context(patient,key,episode,True);value=dict(data['content'])
            if set(value)-{'title','items','source_template','source_template_digest','previous_order','reason','native_draft','native_draft_modified','previous_assessment_order'}:frappe.throw('医嘱草稿字段无效。')
            if doc:
                old=json.loads(doc.content_json)
                for field in ('native_draft','native_draft_modified','previous_assessment_order'):
                    if old.get(field):value[field]=old[field]
                    elif value.get(field):frappe.throw('不能在客户端改绑原始医嘱草稿。')
            elif value.get('native_draft') or value.get('previous_assessment_order'):frappe.throw('原始医嘱须通过留痕编辑入口选择。')
            if value.get('source_template'):
                template=S.read(value['source_template'],kind='PlanTemplate')
                if template.status!='Published' or template.company!=visit.company or template.content_digest!=value.get('source_template_digest'):frappe.throw('组合模板版本已变化或不适用，请重新选择已发布模板。')
            if value.get('previous_order'):
                original,_=native(value['previous_order'])
                if original.status!='Rejected' or original.requested_by!=frappe.session.user:frappe.throw('补充版本须关联本人的退回医嘱。')
                if (original.patient,original.company,_)!=(patient,visit.company,key):S.deny()
                S.rule(S.text,value.get('reason',''),'退回补充说明')
            for item in S.rule(rows,value.get('items',[]),'医嘱草稿',30,False):validate_item(item,patient,key,visit.company,False)
            if doc:S.edit(doc,data['expected_modified'],value)
            else:doc=S.create('OrderDraft',value['title'],value,visit.company,patient,key,episode)
            return dict(name=doc.name,status=doc.status),S.refs_for(doc),dict(patient=patient,encounter=key)
        doc=S.read(data['name'],True,'OrderDraft')
        if doc.author!=frappe.session.user or doc.status!='Draft':S.deny()
        frappe.db.sql('select name from tabPatient where name=%s for update',(doc.patient,))
        previewed=duplicate_preview(data,lock=True);S.V.validate_token(previewed['token'],data['token']);value=json.loads(doc.content_json);results=[];refs=S.refs_for(doc)
        for row in previewed['rows']:
            i=row['index'];item=row['item']
            if row['action']=='Reuse Assessment':
                for task in row['plan']['existing']:
                    results.append(dict(index=i,name=task['name'],doctype='Rehab Assessment Task',action=row['action'],status=task.get('status')));refs.append(dict(kind='assessment',name=task['name']))
                    if doc.patient_episode:S.E.add_source(doc.patient_episode,'assessments',task['name'],str(uuid5(NAMESPACE_URL,request+':a:'+task['name'])),evidence='本次组合明确引用已有评估任务',confirmed=True)
                continue
            if row['action']=='New Assessment Order':
                direct=not row['review_required']
                actual=S.create('AssessmentOrder','评估医嘱 · '+item['template'],dict(item=item,template_source_digest=digest(row['plan']['versions']),signers=[item['clinical_reviewer']],issue_method='Direct' if direct else 'Review',review_reason=row['review_reason']),doc.company,doc.patient,doc.encounter_key,doc.patient_episode,
                    S.RECORD,doc.name,responsible=item.get('assignee'),reviewer=item['clinical_reviewer'],previous=value.get('previous_assessment_order'),status='Pending Review')
                if direct:
                    task_request = str(uuid5(NAMESPACE_URL, request + ":issue:" + actual.name))
                    tasks = dispatch_assessment(actual, item, row["plan"], task_request, direct=True, note="开立医师本人确认并下达")
                    refs.extend(dict(kind="assessment",name=t["name"]) for t in tasks)
                results.append(dict(index=i,name=actual.name,doctype=S.RECORD,action=row['action'],status=actual.status));refs.extend(S.refs_for(actual));continue
            if row['action']=='Reuse':name=item['reuse_order']
            else:
                actual=frappe.get_doc(dict(doctype='Rehab Order',patient=doc.patient,company=doc.company,therapy_type=item['therapy_type'],rehab_order_item=item.get('order_item'),clinical_department=row['execution_department'],
                    care_setting=item['care_setting'],inpatient_record=doc.encounter_key[3:] if doc.encounter_key.startswith('ip:') else None,
                    patient_encounter=doc.encounter_key[3:] if doc.encounter_key.startswith('pe:') else None,clinical_reviewer=item['clinical_reviewer'],assigned_therapist=item.get('assigned_therapist'),
                    sessions_planned=item['sessions'],start_date=item['start_date'],end_date=item['end_date'],order_term=item['order_term'],clinical_notes=item['notes'],
                    frequency=f"{'固定日历周期' if item['prescription']['period_kind']=='Calendar' else '滚动周期'}：每{item['prescription']['period_days']}天最多{item['prescription']['period_limit']}次；单次{item['prescription']['duration_min']}至{item['prescription']['duration_max']}分钟",
                    prescription_json=canonical(item['prescription'])))
                if value.get('native_draft'):
                    if len(previewed['rows'])!=1:frappe.throw('原生草稿编辑只允许一个原始医嘱项目。')
                    original,_=native(value['native_draft'],True);version(original,value['native_draft_modified'])
                    if original.status!='Draft' or original.requested_by!=frappe.session.user:S.deny()
                    original.update({k:actual.get(k) for k in ('therapy_type','rehab_order_item','clinical_department','care_setting','clinical_reviewer','assigned_therapist','sessions_planned','start_date','end_date','order_term','clinical_notes','frequency','prescription_json')});original.save();actual=original
                else:actual.insert()
                if row["review_required"]:
                    W.submit_order(actual.name)
                else:
                    W.issue_by_physician(actual.name)
                name=actual.name
            results.append(dict(index=i,name=name,action=row['action'],status=frappe.db.get_value("Rehab Order",name,"status")));refs.append(dict(kind='order',name=name))
            if item.get("plan_ref"):
                from rehab.plan_execution import link_order
                if doc.patient_episode and doc.patient_episode!=item["plan_ref"]["episode"]:S.deny()
                link_order(item,name,request)
            elif doc.patient_episode:S.E.add_source(doc.patient_episode,'orders',name,str(uuid5(NAMESPACE_URL,request+':'+name)),evidence='本疗程医嘱开立或明确引用原医嘱',confirmed=True)
        pending=any(r.get("review_required") for r in previewed["rows"])
        value['native_orders']=results;S.edit(doc,data['expected_modified'],value,'Order Sources Created')
        doc.status='Pending Review' if pending else 'Completed'
        S.save(doc,'Clinical Confirmation Requested' if pending else 'Order Batch Issued')
        if pending:
            message = '清单已办理，需复核的医嘱已交指定医师。'
        elif previewed["new_count"]:
            message = '医嘱清单已办理，新开医嘱已由本人下达。'
        else:
            message = '医嘱清单已办理，已引用所选的既有记录。'
        return dict(name=doc.name,status=doc.status,results=results,message=message),refs,dict(patient=doc.patient,encounter=doc.encounter_key)
    if action=='order_review' and frappe.db.exists(S.RECORD,data['name']):
        doc=S.read(data['name'],True,'AssessmentOrder');version(doc,data['expected_modified']);value=json.loads(doc.content_json)
        if doc.reviewer!=frappe.session.user or not S.clinical() or doc.status!='Pending Review':S.deny()
        from rehab.function_access import company_function
        if doc.author!=doc.reviewer and doc.reviewer!="Administrator" and "Rehab Clinical Reviewer" not in S.V.live_roles(doc.reviewer) and not company_function("Rehab Clinical Reviewer",doc.company):
            S.deny("当前医师没有本机构的有效复核授权。")
        tasks=[]
        if data['decision']=='accept':
            checked=preview('assessment_confirmation',data);S.V.validate_token(checked['token'],data['token'])
            if digest(checked['plan']['versions'])!=value['template_source_digest']:frappe.throw('评估规则或待办版本已变化，须由开立人补充后重新确认。')
            tasks=dispatch_assessment(doc,value['item'],checked['plan'],request,note=data.get('note',''))
        elif data['decision']=='reject':doc.status='Returned';S.save(doc,'Assessment Order Returned',S.rule(S.text,data.get('note',''),'具体退回原因'))
        else:frappe.throw('确认结论无效。')
        message = ('医嘱已确认，等待科室分派。' if value['item'].get('route_department') else '评估医嘱已确认，评估任务已派工。') if data['decision']=='accept' else '评估医嘱已退回开立人补充。'
        return dict(name=doc.name,status=doc.status,tasks=tasks,message=message),S.refs_for(doc)+[dict(kind='assessment',name=t['name']) for t in tasks],dict(patient=doc.patient,encounter=doc.encounter_key)
    doc,key=native(data['name'],True);version(doc,data['expected_modified'])
    if not key:frappe.throw('原医嘱缺少明确就诊，须先按历史核对流程处理。')
    if action=='order_review':
        W.review_order(doc.name,data['decision'],data.get('note',''))
    elif action=='order_cancel':
        if doc.status!='Draft':frappe.throw('撤销只适用于从未生效的草稿，已提交医嘱请走停止或更正。')
        W.cancel_order(doc.name,S.rule(S.text,data.get('reason',''),'撤销原因'))
    elif action=='order_stop':
        check=preview('stop',data);S.V.validate_token(check['token'],data['token'])
        if check['in_progress']:frappe.throw('仍有执行中治疗，请先完成安全交接后再核对停止范围。')
        result=H.create_hold(doc.patient,key,S.rule(S.text,data.get('reason',''),'停止原因'),request,rehab_order=doc.name,clinical_reference=S.rule(S.text,data.get('evidence',''),'临床依据'),stop=1,stop_effective_at=data['effective_at'])
        for row in check['affected']:
            user=frappe.db.get_value('Rehab Treatment Task',row['name'],'assigned_to')
            if user:S.V.notify_user(user,'医嘱已有停止安排，请核对未执行任务','/rehab/03/04?order='+doc.name,'Rehab Order',doc.name)
        return dict(name=doc.name,status='停止已登记',hold=result['hold'],affected=check['affected'],message='已登记明确生效时间的停止范围，原执行、费用和签名历史保留。'),[dict(kind='order',name=doc.name)],dict(patient=doc.patient,encounter=key)
    elif action=='order_print':
        from rehab.clinical_v8_reports import order_output
        return order_output(doc,key,data,request)
    else:frappe.throw('医嘱办理动作无效。')
    return dict(name=doc.name,status=frappe.db.get_value('Rehab Order',doc.name,'status')),[dict(kind='order',name=doc.name)],dict(patient=doc.patient,encounter=key)
