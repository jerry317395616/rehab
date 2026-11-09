"""Identity projection for the same-origin console; native Frappe owns login."""
import frappe
from frappe.sessions import get_csrf_token

ALLOWED_ROLES = {
    'Rehab Manager', 'Rehab Physician', 'Rehab Clinical Reviewer', 'Rehab Therapist',
    'Rehab Auditor', 'Rehab Nurse', 'System Manager', 'Rehab System Administrator',
    'Rehab Security Reviewer', 'Rehab Operations Engineer', 'Rehab Business Approver',
    'Rehab Security Responsible',
}


@frappe.whitelist(allow_guest=True, methods=['GET'])
def get_session():
    user = frappe.session.user
    if user == 'Guest':
        frappe.throw('请先使用医院账号登录。', frappe.AuthenticationError)
    staff = frappe.db.get_value('User', user, ['enabled', 'user_type', 'full_name', 'user_image', 'email'], as_dict=True)
    roles = set(frappe.get_all('Has Role', filters={'parent': user, 'parenttype': 'User'}, pluck='role'))
    if roles:
        roles -= set(frappe.get_all('Role', filters={'name': ['in', list(roles)], 'disabled': 1}, pluck='name'))
    if not staff or not staff.enabled or staff.user_type != 'System User' or (user != 'Administrator' and not ALLOWED_ROLES.intersection(roles)):
        frappe.throw('当前账号没有康复应用访问权限。', frappe.PermissionError)
    return {
        'userid': user, 'name': staff.full_name or user, 'email': staff.email,
        'avatar': staff.user_image, 'roles': sorted(roles), 'site': frappe.local.site,
        'capabilities': {'can_admin': user == 'Administrator' or bool({'System Manager', 'Rehab System Administrator'}.intersection(roles))},
        'csrf_token': get_csrf_token(),
    }


def no_cache_response(response, request=None):
    request = request or getattr(frappe.local, 'request', None)
    if request and (request.path == '/console' or request.path.startswith('/console/')):
        response.headers['Cache-Control'] = 'private, no-store'
        response.headers['Pragma'] = 'no-cache'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'same-origin'
