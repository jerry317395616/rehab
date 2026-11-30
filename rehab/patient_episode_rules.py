"""Identity rules for a rehabilitation process and its explicitly linked sources.

An episode groups care records; it does not authorize medical treatment or
change the lifecycle, signature, or clinical contents of any source document.
"""
import hashlib
import json
from datetime import date
from contextlib import contextmanager
from contextvars import ContextVar

EPISODE = 'Rehab Patient Episode'
LINK = 'Rehab Patient Episode Link'
EVENT = 'Rehab Patient Episode Event'
SOURCES = {
    'orders': 'Rehab Order',
    'assessments': 'Rehab Assessment Task',
    'followups': 'Rehab Followup Plan',
    'cases': 'Rehab Case Note',
}
_operation=ContextVar('rehab_patient_episode_operation',default=None)


@contextmanager
def episode_operation(action):
    token=_operation.set(action)
    try:yield
    finally:_operation.reset(token)


def operation():return _operation.get()


def identifier(value,label):
    if not isinstance(value,str) or not value or value != value.strip() or len(value)>140 or any(ord(c)<32 or ord(c)==127 for c in value):
        raise ValueError(label+'无效。')
    return value


def context(value):
    value=identifier(value,'就诊关联')
    prefix,separator,name=value.partition(':')
    if not separator or prefix not in ('ip','pe'):
        raise ValueError('请选择明确的住院记录或门诊接诊。')
    return dict(kind='Inpatient Record' if prefix=='ip' else 'Patient Encounter',name=identifier(name,'就诊编号'),key=value)


def source_identity(section,doc):
    """Return only identity and context, excluding all clinical content."""
    if section not in SOURCES:raise ValueError('不支持关联此类来源。')
    result=dict(section=section,doctype=SOURCES[section],name=identifier(doc.get('name'),'来源编号'),
                patient=identifier(doc.get('patient'),'患者'),company=identifier(doc.get('company'),'机构'))
    ip=(doc.get('inpatient_record') or '') if section in ('orders','assessments','followups') else ''
    pe=(doc.get('patient_encounter') or '') if section in ('orders','assessments') else ''
    verified=True
    if section in ('orders','assessments'):
        setting=doc.get('care_setting')
        if ip and pe:raise ValueError('来源同时关联门诊和住院，须先核对。')
        if ip and setting not in ('Inpatient','Bedside'):raise ValueError('来源住院关联与诊疗场景不一致。')
        if pe and setting!='Outpatient':raise ValueError('来源门诊关联与诊疗场景不一致。')
        if section=='orders':
            schema=doc.get('content_schema') or 'rehab-order-v1'
            from rehab.state import CONTENT_SCHEMAS,content_digest
            if schema not in CONTENT_SCHEMAS:raise ValueError('来源医嘱的签署版本无效。')
            cancelled_draft=(doc.get('status')=='Cancelled' and not any(doc.get(k) for k in
                ('order_digest','submitted_at','reviewed_by','reviewed_at','signature_verified','signature_provider','signature_reference','signed_by','signed_at')))
            if doc.get('status') not in (None,'','Draft') and not cancelled_draft and (not doc.get('order_digest') or content_digest(doc)!=doc.get('order_digest')):
                raise ValueError('来源医嘱与冻结内容不一致，请先核对。')
            if pe and schema!='rehab-order-v4':raise ValueError('历史签署版本未包含门诊关联，不能作为明确来源。')
            if ip and schema=='rehab-order-v1':raise ValueError('历史签署版本未包含住院关联，不能作为明确来源。')
        elif (ip or pe) and doc.get('context_schema')!='episode-time-v1':
            verified=False
    elif section=='cases':
        value=doc.get('encounter_key') or 'all'
        if value!='all':
            selected=context(value)
            ip=selected['name'] if selected['kind']=='Inpatient Record' else ''
            pe=selected['name'] if selected['kind']=='Patient Encounter' else ''
    elif section=='followups':
        pe=''
    if ip:identifier(ip,'住院编号')
    if pe:identifier(pe,'门诊编号')
    result['encounter_key']='ip:'+ip if ip else 'pe:'+pe if pe else ''
    result['context_verified']=verified
    return result


def compatibility(episode,source):
    if source['patient']!=episode['patient'] or source['company']!=episode['company']:
        raise ValueError('来源与康复诊疗过程的患者或机构不一致。')
    expected=context(episode['encounter_key'])['key']
    actual=source['encounter_key']
    if not actual:return 'NeedsReview'
    if actual!=expected:raise ValueError('来源与康复诊疗过程不是同一次就诊。')
    return 'Matched' if source['context_verified'] else 'NeedsReview'


def source_digest(source):
    return hashlib.sha256(json.dumps(source,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def active_key(source):
    """One active episode association per actual document, independently of display labels."""
    payload=[source['doctype'],source['name']]
    return hashlib.sha256(json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def order_closeable(order,completed,today):
    """An authorized order must no longer allow additional treatment."""
    if order.get('status') in ('Rejected','Cancelled'):return True
    if order.get('status')!='Authorized':return False
    try:
        current=date.fromisoformat(str(today))
        end_date=order.get('end_date')
        end=date.fromisoformat(str(end_date)) if end_date else None
        planned=int(order.get('sessions_planned') or 0)
    except (ValueError,TypeError,OverflowError):raise ValueError('医嘱有效期或计划次数无效，请先核对。') from None
    return bool((end and end<current) or (planned>0 and completed==planned))
