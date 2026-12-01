"""Current native scope/field checks for internal knowledge projections.

Server-only file locators remain private. Explicitly published education uses
its separate minimal public policy, never a Guest native DocPerm grant.
"""
from rehab.function_access import business_functions
import frappe
from frappe.utils import today
from rehab.assessment_api import _visible_link
from rehab.knowledge_rules import ARTICLE,MEDIA,EVENT,LINK
from rehab.knowledge_permissions import permission,reviewer,editor,public_article
from rehab.protocol_permissions import fields_allowed
from rehab.knowledge_source_rules import verified_content,valid_publication,event_references
from rehab.permissions import is_manager

STANDARD={'name','modified','creation','owner','modified_by','docstatus','idx','doctype'}
MAX_CANDIDATES=3000
ARTICLE_SCOPE={'company','family','status','created_by','draft_editor'}
CONTENT_FIELDS={'content_json','content_digest','search_text','title','audience','category','impairment','public_access','review_due_on','media'}
REVIEW_FIELDS={'created_by','last_edited_by','last_edited_at','draft_editor','reviewer','submitted_at','reviewed_by','reviewed_at','review_note','published_at','withdrawn_by','withdrawn_at','withdraw_reason'}
MEDIA_SCOPE={'company','family','status','created_by'}
MEDIA_BYTES={'company','family','status','created_by','sha256','byte_size','mime_type','media_kind','extension','contains_patient_information'}
EVENT_FIELDS={'article','action','actor','event_time','reason','before_status','after_status','content_digest'}
USER_FIELDS={'enabled','user_type','full_name'}
COUNT_FIELDS=ARTICLE_SCOPE|REVIEW_FIELDS|{'audience','review_due_on','version','active_key'}


def deny(message='当前原生读取范围或字段权限不足，不能读取该知识资料。'):
    frappe.throw(message,frappe.PermissionError)


def require_fields(doctype,fields,user=None):
    user=user or frappe.session.user
    if not frappe.has_permission(doctype,'read',user=user) or not fields_allowed(doctype,set(fields)-STANDARD,user):deny()


def row(doc,fields=(),user=None):
    user=user or frappe.session.user
    needed=set(fields)
    if doc.doctype==ARTICLE:needed|=ARTICLE_SCOPE
    elif doc.doctype==MEDIA:needed|=MEDIA_SCOPE
    elif doc.doctype==EVENT:needed|={'article'}
    require_fields(doc.doctype,needed,user)
    if doc.doctype==MEDIA:media_source(doc,user)
    if not _visible_link(doc.doctype,doc.name,user) or not permission(doc,'read',user=user):deny()
    return doc


def links_allowed(user=None,fields=('media','sha256')):
    user=user or frappe.session.user;require_fields(ARTICLE,{'media'},user)
    if user=='Administrator':return
    parent=frappe.get_meta(ARTICLE);child=frappe.get_meta(LINK)
    levels=set(parent.get_permlevel_access(permission_type='read',user=user))
    if not all(child.get_field(k) and child.get_field(k).permlevel in levels for k in fields):deny()


def media_source(doc,user=None):
    """Private bytes/metadata inherit a current, native-readable Article source."""
    user=user or frappe.session.user;require_fields(ARTICLE,ARTICLE_SCOPE,user)
    uploads=(doc.created_by==user or is_manager(user) or reviewer(user) or 'Rehab Auditor' in business_functions(user))
    if not uploads:links_allowed(user,('media',))
    parents=frappe.get_list(ARTICLE,filters={'company':doc.company,'family':doc.family},fields=['name'],user=user,limit_page_length=101)
    if len(parents)>100:deny('素材的知识来源范围异常，不能截断后授权。')
    for candidate in parents:
        parent=frappe.get_doc(ARTICLE,candidate.name)
        try:row(parent,ARTICLE_SCOPE,user)
        except frappe.PermissionError:continue
        if (parent.company,parent.family)!=(doc.company,doc.family):continue
        if uploads or any(link.media==doc.name for link in parent.media):return
    deny('当前原生知识来源不可读，或素材未被可读取的知识正文引用。')


def content(doc,internal=True):
    if internal:row(doc,CONTENT_FIELDS);links_allowed()
    try:return verified_content(doc.content_json,doc.content_digest,doc.search_text,doc,[dict(media=r.media,sha256=r.sha256) for r in doc.media])
    except (ValueError,TypeError,KeyError):frappe.throw('知识正文、检索索引或素材引用已变化，不能沿用原审核。')


def published(doc):
    return valid_publication(doc,today())


def history_event(doc,parent,redact_inaccessible=False):
    # The append-only reason/actor/time can copy an older review or withdrawal
    # field. Current Event permission cannot grant access to a hidden source.
    row(parent,REVIEW_FIELDS);row(doc,EVENT_FIELDS)
    if doc.article!=parent.name:deny()
    try:references=event_references(doc.action,doc.reason)
    except ValueError:deny('知识历史的当前来源无法核定，请先由管理人员核对。')
    for doctype,name in references:
        source=frappe.get_doc(doctype,name)
        # A draft can contain an earlier upload that the new editor cannot
        # read. Never reveal its event details or block the entire article.
        # Parent and Event rights were independently checked above.
        if redact_inaccessible and (not frappe.has_permission(doctype,'read',doc=source) or not permission(source,'read')):
            return None
        source=row(source)
        if (source.company,source.family)!=(parent.company,parent.family):deny()
    return doc


def visible(doctype,fields,filters=None,or_filters=None,order='modified desc,name desc',maximum=MAX_CANDIDATES):
    needed=set(fields)|set(filters or {})
    if isinstance(or_filters,dict):needed|=set(or_filters)
    else:needed|={f[1] for f in (or_filters or [])}
    require_fields(doctype,needed)
    candidates=frappe.get_list(doctype,filters=filters or {},or_filters=or_filters,fields=['name'],order_by=order,limit_page_length=maximum+1)
    if len(candidates)>maximum:raise OverflowError('当前知识范围超过可完整核验数量，请按机构、分类或关键词缩小范围。')
    result=[]
    for item in candidates:
        doc=frappe.get_doc(doctype,item.name)
        # Native list scope alone does not cover row-specific permission hooks.
        if not frappe.has_permission(doctype,'read',doc=doc) or not permission(doc,'read'):continue
        row(doc,needed);result.append(doc)
    return result


def reviewer_rows(company,page=1,search='',directory='reviewer'):
    if directory not in ('reviewer','editor'):frappe.throw('人员目录类型无效。')
    eligible=reviewer if directory=='reviewer' else editor
    label='临床审核人' if directory=='reviewer' else '编辑人员'
    blank=dict(reviewers=[],reviewers_available=False,reviewers_reason='请先选择机构，再核对可读取的'+label+'。',reviewers_page=page,reviewers_has_more=False,reviewers_search=search)
    if not company:return blank
    if not _visible_link('Company',company):deny()
    try:
        require_fields('User',USER_FIELDS)
        term=search.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')
        candidates=frappe.get_list('User',filters={'enabled':1,'user_type':'System User','name':['!=',frappe.session.user]},or_filters={k:['like','%'+term+'%'] for k in ('name','full_name')} if term else None,fields=['name'],order_by='full_name,name',limit_page_length=MAX_CANDIDATES+1)
        if len(candidates)>MAX_CANDIDATES:raise OverflowError('人员范围过大，请输入姓名或账号关键词后重新核对。')
        result=[]
        for candidate in candidates:
            if not _visible_link('User',candidate.name):continue
            doc=frappe.get_doc('User',candidate.name)
            if doc.enabled and doc.user_type=='System User' and eligible(doc.name) and _visible_link('Company',company,doc.name):result.append(dict(name=doc.name,full_name=doc.full_name))
        start=(page-1)*20
        return dict(reviewers=result[start:start+20],reviewers_available=True,reviewers_reason='' if result else '当前可读取的本机构'+label+'范围内没有匹配账号，不代表医院未配置人员。',reviewers_page=page,reviewers_has_more=len(result)>start+20,reviewers_search=search)
    except frappe.PermissionError:
        blank['reviewers_reason']='当前账号没有完整的原生User目录或姓名字段读取权限，请由已有相应权限的人员办理；系统不会自动扩大权限。'
    except OverflowError as e:blank['reviewers_reason']=str(e)
    return blank


def assigned_reviewer(name,company):
    require_fields('User',USER_FIELDS)
    if not _visible_link('User',name) or not reviewer(name) or not _visible_link('Company',company,name):deny('不能使用当前原生目录不可读、未启用或不具本机构临床审核资格的账号。')


def assigned_editor(name,company):
    require_fields('User',USER_FIELDS)
    if not _visible_link('User',name) or not editor(name) or not _visible_link('Company',company,name):deny('不能使用当前原生目录不可读、未启用或不具本机构编辑资格的账号。')


def authorized_user_names(ids):
    """Names for knowledge output only; IDs never imply a native User grant."""
    if not isinstance(ids,(list,tuple,set,frozenset)):return {}
    names=sorted({value for value in ids if isinstance(value,str) and 0<len(value)<=140})
    if not names or len(names)>300:return {}
    # after_request runs outside the endpoint's read projection. A new read
    # connection also prevents long uploads from reusing an older authority.
    from rehab.knowledge_api import fresh_authority
    with fresh_authority():
        try:
            require_fields('User',{'full_name'})
            rows=frappe.get_list('User',filters={'name':['in',names]},fields=['name','full_name'],limit_page_length=len(names)+1)
            return {item.name:item.full_name for item in rows if item.name in names and item.full_name and _visible_link('User',item.name)}
        except frappe.PermissionError:return {}


def media_identity(doc):
    return {k:doc.get(k) for k in (*sorted(MEDIA_BYTES),'storage_key','file')}


def public_parent(item):
    """Validate a current explicit education publication, not native Guest access."""
    if item.status!='Ready' or item.contains_patient_information!='No':deny('素材尚未公开或已停止公开。')
    rows=frappe.db.sql(f"select a.name from `tab{ARTICLE}` a inner join `tab{LINK}` l on l.parent=a.name and l.parenttype=%s and l.parentfield='media' where l.media=%s and a.status='Published' and a.audience='Education' and a.public_access=1 and a.review_due_on>=%s",(ARTICLE,item.name,today()),as_dict=True)
    if len(rows)>100:deny('素材公开来源数量异常，请先核对版本。')
    for result in rows:
        doc=frappe.get_doc(ARTICLE,result.name)
        if not public_article(doc) or not published(doc) or (doc.company,doc.family)!=(item.company,item.family):continue
        content(doc,False)
        if any(link.media==item.name and link.sha256==item.sha256 for link in doc.media):return dict(name=doc.name,modified=str(doc.modified),digest=doc.content_digest)
    deny('素材尚未公开、来源变化或已经停止公开。')
