"""Fresh recipient/source authority for dispatch timing and receipt views."""
from datetime import datetime
from zoneinfo import ZoneInfo
import time
import frappe
from frappe.utils import now_datetime,get_system_timezone
from rehab.alert_delivery_models import DELIVERY
from rehab.alert_dispatch_rules import CHANNELS,PUBLIC_FIELDS,timing,heartbeat


def fields_allowed():
    meta=frappe.get_meta(DELIVERY);levels=set(meta.get_permlevel_access(permission_type='read',user=frappe.session.user))
    return all(meta.get_field(k) and meta.get_field(k).permlevel in levels for k in PUBLIC_FIELDS)


def subject(name,channel=None):
    from rehab.alert_delivery_api import access,deny
    from rehab.alert_sources import visible
    from rehab.protocol_api import checked
    from rehab.patient_portal_rules import text
    name=checked(text,name,'通知记录',140);access()
    if not fields_allowed():deny('当前通知字段权限不足。')
    d=frappe.get_doc(DELIVERY,name)
    if d.recipient!=frappe.session.user or d.channel not in CHANNELS or (channel and d.channel!=channel):deny()
    a=frappe.get_doc('Rehab Alert',d.alert)
    if not visible(a.kind,a.source_name,frappe.session.user,a):deny()
    return d


def _timing(d,at):
    if d.channel=='WeCom':from rehab import wecom_delivery as provider
    else:from rehab import wechat_service_api as provider
    config=provider.configuration();ready=False
    if config and config.company==d.company and d.status=='Waiting Configuration':
        from rehab.wecom_delivery import source_current
        ready=source_current(d,config,provider.verified)
    value=timing(d.created_at,d.changed_at,d.status,at,ready)
    value['dispatcher']=dict(available=False,state='Unverified')
    if config and config.company==d.company:
        from rehab.alert_dispatch import key
        try:value['dispatcher']=heartbeat(frappe.cache.get_value(key(d.channel)+':pulse'),time.time())
        except Exception:pass
        if value['dispatcher']['available']:
            value['dispatcher']['checked_at']=str(datetime.fromtimestamp(value['dispatcher'].pop('at'),ZoneInfo(get_system_timezone())).replace(tzinfo=None))
    return value


def projections(names,service_only=False):
    if not names:return {}
    from rehab.knowledge_api import fresh_authority
    from rehab import wechat_receipt_rules as R
    from rehab.wechat_receipts import _projection
    values={}
    with fresh_authority():
        at=now_datetime()
        for name in names:
            try:d=subject(name,'WeChat Service Account' if service_only else None)
            except (frappe.PermissionError,frappe.DoesNotExistError):continue
            row={k:d.get(k) for k in ('name',*PUBLIC_FIELDS)};row['dispatch_timing']=_timing(d,at)
            if d.channel=='WeChat Service Account':
                row['provider_receipt']=_projection(d) if frappe.db.table_exists(R.RECEIPT) else dict(available=False,status=None,reason='not_installed')
            values[name]=row
    return values
