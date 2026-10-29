"""Current team membership, company scope and original ERPNext/knowledge permissions."""
import json
import frappe
from rehab.discipline_rules import PROJECT,WORK,REVISION,ASSET,canonical,digest,project,revision
from rehab.assessment_api import _visible_link
from rehab.assistant_sources import staff_scope,access_fields
from rehab.knowledge_permissions import staff,reviewer,public_article
from rehab.permissions import is_manager
from rehab.protocol_api import checked
from rehab.protocol_permissions import fields_allowed
from rehab.patient_portal_rules import text

def deny(message='当前账号没有这项学科运营资料的权限。'):frappe.throw(message,frappe.PermissionError)

def parsed(d):
    v=json.loads(d.content_json)
    if canonical(v)!=d.content_json or digest(v)!=d.content_digest:frappe.throw('运营正文摘要校验失败。')
    return v

def team_role(p,user=None):
    user=user or frappe.session.user
    return next((m['role'] for m in parsed(p)['team'] if m['user']==user),None)

def can_manage(p):return is_manager() or team_role(p)=='Coordinator'

def read_project(name,lock=False):
    name=checked(text,name,'运营项目编号');p=frappe.get_doc(PROJECT,name,for_update=lock);staff_scope(p.company);access_fields(PROJECT)
    if not (is_manager() or team_role(p)):deny()
    native('Project',p.native_project,p.company) if p.native_project else None
    return p

def read_work(name,lock=False):
    name=checked(text,name,'运营任务编号');w=frappe.get_doc(WORK,name,for_update=lock);p=read_project(w.project,lock);access_fields(WORK)
    if p.company!=w.company:deny()
    native('Task',w.native_task,w.company,p.native_project) if w.native_task else None
    return w,p

def can_write(w,p):return can_manage(p) or (team_role(p)=='Editor' and w.assigned_to==frappe.session.user)

def active(p,w=None):
    if p.status!='Active' or (w and w.status!='Open'):frappe.throw('项目或任务尚未启用，或已经关闭。')

def team_check(value):
    for m in value['team']:
        if not staff(m['user']) or not _visible_link('Company',value['company'],m['user']):deny('成员须为具有本机构权限的启用康复系统用户。')

def native(dt,name,company,parent_project=''):
    fields={'Project':{'name','project_name','company','status','modified'},'Task':{'name','subject','project','status','modified'},'Rehab Knowledge Article':{'name','company','title','status','version','audience','review_due_on','reviewed_by','reviewed_at','content_digest'}}[dt]
    if not fields_allowed(dt,fields) or not _visible_link(dt,name):deny('所关联的原始依据当前不可读取。')
    d=frappe.get_doc(dt,name)
    if dt=='Task':
        if not d.project or (parent_project and d.project!=parent_project):frappe.throw('原生任务须关联同一 ERPNext 项目。')
        parent=native('Project',d.project,company)
    elif d.company!=company:deny('原始依据须属于同一机构。')
    value={k:str(d.get(k) or '') for k in fields}
    if dt=='Task':value['project_source']=parent
    value['doctype']=dt
    return value

def source(w,value):
    from rehab.video_edit_sources import bounded
    with bounded():return _source(w,value)


def _source(w,value):
    p=read_project(w.project);assets=[]
    for name in value['assets']:
        a=frappe.get_doc(ASSET,name);access_fields(ASSET)
        if a.work!=w.name or a.project!=p.name or a.company!=p.company or a.status!='Ready' or not a.no_patient_information:deny('只能引用本任务的完整、已核对素材。')
        from rehab.video_edit_sources import derivative_guard
        derivative_guard(a,True)
        assets.append({k:str(a.get(k) or '') for k in ('name','sha256','byte_size','mime_type','media_kind','rights_basis','rights_note')})
    references=[native(r['doctype'],r['name'],w.company,p.native_project if r['doctype']=='Task' else '') for r in value['references']]
    if w.native_task:references.append(native('Task',w.native_task,w.company,p.native_project))
    if p.native_project:references.append(native('Project',p.native_project,w.company))
    return dict(work_digest=w.content_digest,assets=assets,references=references)

def current(w,r):
    try:return digest(source(w,parsed(r)))==r.source_digest
    except frappe.ValidationError:return False

def approval_checks(w,r):
    from rehab.discipline_rules import review_ready
    v=parsed(r);frozen=source(w,v);education=False
    if v['performed_on']:
        from frappe.utils import today
        p=read_project(w.project)
        if not str(p.starts_on)<=v['performed_on']<=str(p.ends_on) or v['performed_on']>today():frappe.throw('实际服务日期须处于项目期间且不能晚于今天。')
    for ref in frozen['references']:
        if ref['doctype']=='Rehab Knowledge Article':
            k=frappe.get_doc('Rehab Knowledge Article',ref['name'])
            if public_article(k):education=True
    checked(review_ready,w.kind,v,[a['media_kind'] for a in frozen['assets']],education)
    if w.kind=='Education' and not reviewer():deny('宣教运营审核还须具有原生临床审核权限。')
    return frozen

def read_revision(name,lock=False):
    r=frappe.get_doc(REVISION,checked(text,name,'成果版本编号'),for_update=lock);w,p=read_work(r.work,lock);access_fields(REVISION)
    if r.project!=p.name or r.company!=p.company:deny()
    parsed(r)
    # Do not disclose copied evidence metadata after native row/field revocation.
    source(w,parsed(r))
    return r,w,p
