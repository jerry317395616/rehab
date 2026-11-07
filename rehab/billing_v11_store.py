"""Source-scoped document versions, private output, and actor-bound receipts."""
import json
import frappe
from frappe.utils import now_datetime,get_datetime
from rehab import clinical_v8_store as V8
from rehab.assessment_rules import digest
from rehab.patient_portal_rules import canonical
from rehab.protocol_api import version
from rehab.billing_v11_models import controlled,EDITABLE
from rehab.billing_v11_readcache import cached
from rehab.clinical_v8_rules import object_value,text

RECORD='Rehab Billing Workspace'
EVENT=RECORD+' Event'
OP=RECORD+' Operation'
PUBLIC=V8.PUBLIC+['department','identity_key']
V=V8.V
plain=V8.plain
rule=V8.rule
deny=V8.deny
from rehab import billing_v11_policy as policy
roles=policy.roles
access=policy.require
manager=lambda:policy.can('reconcile')
can_write=lambda:any(policy.can(k) for k in policy.ROLES)
_visible_link=V8._visible_link

def context(patient,encounter,episode='',active=False):
    return cached('context',(patient,encounter,episode,active),lambda:_context(patient,encounter,episode,active))
def _context(patient,encounter,episode='',active=False):
    from rehab.referral_api import visit
    doc=visit(patient,encounter)
    if episode:
        from rehab.billing_v11_sources import projection
        e=projection('Rehab Patient Episode',episode,{'patient','company','encounter_key'})
        if (e.patient,e.company,e.encounter_key)!=(patient,doc.company,encounter):deny('疗程与本次就诊不一致。')
    return doc

def staff(user,patient='',encounter='',company='',professional=False):
    policy.require('read',company,user=user)
    if patient:
        from rehab.referral_api import visit
        visit(patient,encounter,user,company)
    return user

def value(doc):return object_value(doc.content_json)

def read(name,lock=False,kind=None,current=True):
    access();name=V.ident(name)
    chain=getattr(frappe.local,'billing_v11_chain',set())
    if name in chain:deny('费用证据存在循环引用。')
    frappe.local.billing_v11_chain=chain|{name}
    try:
        def fetch():
            if current and not lock:
                rows=frappe.db.sql('select * from `tabRehab Billing Workspace` where name=%s lock in share mode',(name,),as_dict=True)
                if not rows:frappe.throw('原费用记录不存在。',frappe.DoesNotExistError)
                return frappe.get_doc(dict(doctype=RECORD,**rows[0]))
            return frappe.get_doc(RECORD,name,for_update=lock)
        doc=cached('raw_record',(name,current),fetch,lock=lock)
        if kind and doc.kind!=kind:frappe.throw('业务记录类别不一致。')
        policy.read_kind(doc.kind,doc.company,doc.department or '')
        if doc.patient:context(doc.patient,doc.encounter_key,doc.patient_episode)
        body=value(doc)
        if digest(body)!=doc.content_digest:frappe.throw('费用正文摘要校验失败。')
        if doc.source_doctype==RECORD:
            original=read(doc.source_name,current=current)
            if original.company!=doc.company or doc.patient and (original.patient,original.encounter_key)!=(doc.patient,doc.encounter_key):deny('费用父记录与患者就诊不一致。')
        elif doc.source_doctype:
            source(doc.source_doctype,doc.source_name,doc.patient,doc.company,doc.encounter_key)
        for ref in body.get('source_refs',[]):source(ref['doctype'],ref['name'])
        if doc.kind=='Output' and doc.author!=frappe.session.user:deny('仅原申请人可调阅导出。')
        if doc.kind.startswith(('Insurance','Exception')):
            from rehab.billing_v11_insurance import authorize_record
            authorize_record(doc)
        return doc
    finally:frappe.local.billing_v11_chain=chain

def source(doctype,name,patient='',company='',encounter=''):
    if doctype==RECORD:return read(name)
    if doctype=='Rehab Treatment Task':
        from rehab.billing_v11_sources import execution
        result=execution(name)
        if patient and (result['patient'],result['company'],result['encounter_key'])!=(patient,company,encounter):deny('原执行与费用身份不一致。')
        return result
    if doctype=='File':
        from rehab.billing_v11_files import authorized_file
        return authorized_file(name,skip_record=getattr(frappe.local,'billing_v11_chain',set()))
    allowed={'Company','Patient','Patient Encounter','Inpatient Record','Medical Department','Therapy Type','Item','UOM','Currency','Sales Invoice','Patient Insurance Coverage','Rehab Insurance Policy','Rehab Insurance Credential'}
    if doctype not in allowed:deny('不支持此费用来源类型。')
    return policy.native(doctype,name)

def public(doc,detail=True):
    result=plain({k:doc.get(k) for k in PUBLIC})
    if doc.patient:result['patient_name']=policy.native('Patient',doc.patient,{'patient_name'}).patient_name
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

def create(kind,title,value,company='',patient='',encounter='',episode='',source_doctype='',source_name='',responsible='',reviewer='',previous=None,status='Draft',department='',identity_key=None):
    access()
    if not can_write():deny()
    value=rule(object_value,value)
    if not company:deny('须明确机构。')
    policy.require('read',company,department)
    if patient:
        visit=context(patient,encounter,episode)
        if visit.company!=company:deny()
    prior=read(previous,True,kind) if previous else None
    if prior and tuple(prior.get(k) or '' for k in ('company','patient','encounter_key','patient_episode','source_doctype','source_name'))!=(company or '',patient or '',encounter or '',episode or '',source_doctype or '',source_name or ''):deny('新版不能改绑原患者或来源。')
    name=frappe.generate_hash(length=16);revision=1
    if prior:revision=int(frappe.db.sql('select revision from `tabRehab Billing Workspace` where root_record=%s order by revision desc limit 1 for update',(prior.root_record,))[0][0])+1
    with controlled():
        doc=frappe.get_doc(dict(doctype=RECORD,name=name,kind=kind,title=rule(text,title,'名称',True,160),company=company or None,
            department=department or None,identity_key=identity_key or None,patient=patient or None,encounter_key=encounter or None,patient_episode=episode or None,source_doctype=source_doctype or None,source_name=source_name or None,
            root_record=prior.root_record if prior else name,previous_record=prior.name if prior else None,revision=revision,status=status,
            author=frappe.session.user,responsible=responsible or None,reviewer=reviewer or None,content_json=canonical(value),content_digest=digest(value))).insert(ignore_permissions=True,set_name=name)
    read(name);log(doc,'Created');return doc

def edit(doc,expected,value,action='Saved'):
    version(doc,expected)
    if not can_write() or doc.status not in EDITABLE:deny('本版本已冻结或当前岗位不可修改。')
    doc.content_json=canonical(rule(object_value,value));doc.content_digest=digest(value)
    return save(doc,action)

def records(kinds,filters=None,page=1,limit=20,exclude_statuses=()):
    access();filters=filters or {};criteria={'kind':['in',kinds]}
    for key in ('patient','company','department','patient_episode','status','author','responsible','source_doctype','source_name'):
        if filters.get(key):criteria[key]=V.ident(filters[key])
    if exclude_statuses and not filters.get('status'):criteria['status']=['not in',list(exclude_statuses)]
    if filters.get('encounter'):criteria['encounter_key']=V.ident(filters['encounter'])
    names=frappe.get_all(RECORD,filters=criteria,pluck='name',order_by='modified desc,name',limit_page_length=2001)
    if len(names)>2000:frappe.throw('请缩小患者、机构或状态范围。')
    rows=[];term=rule(text,filters.get('search',''),'检索词',False,100).casefold()
    for name in names:
        doc=V.quietly(lambda:read(name))
        if not doc:continue
        row=public(doc)
        body=row['content']
        business_date=str(body.get('business_date') or body.get('source',{}).get('actual_start') or body.get('starts_on') or row.get('creation') or '')[:10]
        if filters.get('date') and business_date!=filters['date']:continue
        searchable=[row.get(k) for k in ('name','title','patient_name','patient','source_name')]+[body.get(k) for k in ('task','execution','fee','request_name')]
        if term and term not in ' '.join(str(v or '') for v in searchable).casefold():continue
        rows.append(row)
    return dict(rows=rows[(page-1)*limit:page*limit],total=len(rows),page=page,has_more=len(rows)>page*limit)

def complete(kinds,filters):
    query=frappe.get_all(RECORD,filters=dict(filters,kind=['in',kinds]),fields=['name'],order_by='name',limit_page_length=5001,run=False)
    names=[row.name for row in frappe.db.sql(query.get_sql()+' lock in share mode',as_dict=True)]
    if len(names)>5000:frappe.throw('完整费用来源超出在线范围，不能按部分数据计算。')
    return [public(read(name,current=True)) for name in names]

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
        elif ref['kind']=='source':source(ref['doctype'],ref['name'])
        elif ref['kind']=='visit':context(ref['patient'],ref['name'])
        elif ref['kind']=='company':policy.require('read',ref['name'])
        else:deny()

def update(doc,body,status,action,note=''):
    doc.content_json=canonical(body);doc.content_digest=digest(body);doc.status=status
    return save(doc,action,note)
def child(doc,kind,title,body,status='Draft',reviewer='',responsible='',identity_key=None):
    return create(kind,title,body,doc.company,doc.patient or '',doc.encounter_key or '',doc.patient_episode or '',RECORD,doc.name,responsible,reviewer,status=status,department=doc.department or '',identity_key=identity_key)
