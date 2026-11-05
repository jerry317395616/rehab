"""App-owned SPA shell; Frappe remains the only login/session authority."""
import json
from pathlib import Path
import frappe
from frappe.sessions import get_csrf_token

no_cache=1

def get_context(context):
    context.no_cache=1
    if frappe.session.user=='Guest':
        from urllib.parse import quote
        request=getattr(frappe.local,'request',None)
        path=request.path if request and (request.path=='/rehab' or request.path.startswith('/rehab/')) else '/rehab/12/01'
        if request and request.query_string:path+='?'+request.query_string.decode('utf-8',errors='replace')[:2000]
        frappe.local.flags.redirect_location='/login?redirect-to='+quote(path,safe='')
        raise frappe.Redirect
    staff=frappe.db.get_value('User',frappe.session.user,['enabled','user_type'],as_dict=True)
    if not staff or not staff.enabled or staff.user_type!='System User':frappe.throw('仅院内工作人员可进入康复桌面。',frappe.PermissionError)
    if frappe.conf.get('rehab_pro_frontend_disabled'):
        frappe.local.flags.redirect_location='/desk/rehab-patients'
        raise frappe.Redirect
    manifest=Path(__file__).resolve().parents[1]/'public/frontend/manifest.json'
    context.frontend=json.loads(manifest.read_text(encoding='utf-8'))
    context.csrf_token=get_csrf_token()

def no_cache_response(response,request=None):
    request=getattr(frappe.local,'request',None)
    if request and (request.path=='/rehab' or request.path.startswith('/rehab/') or request.path.startswith('/api/method/rehab.admin_') or request.path.startswith('/api/method/rehab.patient_v7_api.') or request.path.startswith('/api/method/rehab.clinical_v8_')):
        response.headers['Cache-Control']='no-store, private'
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Referrer-Policy']='same-origin'
