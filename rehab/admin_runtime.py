"""Published supplementary constraints; they can only tighten existing safeguards."""
import json
from datetime import timedelta
import frappe
from frappe.utils import get_datetime, now_datetime, getdate

def rules(company,department,domain,at):
    if not frappe.db.exists('DocType','Rehab Admin Record'):return []
    rows=frappe.get_all('Rehab Admin Record',filters={'kind':'rule','company':company,'status':'Active'},or_filters=[['department','=',department],['department','is','not set']],fields=['name','department','data_json','valid_from','valid_to','revision'],limit_page_length=101)
    if len(rows)>100:frappe.throw('生效规则超过核对上限，请先核对规则系列。')
    result=[]
    for row in rows:
        data=json.loads(row.data_json)
        if data.get('domain')!=domain or (row.department and row.department!=department):continue
        if row.valid_from and get_datetime(at)<get_datetime(row.valid_from):continue
        if row.valid_to and get_datetime(at)>get_datetime(row.valid_to):continue
        result.append((row,data.get('configuration') or {}))
    return result

def assert_schedule(order,start,end,exclude=None,lock=False):
    active=rules(order.company,order.clinical_department,'排程',start)
    if not active:return
    if lock:frappe.db.sql('select name from tabPatient where name=%s for update',(order.patient,))
    for record,cfg in active:
        window=cfg.get('window_days')
        if window and getdate(start)>getdate(now_datetime())+timedelta(days=int(window)):
            frappe.throw('所选日期超出已审核的默认排程窗口，请调整日期或先发布新的专业规则版本。')
        maximum=cfg.get('max_per_day')
        if maximum:
            day=getdate(start)
            count=frappe.db.sql("select count(*) from `tabRehab Treatment Task` where patient=%s and company=%s and status!='Cancelled' and starts_at>=%s and starts_at<%s and name!=%s",(order.patient,order.company,day,day+timedelta(days=1),exclude or ''))[0][0]
            if count>=int(maximum):frappe.throw('当日治疗安排已达到已审核规则的上限，请核对原安排后处理。')
