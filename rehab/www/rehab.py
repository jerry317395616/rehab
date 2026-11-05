"""App-owned SPA shell; Frappe remains the only login/session authority."""
import json
from pathlib import Path
import frappe
from frappe.sessions import get_csrf_token

no_cache=1

def get_context(context):
    context.no_cache=1
    if frappe.session.user=='Guest':
        frappe.local.flags.redirect_location='/login?redirect-to=%2Frehab%2F12%2F01'
        raise frappe.Redirect
    staff=frappe.db.get_value('User',frappe.session.user,['enabled','user_type'],as_dict=True)
    if not staff or not staff.enabled or staff.user_type!='System User':frappe.throw('仅院内工作人员可进入康复桌面。',frappe.PermissionError)
    manifest=Path(__file__).resolve().parents[1]/'public/frontend/manifest.json'
    context.frontend=json.loads(manifest.read_text(encoding='utf-8'))
    context.csrf_token=get_csrf_token()

def no_cache_response(response,request=None):
    request=getattr(frappe.local,'request',None)
    if request and (request.path=='/rehab' or request.path.startswith('/rehab/') or request.path.startswith('/api/method/rehab.admin_')):
        response.headers['Cache-Control']='no-store, private'
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Referrer-Policy']='same-origin'
