"""Authored content, independent clinical review and minimal public education API."""
from rehab.function_access import business_whitelist, business_functions
from contextlib import contextmanager
from datetime import timedelta
import hashlib
import json
import re
import uuid
import frappe
from frappe.utils import now_datetime,today,getdate
from werkzeug.wrappers import Response
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.care_catalog import check_version
from rehab.knowledge_rules import ARTICLE,MEDIA,EVENT,knowledge_operation,canonical,normalize,media_names,plain,text,byte_range,confirmation,submit_batch_items
from rehab.knowledge_permissions import staff,reviewer,permission,public_article,public_media
from rehab.knowledge_media import inspect,store,maximum,storage_path,ENDPOINT
from rehab.permissions import is_manager
from rehab.scheduling_writes import controlled_write
from rehab import knowledge_sources as sources
from rehab.read_projection import read_view

FIELDS=('name','title','company','family','version','status','audience','category','impairment','public_access','review_due_on','content_digest',
 'created_by','last_edited_by','last_edited_at','draft_editor','reviewer','submitted_at','reviewed_by','reviewed_at','review_note','published_at','withdrawn_by','withdrawn_at','withdraw_reason','modified')
MEDIA_FIELDS=('name','title','status','created_by','rights_basis','rights_note','contains_patient_information','consent_reference','mime_type','media_kind','byte_size','width','height','duration','sha256')


@contextmanager
def fresh_authority():
    """Read current permissions on a new connection without committing caller work."""
    local=frappe.local;original_db=local.db
    original_cache=local.cache;original_roles=local.role_permissions
    had_documents=hasattr(local,'document_cache');original_documents=getattr(local,'document_cache',None)
    fresh=None
    try:
        local.cache={};local.role_permissions={};local.document_cache={}
        frappe.connect(set_admin_as_user=False);fresh=local.db
        yield
    finally:
        try:
            if fresh:
                try:fresh.rollback()
                finally:fresh.close()
        finally:
            local.db=original_db;local.cache=original_cache;local.role_permissions=original_roles
            if had_documents:local.document_cache=original_documents
            elif hasattr(local,'document_cache'):del local.document_cache


def ocr_root():
    from pathlib import Path
    from frappe.utils import get_bench_path
    configured=frappe.conf.get('rehab_ocr_runtime')
    root=Path(configured) if isinstance(configured,str) and configured else Path(get_bench_path())/'opt'/'rehab-ocr'/'5.5.3'
    return str(root.resolve()) if root.is_absolute() else ''


def ocr_available():
    from rehab.pdf_ocr import available
    return available(ocr_root())


def deny(message='当前账号没有该知识资料的操作权限。'):
    frappe.throw(message,frappe.PermissionError)


def access():
    if not staff():deny()


def checked(fn,*args,**kwargs):
    try:return fn(*args,**kwargs)
    except ValueError as error:frappe.throw(str(error))
    except (TypeError,OverflowError,KeyError):frappe.throw('知识内容、日期、权属或素材信息无效，请核对输入。')


def can_write(doc=None):
    access()
    try:sources.require_fields(ARTICLE,sources.ARTICLE_SCOPE|sources.CONTENT_FIELDS|sources.REVIEW_FIELDS)
    except frappe.PermissionError:return False
    return bool((is_manager() or set(business_functions()).intersection({'Rehab Physician','Rehab Therapist','Rehab Nurse','Rehab Clinical Reviewer'})) and
                (doc is None or doc.created_by==frappe.session.user or doc.draft_editor==frappe.session.user or is_manager()))


def can_assign_editor(doc):
    return bool(doc.status=='Draft' and can_write(doc) and (is_manager() or doc.created_by==frappe.session.user))


def check_draft_editor(doc,user,visible=True):
    """Recheck eligible identity, native fields and row scope without granting DocPerm."""
    sources.assigned_editor(user,doc.company)
    sources.require_fields(ARTICLE,sources.ARTICLE_SCOPE|sources.CONTENT_FIELDS|sources.REVIEW_FIELDS,user=user)
    sources.require_fields(EVENT,sources.EVENT_FIELDS,user=user)
    sources.links_allowed(user=user)
    if not frappe.has_permission(ARTICLE,'read',doc=doc,user=user) or not permission(doc,'read',user=user):deny()
    if visible:sources.row(doc,sources.CONTENT_FIELDS|sources.REVIEW_FIELDS,user=user)


def read(dt,name,lock=False):
    access();name=checked(text,name,'知识编号',140)
    if lock:frappe.db.sql(f'select name from `tab{dt}` where name=%s for update nowait',(name,))
    doc=frappe.get_doc(dt,name,for_update=lock);doc.check_permission('read')
    return sources.row(doc)


def save(doc,action):
    with knowledge_operation(action):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc


def version(doc,value):
    try:check_version(doc,value)
    except (ValueError,TypeError,OverflowError):frappe.throw('版本编号无效，请刷新后重试。')


def request(action,value):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,128}',value):frappe.throw('请求编号无效。')
    return digest([frappe.session.user,action,value])


def actor_lock():
    rows=frappe.db.sql('select enabled,user_type from tabUser where name=%s for update nowait',(frappe.session.user,),as_dict=True)
    if not rows or not rows[0].enabled or rows[0].user_type!='System User':deny()


def family_lock(doc):
    rows=frappe.db.sql(f'select name from `tab{ARTICLE}` where family=%s and version=1 for update nowait',(doc.family,),as_dict=True)
    if not rows:frappe.throw('知识系列原始版本不存在。')


def event(doc,action,reason='',before=None):
    sources.require_fields(EVENT,sources.EVENT_FIELDS)
    save(frappe.get_doc(dict(doctype=EVENT,article=doc.name,action=action,actor=frappe.session.user,event_time=now_datetime(),reason=reason,
        before_status=before,after_status=doc.status,content_digest=doc.content_digest)),'event')


def assign_content(doc,value):
    sources.require_fields(ARTICLE,sources.CONTENT_FIELDS|sources.REVIEW_FIELDS|sources.ARTICLE_SCOPE);sources.links_allowed()
    value=checked(normalize,value)
    doc.update({key:value[key] for key in ('title','audience','category','impairment','public_access','review_due_on')})
    doc.content_json=canonical(value);doc.content_digest=digest(value);doc.search_text=plain(value)
    doc.set('media',[])
    for name in media_names(value):
        media=sources.row(read(MEDIA,name),set(MEDIA_FIELDS)|sources.MEDIA_BYTES)
        if media.status!='Ready' or media.company!=doc.company or media.family!=doc.family:frappe.throw('只能使用本知识系列的完整素材。')
        if value['public_access'] and media.contains_patient_information!='No':frappe.throw('公开宣教不能包含可识别患者资料。')
        doc.append('media',dict(media=name,sha256=media.sha256))
    return value


def public_media_values(doc):
    result={key:doc.get(key) for key in ('name','title','mime_type','media_kind','byte_size','width','height','duration')}
    result['url']=ENDPOINT+doc.name
    return result


def article_result(doc):
    sources.row(doc,set(FIELDS)|sources.CONTENT_FIELDS|sources.REVIEW_FIELDS);sources.links_allowed()
    content=sources.content(doc)
    medias=[]
    for item in doc.media:
        media=sources.row(read(MEDIA,item.media),set(MEDIA_FIELDS)|sources.MEDIA_BYTES)
        if media.sha256!=item.sha256:frappe.throw('知识素材摘要不一致。')
        medias.append({**{key:media.get(key) for key in MEDIA_FIELDS},'url':ENDPOINT+media.name})
    history=event_rows(doc)
    history_more=len(history)>50;history=list(reversed(history[:50]))
    people=sources.authorized_user_names([doc.created_by,doc.last_edited_by,doc.draft_editor,doc.reviewer,doc.reviewed_by,*[row.get('actor') for row in history]])
    return {'article':{key:doc.get(key) for key in FIELDS},'content':content,'media':medias,'history':history,'history_has_earlier':history_more,'people':people,
        'can_edit':doc.status=='Draft' and can_write(doc),'can_assign_editor':can_assign_editor(doc),'can_copy':can_write() and (doc.status in ('Published','Superseded','Withdrawn') or can_write(doc)),
        'can_review':doc.status=='In Review' and doc.reviewer==frappe.session.user and reviewer() and frappe.session.user not in (doc.created_by,doc.last_edited_by,doc.draft_editor),
        'can_withdraw':doc.status=='Published' and (is_manager() or doc.created_by==frappe.session.user or doc.reviewed_by==frappe.session.user),
        'review_overdue':str(doc.review_due_on)<today()}


@business_whitelist()
@read_view
def get_options(company=None,reviewer_page=1,reviewer_search='',directory='reviewer'):
    access();page=page_number(reviewer_page);term=checked(text,reviewer_search,'审核人关键词',100,False)
    return {'can_create':can_write(),**sources.reviewer_rows(company,page,term,directory),'max_file_bytes':maximum(),'media_types':['PNG','JPEG','WebP','MP4 (H.264)','WebM','PDF'],
        'public_url':'/rehab-education','server_date':today(),'self':frappe.session.user,'ocr_available':ocr_available()}


def search_filters(audience=None,category=None,impairment=None,status=None,company=None,search='',public=False):
    filters={}
    for key,value in (('audience',audience),('category',category),('impairment',impairment),('status',status),('company',company)):
        if value:filters[key]=checked(text,value,key,140)
    if public:filters.update(status='Published',audience='Education',public_access=1,review_due_on=['>=',today()],reviewed_by=['is','set'],reviewed_at=['is','set'])
    or_filters=None
    if search:
        search=checked(text,search,'检索词',100).replace('\\','\\\\').replace('%','\\%').replace('_','\\_')
        or_filters=[[ARTICLE,key,'like','%'+search+'%'] for key in ('title','search_text')]
    return filters,or_filters


@business_whitelist()
@read_view
def get_catalog(search='',audience=None,category=None,impairment=None,status='Published',company=None,page=1,only_my_reviews=False,include_discarded=True):
    access();page=page_number(page);filters,or_filters=search_filters(audience,category,impairment,status,company,search)
    if checked(confirmation,only_my_reviews,'仅查看本人待审核'):
        if status not in (None,'','In Review'):frappe.throw('本人待审核筛选仅适用于待临床审核状态。')
        filters.update(status='In Review',reviewer=frappe.session.user)
    if company and not _visible_link('Company',company):deny()
    if 'status' not in filters and not checked(confirmation,include_discarded,'包括已删除草稿'):filters['status']=['!=','Discarded']
    try:docs=sources.visible(ARTICLE,FIELDS,filters,or_filters)
    except OverflowError as e:frappe.throw(str(e))
    can_create=can_write();manager=is_manager();start=(page-1)*20
    rows=[{**{k:d.get(k) for k in FIELDS},'can_submit':bool(can_create and d.status=='Draft' and (manager or frappe.session.user in (d.created_by,d.draft_editor)))} for d in docs[start:start+20]]
    counters={kind:None for kind in ('Professional','Education')};counts_available=False;counts_reason=''
    try:
        candidates=sources.visible(ARTICLE,sources.COUNT_FIELDS,{'status':'Published','review_due_on':['>=',today()],**({'company':company} if company else {})})
        counters={kind:sum(d.audience==kind and sources.published(d) for d in candidates) for kind in counters};counts_available=True
    except frappe.PermissionError:counts_reason='当前原生字段或来源权限不足，无法核定有效发布数量；未知数量不显示为零。'
    except OverflowError as e:counts_reason=str(e)
    return {'articles':rows,'total':len(docs),'page':page,'has_more':len(docs)>start+20,'valid_published_counts':counters,'counts_available':counts_available,'counts_reason':counts_reason,'can_create':can_create}


@business_whitelist()
@read_view
def catalog_options(audience,company=None):
    access()
    if audience not in ('Professional','Education'):frappe.throw('知识用途无效。')
    if company and not _visible_link('Company',company):deny()
    companies=frappe.get_list('Company',fields=['name'],order_by='name',limit_page_length=1001)
    if len(companies)>1000:frappe.throw('机构目录超过在线范围，请由管理员核对组织目录。')
    try:
        rows=sources.visible(ARTICLE,{'company','category','impairment','status'},{'audience':audience,**({'company':company} if company else {})})
    except OverflowError as error:frappe.throw(str(error))
    return dict(companies=[row for row in companies if _visible_link('Company',row.name)],can_create=can_write(),
        categories=sorted({row.category for row in rows if row.category}),impairments=sorted({row.impairment for row in rows if row.impairment}),
        max_file_bytes=maximum(),server_date=today())


def page_number(value):
    try:
        number=int(str(value))
        if not 1<=number<=10000:raise ValueError()
    except (ValueError,TypeError):frappe.throw('页码无效。')
    return number


@business_whitelist()
@read_view
def get_article(name):
    return article_result(read(ARTICLE,name))


@business_whitelist(methods=['POST'])
def preview_import_batch(company,items,batch_note):
    from rehab.knowledge_import_api import preview
    return preview(company,items,batch_note)


@business_whitelist(methods=['POST'])
def import_draft_batch(company,items,batch_note,expected_digest,request_id,rights_confirmed=False,patient_data_checked=False):
    from rehab.knowledge_import_api import import_batch
    return import_batch(company,items,batch_note,expected_digest,request_id,rights_confirmed,patient_data_checked)


@business_whitelist(methods=['POST'])
def get_import_batch(name):
    from rehab.knowledge_import_api import get_batch
    return get_batch(name)


@business_whitelist(methods=['POST'])
def get_import_batches(company,page=1):
    from rehab.knowledge_import_api import get_batches
    return get_batches(company,page)


@business_whitelist()
@read_view
def get_materials(name):
    doc=read(ARTICLE,name);sources.row(doc,{'family'})
    try:docs=sources.visible(MEDIA,set(MEDIA_FIELDS)|sources.MEDIA_BYTES,{'family':doc.family,'status':'Ready'},order='creation asc,name asc')
    except OverflowError as e:frappe.throw(str(e))
    if len(docs)>100:frappe.throw('素材系列超过完整范围，请先由管理人员核对；不能截断后使用。')
    return {'media':[{**{k:d.get(k) for k in MEDIA_FIELDS},'url':ENDPOINT+d.name} for d in docs],'has_more':False}


@business_whitelist()
@read_view
def get_history(name,page=1):
    doc=read(ARTICLE,name);page=page_number(page);rows=event_rows(doc,page)
    total=frappe.get_list(EVENT,filters={'article':doc.name},fields=[{'COUNT':'name','as':'total'}])[0].total
    people=sources.authorized_user_names([row.get('actor') for row in rows[:50]])
    return {'events':rows[:50],'total':total,'people':people,'page':page,'has_more':len(rows)>50}


def event_rows(doc,page=1):
    sources.row(doc,sources.REVIEW_FIELDS);sources.require_fields(EVENT,sources.EVENT_FIELDS)
    rows=frappe.get_list(EVENT,filters={'article':doc.name},fields=['name'],order_by='creation desc,name desc',limit_start=(page-1)*50,limit_page_length=51)
    docs=[sources.history_event(frappe.get_doc(EVENT,row.name),doc,redact_inaccessible=True) for row in rows]
    return [{'name':record.name,**{k:d.get(k) for k in ('action','actor','event_time','reason','before_status','after_status')}} if d else
            {'name':record.name,'action':'restricted','actor':None,'event_time':None,'reason':'因当前来源权限限制，部分操作记录不显示详情。','before_status':None,'after_status':None} for record,d in zip(rows,docs)]


def write_fields(company,reviewing=False,assigned=None,doc=None,withdrawing=False,pending=False):
    access();sources.require_fields(ARTICLE,sources.ARTICLE_SCOPE|sources.CONTENT_FIELDS|sources.REVIEW_FIELDS)
    sources.require_fields(EVENT,sources.EVENT_FIELDS);sources.links_allowed()
    if not _visible_link('Company',company):deny()
    if reviewing:
        if not reviewer():deny()
    elif withdrawing:
        if doc is None or not (is_manager() or frappe.session.user in (doc.created_by,doc.reviewed_by)):deny()
    elif not can_write(doc):deny()
    if doc is not None:
        if not frappe.has_permission(ARTICLE,'read',doc=doc) or not permission(doc,'read'):deny()
        # A fresh connection sees the committed source. New Article inserts
        # are still private to the caller transaction and must not be queried
        # on that connection; their native row scope is checked before return.
        if not pending:sources.row(frappe.get_doc(ARTICLE,doc.name),sources.CONTENT_FIELDS|sources.REVIEW_FIELDS)
    if assigned:sources.assigned_reviewer(assigned,company)


@business_whitelist(methods=['POST'])
@controlled_write
def create_article(company,content,request_id,copy_from=None):
    access();write_fields(company)
    if not can_write() or not _visible_link('Company',company):deny()
    value=checked(normalize,content);key=request('create',request_id);payload=digest([company,value,copy_from]);actor_lock()
    existing=frappe.db.sql(f'select name,request_payload_digest from `tab{ARTICLE}` where request_key=%s for update',(key,),as_dict=True)
    if existing:
        if existing[0].request_payload_digest!=payload:frappe.throw('相同请求不能更改建立内容。')
        return {**get_article(existing[0].name),'reused':True}
    family=uuid.uuid4().hex;number=1
    if copy_from:
        old=read(ARTICLE,copy_from);family_lock(old)
        if old.company!=company or (old.status in ('Draft','In Review','Discarded') and not can_write(old)):deny()
        family=old.family
        values=frappe.db.sql(f'select version from `tab{ARTICLE}` where family=%s for update',(family,))
        number=max(r[0] for r in values)+1
        if number>100:frappe.throw('同一知识系列最多保留 100 个版本。')
    doc=frappe.get_doc(dict(doctype=ARTICLE,company=company,family=family,version=number,version_key=digest([family,number]),status='Draft',
        created_by=frappe.session.user,last_edited_by=frappe.session.user,last_edited_at=now_datetime(),request_key=key,request_payload_digest=payload))
    assign_content(doc,value);save(doc,'create');event(doc,'created','建立知识草稿')
    with fresh_authority():write_fields(company,doc=doc,pending=True)
    return {**get_article(doc.name),'reused':False}


@business_whitelist(methods=['POST'])
@controlled_write
def update_article(name,expected_modified,content):
    actor_lock();doc=read(ARTICLE,name,True);write_fields(doc.company,doc=doc);sources.content(doc);version(doc,expected_modified)
    if doc.status!='Draft' or not can_write(doc):deny()
    assign_content(doc,content);doc.update(dict(last_edited_by=frappe.session.user,last_edited_at=now_datetime()));save(doc,'edit');event(doc,'edited','保存知识草稿')
    with fresh_authority():write_fields(doc.company,doc=doc)
    return get_article(name)


@business_whitelist(methods=['POST'])
@controlled_write
def change_article(name,expected_modified,action,reason,assigned_reviewer=None,rights_confirmed=None,clinical_confirmed=None,public_confirmed=None,assigned_editor=None):
    actor_lock();doc=read(ARTICLE,name);sources.row(doc,sources.CONTENT_FIELDS|sources.REVIEW_FIELDS);sources.content(doc)
    sources.require_fields(EVENT,sources.EVENT_FIELDS);family_lock(doc);doc=read(ARTICLE,name,True);version(doc,expected_modified)
    reason=checked(text,reason,'审核或变更说明',2000);previous=doc.status
    if action=='assign_editor':
        if not can_assign_editor(doc):deny()
        if assigned_editor:
            assigned_editor=checked(text,assigned_editor,'草稿编辑负责人',140)
            if assigned_editor==doc.created_by:frappe.throw('作者已有编辑权限，请选择其他编辑负责人。')
            sources.assigned_editor(assigned_editor,doc.company)
        else:assigned_editor=None
        if (doc.draft_editor or None)==assigned_editor:frappe.throw('草稿编辑负责人没有变化。')
        old_editor=doc.draft_editor or '未指定'
        doc.draft_editor=assigned_editor
        if assigned_editor:check_draft_editor(doc,assigned_editor,visible=False)
        reason='编辑负责人：'+old_editor+' → '+(assigned_editor or '未指定')+'；'+reason
        operation='assign_editor'
    elif action=='submit':
        if doc.status!='Draft' or not can_write(doc):deny()
        if not assigned_reviewer or assigned_reviewer in (doc.created_by,doc.last_edited_by,doc.draft_editor):
            frappe.throw('须指定具有机构权限、不同于作者、最近编辑人和当前编辑负责人的启用临床审核人。')
        sources.assigned_reviewer(assigned_reviewer,doc.company)
        if str(doc.review_due_on)<today():frappe.throw('复审日期已过，不能送审。')
        assign_content_check(doc,json.loads(doc.content_json))
        doc.update(dict(status='In Review',reviewer=assigned_reviewer,submitted_at=now_datetime()));operation='request_review'
    elif action in ('return','publish'):
        if doc.status!='In Review' or doc.reviewer!=frappe.session.user or not reviewer() or frappe.session.user in (doc.created_by,doc.last_edited_by,doc.draft_editor):deny()
        if action=='return':
            doc.update(dict(status='Draft',review_note=reason));operation='return'
        else:
            if not checked(confirmation,rights_confirmed,'权属确认') or not checked(confirmation,clinical_confirmed,'临床审核确认'):
                frappe.throw('发布前须明确核对权属及临床适用内容。')
            if str(doc.review_due_on)<today():frappe.throw('复审日期已过，不能发布。')
            value=json.loads(doc.content_json)
            if doc.audience=='Professional' and not value['references']:frappe.throw('专业资料发布前须填写可核对的规范、指南或其他专业来源。')
            if doc.public_access and not checked(confirmation,public_confirmed,'公开确认'):
                frappe.throw('允许公开的患者宣教须另行确认公开范围。')
            assign_content_check(doc,value)
            for other in frappe.get_all(ARTICLE,filters={'family':doc.family,'status':'Published'},pluck='name',limit_page_length=0):
                old=read(ARTICLE,other,True);old.status='Superseded';old.active_key=None;save(old,'supersede');event(old,'superseded','新版本 '+doc.name+' 经临床审核发布','Published')
            doc.update(dict(status='Published',reviewed_by=frappe.session.user,reviewed_at=now_datetime(),review_note=reason,published_at=now_datetime(),active_key=digest([doc.company,doc.family])));operation='publish'
    elif action=='withdraw':
        if doc.status!='Published' or not (is_manager() or doc.created_by==frappe.session.user or doc.reviewed_by==frappe.session.user):deny()
        doc.update(dict(status='Withdrawn',active_key=None,withdrawn_by=frappe.session.user,withdrawn_at=now_datetime(),withdraw_reason=reason));operation='withdraw'
    elif action=='discard':
        if doc.status!='Draft' or not can_write(doc):deny()
        doc.update(dict(status='Discarded',withdrawn_by=frappe.session.user,withdrawn_at=now_datetime(),withdraw_reason=reason));operation='discard'
    else:frappe.throw('知识操作无效。')
    save(doc,operation);event(doc,action,reason,previous)
    if action=='assign_editor' and assigned_editor:check_draft_editor(doc,assigned_editor)
    with fresh_authority():
        write_fields(doc.company,reviewing=action in ('publish','return'),withdrawing=action=='withdraw',assigned=assigned_reviewer if action=='submit' else None,doc=doc)
        if action=='assign_editor' and assigned_editor:check_draft_editor(doc,assigned_editor,visible=False)
    return get_article(name)


@business_whitelist(methods=['POST'])
@controlled_write
def submit_for_review_batch(items,assigned_reviewer,reason,confirmed=False):
    from rehab.screening_api import atomic
    @atomic
    def run():
        access()
        if not checked(confirmation,confirmed,'批量送审确认'):frappe.throw('须确认所选草稿和独立审核人。')
        selected=checked(submit_batch_items,items);person=checked(text,assigned_reviewer,'临床审核人',140);note=checked(text,reason,'送审说明',2000)
        actor_lock();company=None
        for item in selected:
            doc=read(ARTICLE,item['name']);version(doc,item['modified'])
            if doc.status!='Draft' or not can_write(doc):deny('所选草稿状态或当前编辑权限已变化。')
            if company is not None and doc.company!=company:frappe.throw('同一批草稿须属于同一机构。')
            company=doc.company
        rows=[]
        for item in selected:
            result=change_article(item['name'],item['modified'],'submit',note,assigned_reviewer=person)
            rows.append({key:result['article'][key] for key in ('name','title','company','status','reviewer','modified')})
        return dict(articles=rows,count=len(rows),note='仅提交独立临床审核；未审核发布，也不授予治疗或签章许可。')
    return run()


def assign_content_check(doc,value):
    sources.row(doc,sources.CONTENT_FIELDS|sources.REVIEW_FIELDS);sources.links_allowed()
    if digest(checked(normalize,value))!=doc.content_digest:frappe.throw('审核内容摘要不一致。')
    for link in doc.media:
        item=sources.row(read(MEDIA,link.media),set(MEDIA_FIELDS)|sources.MEDIA_BYTES)
        if item.family!=doc.family or item.company!=doc.company or item.status!='Ready' or item.sha256!=link.sha256:
            frappe.throw('审核素材已变化。')
        if value['public_access'] and item.contains_patient_information!='No':frappe.throw('公开素材不能含可识别患者资料。')
        data=storage_path(item.storage_key).read_bytes()
        if hashlib.sha256(data).hexdigest()!=item.sha256 or len(data)!=item.byte_size:frappe.throw('素材原始字节已变化。')
        with fresh_authority():
            current=sources.row(read(MEDIA,item.name),set(MEDIA_FIELDS)|sources.MEDIA_BYTES)
            if sources.media_identity(current)!=sources.media_identity(item):deny('审核素材的当前来源已变化。')


@business_whitelist(methods=['POST'])
@controlled_write
def upload_media(name,expected_modified,rights_basis,rights_note,contains_patient_information,consent_reference,request_id):
    actor_lock();doc=read(ARTICLE,name,True);write_fields(doc.company,doc=doc);version(doc,expected_modified)
    sources.require_fields(MEDIA,set(MEDIA_FIELDS)|sources.MEDIA_BYTES)
    if doc.status!='Draft' or not can_write(doc):deny()
    rights_note=checked(text,rights_note,'素材权属依据',2000);consent_reference=checked(text,consent_reference,'患者资料使用授权',2000,False)
    if rights_basis not in ('Original','Permission') or contains_patient_information not in ('Yes','No'):frappe.throw('素材权属或患者资料声明无效。')
    if contains_patient_information!='No':frappe.throw('知识库用于通用专业资料和宣教，请先去除可识别患者资料后上传。个人临床资料请使用患者档案流程。')
    upload=frappe.request.files.get('file') if frappe.request else None
    if not upload:frappe.throw('请选择要上传的素材。')
    filename=checked(text,upload.filename,'文件名',200);original=upload.stream.read(maximum()+1)
    original_sha=hashlib.sha256(original).hexdigest();key=request('upload',request_id);payload=digest([doc.family,filename,original_sha,rights_basis,rights_note,contains_patient_information,consent_reference])
    existing=frappe.db.sql(f'select name,request_payload_digest from `tab{MEDIA}` where request_key=%s for update',(key,),as_dict=True)
    if existing:
        if existing[0].request_payload_digest!=payload:frappe.throw('相同上传请求不能替换内容。')
        prior=sources.row(read(MEDIA,existing[0].name),set(MEDIA_FIELDS)|sources.MEDIA_BYTES)
        with fresh_authority():
            write_fields(doc.company,doc=doc)
            current=sources.row(read(MEDIA,prior.name),set(MEDIA_FIELDS)|sources.MEDIA_BYTES)
            if sources.media_identity(current)!=sources.media_identity(prior):deny('素材当前来源已变化，请重新读取。')
        return {'media':public_media_values(prior),'reused':True}
    if frappe.db.count(MEDIA,{'family':doc.family})>=100:frappe.throw('每个知识系列最多保留 100 个素材。')
    data,values=inspect(original,filename)
    item=save(frappe.get_doc(dict(doctype=MEDIA,company=doc.company,family=doc.family,title=filename,created_by=frappe.session.user,status='Uploading',
        rights_basis=rights_basis,rights_note=rights_note,contains_patient_information=contains_patient_information,consent_reference=consent_reference,
        original_sha256=original_sha,request_key=key,request_payload_digest=payload)),'upload')
    values=store(data,values)
    with fresh_authority():
        write_fields(doc.company,doc=doc);sources.require_fields(MEDIA,set(MEDIA_FIELDS)|sources.MEDIA_BYTES)
        current=sources.row(read(ARTICLE,doc.name),sources.CONTENT_FIELDS|sources.REVIEW_FIELDS)
        version(current,expected_modified)
        if current.status!='Draft' or not can_write(current):deny()
    with knowledge_operation('upload'):
        file=frappe.get_doc(dict(doctype='File',file_name='rehab-knowledge-'+item.name+'.'+values['extension'],is_private=1,owner='Administrator',
            file_url=ENDPOINT+item.name,file_size=values['byte_size'],attached_to_doctype=MEDIA,attached_to_name=item.name,attached_to_field='file')).insert(ignore_permissions=True)
    item.reload();item.update({**values,'status':'Ready','file':file.name});save(item,'ready');event(doc,'media_uploaded','上传私有素材 '+item.name)
    sources.row(item,set(MEDIA_FIELDS)|sources.MEDIA_BYTES)
    with fresh_authority():
        write_fields(doc.company,doc=doc);sources.require_fields(MEDIA,set(MEDIA_FIELDS)|sources.MEDIA_BYTES)
        if not frappe.has_permission(MEDIA,'read',doc=item) or not permission(item,'read'):deny()
    return {'media':public_media_values(item),'reused':False}


@business_whitelist(methods=['POST'])
def preview_pdf_text(name, expected_modified, media_name, first_page, last_page, rights_confirmed=None, mode='text'):
    """Preview authorised attachment pages for human editing; never publish."""
    from rehab.protocol_permissions import fields_allowed
    if mode not in ('text','ocr'):frappe.throw('PDF 提取方式无效。')
    article_fields={'company','family','status','created_by'}
    media_fields=sources.MEDIA_BYTES|{'rights_basis','rights_note','title'}
    def require_fields():
        if not fields_allowed(ARTICLE,article_fields) or not fields_allowed(MEDIA,media_fields):deny('PDF 来源字段权限不足。')
    if not checked(confirmation,rights_confirmed,'所选页提取及使用授权'):frappe.throw('请先核对所选页允许提取、编辑和用于知识草稿。')
    require_fields()
    doc=read(ARTICLE,name);version(doc,expected_modified)
    if doc.status!='Draft' or not can_write(doc):deny()
    item=sources.row(read(MEDIA,media_name),media_fields);identity=sources.media_identity(item)
    if (item.status!='Ready' or item.family!=doc.family or item.company!=doc.company or
        item.media_kind!='Document' or item.mime_type!='application/pdf' or
        item.rights_basis not in ('Original','Permission') or not (item.rights_note or '').strip() or
        item.contains_patient_information!='No'):
        deny('只能提取本草稿系列中已声明授权且不含患者身份信息的 PDF。')
    if not item.byte_size or item.byte_size>maximum():frappe.throw('PDF 超过本站素材大小限制。')
    try:data=storage_path(item.storage_key).read_bytes()
    except OSError:frappe.throw('PDF 素材不可用。')
    if len(data)!=item.byte_size or hashlib.sha256(data).hexdigest()!=item.sha256:frappe.throw('PDF 素材字节校验失败。')
    if mode=='ocr':
        from rehab.pdf_ocr import extract_scan
        from redis.exceptions import LockError
        lock=frappe.cache.lock('rehab-pdf-ocr:'+frappe.local.site,timeout=120,blocking_timeout=0)
        if not lock.acquire(blocking=False):frappe.throw('当前已有扫描识别任务，请稍后重试。')
        try:result=checked(extract_scan,data,first_page,last_page,ocr_root())
        finally:
            try:lock.release()
            except LockError:pass
    else:
        from rehab.pdf_extract import extract
        result=checked(extract,data,first_page,last_page)
    # A request uses repeatable-read: rechecking its original connection would
    # see an old snapshot. Use a separate read connection and fresh local caches.
    with fresh_authority():
        actor=frappe.session.user
        if actor!='Administrator':
            state=frappe.db.get_value('User',actor,['enabled','user_type'],as_dict=True)
            if not state or not state.enabled or state.user_type!='System User':deny()
        require_fields()
        current=read(ARTICLE,name);version(current,expected_modified)
        if current.status!='Draft' or not can_write(current):deny()
        again=sources.row(read(MEDIA,media_name),media_fields)
        if (again.family!=current.family or again.company!=current.company or again.status!='Ready' or
            sources.media_identity(again)!=identity or
            any(again.get(key)!=item.get(key) for key in ('title','rights_basis','rights_note'))):deny()
    return {'source':{'name':item.name,'title':item.title,'sha256':item.sha256},**result,'method':mode,
        'note':('扫描识别可能漏字或错字，须逐页核对原文、版权和临床适用性；保存后仍须独立审核。' if mode=='ocr' else
                ('提取内容需人工核对页码、版权、完整性与临床适用性；扫描页可选择本地 OCR，保存后仍须独立审核。' if ocr_available() else
                 '提取内容需人工核对页码、版权、完整性与临床适用性；本地 OCR 尚未配置，扫描页需人工录入。'))}


@business_whitelist(allow_guest=True,methods=['GET','HEAD'])
def media(name):
    name=checked(text,name,'素材编号',140)
    item=frappe.get_doc(MEDIA,name)
    public_source=None
    if public_media(name):public_source=sources.public_parent(item)
    else:sources.row(item,sources.MEDIA_BYTES)
    if item.status!='Ready':deny()
    identity=sources.media_identity(item)
    data=storage_path(item.storage_key).read_bytes()
    if len(data)!=item.byte_size or hashlib.sha256(data).hexdigest()!=item.sha256:frappe.throw('素材字节校验失败。')
    with fresh_authority():
        current=frappe.get_doc(MEDIA,name)
        if public_source:
            if sources.public_parent(current)!=public_source:deny('素材当前公开版本已变化，请重新读取。')
        else:sources.row(current,sources.MEDIA_BYTES)
        if sources.media_identity(current)!=identity:deny('素材来源已变化，请重新核对。')
    headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff','Accept-Ranges':'bytes','Vary':'Cookie, Authorization'}
    disposition='attachment' if item.media_kind=='Document' else 'inline'
    headers['Content-Disposition']=f'{disposition}; filename="{item.name}.{item.extension}"'
    try:start,end,partial=byte_range(frappe.request.headers.get('Range'),len(data))
    except ValueError:
        return Response(status=416,headers={**headers,'Content-Range':f'bytes */{len(data)}'})
    if partial:headers['Content-Range']=f'bytes {start}-{end}/{len(data)}'
    headers['Content-Length']=str(end-start+1)
    response=Response(data[start:end+1] if frappe.request.method!='HEAD' else b'',status=206 if partial else 200,mimetype=item.mime_type,headers=headers)
    # Werkzeug's set_data(b'') otherwise replaces HEAD's declared length with 0.
    response.headers['Content-Length']=str(end-start+1)
    return response


@business_whitelist(allow_guest=True,methods=['GET'])
def public_catalog(search='',category=None,page=1):
    page=page_number(page);filters,or_filters=search_filters(category=category,search=search,public=True)
    rows=frappe.get_all(ARTICLE,filters=filters,or_filters=or_filters,fields=['name','title','category','version','published_at','review_due_on'],
        order_by='published_at desc,name asc',limit_start=(page-1)*20,limit_page_length=21)
    return {'articles':rows[:20],'page':page,'has_more':len(rows)>20}


@business_whitelist(allow_guest=True,methods=['GET'])
def public_article_detail(name):
    name=checked(text,name,'宣教编号',140);doc=frappe.get_doc(ARTICLE,name)
    if not public_article(doc) or not sources.published(doc):deny('这份宣教尚未公开、已撤回或已到复审日期。')
    content=sources.content(doc,False)
    medias=[]
    for link in doc.media:
        item=frappe.get_doc(MEDIA,link.media)
        source=sources.public_parent(item)
        if source['name']!=doc.name or item.sha256!=link.sha256:deny()
        medias.append(public_media_values(item))
    with fresh_authority():
        current=frappe.get_doc(ARTICLE,name)
        if not public_article(current) or not sources.published(current) or current.content_digest!=doc.content_digest or str(current.modified)!=str(doc.modified):deny('宣教当前公开版本已变化，请重新读取。')
        sources.content(current,False)
        for link in current.media:
            item=frappe.get_doc(MEDIA,link.media)
            if sources.public_parent(item)['name']!=name or item.sha256!=link.sha256:deny()
    return {'article':{key:doc.get(key) for key in ('name','title','category','impairment','version','published_at','review_due_on','reviewed_at')},
        'content':{key:content[key] for key in ('summary','blocks','tags')},'references':[{'title':r['title'],'url':r['url']} for r in content['references']],
        'media':medias,'review_status':'已临床审核','individual_prescription':False}
