"""Authenticated append-only provider inbox and recipient/source-scoped projections."""
import time,uuid
from datetime import datetime,timezone
from urllib.parse import parse_qs
from zoneinfo import ZoneInfo
from xml.etree.ElementTree import ParseError
import frappe
from frappe.config import get_site_config
from frappe.model.document import Document
from frappe.utils import now_datetime,get_system_timezone
from werkzeug.wrappers import Response
from rehab import wechat_receipt_rules as R
from rehab.assessment_rules import digest
from rehab.alert_delivery_rules import operation,delivery_operation
from rehab.alert_delivery_models import DELIVERY
from rehab.wecom_rules import ConfigurationError

ENDPOINT='/api/method/rehab.wechat_receipts.receive'
QUERY_FIELDS={'signature','timestamp','nonce','echostr','msg_signature','encrypt_type'}


class ReceiptDocument(Document):
    def guard(self):
        if self.docstatus or operation()!='provider_receive':frappe.throw('平台回报只能通过验签接收入口追加。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard

    def validate(self):
        self.guard()
        if self.get_doc_before_save():frappe.throw('平台回报不可改写。',frappe.PermissionError)
        try:R.validate(self.as_dict())
        except (ValueError,KeyError):frappe.throw('平台回报摘要不一致。')

    def on_trash(self,*args,**kwargs):frappe.throw('平台回报须保留，不支持删除或改名。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash


def configuration():
    conf=get_site_config(cached=False)
    if conf.get('maintenance_mode'):return None
    try:return R.profile(conf.get('rehab_wechat_callback'))
    except ConfigurationError:return None


def _params(request):
    # The dedicated proxy strips query values from both proxy and app access logs.
    forwarded=request.headers.get('X-Rehab-WeChat-Params')
    data=parse_qs(forwarded,keep_blank_values=True,strict_parsing=True,max_num_fields=16) if forwarded is not None else request.args.to_dict(flat=False)
    result={}
    for key in QUERY_FIELDS:
        values=data.get(key,[])
        if len(values)>1:raise ValueError('重复参数。')
        if values:result[key]=values[0]
    return result


def _reply(text,status=200):
    result=Response(text,status=status,mimetype='text/plain')
    result.headers['Cache-Control']='private, no-store';result.headers['X-Content-Type-Options']='nosniff'
    return result


def _capture(value,config,packet):
    value.update(doctype=R.RECEIPT,company=config.company,received_at=now_datetime(),verifier_digest=config.fingerprint,packet_digest=packet)
    value['event_digest']=digest(R.payload(value))
    # Savepoint rollback makes duplicate retries idempotent without committing
    # caller work. The HTTP framework commits the receipt before replying.
    point='wechat_receipt_'+uuid.uuid4().hex[:12];frappe.db.savepoint(point)
    try:
        with delivery_operation('provider_receive'):frappe.get_doc(value).insert(ignore_permissions=True)
    except (frappe.DuplicateEntryError,frappe.UniqueValidationError):
        frappe.db.rollback(save_point=point)
        rows=frappe.db.sql('select name from `tabRehab Alert Provider Receipt` where receipt_key=%s for update nowait',(value['receipt_key'],))
        if not rows:raise


@frappe.whitelist(allow_guest=True,methods=['GET','POST'])
def receive(**kwargs):
    request=frappe.request
    if request.path!=ENDPOINT:return _reply('not found',404)
    if frappe.session.user!='Guest':return _reply('invalid',403)
    config=configuration()
    if not config or not frappe.db.table_exists(R.RECEIPT):return _reply('unavailable',503)
    try:
        params=_params(request);now=int(time.time())
        if request.method=='GET':
            R.check_signature(config.token,params.get('timestamp'),params.get('nonce'),params.get('signature'),now)
            echo=params.get('echostr')
            if not isinstance(echo,str) or not 1<=len(echo.encode())<=512 or any(ord(c)<32 for c in echo):raise ValueError()
            return _reply(echo)
        if request.content_length and request.content_length>R.LIMIT:return _reply('too large',413)
        raw=request.get_data(cache=True)
        if len(raw)>R.LIMIT:return _reply('too large',413)
        inner,packet=R.authenticated_payload(raw,config,params,now)
        value=R.normalized(inner,R.account_key(frappe.local.site,config.company,config.app_id),now)
    except (ValueError,TypeError,KeyError,ParseError,UnicodeError,RecursionError):return _reply('invalid',403)
    # Other verified messages/events are acknowledged but never stored or used
    # as clinical data. No user-supplied content is echoed.
    if value is None:return _reply('success')
    try:_capture(value,config,packet)
    except Exception:
        frappe.db.rollback();return _reply('retry',503)
    return _reply('success')


def _subject(name):
    from rehab.alert_delivery_api import access,deny
    from rehab.alert_sources import visible
    from rehab.protocol_api import checked
    from rehab.patient_portal_rules import text
    name=checked(text,name,'通知记录',140)
    access();d=frappe.get_doc(DELIVERY,name)
    if d.recipient!=frappe.session.user or d.channel!='WeChat Service Account':deny()
    a=frappe.get_doc('Rehab Alert',d.alert)
    if not visible(a.kind,a.source_name,frappe.session.user,a):deny()
    return d


def _allowed(user):
    levels=set(frappe.get_meta(DELIVERY).get_permlevel_access(permission_type='read',user=user));meta=frappe.get_meta(R.RECEIPT)
    return all(meta.get_field(k) and meta.get_field(k).permlevel in levels for k in R.PUBLIC_FIELDS)


def _linked(d):
    if not (d.status=='Accepted' and d.attempts==1 and d.provider_message_id and d.provider_account_key and d.provider_recipient_digest and d.provider_claimed_epoch):return False
    matches=frappe.get_all(DELIVERY,filters={'status':'Accepted','channel':'WeChat Service Account','provider_account_key':d.provider_account_key,
        'provider_recipient_digest':d.provider_recipient_digest,'provider_message_id':d.provider_message_id},fields=['name'],limit_page_length=2)
    return len(matches)==1 and matches[0].name==d.name


def _rows(d,start=0,limit=201):
    # Query only the exact account/member/msgid tuple; the opaque IDs never
    # leave the server. Earlier callbacks become visible after send commits.
    return frappe.get_all(R.RECEIPT,filters={'company':d.company,'account_key':d.provider_account_key,'recipient_digest':d.provider_recipient_digest,
        'message_id':d.provider_message_id},fields=['name',*R.FIELDS,'event_digest'],order_by='provider_epoch desc,received_at desc,name desc',limit_start=start,limit_page_length=limit)


def _verify_rows(rows,d):
    minimum=R.epoch(d.provider_claimed_epoch)-R.SKEW
    for r in rows:
        R.validate(r)
        if R.epoch(r.provider_epoch)<minimum:raise ValueError('平台回报时间早于本次发送。')


def _projection(d):
    if not _allowed(frappe.session.user):return dict(available=False,status=None,reason='field_permission')
    if not _linked(d):return dict(available=False,status=None,reason='no_correlatable_acceptance')
    rows=_rows(d)
    try:_verify_rows(rows,d);value=R.summarize(rows[:200],len(rows)>200)
    except (ValueError,KeyError):return dict(available=False,status=None,reason='integrity')
    value['has_history']=bool(rows);value['is_read_receipt']=False
    return value


def projections(names):
    if not names:return {}
    from rehab.knowledge_api import fresh_authority
    result={}
    with fresh_authority():
        for name in names:
            try:d=_subject(name)
            except (frappe.PermissionError,frappe.DoesNotExistError):continue
            value={k:d.get(k) for k in ('name','channel','status','created_at','changed_at')}
            if frappe.db.table_exists(R.RECEIPT):value['provider_receipt']=_projection(d)
            else:value['provider_receipt']=dict(available=False,status=None,reason='not_installed')
            result[name]=value
    return result


def _public(row):
    at=datetime.fromtimestamp(R.epoch(row.provider_epoch),timezone.utc).astimezone(ZoneInfo(get_system_timezone())).replace(tzinfo=None)
    return dict(status=row.status,provider_at=str(at),received_at=str(row.received_at),is_read_receipt=False)


@frappe.whitelist(methods=['POST'])
def get_history(name,page=1):
    from rehab.knowledge_api import fresh_authority
    from rehab.alert_delivery_api import deny
    try:page=int(page)
    except (ValueError,TypeError):frappe.throw('页码无效。')
    if not 1<=page<=10000:frappe.throw('页码无效。')
    with fresh_authority():
        d=_subject(name)
        if not frappe.db.table_exists(R.RECEIPT) or not _allowed(frappe.session.user) or not _linked(d):deny('当前不能核对该通知的平台回报。')
        rows=_rows(d,(page-1)*30,31)
        try:_verify_rows(rows,d)
        except (ValueError,KeyError):deny('平台回报摘要或发送关联待核对。')
        return dict(delivery=d.name,records=[_public(r) for r in rows[:30]],page=page,has_more=len(rows)>30,
            timezone=get_system_timezone(),is_read_receipt=False,note='平台回报不表示本人已读，也不代表站内预警已处理。')
