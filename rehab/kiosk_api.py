"""Scope-limited onsite arrival only; no lookup by patient identity or clinical actions."""
from rehab.function_access import business_whitelist
import json,secrets
import frappe
from frappe.utils import now_datetime,today,getdate,get_datetime
from frappe.rate_limiter import rate_limit
from rehab.screening_api import atomic
from rehab.protocol_api import actor_lock,request_key,checked,version
from rehab.permissions import is_manager
from rehab.assessment_api import _visible_link
from rehab.knowledge_permissions import staff
from rehab.patient_portal_api import own,live,patient_lock,as_user,deny
from rehab.patient_service_api import lock,previous,policy_check
from rehab.patient_service_sources import patient_source,task_source,may_issue,task_view,projection_allowed,TASK_FIELDS
from rehab.patient_service_rules import CHECKIN,visit_ready
from rehab.kiosk_rules import STATION,PASS,EVENT,ROLE,operation,station_content,canonical,digest,text,consent,parse,token_hash,valid_window
from rehab.kiosk_models import pass_value,validate_pass
from rehab.kiosk_guard import account

STATION_FIELDS={'title','company','kiosk_user','location','expires_on','created_by','created_at','status','revoked_by','revoked_at','revoke_reason'}

def save(d,action):
 with operation(action):d.insert(ignore_permissions=True) if d.is_new() else d.save(ignore_permissions=True)
 return d

def event(d,action):
 save(frappe.get_doc(dict(doctype=EVENT,reference_doctype=d.doctype,reference_name=d.name,company=d.company,actor=frappe.session.user,event_time=now_datetime(),action=action)),'event')

def manager(company):
 if not staff() or not is_manager() or not _visible_link('Company',company) or not projection_allowed(STATION,STATION_FIELDS):deny()

def station_snapshot(d):return dict(name=d.name,company=d.company,kiosk_user=d.kiosk_user,created_by=d.created_by,content_digest=d.content_digest)

def active_station(d):
 content=json.loads(d.content_json)
 if canonical(content)!=d.content_json or digest(content)!=d.content_digest or any(str(d.get(k))!=str(v) for k,v in content.items()):deny()
 if d.status!='Active' or getdate(d.expires_on)<getdate(today()) or d.active_key!=digest(d.kiosk_user) or not account(d.kiosk_user):deny('签到终端已停用、到期或专用身份已变化。')
 if not staff(d.created_by) or not is_manager(d.created_by) or not _visible_link('Company',d.company,d.created_by) or not _visible_link('User',d.kiosk_user,d.created_by) or not projection_allowed(STATION,STATION_FIELDS,d.created_by):deny('终端登记人的当前岗位、账号查看或机构权限已变化。')
 return d

def station_for_user(for_update=False):
 if not account():deny('请使用医院已登记的独立签到终端账号。')
 if for_update:
  rows=frappe.db.sql('select enabled,user_type from tabUser where name=%s for update nowait',(frappe.session.user,),as_dict=True)
  if not rows or not rows[0].enabled or rows[0].user_type!='Website User':deny()
 name=frappe.db.get_value(STATION,{'active_key':digest(frappe.session.user)},'name')
 if not name:deny('本账号尚无有效终端登记，请联系医院管理人员。')
 return active_station(lock(STATION,name) if for_update else frappe.get_doc(STATION,name))

@business_whitelist(methods=['POST'])
@atomic
def register_station(content,request_id,confirmed=False):
 actor_lock();checked(consent,confirmed)
 if isinstance(content,str):
  if len(content)>8000:frappe.throw('终端配置超过范围。')
  content=checked(json.loads,content)
 value=checked(station_content,content,today());manager(value['company']);frappe.db.sql('select name from tabCompany where name=%s for update nowait',(value['company'],))
 if not _visible_link('User',value['kiosk_user']) or not account(value['kiosk_user']):deny('请选择已启用、未绑定患者且只具有签到终端角色的独立Website User账号。')
 frappe.db.sql('select name from tabUser where name=%s for update nowait',(value['kiosk_user'],))
 key=request_key('kiosk-registration',request_id);payload=digest(value);old=previous(STATION,key,payload)
 if old:return dict(station=station_dto(old),reused=True)
 if frappe.db.exists(STATION,{'active_key':digest(value['kiosk_user'])}):frappe.throw('此专用账号已有有效终端登记，请先停用旧登记。')
 d=save(frappe.get_doc(dict(doctype=STATION,**value,created_by=frappe.session.user,created_at=now_datetime(),status='Active',content_json=canonical(value),content_digest=payload,active_key=digest(value['kiosk_user']),request_key=key,request_digest=payload)),'register');event(d,'Registered')
 return dict(station=station_dto(d),reused=False)

def station_dto(d):
 # The registration actor is our own audit identifier; no User profile fields
 # are copied. Native visibility of the assigned terminal account is required.
 if not _visible_link('User',d.kiosk_user):deny()
 return {k:d.get(k) for k in ('name',*sorted(STATION_FIELDS),'modified')}

@business_whitelist(methods=['POST'])
def get_stations(company,page_number=1,status='',search=''):
 from rehab.patient_portal_rules import page
 company=checked(text,company,'机构');manager(company);page_number=checked(page,page_number)
 filters={'company':company}
 if status:
  if status not in ('Active','Revoked'):frappe.throw('请选择有效登记状态。')
  filters['status']=status
 search=checked(text,search,'检索词',160) if search else ''
 literal='%'+search.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'
 rows=frappe.get_all(STATION,filters=filters,or_filters=[[STATION,f,'like',literal] for f in ('title','location','kiosk_user')] if search else None,fields=['name'],order_by='creation desc,name desc',limit_start=(page_number-1)*20,limit_page_length=21)
 return dict(stations=[station_dto(frappe.get_doc(STATION,r.name)) for r in rows[:20]],page=page_number,has_more=len(rows)>20,role=ROLE)

@business_whitelist(methods=['POST'])
@atomic
def revoke_station(name,expected_modified,reason):
 actor_lock();d=lock(STATION,checked(text,name,'终端编号'));manager(d.company);version(d,expected_modified)
 if d.status!='Active':frappe.throw('终端已停用，不能改写原记录。')
 d.update(dict(status='Revoked',active_key=None,revoked_by=frappe.session.user,revoked_at=now_datetime(),revoke_reason=checked(text,reason,'实际停用依据',1000)));save(d,'revoke');event(d,'Revoked')
 return dict(station=station_dto(d))

@business_whitelist(methods=['POST'])
def get_status():
 d=station_for_user();return dict(title=d.title,company=d.company,location=d.location,server_now=str(now_datetime()),administrative_only=True)

def current_sources(p,s,g,for_update=False):
 live(g,True,for_update);source=patient_source(g,'task',p.treatment_task,for_update)
 delegated=task_source(p.treatment_task,g.patient,g.company,s.created_by)
 if not may_issue(g,delegated,s.created_by) or digest(delegated)!=digest(source) or digest(source)!=p.source_digest or station_snapshot(s)!=json.loads(p.station_json):deny('到诊码当前授权或原始安排已变化，请本人重新核对。')
 checked(visit_ready,source,now_datetime());return source

def live_pass(value,s,for_update=False):
 value=checked(parse,value);found=frappe.db.get_value(PASS,{'token_hash':token_hash(value),'station':s.name},'name')
 if not found:deny('到诊码不可用，请本人为本终端重新生成。')
 initial=frappe.get_doc(PASS,found);g=lock('Rehab Patient Access',initial.access) if for_update else frappe.get_doc('Rehab Patient Access',initial.access)
 # The shared Patient row also serializes the original hospital-code flow.
 live(g,True,for_update);p=lock(PASS,found) if for_update else initial;validate_pass(p)
 if not secrets.compare_digest(pass_value(p),value) or p.status!='Issued':deny('到诊码已使用、撤销或不可用。')
 source=current_sources(p,s,g,for_update);checked(valid_window,p.issued_at,p.expires_at,now_datetime(),source['task']['ends_at'])
 return p,g,source

def preview_key(p,s):return digest(['rehab-kiosk-preview-v1',p.name,p.token_hash,p.source_digest,station_snapshot(s),p.policy_digest])

@business_whitelist(methods=['POST'])
@rate_limit(limit=60,seconds=60,user_based=True,ip_based=False)
def preview(value):
 s=station_for_user();p,_,_=live_pass(value,s)
 return dict(ready=True,preview_digest=preview_key(p,s),valid_for_seconds=max(0,int((get_datetime(p.expires_at)-now_datetime()).total_seconds())),administrative_only=True)

@business_whitelist(methods=['POST'])
@rate_limit(limit=60,seconds=60,user_based=True,ip_based=False)
@atomic
def confirm(value,preview_digest,request_id,confirmed=False):
 checked(consent,confirmed)
 value=checked(parse,value);s=station_for_user(True);key=request_key('kiosk-confirm',request_id);payload=digest([s.name,token_hash(value),preview_digest]);old=previous(CHECKIN,key,payload)
 if old:
  p=frappe.get_doc(PASS,old.kiosk_pass);g=frappe.get_doc('Rehab Patient Access',old.access);validate_pass(p,False);current_sources(p,s,g)
  if p.status!='Redeemed' or p.checkin!=old.name or old.processed_by!=frappe.session.user or p.token_hash!=token_hash(value):deny()
  return dict(status=old.status,confirmed_at=str(old.confirmed_at),reused=True,administrative_only=True)
 p,g,source=live_pass(value,s,True)
 if preview_digest!=preview_key(p,s):deny('请重新扫描并核对当前到诊码。')
 if frappe.db.exists(CHECKIN,{'service_key':digest([g.patient,g.company,p.treatment_task])}):frappe.throw('本次安排已有有效签到，请勿重复登记。')
 from rehab.knowledge_api import fresh_authority
 with fresh_authority():active_station(frappe.get_doc(STATION,s.name));current_sources(p,s,frappe.get_doc('Rehab Patient Access',g.name))
 from rehab.patient_service_api import save as save_checkin,event as service_event
 now=now_datetime()
 checked(valid_window,p.issued_at,p.expires_at,now,source['task']['ends_at'])
 with operation('confirm'):
  d=save_checkin(frappe.get_doc(dict(doctype=CHECKIN,access=g.name,patient=g.patient,company=g.company,treatment_task=p.treatment_task,kiosk_pass=p.name,kiosk_station=s.name,processed_by=frappe.session.user,patient_consented_at=p.issued_at,confirmed_by=p.created_by,confirmed_at=now,status='Confirmed',service_key=digest([g.patient,g.company,p.treatment_task]),source_json=p.source_json,source_digest=p.source_digest,policy_json=p.policy_json,policy_digest=p.policy_digest,request_key=key,request_digest=payload)))
  p.update(dict(status='Redeemed',active_key=None,redeemed_by=frappe.session.user,redeemed_at=now,checkin=d.name));save(p,'redeem');service_event(d,'Arrival confirmed','患者本人在手机明确同意后，由所选专用终端扫描并现场确认行政到诊；未更改治疗、签章或费用。');event(p,'Redeemed')
  from rehab.kiosk_actions import stop_pending
  stop_pending(g.patient,g.company,p.treatment_task)
 with fresh_authority():active_station(frappe.get_doc(STATION,s.name));current_sources(p,s,frappe.get_doc('Rehab Patient Access',g.name))
 checked(valid_window,p.issued_at,p.expires_at,now_datetime(),source['task']['ends_at'])
 return dict(status='Confirmed',confirmed_at=str(now),reused=False,administrative_only=True)
