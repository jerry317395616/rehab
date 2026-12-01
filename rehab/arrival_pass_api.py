"""Only the authenticated patient can explicitly delegate one current arrival."""
from rehab.function_access import business_whitelist
import base64,io,secrets
from datetime import timedelta
import frappe
from frappe.utils import now_datetime,get_datetime,today
from frappe.rate_limiter import rate_limit
from rehab.screening_api import atomic
from rehab.protocol_api import request_key,checked
from rehab.patient_portal_api import own,patient_lock,as_user,deny
from rehab.patient_service_api import lock,previous,policy_check,require_fields
from rehab.patient_service_sources import patient_source,task_source,may_issue,task_view,TASK_FIELDS,ORDER_FIELDS
from rehab.patient_service_rules import CHECKIN,visit_ready
from rehab.patient_portal_rules import page
from rehab.kiosk_rules import STATION,PASS,POLICY,SECONDS,canonical,digest,text,token_hash,valid_window
from rehab.kiosk_models import pass_value,validate_pass
from rehab.kiosk_api import active_station,station_snapshot,current_sources,save,event

def eligible_station(s,g,source):
 active_station(s)
 if s.company!=g.company:deny()
 delegated=task_source(source['task']['name'],g.patient,g.company,s.created_by)
 if not may_issue(g,delegated,s.created_by) or digest(source)!=digest(delegated):deny()

@business_whitelist(methods=['POST'])
def get_options(name,page_number=1,station_page=1,station_search=''):
 g,_=own(name);p=checked(page,page_number);sp=checked(page,station_page);term=checked(text,station_search,'终端名称或位置关键词',100,True)
 require_fields('Rehab Treatment Task',TASK_FIELDS,g.granted_by);require_fields('Rehab Order',ORDER_FIELDS,g.granted_by)
 with as_user(g.granted_by):rows=frappe.get_list('Rehab Treatment Task',filters={'patient':g.patient,'company':g.company,'status':['in',['Scheduled','Accepted']],'starts_at':['between',[today()+' 00:00:00',today()+' 23:59:59.999999']]},fields=['name'],order_by='starts_at,name',limit_start=(p-1)*20,limit_page_length=21)
 tasks=[]
 for row in rows[:20]:
  source=patient_source(g,'task',row.name)
  try:visit_ready(source,now_datetime())
  except ValueError:continue
  if not frappe.db.exists(CHECKIN,{'service_key':digest([g.patient,g.company,row.name])}):tasks.append(task_view(source))
 stations=[];term=term.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')
 candidates=frappe.get_all(STATION,filters={'company':g.company,'status':'Active','expires_on':['>=',today()]},or_filters={key:['like','%'+term+'%'] for key in ('title','location')} if term else None,pluck='name',order_by='title,name',limit_start=(sp-1)*20,limit_page_length=21)
 for n in candidates[:20]:
  s=frappe.get_doc(STATION,n)
  try:active_station(s)
  except frappe.PermissionError:continue
  stations.append(dict(name=s.name,title=s.title,location=s.location))
 return dict(tasks=tasks,stations=stations,page=p,has_more=len(rows)>20,station_page=sp,station_has_more=len(candidates)>20,policy=POLICY,policy_digest=digest(POLICY),valid_for_seconds=SECONDS)

def result(p,g):
 s=active_station(frappe.get_doc(STATION,p.station));validate_pass(p);source=current_sources(p,s,g)
 if p.status!='Issued':deny('到诊码已使用或终止，请重新核对。')
 checked(valid_window,p.issued_at,p.expires_at,now_datetime(),source['task']['ends_at'])
 import pyqrcode
 value=pass_value(p);buffer=io.BytesIO();pyqrcode.create(value).png(buffer,scale=6,quiet_zone=4)
 return dict(name=p.name,value=value,qr_image='data:image/png;base64,'+base64.b64encode(buffer.getvalue()).decode(),station=dict(title=s.title,location=s.location),task=task_view(source),expires_at=str(p.expires_at),valid_for_seconds=max(0,int((get_datetime(p.expires_at)-now_datetime()).total_seconds())),server_now=str(now_datetime()),administrative_only=True)

@business_whitelist(methods=['POST'])
@rate_limit(limit=20,seconds=60,user_based=True,ip_based=False)
@atomic
def create_pass(name,treatment_task,station,policy_digest,request_id,confirmed=False):
 patient_lock();g,_=own(name,True,True);policy_check(POLICY,policy_digest,confirmed)
 source=patient_source(g,'task',checked(text,treatment_task,'当天治疗安排'),True);checked(visit_ready,source,now_datetime())
 s=lock(STATION,checked(text,station,'现场终端'));eligible_station(s,g,source)
 key=request_key('arrival-pass',request_id);payload=digest([g.name,treatment_task,s.name,policy_digest]);old=previous(PASS,key,payload)
 if old:return {**result(old,g),'reused':True}
 active=digest([g.patient,g.company,treatment_task])
 if frappe.db.exists(CHECKIN,{'service_key':active}):frappe.throw('本次安排已有有效签到。')
 old_name=frappe.db.get_value(PASS,{'active_key':active},'name')
 if old_name:
  old=lock(PASS,old_name);old.status='Cancelled';old.active_key=None;save(old,'cancel');event(old,'Replaced')
 now=now_datetime();expires=min(now+timedelta(seconds=SECONDS),get_datetime(source['task']['ends_at']))
 d=frappe.get_doc(dict(doctype=PASS,station=s.name,access=g.name,patient=g.patient,company=g.company,treatment_task=treatment_task,created_by=frappe.session.user,issued_at=now,expires_at=expires,status='Issued',nonce=secrets.token_hex(32),active_key=active,source_json=canonical(source),source_digest=digest(source),station_json=canonical(station_snapshot(s)),station_digest=digest(station_snapshot(s)),policy_json=canonical(POLICY),policy_digest=digest(POLICY),request_key=key,request_digest=payload));d.token_hash=token_hash(pass_value(d));save(d,'issue');event(d,'Issued')
 return {**result(d,g),'reused':False}

@business_whitelist(methods=['POST'])
@rate_limit(limit=60,seconds=60,user_based=True,ip_based=False)
def get_state(name):
 name=checked(text,name,'本人到诊码编号');row=frappe.db.get_value(PASS,{'name':name,'created_by':frappe.session.user},'access')
 if not row:deny()
 g,_=own(row);p=frappe.get_doc(PASS,name);s=active_station(frappe.get_doc(STATION,p.station));validate_pass(p,p.status=='Issued');source=current_sources(p,s,g)
 if p.status!='Issued':return dict(active=False,status=p.status)
 try:valid_window(p.issued_at,p.expires_at,now_datetime(),source['task']['ends_at'])
 except ValueError:return dict(active=False,status='Expired')
 return dict(active=True,status='Issued',valid_for_seconds=max(0,int((get_datetime(p.expires_at)-now_datetime()).total_seconds())))

@business_whitelist(methods=['POST'])
@atomic
def cancel_pass(name):
 patient_lock();name=checked(text,name,'到诊码编号');row=frappe.db.get_value(PASS,{'name':name,'created_by':frappe.session.user},'access')
 if not row:deny()
 frappe.db.sql('select name from `tabRehab Patient Access` where name=%s for update nowait',(row,));p=lock(PASS,name)
 if p.status=='Issued':p.status='Cancelled';p.active_key=None;save(p,'cancel');event(p,'Cancelled')
 return dict(status=p.status)
