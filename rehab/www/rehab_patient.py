no_cache=1

def get_context(context):
    import hashlib
    from pathlib import Path
    import frappe
    from frappe.sessions import get_csrf_token
    context.no_cache=1
    context.authenticated=frappe.session.user!='Guest'
    context.csrf_token=get_csrf_token() if context.authenticated else ''
    public=Path(__file__).resolve().parents[1]/'public'
    context.portal_version=hashlib.sha256(b''.join((public/p).read_bytes() for p in ('css/patient_portal.css','js/patient_actions.js','js/patient_portal.js','css/assistant.css','js/assistant_ui.js','js/assistant_widget.js'))).hexdigest()[:16]
