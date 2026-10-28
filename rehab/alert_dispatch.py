"""One bounded dispatcher per native site/channel, shared by all invokers."""
from functools import wraps
import time
import frappe
from redis.exceptions import LockError
from rehab.alert_dispatch_rules import CHANNELS,BUDGET,LOCK_SECONDS,fair_work


def key(channel):
    if channel not in CHANNELS:raise ValueError('不支持的通知渠道。')
    return 'rehab-external-dispatch:'+frappe.local.site+':'+str(CHANNELS.index(channel))


def _pulse(channel,state):
    # No patient, source, account, credential or arbitrary exception is cached.
    frappe.cache.set_value(key(channel)+':pulse',dict(version=1,state=state,at=time.time()),expires_in_sec=180)


def serialized(channel):
    if channel not in CHANNELS:raise ValueError('不支持的通知渠道。')
    def decorate(function):
        @wraps(function)
        def run():
            if frappe.session.user!='Administrator':frappe.throw('派发任务仅供系统调度运行。',frappe.PermissionError)
            lock=frappe.cache.lock(key(channel),timeout=LOCK_SECONDS,blocking_timeout=0)
            if not lock.acquire(blocking=False):return dict(busy=True,attempted=0)
            try:
                _pulse(channel,'Running')
                result=function()
                _pulse(channel,'Completed' if result.get('enabled') else 'Disabled')
                return result
            except Exception:
                frappe.db.rollback()
                try:_pulse(channel,'Failed')
                except Exception:pass
                raise
            finally:
                try:lock.release()
                except LockError:pass
        return run
    return decorate


def run_batch(channel,deliveries,verifications,configuration,deliver,verify):
    """Alternate committed notices/proofs; never retry an interrupted claim."""
    if channel not in CHANNELS or len(deliveries)>5 or len(verifications)>5:raise ValueError('派发批次无效。')
    started=time.monotonic();work=list(fair_work(deliveries,verifications));processed=attempted=0;enabled=True
    for kind,row in work:
        if time.monotonic()-started>=BUDGET:break
        if not configuration():enabled=False;break
        try:
            if kind=='delivery':deliver(row.name);attempted+=1
            else:verify(row)
        except Exception:
            frappe.db.rollback()
            frappe.log_error(title='外部通知派发待核对',message='已登记的发送或身份验证尝试不会自动重复；请核对当前来源与处理状态。')
        processed+=1
    return dict(enabled=enabled,attempted=attempted,processed=processed,more_possible=processed<len(work) or len(deliveries)==5 or len(verifications)==5)
