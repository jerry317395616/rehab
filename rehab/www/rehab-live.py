no_cache=1


def get_context(context):
    from pathlib import Path
    import hashlib
    import frappe
    from frappe.sessions import get_csrf_token
    context.no_cache=1
    context.authenticated=frappe.session.user!='Guest'
    context.csrf_token=get_csrf_token() if context.authenticated else ''
    public=Path(__file__).resolve().parents[1]/'public'
    context.live_version=hashlib.sha256(b''.join((public/p).read_bytes() for p in (
        'css/live.css','js/live_player.js','js/live_viewer.js','vendor/hls/hls.light.min.js'))).hexdigest()[:16]
