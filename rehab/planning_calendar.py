"""Batch-read equipment facts reuse the authoritative availability evaluator.

The cache is preview-only. It is deliberately rejected by the locking write
path; applying a plan always revalidates live records in the original gates.
"""
from datetime import datetime,timedelta
from collections import defaultdict
import frappe
from frappe.utils import get_datetime,getdate,now_datetime
from rehab.equipment_availability import PLAN,INSPECTION,HOLD,availability
from rehab.equipment_rules import next_due


def grouped(rows,key):
    result=defaultdict(list)
    for row in rows:result[row[key]].append(row)
    return result


def fetch(table,fields,field,names,extra=''):
    names=sorted(set(value for value in names if value))
    if not names:return []
    rows=frappe.db.sql(f"select {fields} from `tab{table}` where `{field}` in ("+','.join(['%s']*len(names))+') '+extra+' limit 20001',tuple(names),as_dict=True)
    if len(rows)>20000:frappe.throw('本次排程范围的数据过多，请缩小资源范围后重试。')
    return rows


class EquipmentSnapshot:
    def __init__(self,resources):
        self.resources={row.name:row for row in resources if row.resource_type=='Equipment'}
        names=list(self.resources);assets=[row.get('asset') for row in self.resources.values() if row.get('asset')]
        self.holds=grouped(fetch(HOLD,'name,resource,status,starts_at,until_at,released_at','resource',names,"and status!='Cancelled'"),'resource')
        self.plans=grouped(fetch(PLAN,'name,resource,first_due,interval_days,schema_json,schema_digest,status,created_at,retired_at','resource',names),'resource')
        plans=[row.name for values in self.plans.values() for row in values]
        self.passes=grouped(fetch(INSPECTION,'*','inspection_plan',plans,"and result='Passed'"),'inspection_plan')
        for values in self.passes.values():values.sort(key=lambda row:(get_datetime(row.performed_at),row.name),reverse=True)
        self.assets={row.name:row for row in fetch('Asset','name,company,docstatus,status,available_for_use_date,disposal_date','name',assets)}
        self.repairs=grouped(fetch('Asset Repair','name,asset,failure_date,completion_date,repair_status','asset',assets,"and docstatus<2 and repair_status in ('Pending','Completed')"),'asset')
        self.logs=grouped(fetch('Asset Maintenance Log','name,asset_name,due_date,completion_date,maintenance_status,docstatus','asset_name',assets,"and docstatus<2 and maintenance_status!='Cancelled'"),'asset_name')
        self.clock=now_datetime()

    def query(self,table,columns,where,params=(),lock=False,order='name'):
        if lock:raise ValueError('Equipment snapshots are read only')
        key=params[0]
        if table==HOLD:return self.holds.get(key,[])
        if table==PLAN:
            return [p for p in self.plans.get(key,[]) if get_datetime(p.created_at)<params[1]
                and (p.status=='Active' or (p.retired_at and get_datetime(p.retired_at)>params[2]))]
        if table==INSPECTION:return [p for p in self.passes.get(key,[]) if get_datetime(p.performed_at)<=params[1]]
        if table=='Asset':return [self.assets[key]] if key in self.assets else []
        if table=='Asset Repair':return self.repairs.get(key,[])
        if table=='Asset Maintenance Log':return self.logs.get(key,[])
        raise ValueError('Unexpected equipment snapshot query')

    def available(self,name,start,end):
        return availability(self.resources[name],start,end,False,self)['available']

    def boundaries(self,name):
        result={self.clock};resource=self.resources[name];asset=resource.get('asset')
        for hold in self.holds.get(name,[]):
            for key in ('starts_at','until_at','released_at'):
                if hold.get(key):result.add(get_datetime(hold[key]))
        for plan in self.plans.get(name,[]):
            for key in ('created_at','retired_at','first_due'):
                if plan.get(key):result.add(get_datetime(plan[key]))
            for row in self.passes.get(plan.name,[]):
                at=get_datetime(row.performed_at);result.add(at)
                result.add(datetime.combine(next_due(getdate(plan.first_due),plan.interval_days,at),datetime.min.time()))
        if asset in self.assets:
            for key in ('available_for_use_date','disposal_date'):
                if self.assets[asset].get(key):result.add(get_datetime(self.assets[asset][key]))
        for repair in self.repairs.get(asset,[]):
            for key in ('failure_date','completion_date'):
                if repair.get(key):result.add(get_datetime(repair[key]))
        for log in self.logs.get(asset,[]):
            if log.due_date:result.add(get_datetime(log.due_date))
            if log.completion_date:result.add(get_datetime(log.completion_date)+timedelta(days=1))
        return result
