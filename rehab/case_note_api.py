"""Private multidisciplinary communication and clinician-authored rehabilitation summaries."""
from rehab.function_access import business_whitelist, business_functions
import json
import frappe
from frappe.utils import now_datetime,get_system_timezone
from rehab.assessment_api import _visible_link
from rehab.knowledge_permissions import staff
from rehab.permissions import is_manager
from rehab.protocol_api import checked,actor_lock,request_key
from rehab.protocol_permissions import fields_allowed
from rehab.patient_portal_rules import text,page
from rehab.screening_api import atomic
from rehab.case_note_rules import NOTE,EVENT,WARNING,canonical,digest,parse,validate_kind,operation,SUMMARY_FIELDS
from rehab import patient_center_api as pc

WRITE_ROLES={'Rehab Physician','Rehab Clinical Reviewer','Rehab Therapist','Rehab Nurse'}
MAX_LINEAGE=25

def deny():frappe.throw('当前账号无权访问此病例记录或其原始来源。',frappe.PermissionError)
def can_write(user=None):
    user=user or frappe.session.user
    return bool(staff(user) and (is_manager(user) or WRITE_ROLES.intersection(business_functions(user))))
def access():
    if not staff():deny()
def save(doc,action):
    with operation(action):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc

def context(patient,company,encounter):
    access();person=pc.patient_doc(patient)
    company=checked(text,company,'机构',140);encounter=checked(text,encounter,'就诊范围',160)
    if not _visible_link('Company',company):deny()
    _,selected=pc.encounter_context(person,encounter)
    if encounter!='all' and (not selected or selected['key']!=encounter):deny()
    if selected and selected['company']!=company:frappe.throw('所选就诊与机构不一致。')
    return person,selected

def source(person,selected,company,item,require_same=False):
    section=item.get('section')
    if section not in pc.SPECS:deny()
    spec=pc.section_scope(person,selected,section)
    if not spec['accessible']:deny()
    if require_same:
        # Hold the actual source row through the surrounding transaction so it
        # cannot change between version verification and the archive commit.
        table=spec['doctype']
        if not frappe.db.sql(f"select name from `tab{table}` where name=%s for update nowait",(item.get('name'),)):deny()
    values=pc.visible_rows(spec['doctype'],{**spec['filters'],'name':item.get('name')},fields=['modified'])
    if len(values)!=1:deny()
    original=frappe.get_doc(spec['doctype'],values[0].name)
    if original.meta.has_field('company') and original.get('company') and original.company!=company:deny()
    normalized=dict(section=section,name=values[0].name,modified=str(values[0].modified),scope=spec['scope'])
    if item.get('scope')!=normalized['scope']:deny()
    if require_same and item.get('modified')!=normalized['modified']:frappe.throw('来源记录已发生变化，请重新核对并选择。')
    return normalized

def participant_ok(user,person,company,selected):
    if not can_write(user) or not _visible_link('Patient',person.name,user) or not _visible_link('Company',company,user):return False
    if selected and not _visible_link(selected['kind'],selected['name'],user):
        # A worker assigned to a visible order or assessment may join the
        # discussion for that visit without gaining native chart access.
        field = 'patient_encounter' if selected['kind']=='Patient Encounter' else 'inpatient_record'
        permitted=False
        for dt in ('Rehab Order','Rehab Assessment Task'):
            if not fields_allowed(dt,{'patient','company',field},user):continue
            messages=list(getattr(frappe.local,'message_log',[]) or [])
            try:
                rows=frappe.get_list(dt,filters={'patient':person.name,'company':company,field:selected['name']},
                                     fields=['name'],user=user,limit_page_length=100)
                for row in rows:
                    doc=frappe.get_doc(dt,row.name)
                    if frappe.has_permission(dt,'read',doc=doc,user=user):
                        permitted=True;break
            except frappe.PermissionError:
                pass
            finally:
                frappe.local.message_log=messages
            if permitted:break
        if not permitted:return False
    return True

def validate_payload(payload,kind,person,selected,company,complete=False,previous=None):
    payload=checked(parse,payload);checked(validate_kind,kind,payload,complete)
    if frappe.session.user not in payload['participants']:frappe.throw('作者必须是参与人员。')
    if previous and payload['participants']!=previous['participants']:frappe.throw('回复或修订须沿用原记录参与人员。')
    if previous and kind=='Summary':
        inherited={(x['section'],x['name']) for x in previous['sources']}
        chosen={(x['section'],x['name']) for x in payload['sources']}
        if not inherited.issubset(chosen):frappe.throw('小结修订须保留并重新核对原小结的关联来源。')
    for user in payload['participants']:
        if not participant_ok(user,person,company,selected):frappe.throw('参与人必须是具有该患者、机构及就诊当前权限的在职康复人员。')
    # Stable order avoids opposing lock orders for concurrent multi-source notes.
    payload['sources']=[source(person,selected,company,item,True) for item in sorted(payload['sources'],key=lambda x:(x['section'],x['name']))]
    return payload

def current(doc,visited=None):
    visited=set() if visited is None else visited
    if doc.name in visited or len(visited)>=MAX_LINEAGE:deny()
    visited.add(doc.name)
    access();person,selected=context(doc.patient,doc.company,doc.encounter_key)
    payload=checked(parse,doc.payload_json)
    if digest(payload)!=doc.payload_digest or canonical(payload)!=doc.payload_json:deny()
    user=frappe.session.user
    if not (is_manager(user) or 'Rehab Auditor' in business_functions(user) or user in payload['participants']):deny()
    for item in payload['sources']:source(person,selected,doc.company,item)
    if doc.related_note:
        try:parent=frappe.get_doc(NOTE,doc.related_note)
        except frappe.DoesNotExistError:deny()
        if (parent.patient!=doc.patient or parent.company!=doc.company or parent.encounter_key!=doc.encounter_key
            or parent.kind!=doc.kind or parent.status not in ('Posted','Archived')):deny()
        _,_,inherited=current(parent,visited)
        if inherited['participants']!=payload['participants']:deny()
    return person,selected,payload

def read(name,lock=False):
    name=checked(text,name,'病例记录编号',140)
    if lock:frappe.db.sql(f'select name from `tab{NOTE}` where name=%s for update nowait',(name,))
    try:doc=frappe.get_doc(NOTE,name,for_update=lock)
    except frappe.DoesNotExistError:deny()
    person,selected,payload=current(doc)
    return doc,person,selected,payload

def result(doc,person,selected,payload):
    sources=[]
    for old in payload['sources']:
        now=source(person,selected,doc.company,old)
        sources.append({**old,'changed':now['modified']!=old['modified']})
    return dict(name=doc.name,patient=doc.patient,company=doc.company,encounter_key=doc.encounter_key,kind=doc.kind,status=doc.status,
        author=doc.author,related_note=doc.related_note,revision=doc.revision,modified=str(doc.modified),completed_at=str(doc.completed_at or ''),
        payload={**payload,'sources':sources},can_edit=bool(can_write() and doc.author==frappe.session.user and doc.kind=='Summary' and doc.status=='Draft'),
        can_reply=bool(can_write() and frappe.session.user in payload['participants'] and doc.status in ('Posted','Archived')),warning=WARNING)

def event(doc,action):
    snapshot=dict(status=doc.status,revision=doc.revision,payload=json.loads(doc.payload_json))
    save(frappe.get_doc(dict(doctype=EVENT,case_note=doc.name,actor=frappe.session.user,action=action,event_time=now_datetime(),
        revision=doc.revision,snapshot_json=canonical(snapshot),snapshot_digest=digest(snapshot))),'event')

@business_whitelist(methods=['POST'])
def get_options(patient,company,encounter='all'):
    person,selected=context(patient,company,encounter)
    users=[]
    if can_write():
        rows=frappe.get_all('User',filters={'enabled':1,'user_type':'System User'},fields=['name','full_name'],order_by='name',limit_page_length=3001)
        if len(rows)>3000:frappe.throw('可选人员超过上限，请联系管理员缩小人员范围。')
        for row in rows:
            if participant_ok(row.name,person,company,selected):users.append(dict(name=row.name,full_name=row.full_name))
    return dict(users=users,can_write=can_write(),warning=WARNING)

@business_whitelist(methods=['POST'])
def get_sources(patient,company,encounter='all'):
    person,selected=context(patient,company,encounter)
    if not can_write():deny()
    out=[];truncated=[]
    for key in ('orders','plans','assessments','native_assessments','treatments','sessions','nursing','native_nursing','clinical_records','courses','followups','notes'):
        spec=pc.section_scope(person,selected,key)
        rows,available=pc.rows_for(person,selected,key,limit=21)
        if not available:continue
        if len(rows)>20:truncated.append(spec['title'])
        for row in rows[:20]:
            doc=frappe.get_doc(spec['doctype'],row.name)
            if doc.meta.has_field('company') and doc.get('company') and doc.company!=company:continue
            out.append(dict(section=key,name=row.name,modified=str(row.modified),scope=spec['scope'],title=spec['title'],scope_label=spec['scope_label']))
    return dict(sources=out,truncated=truncated)


@business_whitelist(methods=['POST'])
def preview_summary_sources(patient,company,encounter,sources):
    from rehab.case_summary_rules import summary_facts
    person,selected=context(patient,company,encounter)
    if not can_write():deny()
    sources=checked(json.loads,sources) if isinstance(sources,str) else sources
    value=checked(parse,dict(title='来源事实整理',body='',summary={k:'' for k in SUMMARY_FIELDS},participants=[frappe.session.user],sources=sources))
    rows=[];refs=[]
    for item in sorted(value['sources'],key=lambda r:(r['section'],r['name'])):
        live=source(person,selected,company,item)
        if live['modified']!=item['modified']:frappe.throw('来源记录已发生变化，请重新核对并选择。')
        spec=pc.section_scope(person,selected,item['section']);doc=frappe.get_doc(spec['doctype'],item['name'])
        if str(doc.modified)!=live['modified']:frappe.throw('整理期间来源已变化，请重新核对。')
        rows.append(dict(source=live,values={k:doc.get(k) for k in spec['fields']}));refs.append(live)
    result=checked(summary_facts,rows)
    # Recheck scope, permissions and each observed version after composing the excerpts.
    context(patient,company,encounter)
    for item in refs:
        if source(person,selected,company,item)['modified']!=item['modified']:frappe.throw('整理期间来源已变化，请重新核对。')
    return dict(**result,sources=refs,as_of=str(now_datetime()),timezone=get_system_timezone(),writes_performed=False)

@business_whitelist(methods=['POST'])
def get_notes(patient,encounter='all',page_number=1,episode=None):
    access();person=pc.patient_doc(patient);p=checked(page,page_number)
    audit_selected=None
    if encounter!='all':_,audit_selected=pc.encounter_context(person,checked(text,encounter,'就诊范围',160))
    filters={'patient':person.name}
    if episode:
        from rehab.patient_episode_api import selected_sources
        episode_selection=selected_sources(episode,person.name,encounter)
        filters['name']=['in',episode_selection['sources']['cases'] or ['__no_visible_episode_cases__']]
    elif encounter!='all':filters['encounter_key']=encounter
    names=frappe.get_all(NOTE,filters=filters,pluck='name',order_by='modified desc,name desc',limit_page_length=1001)
    if len(names)>1000:frappe.throw('病例记录过多，请选择具体就诊范围。')
    visible=[]
    for name in names:
        messages=list(getattr(frappe.local,'message_log',[]) or [])
        try:doc,note_person,note_selected,payload=read(name);visible.append(result(doc,note_person,note_selected,payload))
        except frappe.PermissionError:
            frappe.local.message_log=messages;continue
    if audit_selected:
        from rehab.patient_archive_audit import record
        record(person,audit_selected,'case_notes')
    return dict(rows=visible[(p-1)*20:p*20],page=p,has_more=len(visible)>p*20,can_write=can_write(),warning=WARNING)

@business_whitelist(methods=['POST'])
def get_note(name):
    doc,person,selected,payload=read(name)
    return result(doc,person,selected,payload)

@business_whitelist(methods=['POST'])
def get_history(name):
    doc,person,selected,payload=read(name);out=[]
    rows=frappe.get_all(EVENT,filters={'case_note':doc.name},fields=['name','actor','action','event_time','revision','snapshot_json','snapshot_digest'],order_by='event_time desc,creation desc,name desc',limit_page_length=1001)
    if len(rows)>1000:frappe.throw('记录历史超出完整显示范围。')
    for row in rows:
        snap=json.loads(row.snapshot_json);v=checked(parse,snap['payload'])
        if digest(snap)!=row.snapshot_digest:deny()
        if not (is_manager() or 'Rehab Auditor' in business_functions() or frappe.session.user in v['participants']):continue
        messages=list(getattr(frappe.local,'message_log',[]) or [])
        try:
            for item in v['sources']:source(person,selected,doc.company,item)
        except frappe.PermissionError:
            frappe.local.message_log=messages;continue
        out.append(dict(actor=row.actor,action=row.action,event_time=str(row.event_time),revision=row.revision,status=snap['status'],payload=v))
    return dict(rows=out,warning=WARNING)

@business_whitelist(methods=['POST'])
@atomic
def create(patient,company,encounter,kind,payload,request_id,related_note=None):
    actor_lock();person,selected=context(patient,company,encounter)
    if not can_write():deny()
    previous=None
    if related_note:
        parent,_,_,previous=read(related_note)
        if parent.patient!=person.name or parent.company!=company or parent.encounter_key!=encounter or parent.kind!=kind or parent.status not in ('Posted','Archived'):
            frappe.throw('回复或修订必须关联同一患者、机构、就诊和已完成的原记录。')
    payload=validate_payload(payload,kind,person,selected,company,kind=='Discussion',previous)
    if previous and kind=='Summary' and not payload.get('revision_reason'):frappe.throw('建立小结修订稿须填写修订原因及依据。')
    key=request_key('case-note-create',request_id);request_digest=digest([person.name,company,encounter,kind,payload,related_note])
    old=frappe.db.get_value(NOTE,{'request_key':key},['name','request_digest'],as_dict=True)
    if old:
        if old.request_digest!=request_digest:frappe.throw('请求编号已用于不同内容。')
        doc,person,selected,payload=read(old.name);return result(doc,person,selected,payload)
    status='Posted' if kind=='Discussion' else 'Draft'
    doc=save(frappe.get_doc(dict(doctype=NOTE,patient=person.name,company=company,encounter_key=encounter,kind=kind,status=status,
        author=frappe.session.user,related_note=related_note,payload_json=canonical(payload),payload_digest=digest(payload),revision=1,
        request_key=key,request_digest=request_digest,completed_at=now_datetime() if status=='Posted' else None)),'create')
    current(doc)  # Check the full lineage before committing a new reply or revision.
    event(doc,'Posted' if status=='Posted' else 'DraftCreated')
    return result(doc,person,selected,payload)

@business_whitelist(methods=['POST'])
@atomic
def edit(name,revision,payload):
    actor_lock();doc,person,selected,old=read(name,True)
    if not can_write() or doc.author!=frappe.session.user or doc.kind!='Summary' or doc.status!='Draft':deny()
    if str(doc.revision)!=str(revision):frappe.throw('记录已更新，请刷新后重试。')
    previous=read(doc.related_note)[3] if doc.related_note else None
    value=validate_payload(payload,'Summary',person,selected,doc.company,False,previous)
    if doc.related_note and not value.get('revision_reason'):frappe.throw('小结修订稿须填写修订原因及依据。')
    doc.payload_json=canonical(value);doc.payload_digest=digest(value);doc.revision+=1
    save(doc,'edit');event(doc,'DraftEdited');return result(doc,person,selected,value)

@business_whitelist(methods=['POST'])
@atomic
def archive(name,revision,confirmed=False):
    actor_lock();doc,person,selected,payload=read(name,True)
    if not can_write() or doc.author!=frappe.session.user or doc.kind!='Summary' or doc.status!='Draft':deny()
    if str(doc.revision)!=str(revision):frappe.throw('记录已更新，请刷新后重试。')
    if confirmed not in (True,1,'1'):frappe.throw('须确认已核对患者、就诊、小结正文及来源。')
    validate_payload(payload,'Summary',person,selected,doc.company,True)
    if doc.related_note and not payload.get('revision_reason'):frappe.throw('小结修订归档前须填写修订原因及依据。')
    doc.status='Archived';doc.completed_at=now_datetime();doc.revision+=1
    save(doc,'archive');event(doc,'Archived');return result(doc,person,selected,payload)


def output_permission(doctype,name,permission,company=None):
    """Require the native per-document output permission, not only list visibility."""
    doc=pc.readable_document(doctype,name)
    from rehab.admin_grants import approved_output
    if not doc or not (doc.has_permission(permission) or approved_output(doc,permission,company)):
        frappe.throw('当前账号缺少患者、就诊或关联来源的'+('打印' if permission=='print' else '导出')+'权限。',frappe.PermissionError)


@business_whitelist(methods=['POST'])
@atomic
def prepare_summary_output(name,mode):
    if mode not in ('print','export'):frappe.throw('输出方式无效。')
    doc,person,selected,payload=read(name)
    if doc.kind!='Summary' or doc.status!='Archived':frappe.throw('仅可输出已系统内归档的康复小结。')
    output_permission('Patient',person.name,mode,doc.company)
    if selected:output_permission(selected['kind'],selected['name'],mode,doc.company)
    chain=[];node=doc;seen=set();checked_sources=set()
    while node:
        if node.name in seen or len(seen)>=MAX_LINEAGE:deny()
        seen.add(node.name)
        # read() rechecks the full lineage, patient, episode, source rows and fields.
        node,person,selected,node_payload=read(node.name)
        sources=[]
        for item in node_payload['sources']:
            spec=pc.section_scope(person,selected,item['section'])
            key=(spec['doctype'],item['name'])
            if key not in checked_sources:
                output_permission(*key,mode,node.company);checked_sources.add(key)
            live=source(person,selected,node.company,item)
            sources.append(dict(section=item['section'],doctype=spec['doctype'],title=spec['title'],name=item['name'],
                scope=item['scope'],recorded_modified=item['modified'],changed=live['modified']!=item['modified']))
        chain.append(dict(name=node.name,revision=node.revision,status=node.status,payload_sha256=node.payload_digest,
            archived_at=str(node.completed_at or ''),sources=sources))
        node=frappe.get_doc(NOTE,node.related_note) if node.related_note else None
    value=dict(schema='rehab.case-summary.v1',output_mode=mode,prepared_at=str(now_datetime()),timezone=get_system_timezone(),
        prepared_by=frappe.session.user,notice=WARNING,official_emr_archived=False,ca_signature_verified=False,
        patient=dict(id=person.name,name=person.patient_name),company=doc.company,
        encounter=dict(key=doc.encounter_key,kind=selected['kind'] if selected else None,name=selected['name'] if selected else None,scope='encounter' if selected else 'patient'),
        summary=dict(id=doc.name,title=payload['title'],sections=payload['summary'],author=doc.author,
            revision=doc.revision,archived_at=str(doc.completed_at),payload_sha256=doc.payload_digest,
            payload_digest_algorithm='SHA-256 over UTF-8 canonical JSON',sealed_payload=payload,related_note=doc.related_note),
        lineage=chain)
    # This records preparation, never claims that a user actually printed or sent it.
    event(doc,'PrintPrepared' if mode=='print' else 'ExportPrepared')
    return value
