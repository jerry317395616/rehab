"""Native personal workbench; responsibility and clinical actions stay authoritative."""
from rehab.function_access import business_whitelist
import frappe
from datetime import timedelta
from frappe.utils import getdate
from rehab import workbench_v15_api as W,workbench_v15_store as S,workbench_v15_tasks as T
from rehab import workbench_v15_messages as M
from rehab.patient_portal_rules import page as page_rule

VIEWS=('tasks','overdue','ledger','patients','transfers','handoffs','reminders','efficiency')
ACTIONS=('layout','nudge','transfer','receive','read')


def context(role,day,company='',department=''):
    return W.personal(role,day,company,department)


def scope(role,day,company='',department=''):
    S.require('01');W.D.window(day)
    if role not in S.roles() & S.PERSONAL:S.deny('当前岗位已撤回，请重新选择岗位。')
    if company and not S.in_scope(frappe.session.user,'Company',company) or department and not S.in_scope(frappe.session.user,'Medical Department',department):S.deny()


@business_whitelist(methods=['GET'])
def options():
    value=W.options('01');layouts={}
    for role in value['roles']:
        doc=S.find(W.layout_name(role['value']),'layout')
        settings=S.body(doc) if doc else W.default_layout()
        for field,dt in [('company','Company'),('department','Medical Department')]:
            if settings[field] and not S.in_scope(frappe.session.user,dt,settings[field]):settings[field]=''
        layouts[role['value']]=settings
    return dict(value,layouts=layouts)


@business_whitelist(methods=['GET'])
def summary(role,day,company='',department=''):
    value=context(role,day,company,department)
    return dict(layout=value['layout'],layout_version=value['layout_version'],unavailable=value['unavailable'],
        counts=dict(tasks=sum(r['status'] in T.LIVE for r in value['ledger']),
            today=len(value['rows']),unfinished=len(value['unfinished']),patients=len(value['patients']),
            completed=sum(r['status']=='Completed' for r in value['ledger']),transfers=len(value['transfers']),
            reminders=len(value['reminders']),handoffs=len(value['handoffs'])))


def efficiency(role,day,company,department):
    scope(role,day,company,department)
    if not company:frappe.throw('查看个人效能前请选择机构。')
    from rehab import operations_v13_metrics as metrics
    result=metrics.workload(company,department,dict(start=day,end=day))
    user=frappe.session.user;rows=[]
    for run in result['runs']:
        if user not in run['allocations']:continue
        doc=T.source('treatment',run['task']);item=T.serialize(doc)
        rows.append(dict(item,name=run['name'],task=doc.name,performed_at=run['end'],weight=run['allocations'][user],unit='%',fact='Ended'))
    bounds=[day+' 00:00:00',str(getdate(day)+timedelta(days=1))+' 00:00:00']
    for kind,dt,by,at in [('assessment',T.ASSESSMENT,'submitted_by','submitted_at'),('nursing',T.NURSING,'completed_by','completed_at')]:
        if not frappe.has_permission(dt,'read'):continue
        filters=dict(company=company,status='Completed',**{by:user,at:['between',bounds]})
        if department:filters['department']=department
        found=metrics.bounded(dt,filters,('name',by,at))
        for row in found:
            if str(row[at])[:10]!=day:continue
            doc=T.source(kind,row.name);item=T.serialize(doc)
            rows.append(dict(item,task=doc.name,performed_at=str(row[at]),weight=1,unit='次',fact='Submitted' if kind=='assessment' else 'Completed'))
    own=next((r for r in result['summaries'] if r['name']==user),dict(name=user,staff=T.username(user),performance='0',assessments=0,nursing=0))
    return dict(rows=rows,personal=own,rule=result['rule'],basis='按实际结束或提交日期归期；绩效归属沿用工作量统计模块。')


@business_whitelist(methods=['GET'])
def queue(role,day,company='',department='',view='tasks',values=None,page=1):
    if view not in VIEWS:frappe.throw('请选择有效的个人工作台清单。')
    scope(role,day,company,department)
    try:page=page_rule(page)
    except ValueError as error:frappe.throw(str(error))
    values=frappe.parse_json(values or {})
    if not isinstance(values,dict) or set(values)-{'search','kind','status','care'}:frappe.throw('个人工作台筛选条件无效。')
    term=S.text(values.get('search',''),'检索词',100,False).casefold()
    extra={}
    if view=='efficiency':
        data=efficiency(role,day,company,department);rows=data.pop('rows');extra=data
    else:
        if view in ('tasks','overdue','ledger'):
            rows,unavailable=T.mine(day,role)
            if view!='ledger':rows=[r for r in rows if r['status'] in T.LIVE and (view!='overdue' or r['at'][:10]<day)]
            data=dict(unavailable=unavailable)
        elif view=='transfers':
            rows=[];data=dict(unavailable=[])
            for item in S.rows('assessment_transfer',{'state':'Pending'},limit=301):
                if company and item.company!=company or department and item.department!=department:continue
                row=S.checked(T.transfer_view,item.name)
                if row and frappe.db.get_value(T.ASSESSMENT,item.source,'assigned_role')==role:rows.append(row)
        elif view=='reminders':
            accepted={'Rehab Physician':{'assessment'},'Rehab Therapist':{'assessment','treatment'},'Rehab Nurse':{'assessment','nursing'},'Rehab Clinical Reviewer':{'review'}}.get(role,set())
            rows=[r for r in M.inbox(day) if r.get('task') and r['task']['kind'] in accepted and r['task']['actor']==frappe.session.user and
                (r['task']['kind']!='assessment' or frappe.db.get_value(T.ASSESSMENT,r['task']['name'],'assigned_role')==role)]
            data=dict(unavailable=[])
        elif view=='handoffs':rows=T.treatment_handoffs(company,department) if role in ('Rehab Therapist','Rehab Manager','Rehab Physician') else [];data=dict(unavailable=[])
        else:data=context(role,day,company,department);rows=data[view]
        layout=S.find(W.layout_name(role),'layout');data['layout']=S.body(layout) if layout else W.default_layout()
        extra['unavailable']=data['unavailable']
        if view=='transfers':rows=[dict(r['task'],name=r['name'],task=r['task']['name'],state=r['state'],receiver=r['receiver'],sender=r['sender'],changed=r['changed'],can_receive=r['can_receive']) for r in rows]
        if view=='reminders':rows=[dict(r['task'],name=r['name'],task=r['task']['name'],subject=r['subject'],state='Read' if r['read_at'] else 'Unread',event_at=r['at']) for r in rows if r.get('task')]
        if view=='handoffs':rows=[dict(r,kind='treatment',status=r['state'],route='/04/04') for r in rows]
        rows=[r for r in rows if (not company or r.get('company')==company) and (not department or r.get('department')==department)]
    for key in ('kind','status','care'):
        if values.get(key):rows=[r for r in rows if r.get(key)==values[key]]
    if term:rows=[r for r in rows if any(term in str(r.get(k) or '').casefold() for k in ('name','task','label','patient','patient_name','encounter','actor_name','subject','receiver','sender'))]
    order='created' if data.get('layout',{}).get('order')=='created' else 'due'
    rows=sorted(rows,key=lambda r:(str(r.get(order) or r.get('event_at') or r.get('performed_at') or ''),r['name']))
    return dict(rows=rows[(page-1)*30:page*30],total=len(rows),page=page,page_size=30,**extra)


def current(action,result):
    if action=='layout':
        doc=S.find(result['name'],'layout')
        if not doc or doc.principal!=frappe.session.user or not any(doc.name==W.layout_name(role) for role in S.roles() & S.PERSONAL):S.deny()
        value=S.body(doc)
        for field,dt in [('company','Company'),('department','Medical Department')]:
            if value[field] and not S.in_scope(frappe.session.user,dt,value[field]):S.deny()
        return dict(layout=value,layout_version=str(doc.modified),name=doc.name)
    if action in ('transfer','receive'):return dict(transfer=T.transfer_view(result['name']))
    if action=='nudge':return dict(message=M.message(result['name'],True))
    if action=='read':
        if len(result.get('items',[]))!=1:S.deny()
        return dict(message=M.message(result['items'][0]['name']))
    S.deny()


@business_whitelist(methods=['POST'])
@W.atomic
def command(action,request_id,data):
    if action not in ACTIONS:S.deny()
    result=W.command(action,request_id,data)
    return dict(accepted=True,request_id=request_id,result=current(action,result))


@business_whitelist(methods=['POST'])
def receipt(action,request_id):
    if action not in ACTIONS:S.deny()
    result=W.receipt(action,request_id)
    return dict(found=bool(result),accepted=bool(result),request_id=request_id,result=current(action,result) if result else None)
