"""Explicit rehabilitation episode grouping; source clinical records stay unchanged."""
from rehab.function_access import business_whitelist, business_functions
import json
import frappe
from frappe.utils import now_datetime,nowdate
from rehab import patient_center_api as pc
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.permissions import is_manager
from rehab.protocol_api import actor_lock,checked,request_key,version
from rehab.protocol_permissions import fields_allowed
from rehab.screening_api import atomic
from rehab.scheduling_writes import controlled_write
from rehab.screening_rules import text
from rehab.patient_episode_rules import (EPISODE,LINK,EVENT,SOURCES,active_key,compatibility,
    context,episode_operation,identifier,order_closeable,source_digest,source_identity)

PUBLIC_EPISODE=('name','patient','company','encounter_key','title','predecessor','status','opened_by','opened_at','closed_by','closed_at','close_reason','modified','responsible_team','responsible_physician','starts_on','ends_on','indication')
PUBLIC_LINK=('name','episode','section','source_name','match_basis','status','evidence','created_by','created_at','reviewed_by','reviewed_at','review_note','withdrawn_by','withdrawn_at','withdraw_note','modified')
ROLES={'Rehab Physician','Rehab Clinical Reviewer'}
MAX=1000


def deny():frappe.throw('当前账号无权访问该康复诊疗过程或其来源。',frappe.PermissionError)
def manage():return bool(is_manager() or ROLES.intersection(business_functions()))
def require_manage():
    pc.access()
    if not manage():deny()
def save(doc,action):
    with episode_operation(action):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc
def public(doc,fields):return {key:doc.get(key) for key in fields}
def log(episode,action,link=None,reason=''):
    save(frappe.get_doc(dict(doctype=EVENT,episode=episode.name,episode_link=link.name if link else None,
        action=action,actor=frappe.session.user,event_time=now_datetime(),reason=reason,
        source_digest=link.source_digest if link else None)),'event')


def visit(person,key,company=None,native=False):
    key=checked(identifier,key,'就诊关联');reference=checked(context,key)
    messages=list(getattr(frappe.local,'message_log',[]) or [])
    try:_,selected=pc.encounter_context(person,key)
    except frappe.PermissionError:
        if native or reference['kind']!='Inpatient Record':raise
        frappe.local.message_log=messages
        # Only identifiers already present on the caller's readable assigned
        # order; read_episode still requires a current verified source link.
        from rehab.patient_schedule_context import projected_admission
        selected=projected_admission(person.name,key)
    if not selected or selected['key']!=key or (company and selected['company']!=company):deny()
    if native and not _visible_link(reference['kind'],reference['name']):deny()
    return selected


def locked_visit(person,key,company):
    selected=visit(person,key,company,native=True);ref=checked(context,key)
    rows=frappe.db.sql(f'select patient,company,docstatus from `tab{ref["kind"]}` where name=%s for update nowait',
        (ref['name'],),as_dict=True)
    if not rows or rows[0].patient!=person.name or rows[0].company!=company or rows[0].docstatus==2:
        frappe.throw('就诊来源已变化，请重新核对。')
    return selected


def read_episode(name,lock=False,*,booking_task=None):
    if booking_task is None:
        pc.access()
    else:
        # Private scheduling lookup only. Never grant access to the general patient centre.
        from rehab.treatment_workstation_api import access
        access(booking_task=booking_task)
    name=checked(identifier,name,'康复诊疗过程')
    try:doc=frappe.get_doc(EPISODE,name,for_update=lock)
    except frappe.DoesNotExistError:deny()
    if booking_task is not None:
        if (doc.patient,doc.company)!=(booking_task.patient,booking_task.company):deny()
        if not frappe.db.exists(LINK,dict(episode=doc.name,section='orders',source_name=booking_task.rehab_order,status='Active')):deny()
    person=pc.patient_doc(doc.patient)
    if not _visible_link('Company',doc.company):deny()
    selected=visit(person,doc.encounter_key,doc.company)
    # A projected visit grants access only through an active, verified source
    # that the current user can actually read.
    if selected.get('source_access') is False:
        names=frappe.get_all(LINK,filters={'episode':doc.name,'section':['in',['orders','assessments']],'status':'Active'},pluck='name',limit_page_length=MAX+1)
        if len(names)>MAX:frappe.throw('关联记录过多，请联系管理员核对。')
        verified=False
        for name in names:
            messages=list(getattr(frappe.local,'message_log',[]) or [])
            try:
                link=frappe.get_doc(LINK,name)
                identity=json.loads(link.source_json)
                if (link.patient!=doc.patient or link.company!=doc.company or link.source_name!=identity['name'] or
                    link.source_digest!=source_digest(identity) or link.active_key!=active_key(identity)):
                    continue
                if link.match_basis=='NeedsReview' and (not link.reviewed_by or link.reviewed_by==link.created_by):continue
                _,actual=source(link.section,link.source_name)
                if source_digest(actual)!=link.source_digest:continue
                if compatibility(public(doc,('patient','company','encounter_key')),actual)!=link.match_basis:continue
                verified=True;break
            except (frappe.PermissionError,frappe.ValidationError,frappe.DoesNotExistError,ValueError,KeyError,TypeError):
                continue
            finally:
                frappe.local.message_log=messages
        if not verified:deny()
    return doc,person,selected


def source(section,name,lock=False):
    section=checked(identifier,section,'来源类型');name=checked(identifier,name,'来源编号')
    if section not in SOURCES:frappe.throw('不支持此来源类型。')
    dt=SOURCES[section]
    if section=='cases':
        from rehab.case_note_api import read
        doc,_,_,_=read(name,lock=lock)
    elif section=='followups':
        from rehab.followup_api import read
        doc=read(dt,name,lock=lock)
    elif section=='assessments':
        from rehab.assessment_api import _read_task
        doc=_read_task(name,lock=lock)
    else:
        if not _visible_link(dt,name):deny()
        doc=frappe.get_doc(dt,name,for_update=lock)
        if not doc.has_permission('read'):deny()
    required={'patient','company'}
    if section=='orders':required.update(('care_setting','inpatient_record','patient_encounter','content_schema','order_digest','status'))
    if section=='assessments':required.update(('care_setting','inpatient_record','patient_encounter','context_schema'))
    if section=='followups':required.add('inpatient_record')
    if section!='cases' and not fields_allowed(dt,required):deny()
    return doc,checked(source_identity,section,doc)


def read_link(name,episode=None,lock=False,allow_stale=False,*,booking_task=None):
    name=checked(identifier,name,'来源关联')
    try:doc=frappe.get_doc(LINK,name,for_update=lock)
    except frappe.DoesNotExistError:deny()
    if episode:
        if doc.episode!=episode.name:deny()
        parent=episode
    else:parent,_,_=read_episode(doc.episode,booking_task=booking_task)
    if doc.status!='Active' and not manage():deny()
    try:original=json.loads(doc.source_json)
    except (ValueError,TypeError):deny()
    if (doc.patient!=parent.patient or doc.company!=parent.company or source_digest(original)!=doc.source_digest or
        original.get('name')!=doc.source_name or original.get('section')!=doc.section):deny()
    try:basis=compatibility(public(parent,('patient','company','encounter_key')),original)
    except (ValueError,KeyError,TypeError):deny()
    if basis!=doc.match_basis or (doc.active_key or None)!=(active_key(original) if doc.status=='Active' else None):deny()
    if doc.status=='Active' and basis=='NeedsReview' and (not doc.reviewed_by or doc.reviewed_by==doc.created_by):deny()
    messages=list(getattr(frappe.local,'message_log',[]) or [])
    try:
        _,current=source(doc.section,doc.source_name)
        same=source_digest(current)==doc.source_digest
    except frappe.ValidationError:
        if not allow_stale:raise
        frappe.local.message_log=messages
        same=False
    if not same and not allow_stale:frappe.throw('来源身份或就诊关联已变化，请重新核对。')
    return doc,parent,same


def selected_sources(name,patient,encounter='all'):
    """Only visible, active and still-consistent explicit associations."""
    doc,person,selected=read_episode(name)
    if person.name!=patient or (encounter not in ('all','current',doc.encounter_key)):
        frappe.throw('所选诊疗过程与当前患者或就诊不一致。',frappe.PermissionError)
    names=frappe.get_all(LINK,filters={'episode':doc.name,'status':'Active'},pluck='name',limit_page_length=MAX+1)
    if len(names)>MAX:frappe.throw('来源关联过多，请联系管理员核对。')
    result={section:[] for section in SOURCES}
    for name in names:
        messages=list(getattr(frappe.local,'message_log',[]) or [])
        try:
            link,_,current=read_link(name,doc,allow_stale=True)
            if current:result[link.section].append(link.source_name)
        except frappe.PermissionError:continue
        finally:frappe.local.message_log=messages
    return dict(episode=public(doc,PUBLIC_EPISODE),selected=selected,sources=result)


def clinical_overview(episode):
    """Use the latest readable, archived summary already linked to this process."""
    from rehab.case_note_api import read
    summaries=[]
    for name in episode['sources']['cases']:
        messages=list(getattr(frappe.local,'message_log',[]) or [])
        try:
            doc,_,_,payload=read(name)
            if doc.kind=='Summary' and doc.status=='Archived':
                summaries.append((str(doc.completed_at or doc.modified),doc.name,payload))
        except (frappe.PermissionError,frappe.ValidationError,frappe.DoesNotExistError):continue
        finally:frappe.local.message_log=messages
    if not summaries:return None
    at,name,payload=max(summaries,key=lambda item:(item[0],item[1]))
    return dict(name=name,title=payload['title'],at=at,goals=payload['summary']['goals'],outcome=payload['summary']['outcome'])


@business_whitelist(methods=['POST'])
def list_episodes(patient,encounter='all'):
    pc.access();person=pc.patient_doc(patient)
    filters={'patient':person.name}
    if encounter!='all':visit(person,encounter);filters['encounter_key']=encounter
    names=frappe.get_all(EPISODE,filters=filters,pluck='name',order_by='opened_at desc,name desc',limit_page_length=MAX+1)
    if len(names)>MAX:frappe.throw('诊疗过程过多，请选择具体就诊范围。')
    result=[]
    for name in names:
        messages=list(getattr(frappe.local,'message_log',[]) or [])
        try:doc,_,_=read_episode(name);result.append(public(doc,PUBLIC_EPISODE))
        except frappe.PermissionError:
            frappe.local.message_log=messages;continue
    return dict(episodes=result,can_manage=manage())


@business_whitelist(methods=['POST'])
def get_episode(name):
    doc,_,selected=read_episode(name)
    names=frappe.get_all(LINK,filters={'episode':doc.name},pluck='name',order_by='created_at desc,name desc',limit_page_length=MAX+1)
    if len(names)>MAX:frappe.throw('来源关联过多，请联系管理员核对。')
    links=[]
    for name in names:
        messages=list(getattr(frappe.local,'message_log',[]) or [])
        try:
            item,_,current=read_link(name,doc,allow_stale=True)
            fields=PUBLIC_LINK if manage() else tuple(x for x in PUBLIC_LINK if x not in ('evidence','review_note','withdraw_note'))
            title=None
            if current:
                actual,_=source(item.section,item.source_name)
                if item.section=='cases':title='病例沟通' if actual.get('kind')=='Discussion' else '康复小结'
                else:title=actual.get('therapy_type') or actual.get('template_name_snapshot') or actual.get('assessment_template') or actual.get('title')
            links.append({**public(item,fields),'source_current':current,'source_title':title})
        except frappe.PermissionError:
            frappe.local.message_log=messages;continue
    reference=checked(context,doc.encounter_key)
    return dict(episode=public(doc,PUBLIC_EPISODE),links=links,
        can_manage=bool(manage() and _visible_link(reference['kind'],reference['name'])))


@business_whitelist(methods=['POST'])
def get_history(name):
    parent,_,_=read_episode(name)
    events=frappe.get_all(EVENT,filters={'episode':parent.name},fields=['name','episode_link','action','actor','event_time','reason'],
        order_by='event_time desc,name desc',limit_page_length=MAX+1)
    if len(events)>MAX:frappe.throw('过程操作记录过多，请联系管理员核对。')
    rows=[]
    for event in events:
        if event.episode_link:
            messages=list(getattr(frappe.local,'message_log',[]) or [])
            try:read_link(event.episode_link,parent,allow_stale=True)
            except frappe.PermissionError:
                frappe.local.message_log=messages;continue
        rows.append(dict(action=event.action,actor=event.actor,event_time=str(event.event_time),reason=event.reason if manage() else None))
    return dict(rows=rows)


@business_whitelist(methods=['POST'])
def list_candidates(episode,section,scope='visit',page=1):
    require_manage();parent,person,selected=read_episode(episode)
    visit(person,parent.encounter_key,parent.company,native=True)
    if section not in SOURCES or scope not in ('visit','patient'):frappe.throw('来源查询范围无效。')
    page=pc._page(page)
    rows=[]
    if section=='cases':
        filters={'patient':person.name,'company':parent.company}
        if scope=='visit':filters['encounter_key']=parent.encounter_key
        names=frappe.get_all(SOURCES[section],filters=filters,pluck='name',order_by='modified desc,name desc',limit_page_length=MAX+1)
        if len(names)>MAX:frappe.throw('来源记录过多，请选择本次就诊范围。')
    else:
        selected=selected if scope=='visit' else None
        candidates,available=pc.rows_for(person,selected,section,limit=MAX+1,view=True)
        if not available:return dict(rows=[],page=page,has_more=False,available=False)
        if len(candidates)>MAX:frappe.throw('来源记录过多，请选择本次就诊范围。')
        names=[row.name for row in candidates]
    for name in names:
        messages=list(getattr(frappe.local,'message_log',[]) or [])
        try:
            doc,identity=source(section,name)
            basis=compatibility(public(parent,('patient','company','encounter_key')),identity)
            if section=='cases':title='病例沟通' if doc.get('kind')=='Discussion' else '康复小结'
            else:title=doc.get('therapy_type') or doc.get('template_name_snapshot') or doc.get('assessment_template') or doc.get('title') or pc.SPECS[section][1]
            rows.append(dict(name=doc.name,title=title,status=doc.get('status'),basis=basis,modified=str(doc.modified)))
        except (frappe.PermissionError,frappe.ValidationError,frappe.DoesNotExistError,ValueError,KeyError,TypeError):
            continue
        finally:frappe.local.message_log=messages
    return dict(rows=rows[(page-1)*pc.PAGE_SIZE:page*pc.PAGE_SIZE],page=page,has_more=len(rows)>page*pc.PAGE_SIZE,available=True)


@business_whitelist(methods=['POST'])
@controlled_write
@atomic
def create_episode(patient,encounter_key,title,request_id,predecessor=None,responsible_team=None,responsible_physician=None,starts_on=None,ends_on=None,indication=None):
    require_manage();person=pc.patient_doc(patient);title=checked(text,title,'诊疗过程名称',140)
    selected=visit(person,encounter_key,native=True)
    planning={}
    if any((responsible_team,responsible_physician,starts_on,ends_on,indication)):
        from frappe.utils import getdate
        if selected['kind']=='Inpatient Record' and selected.get('status') not in ('Admitted','Discharge Scheduled'):frappe.throw('已出院就诊只能查阅历史，不能建立新的在治疗程。')
        if not all((responsible_team,responsible_physician,starts_on,ends_on,indication)):frappe.throw('请完整填写责任团队、负责医师、计划起止及康复指征。')
        responsible_team=checked(identifier,responsible_team,'责任团队');responsible_physician=checked(identifier,responsible_physician,'负责医师')
        if not _visible_link('Rehab Therapy Team',responsible_team):deny()
        team=frappe.get_doc('Rehab Therapy Team',responsible_team)
        if not team.enabled or team.company!=selected['company']:frappe.throw('责任团队须启用并属于本次就诊机构。')
        from rehab.referral_api import enabled,clinical_physician
        if not enabled(responsible_physician) or not clinical_physician(responsible_physician) or not _visible_link('Patient',person.name,responsible_physician) or not _visible_link('Company',selected['company'],responsible_physician):deny()
        start,end=getdate(starts_on),getdate(ends_on)
        if end<start:frappe.throw('计划结束日期不得早于开始日期。')
        planning=dict(responsible_team=responsible_team,responsible_physician=responsible_physician,starts_on=start,ends_on=end,indication=checked(text,indication,'康复指征',2000))
    if not _visible_link('Company',selected['company']):deny()
    actor_lock();frappe.db.sql('select name from tabPatient where name=%s for update nowait',(person.name,))
    locked_visit(person,encounter_key,selected['company'])
    if predecessor:
        previous,_,_=read_episode(predecessor,lock=True)
        if previous.patient!=person.name or previous.company!=selected['company'] or previous.status!='Closed':
            frappe.throw('延续的原诊疗过程须属于同一患者及机构，且已经结束。')
    key=request_key('patient_episode_create',request_id)
    payload=digest([person.name,selected['company'],encounter_key,title,predecessor or None])
    if planning:payload=digest([payload,{k:str(v) for k,v in planning.items()}])
    existing=frappe.db.get_value(EPISODE,{'request_key':key},['name','request_digest'],as_dict=True)
    if existing:
        if existing.request_digest!=payload:frappe.throw('请求编号已用于不同的诊疗过程。')
        doc,_,_=read_episode(existing.name);return dict(episode=public(doc,PUBLIC_EPISODE),reused=True)
    if planning and frappe.db.exists(EPISODE,{'patient':person.name,'company':selected['company'],'encounter_key':encounter_key,'status':'Active'}):
        frappe.throw('本次就诊已有未结束康复疗程，请先核对原疗程，不能重复建立。')
    doc=save(frappe.get_doc(dict(doctype=EPISODE,patient=person.name,company=selected['company'],encounter_key=encounter_key,
        title=title,predecessor=predecessor or None,status='Active',opened_by=frappe.session.user,opened_at=now_datetime(),
        request_key=key,request_digest=payload,**planning)),'episode_create')
    log(doc,'Opened')
    return dict(episode=public(doc,PUBLIC_EPISODE),reused=False)


@business_whitelist(methods=['POST'])
@controlled_write
@atomic
def add_source(episode,section,source_name,request_id,evidence='',confirmed=False):
    require_manage();actor_lock();initial,_,_=read_episode(episode)
    frappe.db.sql('select name from tabPatient where name=%s for update nowait',(initial.patient,))
    parent,person,_=read_episode(episode,lock=True)
    if parent.status!='Active':frappe.throw('已结束的诊疗过程不能新增来源。')
    locked_visit(person,parent.encounter_key,parent.company)
    evidence=checked(text,evidence or '','核对依据',2000,True)
    if confirmed not in (True,1,'1'):frappe.throw('请先确认患者、就诊和来源记录。')
    if section not in SOURCES:frappe.throw('不支持此来源类型。')
    _,identity=source(section,source_name)
    _,identity=source(section,source_name,lock=True)
    basis=checked(compatibility,public(parent,('patient','company','encounter_key')),identity)
    if basis=='NeedsReview' and not evidence:frappe.throw('未明确关联就诊的历史来源须填写实际核对依据。')
    key=request_key('patient_episode_source',request_id);payload=digest([parent.name,identity,evidence])
    existing=frappe.db.get_value(LINK,{'request_key':key},['name','request_digest'],as_dict=True)
    if existing:
        if existing.request_digest!=payload:frappe.throw('请求编号已用于不同来源。')
        doc,_,_=read_link(existing.name,parent);return dict(link=public(doc,PUBLIC_LINK),reused=True)
    unique=active_key(identity) if basis=='Matched' else None
    if unique and frappe.db.exists(LINK,{'active_key':unique}):frappe.throw('该来源已有有效的康复诊疗过程关联。')
    now=now_datetime();doc=save(frappe.get_doc(dict(doctype=LINK,episode=parent.name,patient=parent.patient,company=parent.company,
        section=section,source_name=source_name,match_basis=basis,status='Active' if unique else 'Pending',evidence=evidence,
        created_by=frappe.session.user,created_at=now,reviewed_by=frappe.session.user if unique else None,reviewed_at=now if unique else None,
        source_json=json.dumps(identity,ensure_ascii=False,sort_keys=True,separators=(',',':')),source_digest=source_digest(identity),
        active_key=unique,request_key=key,request_digest=payload)),'link_create')
    log(parent,'SourceLinked' if unique else 'SourceReviewRequested',doc,evidence)
    return dict(link=public(doc,PUBLIC_LINK),reused=False)


@business_whitelist(methods=['POST'])
@controlled_write
@atomic
def review_source(name,expected_modified,decision,note,confirmed=False):
    require_manage();actor_lock();initial,parent,_=read_link(name,allow_stale=True)
    frappe.db.sql('select name from tabPatient where name=%s for update nowait',(parent.patient,))
    parent,person,_=read_episode(parent.name,lock=True)
    doc,_,current=read_link(initial.name,parent,lock=True,allow_stale=True)
    checked(version,doc,expected_modified)
    note=checked(text,note,'复核说明',2000)
    locked_visit(person,parent.encounter_key,parent.company)
    if parent.status!='Active' or doc.status!='Pending' or doc.created_by==frappe.session.user:
        frappe.throw('须由另一位临床人员复核进行中诊疗过程的待核对来源。')
    if decision not in ('approve','reject'):frappe.throw('复核结果无效。')
    if decision=='approve':
        if confirmed not in (True,1,'1'):frappe.throw('请确认已独立核对患者、就诊及来源依据。')
        if not current:frappe.throw('来源身份已变化，请撤销后重新登记。')
        _,identity=source(doc.section,doc.source_name,lock=True)
        if source_digest(identity)!=doc.source_digest:frappe.throw('来源身份已变化，请撤销后重新登记。')
        checked(compatibility,public(parent,('patient','company','encounter_key')),identity)
        unique=active_key(identity)
        if frappe.db.exists(LINK,{'active_key':unique}):frappe.throw('该来源已有有效的康复诊疗过程关联。')
        doc.status='Active';doc.active_key=unique
    else:doc.status='Rejected';doc.active_key=None
    doc.reviewed_by=frappe.session.user;doc.reviewed_at=now_datetime();doc.review_note=note
    save(doc,'link_review');log(parent,'SourceReviewed' if decision=='approve' else 'SourceRejected',doc,note)
    return dict(link=public(doc,PUBLIC_LINK))


@business_whitelist(methods=['POST'])
@controlled_write
@atomic
def withdraw_source(name,expected_modified,reason):
    require_manage();actor_lock();initial,parent,_=read_link(name,allow_stale=True)
    frappe.db.sql('select name from tabPatient where name=%s for update nowait',(parent.patient,))
    parent,person,_=read_episode(parent.name,lock=True)
    doc,_,_=read_link(initial.name,parent,lock=True,allow_stale=True)
    checked(version,doc,expected_modified);reason=checked(text,reason,'撤销原因',2000)
    locked_visit(person,parent.encounter_key,parent.company)
    if doc.status not in ('Pending','Active'):frappe.throw('该来源关联已经关闭。')
    doc.update(dict(status='Withdrawn',withdrawn_by=frappe.session.user,withdrawn_at=now_datetime(),withdraw_note=reason,active_key=None))
    save(doc,'link_withdraw');log(parent,'SourceWithdrawn',doc,reason)
    return dict(link=public(doc,PUBLIC_LINK))


@business_whitelist(methods=['POST'])
@controlled_write
@atomic
def close_episode(name,expected_modified,reason,confirmed=False):
    """Close grouping only after linked clinical orders are independently closed."""
    require_manage();actor_lock();initial,_,_=read_episode(name)
    frappe.db.sql('select name from tabPatient where name=%s for update nowait',(initial.patient,))
    doc,person,_=read_episode(name,lock=True);checked(version,doc,expected_modified)
    locked_visit(person,doc.encounter_key,doc.company)
    reason=checked(text,reason,'结束原因',2000)
    if doc.status!='Active':frappe.throw('该康复诊疗过程已经结束。')
    if confirmed not in (True,1,'1'):frappe.throw('请确认已核对关联医嘱、治疗任务及结案资料。')
    names=frappe.get_all(LINK,filters={'episode':doc.name,'status':['in',['Pending','Active']]},
        pluck='name',order_by='name',limit_page_length=MAX+1)
    if len(names)>MAX:frappe.throw('来源关联过多，请先核对。')
    links=[]
    for link_name in names:
        link,_,current=read_link(link_name,doc,lock=True,allow_stale=True)
        if link.status=='Pending':frappe.throw('仍有待复核的历史来源，请先处理。')
        if not current:frappe.throw('关联来源身份已变化，请先核对。')
        links.append(link)
    # Hold every actual source through the transaction. In particular an order
    # cannot be reopened or a final summary changed between checks and close.
    for link in sorted(links,key=lambda item:(SOURCES[item.section],item.source_name)):
        _,identity=source(link.section,link.source_name,lock=True)
        if source_digest(identity)!=link.source_digest:frappe.throw('关联来源身份已变化，请先核对。')
    orders=sorted(link.source_name for link in links if link.section=='orders')
    final_assessment=False;summary=False;has_treatment=False
    for link in links:
        if link.section not in ('assessments','cases'):continue
        source_doc,_=source(link.section,link.source_name)
        if link.section=='assessments' and source_doc.status=='Completed' and source_doc.docstatus==1 and source_doc.stage=='Final':
            from rehab.clinical_v8_reports import marker
            if marker(source_doc.name,lock=True)['status']=='Current':final_assessment=True
        if link.section=='cases' and source_doc.kind=='Summary' and source_doc.status=='Archived':summary=True
    for order_name in orders:
        if not frappe.db.sql('select name from `tabRehab Order` where name=%s for update nowait',(order_name,)):deny()
        order,_=source('orders',order_name)
        from rehab.treatment_hold_api import active_for
        if any(item.status=='Active' for item in active_for(order,lock=True)):
            frappe.throw('关联治疗仍有未解除的暂停，请先按实际情况处理。')
        if frappe.db.exists('Rehab Treatment Task',{'rehab_order':order_name,'status':['in',['Scheduled','Accepted']]}):
            frappe.throw('仍有未完成的关联治疗任务，请先处理。')
        if frappe.db.exists('Rehab Nursing Task',{'rehab_order':order_name,'status':['in',['Assigned','Verified','Mismatch']]}):
            frappe.throw('仍有未完成的关联护理任务，请先处理。')
        completed=frappe.get_all('Rehab Treatment Task',filters={'rehab_order':order_name,'status':'Completed'},
            fields=['name','therapy_session','patient','company','therapy_type'],limit_page_length=10001)
        if len(completed)>10000:frappe.throw('治疗记录过多，请先核对。')
        for task in completed:
            session=frappe.db.get_value('Therapy Session',task.therapy_session,
                ['docstatus','patient','company','therapy_type','rehab_order','rehab_treatment_task'],as_dict=True) if task.therapy_session else None
            if (not session or session.docstatus!=1 or session.patient!=task.patient or session.company!=task.company or
                session.therapy_type!=task.therapy_type or session.rehab_order!=order_name or
                (order.get('content_schema') in ('rehab-order-v3','rehab-order-v4') and session.rehab_treatment_task!=task.name)):
                frappe.throw('已完成治疗任务与提交的治疗记录不一致，请先核对。')
        has_treatment=has_treatment or bool(completed)
        from rehab.treatment_hold_api import order_stopped
        if not checked(order_closeable,order,len(completed),nowdate()) and not order_stopped(order,lock=True):
            frappe.throw('关联医嘱仍可继续治疗；请先按医嘱流程处理，或在已完成全部计划次数后结束。')
    for link in links:
        if link.section=='assessments':
            assessment,_=source('assessments',link.source_name)
            if assessment.status in ('Assigned','In Progress'):frappe.throw('仍有未完成的关联评估任务，请先处理。')
    if has_treatment and not (final_assessment and summary):
        frappe.throw('已有完成的治疗，结束前须关联现行的已归档末期评估和康复小结。')
    doc.update(dict(status='Closed',closed_by=frappe.session.user,closed_at=now_datetime(),close_reason=reason))
    save(doc,'episode_close');log(doc,'Closed',reason=reason)
    return dict(episode=public(doc,PUBLIC_EPISODE))
