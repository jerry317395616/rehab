import hashlib
from pathlib import Path

no_cache=1
PORTAL_ASSETS=('js/arrival_pass.js','css/patient_portal.css','js/patient_actions.js','js/patient_portal.js','js/patient_message_ui.js',
               'css/consent.css','js/consent_document.js','js/consent_patient.js',
               'css/assistant.css','js/assistant_ui.js','js/assistant_widget.js')


def portal_asset_version(public):
    return hashlib.sha256(b''.join((public/p).read_bytes() for p in PORTAL_ASSETS)).hexdigest()[:16]

def get_context(context):
    import frappe
    from frappe.sessions import get_csrf_token
    context.no_cache=1
    context.authenticated=frappe.session.user!='Guest'
    context.csrf_token=get_csrf_token() if context.authenticated else ''
    public=Path(__file__).resolve().parents[1]/'public'
    context.portal_version=portal_asset_version(public)
