"""Bounded fair dispatch and exact queue-to-state timing, never delivery proof."""
from datetime import datetime,timedelta
import math

CHANNELS=('WeCom','WeChat Service Account')
PUBLIC_FIELDS=('channel','status','created_at','changed_at')
BUDGET=12
LOCK_SECONDS=120


def fair_work(deliveries,verifications):
    # A backlog of identity proofs must not consume every pass before notices.
    for index in range(max(len(deliveries),len(verifications))):
        if index<len(deliveries):yield 'delivery',deliveries[index]
        if index<len(verifications):yield 'verification',verifications[index]


def _instant(value):
    result=value if isinstance(value,datetime) else datetime.fromisoformat(value)
    if result.tzinfo is not None:raise ValueError('需要站点本地时间。')
    return result


def timing(created,changed,status,now,ready=False):
    try:
        if status not in ('Waiting Configuration','Sending','Accepted','Unknown','Failed','Suppressed'):raise ValueError()
        start,end,at=map(_instant,(created,changed,now))
        if not start<=end<=at:raise ValueError()
        waiting=status=='Waiting Configuration';pending=waiting or status=='Sending'
        duration=(at if pending else end)-start
        return dict(available=True,basis='queue_to_check' if pending else 'queue_to_state',
            seconds=round(duration.total_seconds(),6),over_30_seconds=duration>timedelta(seconds=30),
            ready=bool(ready) if waiting else None,is_delivery_proof=False,is_read_proof=False)
    except (ValueError,TypeError,OverflowError):return dict(available=False,reason='unverifiable_time')


def heartbeat(value,now):
    """Do not treat missing, future or stale process evidence as healthy."""
    try:
        if not isinstance(value,dict) or type(value.get('version'))!=int or value['version']!=1 or value['state'] not in ('Running','Completed','Disabled','Failed'):raise ValueError()
        at=value['at']
        if type(at) not in (int,float) or not math.isfinite(at) or not 0<=now-at<=45:raise ValueError()
        return dict(available=True,state=value['state'],at=at)
    except (KeyError,TypeError,ValueError):return dict(available=False,state='Unverified')
