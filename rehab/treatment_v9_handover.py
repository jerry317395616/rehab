"""Ant workspace adapter for native personal transfers and interrupted facts."""
from uuid import uuid4
import frappe
from rehab import treatment_v9_store as S,transfer_api as T,interruption_api as I
from rehab import schedule_change_api as C,treatment_workstation_api as W
from rehab.treatment_v9_execution import invoke,all_tasks

ACTIONS={'handover_request','handover_accept','handover_reject','interrupt_submit','interrupt_save','interrupt_receive',
         'interrupt_review','interrupt_save_handling','interrupt_makeup','appointment_cancel','treatment_not_completed'}

def collect(fn,**args):
    rows=[]
    for page in range(1,102):
        value=fn(**args,page=page);rows.extend(value['rows'])
        if not value['has_more']:return rows
    frappe.throw('交接记录较多，请按患者缩小范围。')

def queue(filters,page):
    view=filters.get('view','all');patient=filters.get('patient') or ''
    transfers=collect(T.get_queue,patient=patient or None,status='all' if view in ('all','history') else 'Pending')
    interrupts=collect(I.get_queue,patient=patient)
    for row in transfers:row.update(transfer_request=row['name'],name=row['source_task'],kind='Transfer',assigned_to_name=row['from_name'])
    for row in interrupts:row.update(kind='Interruption')
    if view in ('pending','mine'):rows=transfers
    elif view=='interrupted':rows=interrupts
    elif view=='history':rows=transfers+interrupts
    elif view=='all':
        native,_=all_tasks(filters)
        rows=[dict(r,kind='Task') for r in native]+transfers+interrupts
    else:frappe.throw('交接队列视图无效。')
    if view=='mine':rows=[r for r in rows if r.get('can_receive')]
    if filters.get('encounter'):rows=[r for r in rows if r.get('encounter_key')==filters['encounter'] or S.V.quietly(lambda: S.source('Rehab Treatment Task',r['name'])[2])==filters['encounter']]
    if filters.get('patient_episode'):
        from rehab.patient_episode_api import selected_sources
        orders=selected_sources(filters['patient_episode'],filters['patient'],filters['encounter'])['sources']['orders']
        rows=[r for r in rows if r.get('episode')==filters['patient_episode'] or S.V.quietly(lambda: S.scheduling._read(r['name']).rehab_order) in orders]
    if filters.get('starts_on'):rows=[r for r in rows if str(r.get('creation') or r.get('actual_end') or r.get('starts_at') or '')[:10]>=filters['starts_on']]
    if filters.get('ends_on'):rows=[r for r in rows if str(r.get('creation') or r.get('actual_end') or r.get('starts_at') or '')[:10]<=filters['ends_on']]
    term=S.rule(S.text,filters.get('search',''),'检索词',False,100).casefold()
    if term:rows=[r for r in rows if term in ' '.join(str(r.get(k) or '') for k in ('name','patient','patient_name','reason')).casefold()]
    unique={}
    for row in rows:unique[(row['name'],row.get('transfer_request',''),row['kind'])]=row
    rows=list(unique.values())
    return dict(rows=rows[(page-1)*20:page*20],total=len(rows),page=page,has_more=page*20<len(rows))

def detail(name):
    # A pending recipient obtains only that explicitly scoped source, never a generic task grant.
    names=frappe.get_all(T.REQUEST,filters={'source_task':name},pluck='name',order_by='creation desc',limit_page_length=101)
    if len(names)>100:frappe.throw('原任务交接超过100项，请申请完整历史核对。')
    transfers=[];scope=None
    for candidate in names:
        value=S.V.quietly(lambda:T.get_state(candidate))
        if value:
            transfers.append(value)
            if scope is None:scope=T.read(candidate)
    value=S.V.quietly(lambda:W.get_task(name))
    if value is None and scope:
        r,s,_=scope
        with T.authorized_sources(r,s):value=W.get_task(name)
    run=I.execution.by_task(frappe.get_doc('Rehab Treatment Task',name))
    interrupted=S.V.quietly(lambda:I.get_state(name)) if run and run.status in ('Running','Interrupted') else None
    if value is None and interrupted:
        task,order,_,_=I.source(name)
        value=dict(task=dict(interrupted['task'],modified=str(task.modified),starts_at=str(task.starts_at),ends_at=str(task.ends_at),rehab_order=task.rehab_order),
                   order={k:order.get(k) for k in ('name','status','therapy_type','frequency')},visit={'key':I.execution.workstation.visit_identity(task,order)['key']})
    if value is None:S.deny()
    task=value['task'];task['assigned_to_name']=W.staff_name(task.get('assigned_to'))
    value['order']=S.order_header(S.V.quietly(lambda:S.scheduling._order(task['rehab_order'])))
    normal=S.V.quietly(lambda:S.scheduling._read(name))
    can_transfer=bool(normal and normal.status in S.scheduling.ACTIVE and not run and T.can_initiate(normal))
    draft=S.records(['InterruptDraft'],{'source_name':name,'author':frappe.session.user,'status':'Draft'},limit=1)['rows']
    result=dict(value)
    result.update(transfers=transfers,interruption=interrupted,can_transfer=can_transfer,
                can_cancel=bool(normal and S.scheduling._planner() and normal.status in S.scheduling.ACTIVE and not I.execution.by_task(normal)),
                encounter_key=(value.get('visit') or {}).get('key'),patient_episode=value.get('episode'),
                events=value.get('events',[]),interrupt_draft=draft[0] if draft else None)
    return result

def preview(action,data):
    if action=='change_options':return C.get_options(data['name'])
    if action=='transfer_options':return T.get_options(data['name'])
    if action=='transfer':return invoke(T.preview_scope if data.get('mode')!='single' else T.preview,data)
    if action=='accept':return invoke(T.preview_accept,data,str(uuid4()))
    if action=='makeup_options':return invoke(I.get_makeup_options,data)
    if action=='cancel':
        value=invoke(C.preview,dict(data,action='Cancel'))
        return dict(value,token=value['preview_token'])
    frappe.throw('交接预览操作无效。')

def command(action,data,request):
    if action in ('handover_request','handover_accept','handover_reject'):
        result=invoke({'handover_request':T.request,'handover_accept':T.accept,'handover_reject':T.reject}[action],data,request)
        name=result.get('request') or result.get('name') or (data['name'] if action!='handover_request' else None)
        if isinstance(name,dict):name=name['name']
        if not name:frappe.throw('交接未返回可核对的原申请编号。')
        return dict(result,name=name),[dict(kind='transfer',name=name)],{}
    if action=='interrupt_save':
        task,order,run=I.execution._read(data['name'],True);I.execution._own(task,run);I.execution._version(run,data['expected_modified'])
        if run.status!='Running':frappe.throw('执行已结束或中断，不能覆盖现场草稿。')
        value=S.rule(S.object_value,data['content'])
        allowed={'receiver','reason','handling','amount','unit','result','reaction','time_mode','actual_end','entry_reason'}
        if set(value)-allowed:frappe.throw('中断草稿字段无效。')
        if data.get('draft_name'):
            doc=S.read(data['draft_name'],True,'InterruptDraft')
            if doc.source_name!=task.name or doc.author!=frappe.session.user:S.deny()
            S.edit(doc,data['draft_modified'],value)
        else:
            if frappe.db.exists(S.RECORD,{'kind':'InterruptDraft','source_doctype':'Rehab Treatment Task','source_name':task.name,'author':frappe.session.user,'status':'Draft'}):
                frappe.throw('本人已有中断草稿，请先刷新并核对原草稿版本。',frappe.TimestampMismatchError)
            doc=S.create('InterruptDraft','中断现场草稿',value,task.company,task.patient,run.encounter_key,run.episode,'Rehab Treatment Task',task.name)
        return S.public(doc),S.refs_for(doc),{}
    if action.startswith('interrupt_'):
        draft=None
        if action=='interrupt_submit' and (data.get('draft_name') or data.get('draft_modified')):
            if not data.get('draft_name') or not data.get('draft_modified'):frappe.throw('请提供本人中断草稿及对应版本。')
            draft=S.read(data['draft_name'],True,'InterruptDraft')
            if draft.source_doctype!='Rehab Treatment Task' or draft.source_name!=data['name'] or draft.author!=frappe.session.user:S.deny('中断草稿不属于本次任务和原执行人。')
            S.version(draft,data['draft_modified'])
            if draft.status!='Draft':frappe.throw('中断草稿已提交，不能作为新的中断申请重复使用。')
        elif action=='interrupt_submit' and frappe.db.exists(S.RECORD,{'kind':'InterruptDraft','source_doctype':'Rehab Treatment Task','source_name':data['name'],'author':frappe.session.user,'status':'Draft'}):
            frappe.throw('本人已有中断草稿，请刷新核对并提交明确的草稿版本。',frappe.TimestampMismatchError)
        fn={'interrupt_submit':I.register,'interrupt_receive':I.receive,'interrupt_review':I.review,
            'interrupt_save_handling':I.save_handling,'interrupt_makeup':I.create_makeup}[action]
        result=invoke(fn,data,request)
        if action=='interrupt_submit':
            from rehab.treatment_v9_fees import register
            result['fee_intent']=register(data['name'])
        refs=[dict(kind='interruption',name=data['name'])]
        if draft:
            # Retain the saved draft exactly. The native handoff is the submitted
            # fact; finishing both in this transaction cannot consume a failed save.
            from frappe.utils import now_datetime
            draft.status='Completed';draft.submitted_at=now_datetime()
            S.save(draft,'Interrupt Submitted','原始中断事实：'+data['name'])
            refs.extend(S.refs_for(draft))
        return dict(result,name=data['name']),refs,{}
    if action=='appointment_cancel':
        result=invoke(C.confirm,dict(data,action='Cancel',preview_token=data.get('preview_token') or data.get('token')),request)
        return dict(result,name=result['task']),[dict(kind='task',name=result['task'])],{}
    if action=='treatment_not_completed':
        result=S.scheduling.change_task(data['name'],'not_completed',data['expected_modified'],reason=data['reason'])
        return dict(result,name=data['name']),[dict(kind='task',name=data['name'])],{}
    frappe.throw('交接操作无效。')
