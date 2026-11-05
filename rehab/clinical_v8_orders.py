"""Ant Design order workflow over the original clinical and CA guards."""
import json
from uuid import uuid5,NAMESPACE_URL
import frappe
from frappe.utils import getdate,get_datetime,now_datetime
from rehab import clinical_v8_store as S
from rehab import workflow as W
from rehab import treatment_hold_api as H
from rehab.assessment_rules import digest
from rehab.prescription_rules import normalize,safety_error
from rehab.protocol_api import version
from rehab.clinical_v8_rules import rows
from rehab.patient_portal_rules import canonical

FIELDS=['patient','patient_name','company','therapy_type','clinical_department','care_setting','inpatient_record','patient_encounter','status','requested_by','clinical_reviewer','assigned_therapist','sessions_planned','start_date','end_date','notes','order_term','prescription_json','order_digest','content_schema','signature_status','signature_verified','review_comment','reviewed_by','reviewed_at']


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
        value.update(encounter_key=key,requested_by_name=frappe.db.get_value('User',doc.requested_by,'full_name'),stopped=H.order_stopped(doc))
        values.append(value)
    return dict(rows=values,page=page,has_more=len(result)>20,total=None,can_create=S.doctor())


def detail(name):
    if frappe.db.exists(S.RECORD,name):
        doc=S.read(name,kind='OrderDraft');return dict(draft=S.public(doc),can_edit=doc.status in ('Draft','Returned') and doc.author==frappe.session.user)
    doc,key=native(name);value=S.plain({k:doc.get(k) for k in ['name','modified',*FIELDS]});value.pop('prescription_json',None)
    value.update(encounter_key=key,requested_by_name=frappe.db.get_value('User',doc.requested_by,'full_name'),clinical_reviewer_name=frappe.db.get_value('User',doc.clinical_reviewer,'full_name'),
        prescription=json.loads(doc.prescription_json) if doc.prescription_json else None)
    value['events']=S.plain(frappe.get_list('Rehab Order Event',filters={'rehab_order':doc.name},fields=['name','actor','event_time','action','from_status','to_status','comment','order_digest'],order_by='event_time,name',limit_page_length=1000))
    value['tasks']=S.plain(frappe.get_list('Rehab Treatment Task',filters={'rehab_order':doc.name},fields=['name','modified','status','assigned_to','starts_at','ends_at','therapy_session'],order_by='starts_at,name',limit_page_length=501))
    if len(value['tasks'])>500:frappe.throw('任务超过完整核验范围，请限定医嘱有效期。')
    value['execution_gate']=dict(clinical_confirmed=bool(doc.reviewed_at and doc.status in ('Awaiting Signature','Authorized')),ca_verified=bool(doc.signature_verified),
        provider_ready=False,execution_allowed=False,billing_allowed=False,notice='CA验签服务尚未接通；临床确认、设备回传和签到均不解除执行及计费校验。')
    value['integrations']=dict(his=dict(status='Not Configured',request=None),ca=dict(status=doc.signature_status,verified=bool(doc.signature_verified)))
    value['can_review']=doc.status=='Pending Review' and doc.clinical_reviewer==frappe.session.user and S.clinical()
    value['can_cancel']=doc.status=='Draft' and (doc.requested_by==frappe.session.user or S.manager())
    value['can_stop']=bool(key and H.can_stop() and doc.status in ('Pending Review','Awaiting Signature','Authorized'))
    return value


def validate_item(item,patient,encounter,company,complete):
    if set(item)-{'therapy_type','sessions','start_date','end_date','order_term','team','assigned_therapist','clinical_reviewer','notes','prescription','reuse_order','overlap_reason','execution_role','frequency_label'}:frappe.throw('医嘱项目包含不可编辑字段。')
    value=dict(item)
    if complete:
        for key,label in [('therapy_type','医嘱项目'),('team','责任团队'),('clinical_reviewer','临床主管医师'),('notes','临床目的与注意事项')]:S.rule(S.text,value.get(key,''),label,True,4000)
        if value.get('order_term') not in ('Long Term','Temporary'):frappe.throw('请选择长期或临时医嘱。')
        if value.get('execution_role') not in ('Rehab Physician','Rehab Therapist','Rehab Nurse'):frappe.throw('请明确执行岗位。')
        if type(value.get('sessions')) is not int or not 1<=value['sessions']<=10000:frappe.throw('计划量须为1至10000的整数。')
        if not value.get('start_date') or not value.get('end_date') or getdate(value['start_date'])>getdate(value['end_date']):frappe.throw('请填写有效的医嘱起止日期。')
        prescription=S.rule(normalize,value.get('prescription'));error=safety_error(prescription,now_datetime())
        if error:frappe.throw(error)
        value['prescription']=prescription
        S.V.team_metadata(value['team'],company)
        S.staff(value['clinical_reviewer'],patient,encounter,company,professional=True)
        if value['clinical_reviewer']!='Administrator' and 'Rehab Clinical Reviewer' not in S.V.live_roles(value['clinical_reviewer']):S.deny('指定临床主管须具有实际临床签收角色。')
    if value.get('therapy_type'):
        if not S._visible_link('Therapy Type',value['therapy_type']):S.deny()
        if frappe.db.get_value('Therapy Type',value['therapy_type'],'disabled'):frappe.throw('不能使用已停用项目。')
    if value.get('assigned_therapist'):
        S.staff(value['assigned_therapist'],patient,encounter,company)
        if 'Rehab Therapist' not in S.V.live_roles(value['assigned_therapist']):S.deny('指定人员须为有效康复治疗师。')
    return value


def duplicate_preview(data):
    doc=S.read(data['name'],kind='OrderDraft');version(doc,data['expected_modified']);content=json.loads(doc.content_json)
    S.context(doc.patient,doc.encounter_key,doc.patient_episode,True)
    result=[];seen={}
    for i,item in enumerate(S.rule(rows,content.get('items'),'医嘱项目',30)):
        item=validate_item(item,doc.patient,doc.encounter_key,doc.company,True)
        key=digest([item['therapy_type'],item['start_date'],item['end_date'],item['sessions'],item['prescription']])
        candidates=[]
        if key in seen:
            result.append(dict(index=i,duplicate_of=seen[key],action='Reuse Batch Row',item=item,candidates=[]));continue
        seen[key]=i
        query={'patient':doc.patient,'company':doc.company,'therapy_type':item['therapy_type'],'status':['in',['Pending Review','Awaiting Signature','Authorized']],
            'start_date':['<=',item['end_date']],'end_date':['>=',item['start_date']]}
        query['inpatient_record' if doc.encounter_key.startswith('ip:') else 'patient_encounter']=doc.encounter_key[3:]
        for row in frappe.get_list('Rehab Order',filters=query,fields=['name'],limit_page_length=101):
            original,_=native(row.name);candidates.append(dict(name=original.name,modified=str(original.modified),status=original.status,order_digest=original.order_digest))
        if len(candidates)>100:frappe.throw('同项目未结医嘱过多，须先由临床核对。')
        if item.get('reuse_order'):
            if item['reuse_order'] not in {c['name'] for c in candidates}:frappe.throw('所选复用医嘱不属于本次同项目有效区间。')
            original,_=native(item['reuse_order']);old=S.rule(normalize,original.prescription_json)
            if (original.start_date and getdate(original.start_date)>getdate(item['start_date'])) or not original.end_date or getdate(original.end_date)<getdate(item['end_date']):frappe.throw('复用区间不能超出原医嘱有效期。')
            if any(old[k]!=item['prescription'][k] for k in ('duration_min','duration_max','period_kind','period_days','period_limit','gap_minutes','weekdays','equipment')):frappe.throw('复用医嘱的频次、时长或资源要求不同，请核对临床方案。')
            action='Reuse'
        else:
            if candidates:S.rule(S.text,item.get('overlap_reason',''),'重复项目仍新开立的临床依据',True,2000)
            action='New'
        result.append(dict(index=i,item=item,candidates=candidates,action=action))
    return dict(rows=result,token=digest([doc.name,str(doc.modified),result]),new_count=sum(r['action']=='New' for r in result),notice='仅在明确选择复用或说明重复依据后继续；新医嘱仍须临床确认与本人签章。')


def preview(action,data):
    if action=='duplicates':return duplicate_preview(data)
    if action=='stop':
        value=detail(data['name']);effective=get_datetime(data['effective_at'])
        if effective<now_datetime().replace(second=0,microsecond=0):frappe.throw('拟停止时间不得早于当前医院分钟。')
        affected=[r for r in value['tasks'] if r['status'] not in ('Completed','Cancelled') and get_datetime(r['ends_at'])>effective]
        executions=[]
        for row in affected:
            names=frappe.get_list('Rehab Treatment Execution',filters={'treatment_task':row['name'],'status':['in',['Running','Started']]},fields=['name','status'],limit_page_length=2)
            if names:executions.append(dict(task=row['name'],executions=names))
        return dict(order=value,affected=affected,in_progress=S.plain(executions),token=digest([value['name'],value['modified'],data['effective_at'],affected,S.plain(executions)]),notice='执行中任务须先完成安全交接；停止不会改写已完成执行或费用。')
    if action=='catalog':
        return dict(projects=S.V.options_for('Therapy Type',['therapy_type','disabled'],{'disabled':0}),teams=S.V.options()['teams'])
    frappe.throw('医嘱预览操作无效。')


def command(action,data,request):
    if action in ('order_save','order_submit'):
        if not S.doctor():S.deny('医嘱开立须由具有实际临床职责的康复医师操作。')
        if action=='order_save':
            if data.get('name'):
                doc=S.read(data['name'],True,'OrderDraft');patient,key,episode=doc.patient,doc.encounter_key,doc.patient_episode or ''
                if doc.author!=frappe.session.user:S.deny()
            else:doc=None;patient,key,episode=data['patient'],data['encounter'],data.get('episode','')
            visit=S.context(patient,key,episode,True);value=dict(data['content'])
            if set(value)-{'title','items','source_template','source_template_digest','previous_order','reason'}:frappe.throw('医嘱草稿字段无效。')
            if value.get('previous_order'):
                original,_=native(value['previous_order'])
                if original.status!='Rejected' or original.requested_by!=frappe.session.user:frappe.throw('补充版本须关联本人的退回医嘱。')
                if (original.patient,original.company)!=(patient,visit.company):S.deny()
                S.rule(S.text,value.get('reason',''),'退回补充说明')
            for item in S.rule(rows,value.get('items',[]),'医嘱草稿',30,False):validate_item(item,patient,key,visit.company,False)
            if doc:S.edit(doc,data['expected_modified'],value)
            else:doc=S.create('OrderDraft',value['title'],value,visit.company,patient,key,episode)
            return dict(name=doc.name,status=doc.status),S.refs_for(doc),dict(patient=patient,encounter=key)
        doc=S.read(data['name'],True,'OrderDraft')
        if doc.author!=frappe.session.user or doc.status!='Draft':S.deny()
        frappe.db.sql('select name from tabPatient where name=%s for update',(doc.patient,))
        previewed=duplicate_preview(data);S.V.validate_token(previewed['token'],data['token']);value=json.loads(doc.content_json);created={};results=[];refs=S.refs_for(doc)
        for row in previewed['rows']:
            i=row['index'];item=row['item']
            if row['action']=='Reuse Batch Row':name=created[row['duplicate_of']]
            elif row['action']=='Reuse':name=item['reuse_order']
            else:
                visit=S.context(doc.patient,doc.encounter_key,doc.patient_episode,True)
                actual=frappe.get_doc(dict(doctype='Rehab Order',patient=doc.patient,company=doc.company,therapy_type=item['therapy_type'],clinical_department=visit.medical_department,
                    care_setting='Inpatient' if doc.encounter_key.startswith('ip:') else 'Outpatient',inpatient_record=visit.name if doc.encounter_key.startswith('ip:') else None,
                    patient_encounter=visit.name if doc.encounter_key.startswith('pe:') else None,clinical_reviewer=item['clinical_reviewer'],assigned_therapist=item.get('assigned_therapist'),
                    sessions_planned=item['sessions'],start_date=item['start_date'],end_date=item['end_date'],order_term=item['order_term'],notes=item['notes'],prescription_json=canonical(item['prescription'])))
                actual.insert();W.submit_order(actual.name);name=actual.name
            created[i]=name;results.append(dict(index=i,name=name,action=row['action']));refs.append(dict(kind='order',name=name))
            if doc.patient_episode:S.E.add_source(doc.patient_episode,'orders',name,str(uuid5(NAMESPACE_URL,request+':'+name)),evidence='本疗程医嘱开立或明确引用原医嘱',confirmed=True)
        value['native_orders']=results;S.edit(doc,data['expected_modified'],value,'Order Sources Created');doc.status='Pending Review';S.save(doc,'Clinical Confirmation Requested')
        return dict(name=doc.name,status=doc.status,results=results,message='已创建或引用实际医嘱，新增医嘱进入临床待确认。'),refs,dict(patient=doc.patient,encounter=doc.encounter_key)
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
