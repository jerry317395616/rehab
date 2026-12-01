"""Team-scoped operations workbench with retained independently reviewed deliverables."""
from rehab.function_access import business_whitelist
import json
import frappe
from frappe.utils import now_datetime,today
from rehab.discipline_rules import PROJECT,WORK,REVISION,ASSET,EVENT,KINDS,TEAM_ROLES,project,work,revision,transition,operation,canonical,digest,page,text
from rehab.discipline_sources import deny,parsed,team_role,can_manage,read_project,read_work,can_write,active,team_check,native,source,current,approval_checks,read_revision
from rehab.assistant_sources import staff_scope,access_fields
from rehab.knowledge_permissions import staff
from rehab.permissions import is_manager
from rehab.protocol_api import checked,actor_lock,request_key,version
from rehab.screening_api import atomic
from rehab.assessment_api import _query_for,_visible_link

def save(d,action):
    with operation(action):d.insert(ignore_permissions=True) if d.is_new() else d.save(ignore_permissions=True)
    return d

def event(p,action,reason='',w=None,r=None):
    save(frappe.get_doc(dict(doctype=EVENT,company=p.company,project=p.name,work=w.name if w else None,revision=r.name if r else None,actor=frappe.session.user,event_time=now_datetime(),action=action,reason=reason,source_digest=r.source_digest if r else p.content_digest)),'event')

def assign(d,v):
    d.update({k:v[k] for k in v if frappe.get_meta(d.doctype).get_field(k) and k!='team'});d.content_json=canonical(v);d.content_digest=digest(v)

def request(action,request_id,payload,dt):
    key=request_key('discipline-'+action,request_id);sig=digest(payload);old=frappe.db.get_value(dt,{'request_key':key},['name','request_digest'],as_dict=True)
    if old and old.request_digest!=sig:frappe.throw('同一请求不能更换运营内容。')
    return key,sig,old.name if old else None

def project_dto(p):
    return dict(project={k:p.get(k) for k in ('name','title','company','status','starts_on','ends_on','modified','created_by','close_reason')},content=parsed(p),can_manage=can_manage(p))

def work_dto(w,p):
    return dict(work={k:w.get(k) for k in ('name','project','title','kind','assigned_to','due_on','status','modified','created_by','latest_revision','approved_revision','close_reason')},content=parsed(w),can_edit=can_write(w,p) and p.status=='Active' and w.status=='Open')

def revision_dto(r,w,p):
    ready=current(w,r);role=team_role(p);review_allowed=role in ('Reviewer','Coordinator') or is_manager()
    return dict(revision={k:r.get(k) for k in ('name','work','version','status','created_by','reviewer','reviewed_by','reviewed_at','review_note','modified')},content=parsed(r),source_current=ready,can_submit=r.status=='Draft' and w.latest_revision==r.name and can_write(w,p) and p.status=='Active' and w.status=='Open',can_review=r.status=='In Review' and r.reviewer==frappe.session.user and r.created_by!=frappe.session.user and review_allowed and ready and p.status=='Active' and w.status=='Open',can_recall=r.status=='In Review' and can_write(w,p) and p.status=='Active' and w.status=='Open',can_withdraw=r.status=='Approved' and can_manage(p),contract_service_accepted=False)

@business_whitelist()
def get_options(company=None):
    if not staff():deny()
    if company:staff_scope(company)
    return dict(can_create=is_manager(),kinds=KINDS,team_roles=TEAM_ROLES,server_date=today(),self=frappe.session.user)

@business_whitelist()
def get_projects(company,page_number=1,search=''):
    staff_scope(company);access_fields(PROJECT);n=checked(page,page_number)
    term=checked(text,search or '','检索词',100,True).casefold()
    filters={'company':company};rows=frappe.get_all(PROJECT,filters=filters,fields=['name','content_json'],order_by='modified desc,name desc',limit_page_length=201)
    if len(rows)>200:frappe.throw('单机构运营项目超过在线完整范围，请分期归档并联系管理员。')
    visible=[]
    for r in rows:
        try:p=read_project(r.name)
        except frappe.PermissionError:continue
        row={k:p.get(k) for k in ('name','title','status','starts_on','ends_on','modified')}
        if not term or term in ((row['name'] or '')+' '+(row['title'] or '')).casefold():visible.append(row)
    return dict(rows=visible[(n-1)*20:n*20],page=n,has_more=len(visible)>n*20,can_create=is_manager())

@business_whitelist(methods=['POST'])
@atomic
def create_project(content,request_id):
    if not staff() or not is_manager():deny()
    actor_lock();access_fields(PROJECT);v=checked(project,content);staff_scope(v['company']);team_check(v)
    if v['native_project']:native('Project',v['native_project'],v['company'])
    key,sig,old=request('project',request_id,v,PROJECT)
    if old:return project_dto(read_project(old))
    frappe.db.sql('select name from tabCompany where name=%s for update nowait',(v['company'],))
    if frappe.db.count(PROJECT,{'company':v['company']})>=200:frappe.throw('单机构运营项目达到在线完整范围。')
    p=frappe.get_doc(dict(doctype=PROJECT,company=v['company'],created_by=frappe.session.user,status='Draft',request_key=key,request_digest=sig));assign(p,v);save(p,'create');event(p,'ProjectCreated');return project_dto(p)

@business_whitelist()
def get_project(name):return project_dto(read_project(name))

@business_whitelist(methods=['POST'])
@atomic
def edit_project(name,expected_modified,content):
    actor_lock();p=read_project(name,True);version(p,expected_modified)
    if not can_manage(p) or p.status not in ('Draft','Active'):deny()
    v=checked(project,content)
    if v['company']!=p.company:frappe.throw('运营项目不能更换机构。')
    if v['native_project']!=(p.native_project or '') and frappe.db.count(WORK,{'project':p.name,'native_task':['is','set']}):frappe.throw('已有原生关联任务的项目不能更换 ERPNext 项目，请分期建立新项目。')
    team_check(v)
    if v['native_project']:native('Project',v['native_project'],p.company)
    assigned=frappe.get_all(WORK,filters={'project':p.name,'status':'Open'},fields=['assigned_to','due_on'],limit_page_length=501)
    if len(assigned)>500:frappe.throw('项目任务超过在线完整范围。')
    editors={m['user'] for m in v['team'] if m['role'] in ('Editor','Coordinator')}
    if any(w.assigned_to not in editors or not v['starts_on']<=str(w.due_on)<=v['ends_on'] for w in assigned):frappe.throw('请先转派在办任务或调整截止日期，再移除执行成员或缩短项目期间。')
    assign(p,v);save(p,'project');event(p,'ProjectUpdated','更新团队、目标或项目期间。');return project_dto(p)

@business_whitelist(methods=['POST'])
@atomic
def change_project(name,expected_modified,action,reason=''):
    actor_lock();p=read_project(name,True);version(p,expected_modified)
    if not can_manage(p):deny()
    if action=='activate' and p.status=='Draft':team_check(parsed(p));p.status='Active'
    elif action in ('close','cancel') and p.status in ('Draft','Active'):
        reason=checked(text,reason,'关闭原因',2000)
        if frappe.db.count(WORK,{'project':p.name,'status':'Open'}):frappe.throw('须先关闭或取消全部在办任务。')
        p.status='Closed' if action=='close' else 'Cancelled';p.close_reason=reason
    else:frappe.throw('项目状态已变化，请刷新。')
    save(p,'project');event(p,'ProjectStatus',reason);return project_dto(p)

@business_whitelist(methods=['POST'])
@atomic
def create_work(project_name,content,request_id):
    actor_lock();p=read_project(project_name,True);active(p);access_fields(WORK)
    if not can_manage(p):deny()
    v=checked(work,content);validate_work(p,v);key,sig,old=request('work',request_id,[p.name,v],WORK)
    if old:return work_dto(*read_work(old))
    if frappe.db.count(WORK,{'project':p.name})>=500:frappe.throw('每个项目最多500个运营任务。')
    w=frappe.get_doc(dict(doctype=WORK,project=p.name,company=p.company,created_by=frappe.session.user,status='Open',request_key=key,request_digest=sig));assign(w,v);save(w,'create');event(p,'WorkCreated',w=w);return work_dto(w,p)

def validate_work(p,v):
    members={m['user']:m['role'] for m in parsed(p)['team']}
    if members.get(v['assigned_to']) not in ('Coordinator','Editor') or not staff(v['assigned_to']) or not _visible_link('Company',p.company,v['assigned_to']):deny('任务须分配给当前团队中具机构权限的执行或统筹成员。')
    if not str(p.starts_on)<=v['due_on']<=str(p.ends_on):frappe.throw('任务截止日期须在项目期间内。')
    if v['native_task']:native('Task',v['native_task'],p.company,p.native_project)

@business_whitelist(methods=['POST'])
@atomic
def edit_work(name,expected_modified,content):
    actor_lock();w,p=read_work(name,True);active(p,w);version(w,expected_modified)
    if not can_manage(p):deny()
    v=checked(work,content);validate_work(p,v)
    if w.latest_revision and frappe.db.get_value(REVISION,w.latest_revision,'status')=='In Review':frappe.throw('任务有待审成果，须先退回后修改要求或执行人。')
    if w.latest_revision and v['kind']!=w.kind:frappe.throw('已有成果的任务不能更换类别，请新建任务。')
    assign(w,v);save(w,'work');event(p,'WorkUpdated','调整任务要求、期限或执行人。',w);return work_dto(w,p)

@business_whitelist(methods=['POST'])
@atomic
def change_work(name,expected_modified,action,reason):
    actor_lock();w,p=read_work(name,True);active(p,w);version(w,expected_modified)
    if not can_manage(p):deny()
    reason=checked(text,reason,'关闭原因',2000)
    if action=='close':
        if not w.approved_revision:frappe.throw('关闭任务须有当前已审核成果。')
        r,_,_=read_revision(w.approved_revision)
        if r.status!='Approved' or not current(w,r):frappe.throw('成果已经撤回或依据变化，请先重新审核。')
        w.status='Closed'
    elif action=='cancel':w.status='Cancelled'
    else:frappe.throw('任务操作无效。')
    if w.latest_revision and frappe.db.get_value(REVISION,w.latest_revision,'status')=='In Review':frappe.throw('须先处理待审成果再关闭或取消。')
    w.close_reason=reason;save(w,'work');event(p,'WorkStatus',reason,w);return work_dto(w,p)

@business_whitelist()
def get_work(name):
    w,p=read_work(name);return work_dto(w,p)

@business_whitelist()
def get_board(name,kind='',status='',search='',page_number=1):
    p=read_project(name);access_fields(WORK);n=checked(page,page_number);search=checked(text,search,'检索词',100,True)
    if kind and kind not in KINDS:frappe.throw('任务类别无效。')
    if status and status not in ('Open','Closed','Cancelled'):frappe.throw('任务状态无效。')
    rows=frappe.get_all(WORK,filters={'project':p.name},fields=['name'],order_by='due_on asc,name asc',limit_page_length=501)
    if len(rows)>500:frappe.throw('项目任务超过在线完整范围。')
    visible=[];counts=dict(open=0,closed=0,cancelled=0,overdue=0,in_review=0,approved_current=0)
    for row in rows:
        try:w,_=read_work(row.name)
        except frappe.PermissionError:continue
        if (kind and w.kind!=kind) or (status and w.status!=status) or (search and search.casefold() not in (w.title+' '+parsed(w)['brief']).casefold()):continue
        approved=False;latest_status=''
        if w.latest_revision:
            try:r,_,_=read_revision(w.latest_revision);latest_status=r.status
            except frappe.PermissionError:continue
        if latest_status=='In Review':counts['in_review']+=1
        if w.approved_revision:
            try:r,_,_=read_revision(w.approved_revision);approved=r.status=='Approved' and current(w,r)
            except frappe.PermissionError:approved=False
        counts[w.status.lower()]+=1
        if w.status=='Open' and str(w.due_on)<today():counts['overdue']+=1
        counts['approved_current']+=int(approved)
        visible.append({**work_dto(w,p)['work'],'revision_status':latest_status,'approved_current':approved})
    return dict(project=project_dto(p),rows=visible[(n-1)*20:n*20],page=n,has_more=len(visible)>n*20,counts=counts,can_create=can_manage(p) and p.status=='Active',contract_service_accepted=False)

@business_whitelist(methods=['POST'])
@atomic
def create_revision(work_name,content,request_id):
    actor_lock();w,p=read_work(work_name,True);active(p,w);access_fields(REVISION)
    if not can_write(w,p):deny()
    v=checked(revision,content);key,sig,old=request('revision',request_id,[w.name,v],REVISION)
    if old:return revision_dto(*read_revision(old))
    if w.latest_revision and frappe.db.get_value(REVISION,w.latest_revision,'status')=='In Review':frappe.throw('当前成果正在审核，请先完成或退回。')
    previous=frappe.get_all(REVISION,filters={'work':w.name},fields=['version'],order_by='version desc',limit_page_length=1)
    number=int(previous[0].version if previous else 0)+1
    if number>200:frappe.throw('单任务成果版本达到在线完整范围。')
    frozen=source(w,v)
    r=frappe.get_doc(dict(doctype=REVISION,project=p.name,work=w.name,company=p.company,created_by=frappe.session.user,version=number,version_key=digest([w.name,number]),status='Draft',request_key=key,request_digest=sig,content_json=canonical(v),content_digest=digest(v),source_json=canonical(frozen),source_digest=digest(frozen)));save(r,'create');w.latest_revision=r.name;save(w,'work');event(p,'RevisionCreated',w=w,r=r);return revision_dto(r,w,p)

@business_whitelist()
def get_revision(name):return revision_dto(*read_revision(name))

@business_whitelist()
def get_revisions(work_name,page_number=1):
    w,p=read_work(work_name);n=checked(page,page_number);access_fields(REVISION)
    rows=frappe.get_all(REVISION,filters={'work':w.name},fields=['name','version','status','created_by','reviewed_by','reviewed_at','modified'],order_by='version desc',limit_start=(n-1)*20,limit_page_length=21)
    return dict(rows=rows[:20],page=n,has_more=len(rows)>20)

@business_whitelist(methods=['POST'])
@atomic
def review_revision(name,expected_modified,action,reviewer_user='',note=''):
    actor_lock();r,w,p=read_revision(name,True);version(r,expected_modified)
    if action!='withdraw':active(p,w)
    if action=='submit':
        if not can_write(w,p) or w.latest_revision!=r.name:deny()
        if reviewer_user==r.created_by or not staff(reviewer_user) or not _visible_link('Company',p.company,reviewer_user):deny('须选择另一名有本机构权限的团队审核人。')
        if team_role(p,reviewer_user) not in ('Coordinator','Reviewer'):deny('指定审核人须是当前团队审核或统筹成员。')
        if w.kind=='Education' and not __import__('rehab.knowledge_permissions',fromlist=['reviewer']).reviewer(reviewer_user):deny('宣教运营须指定临床审核人员。')
        if not current(w,r):frappe.throw('任务要求或原始依据变化，请建立新成果版本。')
        r.status=checked(transition,r.status,action);r.reviewer=reviewer_user;r.submitted_at=now_datetime()
    elif action in ('approve','return','recall'):
        if action=='recall':
            if not can_write(w,p):deny()
        elif r.reviewer!=frappe.session.user or r.created_by==frappe.session.user or not (can_manage(p) or team_role(p)=='Reviewer'):deny()
        note=checked(text,note,'审核意见',2000)
        if action=='approve':
            if w.latest_revision!=r.name or not current(w,r):frappe.throw('任务或原始依据已变化，请退回后重新提交。')
            frozen=approval_checks(w,r)
            if digest(frozen)!=r.source_digest:frappe.throw('审核依据已变化。')
            if w.approved_revision:
                old=frappe.get_doc(REVISION,w.approved_revision,for_update=True)
                if old.status=='Approved':old.status='Superseded';save(old,'review')
            r.reviewed_by=frappe.session.user;r.reviewed_at=now_datetime();w.approved_revision=r.name;save(w,'work')
        r.status=checked(transition,r.status,'return' if action=='recall' else action);r.review_note=note
    elif action=='withdraw':
        if not can_manage(p):deny()
        note=checked(text,note,'撤回原因',2000);r.status=checked(transition,r.status,action);r.review_note=note
        if w.approved_revision==r.name:w.approved_revision=None;save(w,'work')
    else:frappe.throw('成果审核操作无效。')
    save(r,'review');event(p,'Revision'+action.title(),note,w,r);return revision_dto(r,w,p)

@business_whitelist()
def get_history(project_name,page_number=1):
    p=read_project(project_name);access_fields(EVENT);n=checked(page,page_number)
    rows=frappe.get_all(EVENT,filters={'project':p.name},fields=['name','work','revision','actor','event_time','action','reason','source_digest'],order_by='creation desc,name desc',limit_start=(n-1)*30,limit_page_length=31)
    return dict(rows=rows[:30],page=n,has_more=len(rows)>30)
