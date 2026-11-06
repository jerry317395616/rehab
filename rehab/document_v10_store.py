"""Source-scoped document versions, private output, and actor-bound receipts."""
import json
from contextlib import contextmanager
import frappe
from frappe.utils import now_datetime,get_datetime
from rehab import clinical_v8_store as V8
from rehab.assessment_rules import digest
from rehab.patient_portal_rules import canonical
from rehab.protocol_api import version
from rehab.document_v10_models import controlled,EDITABLE
from rehab.clinical_v8_rules import object_value,text

RECORD='Rehab Document Workspace'
EVENT=RECORD+' Event'
OP=RECORD+' Operation'
PUBLIC=V8.PUBLIC
V=V8.V
plain=V8.plain
rule=V8.rule
deny=V8.deny
roles=V8.roles
doctor=V8.doctor
clinical=V8.clinical
manager=V8.manager
can_write=V8.can_write
staff=V8.staff
access=V8.access
_visible_link=V8._visible_link

def read_cache():
    cache=getattr(frappe.local,'document_v10_queue_cache',None)
    return cache if cache and cache['actor']==frappe.session.user else None

@contextmanager
def queue_cache():
    """A single synchronous read only list; never reused by another request/actor."""
    previous=getattr(frappe.local,'document_v10_queue_cache',None)
    if not read_cache():frappe.local.document_v10_queue_cache=dict(actor=frappe.session.user,records={},sources={},contexts={},episodes={})
    try:yield
    finally:frappe.local.document_v10_queue_cache=previous

def context(patient,encounter,episode='',active=False):
    cache=read_cache();key=(patient,encounter,episode or '',active)
    if cache is not None and key in cache['contexts']:return cache['contexts'][key]
    value=V8.context(patient,encounter,episode,active)
    if cache is not None:cache['contexts'][key]=value
    return value
def value(doc):return object_value(doc.content_json)

def read(name,lock=False,kind=None):
    cache=read_cache() if not lock else None;key=(name,kind)
    if cache is not None and key in cache['records']:return cache['records'][key]
    doc=_read(name,lock,kind)
    if cache is not None:cache['records'][key]=doc
    return doc

def _read(name,lock=False,kind=None):
    access();name=V.ident(name)
    chain=getattr(frappe.local,'document_v10_chain',set())
    if name in chain:deny('文书来源存在循环引用。')
    frappe.local.document_v10_chain=chain|{name}
    try:
        doc=frappe.get_doc(RECORD,name,for_update=lock)
        if kind and doc.kind!=kind:frappe.throw('业务记录类别不一致。')
        if doc.kind=='AccessRequest':
            if doc.author!=frappe.session.user and not manager():deny()
        elif doc.patient:context(doc.patient,doc.encounter_key,doc.patient_episode)
        elif not doc.company or not _visible_link('Company',doc.company):deny()
        body=value(doc)
        if digest(body)!=doc.content_digest:frappe.throw('存储正文摘要校验失败。')
        if doc.kind.startswith('QC'):
            from rehab.quality_permissions import reader,scope
            assigned=doc.kind=='QCIssue' and frappe.session.user in (doc.responsible,doc.reviewer)
            if not assigned and not reader():deny('需要本次质控岗位或明确的问题处理职责。')
            if not assigned and not scope(doc.company,body.get('department') or ''):deny('质控机构或科室范围未授权。')
        if doc.kind in ('TerminalSession','Output') and doc.author!=frappe.session.user:deny('仅原申请人可调阅本次会话或文件。')
        if doc.source_doctype==RECORD:
            if doc.kind in ('QCHit','QCIssue'):
                original=frappe.get_doc(RECORD,doc.source_name)
                expected='QCCheck' if doc.kind=='QCHit' else 'QCHit'
                if original.kind!=expected or original.company!=doc.company or digest(value(original))!=original.content_digest:deny('质控批次与命中依据关联不一致。')
                if doc.kind=='QCIssue':
                    from rehab.document_v10_sources import read_source
                    for ref in value(original).get('source_refs',[]):read_source(ref['doctype'],ref['name'],doc.patient,doc.encounter_key)
            else:original=read(doc.source_name)
            if doc.patient and original.patient and (original.patient,original.company,original.encounter_key)!=(doc.patient,doc.company,doc.encounter_key):deny('业务父记录与当前患者就诊不一致。')
        elif doc.source_doctype:
            from rehab.document_v10_sources import read_source
            original=read_source(doc.source_doctype,doc.source_name)
            if doc.patient and (original['patient'],original['company'],original['encounter_key'])!=(doc.patient,doc.company,doc.encounter_key):deny('文书来源与本次患者就诊不一致。')
        for ref in body.get('source_refs',[]):
            from rehab.document_v10_sources import read_source
            if ref['doctype']==RECORD:read(ref['name'])
            else:read_source(ref['doctype'],ref['name'])
        if doc.kind=='QCPackage':
            from rehab.document_v10_metrics import material
            for ref in body.get('material_refs',[]):material(ref)
        return doc
    finally:frappe.local.document_v10_chain=chain

def public(doc,detail=True):
    result=plain({k:doc.get(k) for k in PUBLIC})
    if doc.patient and doc.kind!='AccessRequest':result['patient_name']=V.P.patient_doc(doc.patient).patient_name
    for key in ('author','responsible','reviewer'):
        if doc.get(key):result[key+'_name']=frappe.db.get_value('User',doc.get(key),'full_name') or '姓名未登记'
    if detail:
        content=value(doc).copy()
        for key in ('token_hash','raw_token'):content.pop(key,None)
        result['content']=content
    return result

def log(doc,action,note='',before=None):
    with controlled():
        return frappe.get_doc(dict(doctype=EVENT,record=doc.name,actor=frappe.session.user,action=action,before_digest=before,
            after_digest=doc.content_digest,snapshot_json=canonical(public(doc)),note=note)).insert(ignore_permissions=True).name

def save(doc,action,note=''):
    before=frappe.db.get_value(RECORD,doc.name,'content_digest') if not doc.is_new() else None
    with controlled():doc.save(ignore_permissions=True)
    read(doc.name);log(doc,action,note,before)
    return public(doc)

def create(kind,title,value,company='',patient='',encounter='',episode='',source_doctype='',source_name='',responsible='',reviewer='',previous=None,status='Draft'):
    access()
    if not can_write():deny()
    value=rule(object_value,value)
    if kind!='AccessRequest':
        if patient:
            visit=context(patient,encounter,episode)
            if visit.company!=company:deny()
        if not company or not _visible_link('Company',company):deny()
    prior=read(previous,True,kind) if previous else None
    if prior and tuple(prior.get(k) or '' for k in ('company','patient','encounter_key','patient_episode','source_doctype','source_name'))!=(company or '',patient or '',encounter or '',episode or '',source_doctype or '',source_name or ''):deny('新版不能改绑原患者或来源。')
    name=frappe.generate_hash(length=16);revision=1
    if prior:revision=int(frappe.db.sql('select coalesce(max(revision),0) from `tabRehab Document Workspace` where root_record=%s',(prior.root_record,))[0][0])+1
    with controlled():
        doc=frappe.get_doc(dict(doctype=RECORD,name=name,kind=kind,title=rule(text,title,'名称',True,160),company=company or None,
            patient=patient or None,encounter_key=encounter or None,patient_episode=episode or None,source_doctype=source_doctype or None,source_name=source_name or None,
            root_record=prior.root_record if prior else name,previous_record=prior.name if prior else None,revision=revision,status=status,
            author=frappe.session.user,responsible=responsible or None,reviewer=reviewer or None,content_json=canonical(value),content_digest=digest(value))).insert(ignore_permissions=True,set_name=name)
    read(name);log(doc,'Created');return doc

def edit(doc,expected,value,action='Saved'):
    version(doc,expected)
    if not can_write() or doc.status not in EDITABLE:deny('本版本已冻结或当前岗位不可修改。')
    doc.content_json=canonical(rule(object_value,value));doc.content_digest=digest(value)
    return save(doc,action)

def records(kinds,filters=None,page=1,limit=20):
    access();filters=filters or {};criteria={'kind':['in',kinds]}
    for key in ('patient','company','patient_episode','status','author','responsible','source_doctype','source_name'):
        if filters.get(key):criteria[key]=V.ident(filters[key])
    if filters.get('encounter'):criteria['encounter_key']=V.ident(filters['encounter'])
    names=frappe.get_all(RECORD,filters=criteria,pluck='name',order_by='modified desc,name',limit_page_length=2001)
    if len(names)>2000:frappe.throw('请缩小患者、机构或状态范围。')
    rows=[];term=rule(text,filters.get('search',''),'检索词',False,100).casefold()
    for name in names:
        doc=V.quietly(lambda:read(name))
        if not doc:continue
        if filters.get('department') and value(doc).get('department')!=filters['department']:continue
        row=public(doc)
        if term and term not in ' '.join(str(row.get(k) or '') for k in ('name','title','patient_name','patient')).casefold():continue
        rows.append(row)
    return dict(rows=rows[(page-1)*limit:page*limit],total=len(rows),page=page,has_more=len(rows)>page*limit)

def history(doc):
    read(doc.name)
    rows=frappe.get_all(EVENT,filters={'record':doc.name},fields=['name','action','actor','creation','note','before_digest','after_digest'],order_by='creation,name',limit_page_length=501)
    if len(rows)>500:frappe.throw('历史过多，请按原始编号审计。')
    for row in rows:row['actor_name']=frappe.db.get_value('User',row.actor,'full_name') or '已认证办理人';row.pop('actor',None)
    return plain(rows)
def refs_for(doc):return [dict(kind='record',name=doc.name)]
def verify_refs(refs):
    for ref in refs:
        if ref['kind']=='record':read(ref['name'])
        elif ref['kind']=='source':
            from rehab.document_v10_sources import read_source
            read_source(ref['doctype'],ref['name'])
        elif ref['kind']=='visit':context(ref['patient'],ref['name'])
        elif ref['kind']=='company':
            if not _visible_link('Company',ref['name']):deny()
        else:deny()
def notify(doc,user,title):
    menu='05' if doc.kind in ('QCRule','QCTrial','QCReport','QCPackage') else '03' if doc.kind in ('QCCheck','QCHit','QCExclusion') else '04' if doc.kind=='QCIssue' else '02'
    return V.notify_user(user,title,'/rehab/07/'+menu+'?record='+doc.name,RECORD,doc.name)
