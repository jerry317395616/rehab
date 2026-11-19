"""Small own-patient views through the hospital issuer's current native scopes."""
from datetime import timedelta
import frappe
from frappe.utils import today,getdate,get_datetime,now_datetime,get_system_timezone
from rehab.assessment_api import _visible_link
from rehab.protocol_permissions import fields_allowed
from rehab.patient_portal_api import as_user,deny

MAX_CANDIDATES=3000

SOURCES={
 'plans':dict(dt='Rehab Order',fields=['name','patient','company','therapy_type','sessions_planned','start_date','end_date','frequency','clinical_department','status','reviewed_at'],order='start_date desc,name desc',filters={'status':['in',['Awaiting Signature','Authorized','Cancelled']],'reviewed_at':['is','set']}),
 'treatments':dict(dt='Rehab Treatment Task',fields=['name','patient','company','rehab_order','therapy_type','starts_at','ends_at','status','room','assigned_to','therapy_session'],order='starts_at desc,name desc',filters={}),
 'assessments':dict(dt='Rehab Assessment Task',fields=['name','patient','company','template_name_snapshot','assessment_template','stage','due_date','status','submitted_at','docstatus','total_score'],order='due_date desc,name desc',filters={'docstatus':['!=',2]}),
 'followups':dict(dt='Rehab Followup Task',fields=['name','patient','company','followup_plan','node_label','due_on','status'],order='due_on desc,name desc',filters={}),
 'history':dict(dt='Therapy Session',fields=['name','patient','company','therapy_type','start_date','start_time','duration','docstatus'],order='start_date desc,start_time desc,name desc',filters={'docstatus':1}),
}
OUTPUT={
 'plans':['name','therapy_type','sessions_planned','start_date','end_date','frequency','clinical_department','status'],
 'treatments':['name','therapy_type','starts_at','ends_at','status'],
 'assessments':['name','template_name_snapshot','stage','due_date','status','submitted_at','total_score'],
 'followups':['name','node_label','due_on','status'],
 'history':['name','therapy_type','start_date','start_time','duration'],
}

def available(grant,kind):
    source=SOURCES[kind]
    if not frappe.has_permission(source['dt'],'read',user=grant.granted_by) or not fields_allowed(source['dt'],set(source['fields']),grant.granted_by):return False
    if kind=='treatments' and not fields_allowed('Rehab Order',{'patient','company','status','therapy_type','reviewed_at'},grant.granted_by):return False
    if kind=='assessments':
        from rehab.quality_case_sources import assessment_allowed
        if not assessment_allowed(grant.granted_by):return False
    return True

def source_filters(grant,kind):
    filters=dict(SOURCES[kind]['filters'],patient=grant.patient,company=grant.company)
    if kind=='treatments':
        # Only clinically reviewed plans in the patient's authorized scope may
        # supply copied treatment arrangements. Generic list query permissions
        # alone do not cover document-level has_permission hooks.
        plans=frappe.get_list('Rehab Order',filters={**SOURCES['plans']['filters'],'patient':grant.patient,'company':grant.company},pluck='name',limit_page_length=MAX_CANDIDATES+1)
        if len(plans)>MAX_CANDIDATES:frappe.throw('本人计划来源超过完整核验上限，请联系医院核对档案范围。')
        parents=[name for name in plans if _visible_link('Rehab Order',name,grant.granted_by)]
        filters['rehab_order']=['in',parents or ['__no_current_parent__']]
    return filters


def visible_source(grant,kind,row):
    # get_list already applies query/User Permissions. The per-document hook is
    # an additional independent check and the live patient/company must agree.
    doc=frappe.get_doc(SOURCES[kind]['dt'],row.name)
    return bool(doc.has_permission('read',user=grant.granted_by) and doc.get('patient')==grant.patient and doc.get('company')==grant.company)


def _assessment_episode(grant,doc):
    from rehab.patient_portal_rules import assessment_episode
    from rehab.protocol_api import checked
    from rehab.assessment_context import validate_binding,validate_time
    context=checked(assessment_episode,doc)
    validate_binding(doc.patient,doc.company,doc.care_setting,context['inpatient_record'],context['patient_encounter'],user=grant.granted_by)
    validate_time(doc)
    if doc.get('assessed_at') and doc.get('submitted_at') and get_datetime(doc.assessed_at)>get_datetime(doc.submitted_at):frappe.throw('实际评估时间晚于归档时间，请联系医院核对。')
    return context


def project(grant,kind,row):
    if not visible_source(grant,kind,row):return None
    out={key:row.get(key) for key in OUTPUT[kind]}
    if kind=='assessments':
        try:_assessment_episode(grant,frappe.get_doc('Rehab Assessment Task',row.name));out['context_available']=True
        except (frappe.PermissionError,frappe.ValidationError,ValueError,TypeError,OverflowError):out['context_available']=False
        if not out['context_available'] or row.docstatus!=1 or row.status!='Completed':out['total_score']=None;out['submitted_at']=None
    if kind=='treatments':
        # Copying the patient's task must not reveal a reassigned parent order.
        if not _visible_link('Rehab Order',row.rehab_order,grant.granted_by):return None
        parent=frappe.db.get_value('Rehab Order',row.rehab_order,['patient','company','status','therapy_type','reviewed_at'],as_dict=True)
        if not parent or parent.patient!=grant.patient or parent.company!=grant.company or parent.therapy_type!=row.therapy_type or parent.status not in ('Awaiting Signature','Authorized','Cancelled') or not parent.reviewed_at:return None
        out['plan_status']=parent.status
        if row.status=='Completed':
            permitted=fields_allowed('Therapy Session',{'patient','company','docstatus','rehab_treatment_task'},grant.granted_by)
            if not permitted or (row.therapy_session and not _visible_link('Therapy Session',row.therapy_session,grant.granted_by)):
                out['actual_record_submitted']=None
            elif not row.therapy_session:out['actual_record_submitted']=False
            else:
                session=frappe.db.get_value('Therapy Session',row.therapy_session,['patient','company','docstatus','rehab_treatment_task'],as_dict=True)
                out['actual_record_submitted']=bool(session and session.patient==grant.patient and session.company==grant.company and session.docstatus==1 and session.rehab_treatment_task==row.name)
    return out

def projected_rows(grant,kind):
    source=SOURCES[kind]
    rows=frappe.get_list(source['dt'],filters=source_filters(grant,kind),fields=source['fields'],order_by=source['order'],limit_page_length=MAX_CANDIDATES+1)
    if len(rows)>MAX_CANDIDATES:frappe.throw('本人记录超过完整核验上限，请联系医院核对档案范围。')
    return [value for row in rows if (value:=project(grant,kind,row)) is not None]


def timeline(grant,kind,page_number):
    if kind not in SOURCES:frappe.throw('患者记录类型无效。')
    if not available(grant,kind):deny('医院来源资料的当前读取权限不足。')
    with as_user(grant.granted_by):
        values=projected_rows(grant,kind)
    offset=(page_number-1)*30
    return dict(kind=kind,rows=values[offset:offset+30],page=page_number,has_more=len(values)>offset+30,as_of=str(now_datetime()),scope='本人在本授权机构内的当前可见记录；非全院或HIS完整性证明')


def dashboard(grant,person):
    profile=None
    if fields_allowed('Patient',{'patient_name','mobile','phone'},grant.granted_by):
        profile=dict(patient_name=person.patient_name,mobile=person.mobile or '',phone=person.phone or '')
        if fields_allowed('Patient',{'email'},grant.granted_by):profile['email']=person.email or ''
    result=dict(profile=profile,company=grant.company,timezone=get_system_timezone(),as_of=str(now_datetime()),sources={},today=[],progress=None,external_notifications_sent=False)
    day=getdate(today())
    with as_user(grant.granted_by):
        for kind in SOURCES:
            readable=available(grant,kind);result['sources'][kind]=dict(available=readable)
            if not readable:continue
            rows=projected_rows(grant,kind)
            result['sources'][kind]['count']=len(rows)
            if kind=='treatments':
                today_rows=[r for r in rows if r['status'] in ('Scheduled','Accepted') and r['plan_status']!='Cancelled' and r.get('starts_at') and get_datetime(r['starts_at']).date()==day]
                progress={}
                for row in rows:
                    state=('Completed' if row.get('actual_record_submitted') is True else 'CompletedUnverified') if row['status']=='Completed' else 'PlanCancelled' if row['plan_status']=='Cancelled' else row['status']
                    progress[state]=progress.get(state,0)+1
                result['progress']=progress
            elif kind=='assessments':today_rows=[r for r in rows if r['status'] in ('Assigned','In Progress') and r.get('due_date') and getdate(r['due_date'])==day]
            elif kind=='followups':today_rows=[r for r in rows if r['status']=='Pending' and r.get('due_on') and getdate(r['due_on'])==day]
            else:continue
            result['sources'][kind]['today_has_more']=len(today_rows)>100
            result['today'].extend(dict(kind=kind,record=row) for row in today_rows[:100])
    return result


def _assessment_detail(grant,name):
    """Project only the patient's own complete, immutable assessment scores."""
    from rehab.assessment_rules import snapshot_from_task,score_responses,digest
    from rehab.protocol_api import checked
    from rehab.patient_portal_rules import text
    if not available(grant,'assessments'):deny('医院评估来源及评分字段的当前读取权限不足。')
    name=checked(text,name,'评估编号',140)
    with as_user(grant.granted_by):
        if not _visible_link('Rehab Assessment Task',name,grant.granted_by):deny()
        doc=frappe.get_doc('Rehab Assessment Task',name)
        if doc.patient!=grant.patient or doc.company!=grant.company or doc.docstatus!=1 or doc.status!='Completed' or not doc.submitted_at:deny()
        context=_assessment_episode(grant,doc)
        snapshot=snapshot_from_task(doc)
        if not 1<=len(snapshot['parameters'])<=500:frappe.throw('归档评估项目数量异常，请联系医院核对。')
        responses=[dict(idx=r.idx,answered=r.answered,score=r.score if r.answered else None) for r in doc.responses]
        try:ordered,total=score_responses(snapshot,responses,complete=True)
        except (ValueError,TypeError,KeyError):frappe.throw('归档评估项目或评分不一致，请联系医院核对。')
        if digest(snapshot)!=doc.template_digest or total!=doc.total_score:frappe.throw('归档量表版本或总分不一致，请联系医院核对。')
        items=[dict(idx=param['idx'],parameter=param['parameter'],minimum_score=param['minimum_score'],maximum_score=param['maximum_score'],score=answer['score'])
            for param,answer in zip(snapshot['parameters'],ordered)]
        for item,param in zip(items,snapshot['parameters']):
            if item['score'] is not None and param.get('allowed_scores'):item['selected_label']=next(c['label'] for c in param['allowed_scores'] if c['score']==item['score'])
        value=dict(name=doc.name,template=doc.template_name_snapshot or doc.assessment_template,template_digest=doc.template_digest,
            stage=doc.stage,submitted_at=str(doc.submitted_at),assessed_at=str(doc.get('assessed_at') or ''),episode_kind=context['kind'],timezone=get_system_timezone(),total_score=total,items=items,
            notice='以下为本人已归档评估原始评分；实际时间未登记时不以归档时间代替。分数不自动解释为疗效或诊断，签章状态请向医院核对。')
        return value,context


def assessment_detail(grant,name):
    return _assessment_detail(grant,name)[0]


def assessment_comparison(grant,name,scope='Encounter'):
    from rehab.patient_portal_rules import assessment_comparison_scope,assessment_comparison_filters
    from rehab.protocol_api import checked
    scope=checked(assessment_comparison_scope,scope);anchor,context=_assessment_detail(grant,name)
    with as_user(grant.granted_by):
        names=frappe.get_list('Rehab Assessment Task',filters={'patient':grant.patient,'company':grant.company,
            'template_digest':anchor['template_digest'],'docstatus':1,'status':'Completed',**assessment_comparison_filters(context,name,scope)},pluck='name',
            order_by='submitted_at desc,name desc',limit_page_length=501)
        if len(names)>500:frappe.throw('同版本评估超过完整对比范围，请联系医院核对。')
        rows=[]
        for candidate in names:
            if not _visible_link('Rehab Assessment Task',candidate,grant.granted_by):continue
            detail,current_context=_assessment_detail(grant,candidate)
            if detail['template_digest']!=anchor['template_digest']:frappe.throw('量表版本已变化，请重新核对。')
            if scope=='Encounter' and current_context!=context:frappe.throw('评估就诊来源已变化，请重新核对。')
            rows.append({key:detail[key] for key in ('name','stage','assessed_at','submitted_at','episode_kind','total_score')})
    rows.sort(key=lambda r:(bool(r['assessed_at']),r['assessed_at'],r['submitted_at'],r['name']),reverse=True)
    note='已主动选择全部已授权就诊，不同就诊的分数不能视为单次疗程变化。' if scope=='All' else '所选评估未关联就诊，默认只显示本条；不将其他未关联记录推定为同次就诊。' if context['kind']=='Unlinked' else '默认只对比所选评估同一次就诊。'
    return dict(anchor=anchor['name'],scope=scope,timezone=anchor['timezone'],template=anchor['template'],template_digest=anchor['template_digest'],rows=rows,
        notice=note+'仅显示当前授权范围内同一量表版本的归档总分；实际时间未登记时保留缺失，分数变化不自动解释为疗效。')


def treatment_history_detail(grant,name):
    """Expose only submitted native treatment facts and permitted exercise fields."""
    from rehab.protocol_api import checked
    from rehab.patient_portal_rules import text
    dt='Therapy Session';fields={'patient','company','therapy_type','start_date','start_time','duration','exercises'}
    if not available(grant,'history') or not fields_allowed(dt,fields,grant.granted_by):
        deny('医院治疗来源及训练项目字段的当前读取权限不足。')
    if grant.granted_by!='Administrator':
        levels=set(frappe.get_meta(dt).get_permlevel_access(permission_type='read',user=grant.granted_by))
        meta=frappe.get_meta('Exercise')
        if any(not meta.get_field(k) or (meta.get_field(k).permlevel or 0) not in levels for k in ('exercise_type','counts_target','counts_completed','assistance_level')):
            deny('医院治疗来源及训练项目字段的当前读取权限不足。')
    name=checked(text,name,'治疗记录编号',140)
    with as_user(grant.granted_by):
        if not _visible_link(dt,name,grant.granted_by):deny()
        doc=frappe.get_doc(dt,name)
        if doc.patient!=grant.patient or doc.company!=grant.company or doc.docstatus!=1:deny()
        exercises=doc.get('exercises') or []
        if len(exercises)>500:frappe.throw('训练项目超过完整显示范围，请联系医院核对。')
        rows=[dict(exercise_type=r.get('exercise_type'),counts_target=r.get('counts_target'),
            counts_completed=r.get('counts_completed'),assistance_level=r.get('assistance_level')) for r in exercises]
        return dict(name=doc.name,therapy_type=doc.therapy_type,start_date=str(doc.start_date or ''),
            start_time=str(doc.start_time or ''),duration=doc.duration,exercises=rows,
            notice='以下摘录本人已提交治疗记录，不自动解释疗效。次数为系统记录值，零值可能表示未录入，请向医院核对。')


def followup_detail(grant, name):
    """Project answers given by this patient in an actually archived follow-up."""
    from rehab.patient_portal_rules import own_followup_answers, text
    from rehab.protocol_api import checked
    task_dt, record_dt = 'Rehab Followup Task', 'Rehab Followup Record'
    task_fields = {'patient','company','followup_plan','status','completed_record'}
    record_fields = {'patient','company','followup_plan','followup_task','status','submitted_at',
                     'outcome','recorded_by','task_snapshot','record_json','content_digest'}
    if not available(grant,'followups') or not fields_allowed(task_dt,task_fields,grant.granted_by) or not fields_allowed(record_dt,record_fields,grant.granted_by):
        deny('医院随访来源或字段的当前读取权限不足。')
    name=checked(text,name,'随访任务编号',140)
    with as_user(grant.granted_by):
        if not _visible_link(task_dt,name,grant.granted_by):deny()
        task=frappe.get_doc(task_dt,name)
        if task.patient!=grant.patient or task.company!=grant.company or task.status!='Completed' or not task.completed_record:deny()
        if not _visible_link(record_dt,task.completed_record,grant.granted_by):deny()
        doc=frappe.get_doc(record_dt,task.completed_record)
        if doc.patient!=grant.patient or doc.company!=grant.company or doc.followup_plan!=task.followup_plan or doc.followup_task!=task.name:deny()
        value=checked(own_followup_answers,doc,task.name,task.followup_plan)
        if value is None:deny('该随访节点没有可供本人查看的本人回答。')
        return dict(name=task.name,**value,notice='以下为本人已归档的随访回答摘录；不包含代答内容或医护内部结论。签章状态请向医院核对。')
