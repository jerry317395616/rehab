"""Additional reviewed credentials never replace existing shift/execution guards."""
import json
import frappe
from frappe.utils import get_datetime

def assert_current(user,company,department,therapy_type,start,end,lock=False):
    from rehab.staff_project_scope import assert_allowed
    assert_allowed(user,company,therapy_type,lock)
    # During an upgrade the additional registry may not exist yet; existing shift
    # and signature guards continue to apply. Never create credentials here.
    if not frappe.db.exists('DocType','Rehab Admin Record'):return
    rows=frappe.db.sql("select name,status,data_json,valid_from,valid_to from `tabRehab Admin Record` where kind='qualification' and assigned_to=%s and company=%s and status in ('Active','Revoked') order by name"+(' for update' if lock else ''),(user,company),as_dict=True)
    matching=[]
    for row in rows:
        value=json.loads(row.data_json)
        if value.get('therapy_type')==therapy_type and value.get('department')==department:matching.append(row)
    if not matching:return
    if not any(r.status=='Active' and r.valid_from and r.valid_to and get_datetime(r.valid_from)<=get_datetime(start) and get_datetime(r.valid_to)>=get_datetime(end) for r in matching):
        frappe.throw('此项目的已登记专业资质已过期、撤销或未覆盖本次服务时间，请先完成续期核验或改派；历史执行保留。')
