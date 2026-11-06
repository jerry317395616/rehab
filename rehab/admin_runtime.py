"""Published supplementary constraints; they can only tighten existing safeguards."""
import json
from datetime import timedelta
import frappe
from frappe.utils import get_datetime, now_datetime, getdate

def rules(company,department,domain,at):
    if not frappe.db.exists('DocType','Rehab Admin Record'):return []
    rows=frappe.get_all('Rehab Admin Record',filters={'kind':'rule','company':company,'status':['in',['Active','Revoked']]},or_filters=[['department','=',department],['department','is','not set']],fields=['name','department','data_json','result_json','status','valid_from','valid_to','revision','modified'],limit_page_length=501)
    if len(rows)>500:frappe.throw('规则版本超过核对上限，请先核对规则系列。')
    superseded=set()
    for row in rows:
        data=json.loads(row.data_json);link=json.loads(row.result_json or '{}').get('activation',{}).get('supersession') or {}
        if data.get('domain')!=domain or link.get('domain')!=domain or link.get('company')!=company or (link.get('department') or '')!=(row.department or ''):continue
        when=get_datetime(link.get('effective_from')) if link.get('effective_from') else None
        if not when or get_datetime(at)<when:continue
        if row.status=='Revoked' and get_datetime(row.modified)<when:continue
        superseded.add(link.get('source_record'))
    result=[]
    for row in rows:
        data=json.loads(row.data_json)
        if row.status!='Active' or row.name in superseded:continue
        if data.get('domain')!=domain or (row.department and row.department!=department):continue
        if row.valid_from and get_datetime(at)<get_datetime(row.valid_from):continue
        if row.valid_to and get_datetime(at)>get_datetime(row.valid_to):continue
        result.append((row,data.get('configuration') or {}))
    return result

def assert_schedule(order,start,end,exclude=None,lock=False):
    if order.get('therapy_type') and not exclude:
        from rehab.project_availability import require_active
        require_active([order.therapy_type], lock=lock)
    elif order.get('therapy_type') and frappe.db.get_value('Therapy Type',order.therapy_type,'disabled'):
        frappe.throw('所选原生治疗项目已停用，不能调整排程。')
    active=rules(order.company,order.clinical_department,'排程',start)
    if not active:return
    if lock:frappe.db.sql('select name from tabPatient where name=%s for update',(order.patient,))
    for record,cfg in active:
        # The approved entrance window is a UI default, never a clinical date cap.
        maximum=cfg.get('max_per_day')
        if maximum:
            day=getdate(start)
            count=frappe.db.sql("select count(*) from `tabRehab Treatment Task` where patient=%s and company=%s and status!='Cancelled' and starts_at>=%s and starts_at<%s and name!=%s",(order.patient,order.company,day,day+timedelta(days=1),exclude or ''))[0][0]
            if count>=int(maximum):frappe.throw('当日治疗安排已达到已审核规则的上限，请核对原安排后处理。')

def schedule_defaults(company,department=None,at=None):
    """Defaults do not replace native treatment gates or limit user date filters."""
    active=rules(company,department,'排程',at or now_datetime())
    active.sort(key=lambda item:(bool(item[0].department),str(item[0].modified),item[0].name))
    result={}
    for record,cfg in active:
        for key in ('window_days','page_size'):
            if cfg.get(key) is not None:result[key]=int(cfg[key])
    return result

def message_channel_allowed(alert,channel,at=None):
    # Existing native recipient, consent, deduplication and source checks still run.
    if channel=='In App':return True
    for record,cfg in rules(alert.company,alert.get('department'),'消息',at or now_datetime()):
        if channel not in cfg.get('channels',['In App']):return False
    return True
