"""Dedicated terminal identities cannot acquire generic or clinical API access."""
import frappe
from rehab.function_access import assigned_functions, dedicated_identity
from rehab.kiosk_rules import ROLE,STATION,allowed_request

def enrolled(user=None):
 user=user or frappe.session.user
 return user not in ('Guest','Administrator') and (ROLE in frappe.get_roles(user) or dedicated_identity(user,ROLE) or frappe.db.table_exists(STATION) and bool(frappe.db.exists(STATION,{'kiosk_user':user})))

def account(user=None):
 user=user or frappe.session.user;row=frappe.db.get_value('User',user,['enabled','user_type'],as_dict=True);roles=set(frappe.get_roles(user)) | assigned_functions(user)
 return bool(row and row.enabled and row.user_type=='Website User' and ROLE in roles and roles<={ROLE,'All','Guest'} and not frappe.db.exists('Patient',{'user_id':user}) and not frappe.db.exists('Rehab Patient Access',{'portal_user':user}))

def guard():
 if not enrolled():return
 request=getattr(frappe.local,'request',None)
 if request and not allowed_request(request.path,(getattr(frappe.local,'form_dict',None) or {}).get('cmd') or ''):frappe.throw('签到终端专用账号仅可办理现场行政签到，不能访问患者档案、文件或其他系统接口。',frappe.PermissionError)

def validate_user(doc,method=None):
 roles={r.role for r in doc.get('roles',[])}
 registered=frappe.db.table_exists(STATION) and frappe.db.exists(STATION,{'kiosk_user':doc.name})
 if ROLE in roles or registered or dedicated_identity(doc.name,ROLE):
  if doc.user_type!='Website User' or roles-{ROLE,'All','Guest'} or frappe.db.exists('Patient',{'user_id':doc.name}) or frappe.db.exists('Rehab Patient Access',{'portal_user':doc.name}):frappe.throw('签到终端须使用独立的Website User专用账号，不能绑定患者、沿用个人门户身份或混用其他业务角色。')

def validate_patient(doc,method=None):
 if doc.user_id and enrolled(doc.user_id):frappe.throw('签到终端专用账号不能绑定为患者本人账号。')
