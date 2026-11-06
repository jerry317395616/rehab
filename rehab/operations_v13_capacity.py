"""Device utilization from native usage, approved service windows and recorded downtime."""
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal

import frappe
from frappe.utils import get_datetime, getdate

from rehab import operations_v13_store as S
from rehab.equipment_availability import HOLD, hold_end
from rehab.equipment_workbench_api import HOLD_FIELDS, scoped_rows


def minutes(intervals):
    if not intervals:
        return Decimal(0)
    intervals = sorted(intervals)
    ranges = [intervals[0]]
    for start, end in intervals[1:]:
        previous_start, previous_end = ranges[-1]
        if start <= previous_end:
            ranges[-1] = previous_start, max(previous_end,end)
        else:
            ranges.append((start,end))
    return sum((Decimal(str((end-start).total_seconds()))/60 for start,end in ranges),Decimal(0))


def approved_windows(device, start, end):
    declared = frappe.conf.get('rehab_v13_equipment_service_hours') or {}
    policy = declared.get(device) if isinstance(declared,dict) else None
    if not isinstance(policy,dict) or not policy.get('reference') or not policy.get('effective_from'):
        return None, None
    try:
        if start < getdate(policy['effective_from']) or (policy.get('effective_to') and end > getdate(policy['effective_to'])):
            return None, None
        week = policy['week']
        if not isinstance(week,dict) or set(week)-set('1234567'):
            raise ValueError()
        intervals = {}
        for day, declared_ranges in week.items():
            if not isinstance(declared_ranges,list) or len(declared_ranges)>4:
                raise ValueError()
            ranges = sorted((time.fromisoformat(lo),time.fromisoformat(hi)) for lo,hi in declared_ranges)
            for index,(lo,hi) in enumerate(ranges):
                if lo.tzinfo or hi.tzinfo or hi<=lo or (index and lo<ranges[index-1][1]):
                    raise ValueError()
            intervals[day]=ranges
    except (ValueError, TypeError, KeyError):
        frappe.throw('原设备的院方服务窗口配置格式无效。')
    windows = []
    for offset in range((end-start).days+1):
        day = start+timedelta(days=offset)
        windows.extend((datetime.combine(day,lo),datetime.combine(day,hi)) for lo,hi in intervals.get(str(day.isoweekday()),[]))
    return windows, S.text(policy['reference'],'设备容量来源',2000)


def device_efficiency(company, department, start, end):
    from rehab.analytics_api import get_report
    if not department and frappe.db.exists('User Permission',{'user':frappe.session.user,'allow':'Medical Department'}):
        S.deny('请选择明确的授权科室。')
    report = get_report(company,start,end,['equipment'],{'department':department} if department else {})
    rows = [dict(row,name=row['dimensions']['equipment']) for row in report['rows'] if row['dimensions'].get('equipment')]
    devices = {row['name'] for row in rows}
    historical = defaultdict(list)
    for hold in scoped_rows(HOLD, sorted(devices), HOLD_FIELDS):
        if hold.status != 'Cancelled':
            historical[hold.resource].append((get_datetime(hold.starts_at),hold_end(hold)))
    for row in rows:
        windows, reference = approved_windows(row['name'],getdate(start),getdate(end))
        row.update(service_minutes=None,down_minutes=None,available_minutes=None,utilization=None,capacity_source=reference)
        if windows is None:
            continue
        unavailable = []
        for lo,hi in windows:
            for begins,ends in historical[row['name']]:
                cut_start,cut_end=max(lo,begins),min(hi,ends or hi)
                if cut_end>cut_start:
                    unavailable.append((cut_start,cut_end))
        planned, downtime = minutes(windows), minutes(unavailable)
        available = planned-downtime
        row.update(service_minutes=str(round(planned,2)),down_minutes=str(round(downtime,2)),
                   available_minutes=str(round(available,2)),
                   utilization=str(round(Decimal(str(row['actual_minutes']))*100/available,2))+'%' if available>0 else None)
    report['rows']=rows
    report['basis'] += ' 计划服务容量采用同设备的有效院方窗口，停机按原停用时段与窗口的并集交集扣减，未配置时不推算利用率。'
    return report
