"""Single-purpose page; credentials and patient data never enter page HTML."""
no_cache=1
def get_context(context):
 import frappe
 from frappe.sessions import get_csrf_token
 context.no_cache=1;context.authenticated=frappe.session.user!='Guest'
 context.csrf_token=get_csrf_token() if context.authenticated else ''
