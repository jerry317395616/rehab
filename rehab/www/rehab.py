"""App-owned SPA shell; Frappe remains the only login/session authority."""
import json
from pathlib import Path
import frappe
from frappe.sessions import get_csrf_token

no_cache=1

def get_context(context):
    context.no_cache=1
    request=getattr(frappe.local,'request',None)
    current_path=request.path.rstrip('/') if request else ''
    if current_path=='/rehab/document-sign':
        manifest=Path(__file__).resolve().parents[1]/'public/frontend/manifest.json'
        context.frontend=json.loads(manifest.read_text(encoding='utf-8'))
        context.csrf_token=get_csrf_token()
        return
    if frappe.session.user=='Guest':
        from urllib.parse import quote
        request=getattr(frappe.local,'request',None)
        path=request.path if request and (request.path=='/rehab' or request.path.startswith('/rehab/')) else '/rehab/12/01'
        if request and request.query_string:path+='?'+request.query_string.decode('utf-8',errors='replace')[:2000]
        frappe.local.flags.redirect_location='/login?redirect-to='+quote(path,safe='')
        raise frappe.Redirect
    staff=frappe.db.get_value('User',frappe.session.user,['enabled','user_type'],as_dict=True)
    dedicated=False
    if current_path=='/rehab/checkin-terminal':
        from rehab.kiosk_guard import account
        dedicated=account()
    elif current_path=='/rehab/my-visit':
        from rehab.patient_portal_rules import ROLE
        dedicated=bool(staff and staff.enabled and staff.user_type=='Website User' and ROLE in frappe.get_roles())
    if not staff or not staff.enabled or not dedicated and staff.user_type!='System User':frappe.throw('请使用此入口对应的医院授权账号。',frappe.PermissionError)
    if frappe.conf.get('rehab_pro_frontend_disabled'):
        frappe.local.flags.redirect_location='/desk/rehab-patients'
        raise frappe.Redirect
    if (current_path=='/rehab/07' or current_path.startswith('/rehab/07/')) and frappe.conf.get('rehab_document_frontend_disabled'):
        frappe.local.flags.redirect_location='/desk/rehab-patients'
        raise frappe.Redirect
    if (current_path=='/rehab/08' or current_path.startswith('/rehab/08/')) and frappe.conf.get('rehab_billing_frontend_disabled'):
        frappe.local.flags.redirect_location='/desk/rehab-patients'
        raise frappe.Redirect
    if any(current_path.startswith('/rehab/'+section+'/') for section in ('09','10')) and frappe.conf.get('rehab_v13_frontend_disabled'):
        frappe.local.flags.redirect_location='/desk'
        raise frappe.Redirect
    manifest=Path(__file__).resolve().parents[1]/'public/frontend/manifest.json'
    context.frontend=json.loads(manifest.read_text(encoding='utf-8'))
    context.csrf_token=get_csrf_token()

def no_cache_response(response,request=None):
    request=getattr(frappe.local,'request',None)
    if request and request.path.startswith(('/api/method/rehab.operations_v13_', '/api/method/rehab.workbench_v15_')):
        response.headers['Cache-Control']='no-store, private'
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Referrer-Policy']='same-origin'
    if request and (request.path=='/rehab' or request.path.startswith('/rehab/') or request.path.startswith('/api/method/rehab.admin_') or request.path.startswith('/api/method/rehab.patient_v7_api.') or request.path.startswith('/api/method/rehab.clinical_v8_') or request.path.startswith('/api/method/rehab.treatment_v9_') or request.path.startswith('/api/method/rehab.document_v10_') or request.path.startswith('/api/method/rehab.billing_v11_')):
        response.headers['Cache-Control']='no-store, private'
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Referrer-Policy']='same-origin'
