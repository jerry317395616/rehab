"""Dedicated patient sessions never inherit general clinical API capabilities."""
import frappe
from rehab.function_access import business_functions, dedicated_identity
from rehab.patient_portal_rules import ROLE,allowed_request

def home_page(user):
    # Administrator's effective roles include every portal/terminal role. A
    # concrete Desk landing prevents Frappe's role_home_page fallback from
    # mistaking that virtual privilege set for an actual patient identity.
    if user == 'Administrator':return '/desk'
    from rehab.kiosk_guard import enrolled
    if enrolled(user):return '/rehab-kiosk'
    if user not in ('Guest','Administrator') and (ROLE in business_functions(user) or dedicated_identity(user,ROLE)):return '/rehab-patient'
    # Preserve an existing application's homepage hook for every other identity.
    own='rehab.patient_portal_guard.home_page'
    hooks=frappe.get_hooks('get_website_user_home_page') or []
    previous=[h for h in hooks if h!=own]
    return frappe.get_attr(previous[-1])(user) if previous else None

def guard():
    if frappe.session.user in ('Guest','Administrator'):return
    enrolled=ROLE in frappe.get_roles() or dedicated_identity(frappe.session.user,ROLE)
    if not enrolled and frappe.db.table_exists('Rehab Patient Access'):
        enrolled=bool(frappe.db.exists('Rehab Patient Access',{'portal_user':frappe.session.user}))
    if not enrolled:return
    request=getattr(frappe.local,'request',None)
    if request and not allowed_request(request.path,(getattr(frappe.local,'form_dict',None) or {}).get('cmd') or ''):
        frappe.throw('患者服务账号仅可使用本人的康复患者服务及登录安全功能。',frappe.PermissionError)

def validate_user(doc,method=None):
    roles={r.role for r in doc.get('roles',[])}
    if ROLE in roles or dedicated_identity(doc.name,ROLE):
        if doc.user_type!='Website User' or roles-{ROLE,'All','Guest','Patient'}:
            frappe.throw('康复患者门户须使用独立的Website User账号，不可混用医护、系统或其他业务角色。')
        if frappe.db.count('Patient',{'user_id':doc.name})>1:frappe.throw('同一患者门户账号不可关联多个患者档案。')

def validate_patient(doc,method=None):
    old=doc.get_doc_before_save()
    before=(old.user_id or '') if old else ''
    after=doc.user_id or ''
    if old and before!=after:
        # Grant creation locks this same patient before insertion. A current
        # read prevents changing the identity while any old consent could later
        # become effective again if the previous association is restored.
        current=frappe.db.sql('select user_id from `tabPatient` where name=%s for update nowait',(doc.name,),as_dict=True)
        if not current or (current[0].user_id or '')!=before:frappe.throw('患者账号关联已变化，请刷新后重新核对。')
        if frappe.db.table_exists('Rehab Patient Access') and frappe.db.sql("select name from `tabRehab Patient Access` where patient=%s and status in ('Pending Consent','Active') limit 1 for update nowait",(doc.name,)):
            frappe.throw('患者仍有待同意或未撤回的患者服务授权。请先由本人或各授权机构撤回，再更换账号关联。')
        if after and frappe.db.table_exists('Rehab Patient Access') and frappe.db.sql("select name from `tabRehab Patient Access` where portal_user=%s and status in ('Pending Consent','Active') limit 1 for update nowait",(after,)):
            frappe.throw('新账号仍有待同意或未撤回的患者服务授权，请先核对并撤回。')
    if not after or after=='Administrator' or (ROLE not in frappe.get_roles(after) and not dedicated_identity(after,ROLE)):return
    frappe.db.sql('select name from tabUser where name=%s for update nowait',(after,))
    if frappe.db.sql('select name from `tabPatient` where user_id=%s and name!=%s limit 1 for update nowait',(after,doc.name or '')):
        frappe.throw('专用患者门户账号只能关联唯一的本人档案。')

def no_cache(response,request):
    # Every app method may carry sensitive source data, including future and
    # compatibility endpoints. Static assets keep their normal caching policy.
    path = request.path
    if path=='/rehab-kiosk':
        response.headers['X-Frame-Options']='DENY'
        response.headers['Referrer-Policy']='no-referrer'
    routes = ('/api/method/rehab.', '/api/v1/method/rehab.', '/api/v2/method/rehab.')
    command = str((getattr(frappe.local, 'form_dict', None) or {}).get('cmd') or '')
    if path in ('/rehab-patient', '/rehab-live','/rehab-kiosk') or path.startswith(routes) or command.startswith('rehab.'):
        response.headers['Cache-Control']='private, no-store'
        response.headers['Pragma']='no-cache'
        response.headers.add('Vary','Cookie, Authorization')
