"""Identity projection for the same-origin console; native Frappe owns login."""
import frappe
from frappe.sessions import get_csrf_token

def _staff():
    user = frappe.session.user
    if user == 'Guest':
        frappe.throw('请先使用医院账号登录。', frappe.AuthenticationError)
    staff = frappe.db.get_value('User', user, ['enabled', 'user_type', 'full_name', 'user_image', 'email'], as_dict=True)
    if not staff or not staff.enabled or staff.user_type != 'System User':
        frappe.throw('当前账号无法访问应用桌面。', frappe.PermissionError)
    return staff


@frappe.whitelist(allow_guest=True, methods=['GET'])
def get_session():
    staff = _staff()
    user = frappe.session.user
    roles = set(frappe.get_all('Has Role', filters={'parent': user, 'parenttype': 'User'}, pluck='role'))
    if roles:
        roles -= set(frappe.get_all('Role', filters={'name': ['in', list(roles)], 'disabled': 1}, pluck='name'))
    return {
        'userid': user, 'name': staff.full_name or user, 'email': staff.email,
        'avatar': staff.user_image, 'roles': sorted(roles), 'site': frappe.local.site,
        'capabilities': {'can_admin': user == 'Administrator' or bool({'System Manager', 'Rehab System Administrator'}.intersection(roles))},
        'csrf_token': get_csrf_token(),
    }


@frappe.whitelist(allow_guest=True, methods=['GET'])
def get_apps():
    """Keep native apps and include the framework's permission-checked registration."""
    _staff()
    from frappe.apps import get_apps as native_get_apps
    apps = native_get_apps()
    # Native discovery deliberately skips frappe, even though it registers an app.
    if any(app.get('name') == 'frappe' for app in apps) or 'frappe' not in frappe.get_active_apps():
        return apps
    for detail in frappe.get_hooks('add_to_apps_screen', app_name='frappe'):
        permission = detail.get('has_permission')
        if permission and not frappe.get_attr(permission)():
            continue
        # Native discovery is request-cached; never append to its shared list.
        apps = [*apps, {
            'name': 'frappe', 'logo': detail.get('logo'),
            'title': frappe._(detail.get('title')), 'route': detail.get('route'),
        }]
    return apps


def no_cache_response(response, request=None):
    request = request or getattr(frappe.local, 'request', None)
    if request and (request.path == '/console' or request.path.startswith('/console/')):
        response.headers['Cache-Control'] = 'private, no-store'
        response.headers['Pragma'] = 'no-cache'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'same-origin'
