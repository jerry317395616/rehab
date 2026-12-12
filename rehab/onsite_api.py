"""Append-only onsite checks. These APIs never start, complete or charge treatment."""
from rehab.function_access import business_whitelist, business_functions
from datetime import timedelta
import hmac
import frappe
from frappe.utils import now_datetime, get_datetime
from frappe.rate_limiter import rate_limit
from rehab import patient_center_api as pc, scheduling_api as scheduling
from rehab import treatment_workstation_api as workstation
from rehab.onsite_rules import CHECK, SCHEMA, canonical, digest, fresh, identity_matches, operation, risk_ack
from rehab.screening_api import atomic
from rehab.scheduling_writes import controlled_write
from rehab.protocol_api import request_key

PUBLIC=('name','kind','method','checked_at','expires_at','parent_check','actor','note')


def _scope(name,episode,expected_modified=None,lock=False,*,booking_task=None):
    if booking_task is not None and booking_task.name!=name:
        scheduling._deny()
    workstation.access(booking_task=booking_task)
    if lock:task,order=scheduling._locked_task(name,expected_modified)
    else:
        task=scheduling._read(name);order=workstation.care_order(task)
    if not order:frappe.throw('医嘱来源不可完整读取。',frappe.PermissionError)
    from rehab import patient_episode_api as episodes
    from rehab.treatment_hold_rules import order_encounter
    episode=workstation.text(episode,'康复疗程')
    if not episode:frappe.throw('请先选择明确关联的康复疗程。')
    parent,person,_=episodes.read_episode(episode,lock=lock,booking_task=booking_task)
    encounter=order_encounter(order)
    if (not encounter or parent.patient!=task.patient or parent.company!=task.company or
        parent.encounter_key!=encounter):frappe.throw('患者、就诊、疗程与任务不一致。',frappe.PermissionError)
    links=[r.name for r in frappe.db.sql(f"select name from `tab{episodes.LINK}` where episode=%s and section='orders' and source_name=%s and status='Active' limit 2"+(' for update' if lock else ''),
        (episode,order.name),as_dict=True)]
    if len(links)!=1:frappe.throw('本次任务缺少唯一有效的疗程医嘱关联。')
    link,_,current=episodes.read_link(links[0],parent,lock=lock)
    if not current:frappe.throw('疗程医嘱关联已变化，请重新核对。')
    if not pc.allowed('Patient',{'patient_name'}):frappe.throw('患者身份字段未获授权。',frappe.PermissionError)
    snapshot=dict(schema=SCHEMA,task={k:task.get(k) for k in ('name','patient','company','rehab_order','modified',
        'assigned_to','accepted_at','status','starts_at','ends_at','room','equipment','equipment_asset')},
        order={k:order.get(k) for k in ('name','modified','order_digest','content_schema','status')},
        patient=dict(name=person.name,modified=person.modified,patient_name=person.patient_name),
        encounter=encounter,episode=dict(name=parent.name,status=parent.status,modified=parent.modified),
        link=dict(name=link.name,modified=link.modified,source_digest=link.source_digest))
    # Hash authoritative visit changes; never expose hidden native admission facts.
    from rehab.patient_episode_rules import context
    ref=context(encounter)
    source=frappe.get_doc(ref['kind'],ref['name'],for_update=lock)
    if source.patient!=task.patient or source.company!=task.company or source.docstatus==2:
        frappe.throw('本次就诊来源已变化，请重新核对。')
    snapshot['visit_stamp']=digest({k:source.get(k) for k in ('name','patient','company','modified','docstatus','status')})
    return task,order,parent,snapshot


def _own(task,parent):
    if task.assigned_to!=frappe.session.user or 'Rehab Therapist' not in business_functions():
        frappe.throw('仅本任务当前责任治疗师可登记现场核验。',frappe.PermissionError)
    if task.status!='Accepted':frappe.throw('请先领取本次治疗任务。')
    if parent.status!='Active':frappe.throw('本次康复疗程已结束，仅可查询历史核验。')


def _clinical(task,order):
    from rehab.eligibility import assert_authorized_order
    assert_authorized_order(order.name,patient=task.patient,therapy_type=task.therapy_type,company=task.company)
    from rehab.treatment_hold_api import assert_allowed,assert_replanned
    assert_allowed(order,task.assigned_to,task.name);assert_replanned(order,task)
    from rehab.appointment_link import validate_task
    validate_task(task,True)
    from rehab.nursing_api import assert_ready
    assert_ready(task.name)
    from rehab.equipment_availability import assert_task_equipment
    assert_task_equipment(task)
    scheduling._therapist(task.assigned_to,order)


def _risk(task,order):
    if not pc.allowed('Rehab Order',{'prescription_json','content_schema','order_digest'}):
        frappe.throw('未获授权读取本次医嘱风险依据。',frappe.PermissionError)
    from rehab.prescription_policy import rules
    value=rules(order)
    if not value:frappe.throw('本次医嘱缺少冻结的结构化风险依据，请交医师复核。')
    result=dict(value['risk'])
    from rehab.specialty_v14_cga import current_risks
    from rehab.treatment_hold_rules import order_encounter
    cga = current_risks(task.patient, order_encounter(order), order.company)
    if cga:
        result['checks'] = [*result['checks'], *cga]
        if any(item['result'] == 'Contraindicated' for item in cga):
            result['disposition'] = 'Do Not Treat'
        elif result['disposition'] == 'Clear' and any(item['result'] == 'Precaution' for item in cga):
            result['disposition'] = 'Precautions'
    meta=frappe.get_meta('Patient')
    if meta.has_field('allergies'):
        if not pc.allowed('Patient',{'allergies'}):frappe.throw('过敏信息未获授权，不能认定现场风险已核清。',frappe.PermissionError)
        result['allergies']=pc.patient_doc(task.patient).get('allergies') or '来源未记录过敏信息，仍须现场核实'
    else:result['allergies']='当前患者来源未提供结构化过敏字段，须现场核实'
    return result


def _public(doc):
    result={k:doc.get(k) for k in PUBLIC};result['actor_name']=workstation.staff_name(doc.actor)
    return result


def _latest(task,episode,actor,kinds,lock=False):
    # Current reads after the task lock must see a just-committed mismatch,
    # including under MariaDB repeatable-read isolation.
    rows=frappe.db.sql(f'select name from `tab{CHECK}` where treatment_task=%s and episode=%s and actor=%s and kind in %s order by creation desc,name desc limit 1'+(' for update' if lock else ''),
        (task.name,episode,actor,tuple(kinds)),as_dict=True)
    return frappe.get_doc(CHECK,rows[0].name,for_update=lock) if rows else None


def _identity(task,parent,snapshot,name='',lock=False):
    latest=_latest(task,parent.name,frappe.session.user,['Identity','Mismatch'],lock)
    if (not latest or (name and latest.name!=name) or not fresh(latest,snapshot,frappe.session.user,now_datetime(),'Identity')):
        frappe.throw('本次身份核验缺失、已失效或存在后续不一致记录，请重新核验。')
    return latest


def _previous(key,payload,task,episode,lock=False):
    rows=frappe.db.sql(f'select name from `tab{CHECK}` where request_key=%s limit 1'+(' for update' if lock else ''),(key,),as_dict=True)
    if not rows:return None
    doc=frappe.get_doc(CHECK,rows[0].name,for_update=lock)
    if doc.request_digest!=payload or doc.treatment_task!=task or doc.episode!=episode or doc.actor!=frappe.session.user:
        frappe.throw('请求编号已用于其他核验，请核对原保存结果。')
    return doc


def _save(task,parent,snapshot,kind,method,note,key,payload,inputs=None,parent_check=None):
    now=now_datetime()
    doc=frappe.get_doc(dict(doctype=CHECK,treatment_task=task.name,patient=task.patient,company=task.company,
        rehab_order=task.rehab_order,encounter_key=snapshot['encounter'],episode=parent.name,actor=frappe.session.user,
        kind=kind,method=method,checked_at=now,expires_at=now+timedelta(minutes=15),parent_check=parent_check,
        context_digest=digest(snapshot),snapshot_json=canonical(dict(context=snapshot,evidence=
            dict(face_to_face_confirmed=True) if kind=='Identity' else
            dict(confirmed_keys=[r['key'] for r in snapshot['risk']['checks']],onsite_clear=True) if kind=='Risk' else
            dict(blocked=True))),note=note,
        input_digest=digest(inputs) if inputs is not None else None,request_key=key,request_digest=payload))
    with operation('check'):doc.insert(ignore_permissions=True)
    return dict(check=_public(doc),matched=kind!='Mismatch',treatment_started=False,billing_created=False)


def _code_matches(value,task):
    """A task label is insufficient. Validate a current hospital-signed patient code."""
    from rehab.patient_service_rules import parse_code,code_hash,CODE
    from rehab.patient_service_sources import staff_grant,check_code_source
    from rehab.patient_visit_api import code_value
    from rehab.patient_portal_api import live
    try:value=parse_code(value)
    except ValueError:return False
    name=frappe.db.get_value(CODE,{'token_hash':code_hash(value)},'name')
    if not name:return False
    doc=frappe.get_doc(CODE,name,for_update=True)
    if doc.treatment_task!=task.name or doc.patient!=task.patient or doc.company!=task.company:return False
    if doc.status!='Issued' or get_datetime(doc.expires_at)<=now_datetime():return False
    grant=staff_grant(doc.access,lock=True);live(grant,True,True)
    check_code_source(doc,grant,lock=True)
    return hmac.compare_digest(value,code_value(doc))


@business_whitelist(methods=['POST'])
def get_state(name,episode):
    task,order,parent,snapshot=_scope(name,episode)
    names=frappe.get_all(CHECK,filters=dict(treatment_task=task.name,episode=parent.name),pluck='name',
        order_by='creation desc,name desc',limit_page_length=20)
    result=dict(history=[_public(frappe.get_doc(CHECK,n)) for n in names],can_verify=False,clinical_ready=False,identity=None,risk=None,
        risk_check=None,reason='',server_now=str(now_datetime()),note='现场核验独立保存；不代表治疗已开始、签署或产生费用。')
    messages=list(getattr(frappe.local,'message_log',[]) or [])
    try:
        _own(task,parent);result['can_verify']=True
        _clinical(task,order)
        result['clinical_ready']=True
        identity=_identity(task,parent,snapshot);result['identity']=_public(identity)
        risk=_risk(task,order);result['risk']=risk
        check=_latest(task,parent.name,frappe.session.user,['Risk'])
        risk_snapshot=dict(snapshot,risk=risk)
        if check and check.parent_check==identity.name and fresh(check,risk_snapshot,frappe.session.user,now_datetime(),'Risk'):
            result['risk_check']=_public(check)
    except (frappe.PermissionError,frappe.ValidationError) as error:result['reason']=str(error)
    finally:frappe.local.message_log=messages
    return result


@business_whitelist(methods=['POST'])
@rate_limit(limit=20,seconds=60,user_based=True,ip_based=False)
@atomic
@controlled_write
def verify_identity(name,episode,expected_modified,method,request_id,patient_id='',patient_name='',encounter='',task_id='',episode_id='',code='',face_confirmed=0,note=''):
    # Read authorization before request recovery; successful retries return the
    # original fact even if its preflight has since expired, without creating one.
    workstation.access();original=scheduling._read(name)
    key=request_key('onsite-identity',request_id)
    inputs=dict(patient=patient_id,name=patient_name,encounter=encounter,task=task_id,episode=episode_id,code=code)
    if method not in ('Manual','Code','Mismatch') or len(canonical(inputs))>2500:frappe.throw('现场核验方式或输入无效。')
    note=workstation.text(note,'核验说明',1000)
    payload=digest([name,episode,method,inputs,face_confirmed,note])
    previous=_previous(key,payload,name,episode)
    if previous:
        _scope(name,episode)
        return dict(check=_public(previous),matched=previous.kind=='Identity',treatment_started=False,billing_created=False)
    task,order,parent,snapshot=_scope(name,episode,expected_modified,True);_own(task,parent)
    previous=_previous(key,payload,name,episode,True)
    if previous:return dict(check=_public(previous),matched=previous.kind=='Identity',treatment_started=False,billing_created=False)
    if method=='Manual' and not note:frappe.throw('人工核验须记录实际核验依据，请勿填写他人资料。')
    expected=dict(patient=task.patient,encounter=snapshot['encounter'],task=task.name,episode=parent.name)
    messages=list(getattr(frappe.local,'message_log',[]) or [])
    try:
        matched=(identity_matches(expected,patient_id,encounter,task_id,episode_id) and
            patient_name==snapshot['patient']['patient_name']) if method=='Manual' else _code_matches(code,task) if method=='Code' else False
    except (frappe.PermissionError,frappe.ValidationError):matched=False
    finally:frappe.local.message_log=messages
    if not matched:
        # The entered values are never persisted in plain text, nor is any
        # other patient loaded or identified in the response.
        return _save(task,parent,snapshot,'Mismatch',method,'现场核验不一致或码无效，已阻断并要求重新核验。',key,payload,inputs)
    if face_confirmed not in (1,'1',True):frappe.throw('请当面核实患者身份及本次项目后再确认。')
    _clinical(task,order)
    return _save(task,parent,snapshot,'Identity',method,note,key,payload,inputs)


@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def confirm_risk(name,episode,expected_modified,identity_check,keys,onsite_clear,request_id):
    workstation.access();scheduling._read(name)
    if isinstance(keys,str):keys=frappe.parse_json(keys)
    key=request_key('onsite-risk',request_id);payload=digest([name,episode,identity_check,keys,onsite_clear])
    previous=_previous(key,payload,name,episode)
    if previous:
        _scope(name,episode)
        return dict(check=_public(previous),matched=True,treatment_started=False,billing_created=False)
    task,order,parent,snapshot=_scope(name,episode,expected_modified,True);_own(task,parent)
    previous=_previous(key,payload,name,episode,True)
    if previous:return dict(check=_public(previous),matched=True,treatment_started=False,billing_created=False)
    _clinical(task,order)
    identity=_identity(task,parent,snapshot,identity_check,True);risk=_risk(task,order)
    try:risk_ack(risk,keys,onsite_clear)
    except ValueError as error:frappe.throw(str(error))
    return _save(task,parent,dict(snapshot,risk=risk),'Risk','Checklist','已逐项核对当前风险与注意事项，并确认现场无新增未处理风险。',
        key,payload,parent_check=identity.name)
