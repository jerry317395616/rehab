"""Manager-designated current handoff leads, without global clinical privileges."""
from rehab.function_access import business_functions
import frappe
from frappe.model.document import Document
from frappe.utils import getdate,now_datetime
from rehab.assessment_api import _visible_link,_query_for
from rehab.permissions import is_manager
from rehab.knowledge_permissions import staff
from rehab.handoff_notice_rules import ROUTING,NOTICE,route_key,select_route,notice_key,notice_digest,writing,writing_digest,canonical
from rehab.transfer_rules import source_scope,source_orders

ROUTE_FIELDS=('name','modified','company','department','therapy_team','lead','enabled','valid_from','valid_to')
LEAD_ROLES={'Rehab Manager','Rehab Physician','Rehab Therapist'}

def routing_day():return getdate(now_datetime())

def query(user=None):
    user=user or frappe.session.user
    if not is_manager(user):return '1=0'
    try:return 'company in ('+_query_for('Company',user)+') and department in ('+_query_for('Medical Department',user)+') and (coalesce(therapy_team,\'\')=\'\' or therapy_team in ('+_query_for('Rehab Therapy Team',user)+'))'
    except frappe.PermissionError:return '1=0'

def permission(doc,ptype=None,user=None,permission_type=None,**kwargs):
    user=user or frappe.session.user;action=ptype or permission_type or 'read'
    return bool(action in ('read','select','create','write') and is_manager(user) and _visible_link('Company',doc.company,user) and _visible_link('Medical Department',doc.department,user) and (not doc.therapy_team or _visible_link('Rehab Therapy Team',doc.therapy_team,user)))

def lead_eligible(route,user):
    if not staff(user) or not (user=='Administrator' or LEAD_ROLES.intersection(business_functions(user))):return False
    if not all(_visible_link(dt,route.get(k),user) for dt,k in (('Company','company'),('Medical Department','department'))):return False
    if route.get('therapy_team'):
        if not _visible_link('Rehab Therapy Team',route.get('therapy_team'),user):return False
        from rehab.protocol_permissions import fields_allowed
        if not fields_allowed('Rehab Therapy Team',{'enabled','company','department'},user):return False
        team=frappe.get_doc('Rehab Therapy Team',route.get('therapy_team'))
        if not team.enabled or (team.company,team.department)!=(route.get('company'),route.get('department')):return False
    return True

class Routing(Document):
    def validate(self):
        if not permission(self,'write'):frappe.throw('仅具有本机构、科室权限的康复管理员可维护交接组长。',frappe.PermissionError)
        if self.docstatus:frappe.throw('交接负责组长配置通过启用状态管理，不能作废。')
        old=self.get_doc_before_save()
        if old and any((old.get(k) or '')!=(self.get(k) or '') for k in ('company','department','therapy_team')):frappe.throw('配置的机构、科室及治疗组不能改写，请保留旧配置并新建。')
        self.scope_key=route_key(self.company,self.department,self.therapy_team)
        if self.therapy_team:
            team=frappe.get_doc('Rehab Therapy Team',self.therapy_team)
            if not team.enabled or (team.company,team.department)!=(self.company,self.department):frappe.throw('治疗组须启用，且属于当前机构、科室。')
        if not self.valid_from or self.valid_to and getdate(self.valid_to)<getdate(self.valid_from):frappe.throw('生效日期须明确，结束日期不能早于开始日期。')
        if self.enabled and not lead_eligible(self,self.lead):frappe.throw('负责组长须为已启用的康复医护或管理账号，并具有当前机构、科室及治疗组权限。')
        self.lead_name=frappe.db.get_value('User',self.lead,'full_name') or '未维护姓名'
    def on_update(self):
        old=self.get_doc_before_save()
        if old and all(str(old.get(k) or '')==str(self.get(k) or '') for k in ROUTE_FIELDS if k not in ('name','modified')):return
        synchronize(self)
        invalidate({self.lead,old.lead if old else None})
    def on_trash(self,*args,**kwargs):frappe.throw('交接负责组长配置须保留追溯，请停用，不能删除或重命名。',frappe.PermissionError)
    before_rename=on_trash
    before_discard=on_trash

class Notice(Document):
    def validate(self):
        value=notice_digest(self)
        if not self.is_new() or self.docstatus or self.actor!=frappe.session.user or self.event not in ('Pending','Accepted','Rejected','Withdrawn') or writing_digest()!=value or self.content_digest!=value:
            frappe.throw('站内交接通知证据只能通过受控入口追加。',frappe.PermissionError)
    def on_trash(self,*args,**kwargs):frappe.throw('站内交接通知历史不能删除、改写或重命名。',frappe.PermissionError)
    before_cancel=on_trash
    before_rename=on_trash
    before_discard=on_trash

def routes(snapshot,current=True):
    rows=frappe.db.sql(f'select '+','.join('`'+key+'`' for key in ROUTE_FIELDS)+f' from `tab{ROUTING}` where company=%s and enabled=1 order by name'+(' lock in share mode' if current else ''),(snapshot['company'],),as_dict=True)
    return [select_route(rows,t['company'],t['department'],t.get('therapy_team'),routing_day()) for t in snapshot['tasks']]

def lead_scope(snapshot,user):
    selected=routes(snapshot)
    return bool(selected and all(r and r.lead==user and lead_eligible(r,user) for r in selected))

def source_access(request,snapshot,user):
    from rehab import transfer_api as api
    if not staff(user):return False
    tasks=[api.read_task(t['name']) for t in snapshot['tasks']]
    if any((t.patient,t.company,t.rehab_order)!=(request.patient,request.company,original['rehab_order']) or not api.basic(t,user) for t,original in zip(tasks,snapshot['tasks'])):return False
    with source_scope(user,request.patient,request.company,request.rehab_order,[t['name'] for t in snapshot['tasks']],[o['name'] for o in source_orders(snapshot)]):
        return all(_visible_link('Rehab Order',o['name'],user) for o in source_orders(snapshot))

def current_leads(request,snapshot,current=True):
    selected=routes(snapshot,current);users={r.lead for r in selected if r};result=[]
    for user in sorted(users):
        if all(r and r.lead==user and lead_eligible(r,user) for r in selected) and source_access(request,snapshot,user):
            result.append(dict(user=user,routes=[{k:str(r.get(k)) if r.get(k) is not None else None for k in ROUTE_FIELDS} for r in selected]))
    state='Ready' if result else 'Unconfigured' if not any(selected) else 'Unavailable'
    return result,state

def candidate_sql(actor='%(actor)s',asof='%(asof)s'):
    return (f'exists (select 1 from `tab{ROUTING}` hc where hc.`lead`={actor} and hc.enabled=1 '
        f'and hc.valid_from<={asof} and (hc.valid_to is null or hc.valid_to>={asof}) and hc.company=r.company '
        "and JSON_CONTAINS(JSON_EXTRACT(r.source_json,'$.tasks[*].department'),JSON_QUOTE(hc.department)) "
        "and (coalesce(hc.therapy_team,'')='' or JSON_CONTAINS(JSON_EXTRACT(r.source_json,'$.tasks[*].therapy_team'),JSON_QUOTE(hc.therapy_team))))")

def append(request,snapshot,decision,user,roles,route_rows):
    event=decision.decision if decision else 'Pending';key=notice_key(request.name,decision.name if decision else None,user)
    rows=frappe.db.sql(f'select * from `tab{NOTICE}` where notice_key=%s lock in share mode',(key,),as_dict=True)
    if rows:
        row=rows[0]
        if (row.transfer_request,row.recipient,row.source_digest,row.event)!=(request.name,user,request.source_digest,event) or row.content_digest!=notice_digest(row):frappe.throw('原站内通知记录与交接来源不一致。')
        return row.name
    doc=frappe.get_doc(dict(doctype=NOTICE,transfer_request=request.name,transfer_decision=decision.name if decision else None,event=event,recipient=user,recipient_roles_json=canonical(sorted(roles)),routing_json=canonical(route_rows),source_digest=request.source_digest,actor=frappe.session.user,notice_key=key))
    doc.content_digest=notice_digest(doc)
    with writing(doc.content_digest):doc.insert(ignore_permissions=True)
    return doc.name

def capture(request,decision=None,only_leads=False,current=True):
    from rehab import transfer_api as api
    snapshot=api.snapshot(request);leads,_=current_leads(request,snapshot,current);targets={}
    if not only_leads:
        for user,role in ((request.actor,'Requester'),(request.from_therapist,'SourceTherapist'),(request.receiver,'Receiver')):targets.setdefault(user,set()).add(role)
    for row in leads:targets.setdefault(row['user'],set()).add('TeamLead')
    queued=set()
    for user,roles in targets.items():
        if source_access(request,snapshot,user):
            route_rows=next((row['routes'] for row in leads if row['user']==user),[])
            append(request,snapshot,decision,user,roles,route_rows);queued.add(user)
    invalidate(queued)

def invalidate(users):
    values={u for u in users if u}
    def send():
        from frappe.realtime import get_user_room
        for user in values:
            if staff(user):frappe.publish_realtime('rehab_tasks_changed',{},room=get_user_room(user))
    frappe.db.after_commit.add(send)

def synchronize(config):
    from rehab import transfer_api as api
    from rehab.transfer_rules import REQUEST,DECISION
    if not frappe.db.table_exists(REQUEST) or not frappe.db.table_exists(NOTICE):return
    sql=(f'select r.name from `tab{REQUEST}` r left join `tab{DECISION}` d on d.transfer_request=r.name '
        "where r.company=%s and (d.name is null or d.decision='Rejected') "
        "and JSON_CONTAINS(JSON_EXTRACT(r.source_json,'$.tasks[*].department'),JSON_QUOTE(%s)) "
        f'and not exists (select 1 from `tab{REQUEST}` n where n.source_task=r.source_task and (n.creation>r.creation or (n.creation=r.creation and n.name>r.name))) '
        'order by r.name limit 2001')
    rows=frappe.db.sql(sql,(config.company,config.department),as_dict=True)
    if len(rows)>2000:frappe.throw('当前范围待跟进交接过多，请先缩小配置范围并核对待办。')
    for row in rows:
        # A native config save already holds its own routing row. Do not wait
        # for clinical decision locks in reverse order; current inbox reads
        # independently suppress requests that have meanwhile become terminal.
        request=frappe.get_doc(REQUEST,row.name);capture(request,api.decision(request,current=False),only_leads=True,current=False)

def tick():
    """Reconcile effective-date boundaries; no clinical or external delivery action."""
    if frappe.conf.get('maintenance_mode') or frappe.conf.get('pause_scheduler') or frappe.conf.get('disable_async'):return
    if frappe.session.user!='Administrator':frappe.throw('仅系统调度可运行交接组长待办核对。',frappe.PermissionError)
    rows=frappe.db.sql(f'select name from `tab{ROUTING}` where enabled=1 and valid_from<=%s and (valid_to is null or valid_to>=%s) order by name limit 2001',(routing_day(),routing_day()),as_dict=True)
    if len(rows)>2000:frappe.throw('交接组长配置核对范围过大，请联系康复管理员核对。')
    for row in rows:synchronize(frappe.get_doc(ROUTING,row.name))

def ensure_job():
    if not frappe.db.table_exists(ROUTING) or not frappe.db.table_exists(NOTICE):return
    from frappe.core.doctype.scheduled_job_type.scheduled_job_type import insert_single_event
    insert_single_event('Cron','rehab.handoff_routing.tick','* * * * *')

def summary(request,snapshot,page=1):
    from rehab.transfer_rules import REQUEST,DECISION
    from rehab.transfer_api import person
    leads,state=current_leads(request,snapshot);page=int(page)
    if page<1:frappe.throw('通知记录页码无效。')
    rows=frappe.get_all(NOTICE,filters={'transfer_request':request.name},fields=['name','transfer_request','transfer_decision','event','recipient','recipient_roles_json','routing_json','source_digest','actor','notice_key','content_digest','creation'],order_by='creation desc,name desc',limit_start=(page-1)*20,limit_page_length=21)
    values=[]
    for row in rows[:20]:
        if row.source_digest!=request.source_digest or row.content_digest!=notice_digest(row):frappe.throw('站内通知历史与原交接来源不一致。')
        import json
        values.append(dict(name=row.name,event=row.event,recipient_name=person(row.recipient),roles=json.loads(row.recipient_roles_json),queued_at=str(row.creation),registered_by=person(row.actor),delivery='InApp',external_delivered=False))
    targets={}
    for user,role in ((request.actor,'Requester'),(request.from_therapist,'SourceTherapist'),(request.receiver,'Receiver')):targets.setdefault(user,set()).add(role)
    for row in leads:targets.setdefault(row['user'],set()).add('TeamLead')
    current=[dict(name=person(user),roles=sorted(roles)) for user,roles in targets.items() if source_access(request,snapshot,user)]
    return dict(current_leads=[dict(name=person(row['user'])) for row in leads],current_targets=current,lead_state=state,history=values,page=page,has_more=len(rows)>20,external_notifications_sent=False)
