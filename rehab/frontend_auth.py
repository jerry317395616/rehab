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
    from rehab.role_catalog import PHYSICIAN, workstation_jobs
    staff = _staff()
    user = frappe.session.user
    roles = set(frappe.get_all('Has Role', filters={'parent': user, 'parenttype': 'User'}, pluck='role'))
    if roles:
        roles -= set(frappe.get_all('Role', filters={'name': ['in', list(roles)], 'disabled': 1}, pluck='name'))
    jobs = workstation_jobs(roles) if user != 'Administrator' else ()
    return {
        'userid': user, 'name': staff.full_name or user, 'email': staff.email,
        'avatar': staff.user_image, 'roles': sorted(roles), 'site': frappe.local.site,
        'rehab_home': bool(jobs),
        'physician_home': jobs == (PHYSICIAN,),
        'capabilities': {'can_admin': user == 'Administrator' or bool({'System Manager', 'Rehab System Administrator'}.intersection(roles))},
        'csrf_token': get_csrf_token(),
    }


@frappe.whitelist(allow_guest=True, methods=['GET'])
def get_apps():
    from rehab.console.navigation import get_apps as visible_apps
    return visible_apps()


@frappe.whitelist(allow_guest=True, methods=['GET'])
def get_application(app_name):
    from rehab.console.navigation import get_application as visible_application
    return visible_application(app_name)
