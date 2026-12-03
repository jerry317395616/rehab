"""Identity projection for the same-origin console; native Frappe owns login."""
from hashlib import sha256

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
    from rehab.role_catalog import physician_only
    staff = _staff()
    user = frappe.session.user
    roles = set(frappe.get_all('Has Role', filters={'parent': user, 'parenttype': 'User'}, pluck='role'))
    if roles:
        roles -= set(frappe.get_all('Role', filters={'name': ['in', list(roles)], 'disabled': 1}, pluck='name'))
    return {
        'userid': user, 'name': staff.full_name or user, 'email': staff.email,
        'avatar': staff.user_image, 'roles': sorted(roles), 'site': frappe.local.site,
        'physician_home': user != 'Administrator' and physician_only(roles),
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


def _sidebar_navigation(rows, shell):
    """Mirror Sidebar.nest_section_items after native permissions and arrangement."""
    roots = []
    section = None
    for row in rows:
        key = sha256((shell + '\0' + row['key']).encode()).hexdigest()
        if row.get('type') == 'Section Break':
            section = {
                'type': 'section', 'key': key, 'title': row.get('label') or '',
                'icon': row.get('icon') or None,
                **{field: bool(row.get(field)) for field in ('indent', 'collapsible', 'show_arrow', 'keep_closed')},
                'children': [],
            }
            roots.append(section)
            continue
        if row.get('type') == 'Spacer':
            node = {'type': 'divider', 'key': key}
        elif row.get('link_to') or row.get('url'):
            node = {'type': 'item', 'key': key, 'id': sha256(row['key'].encode()).hexdigest(),
                'title': row.get('label') or row.get('link_to') or frappe._('Link'), 'icon': row.get('icon') or None}
        else:
            continue
        # A root entry does not end the current section in the native renderer.
        target = section['children'] if section is not None and row.get('child') else roots
        target.append(node)
    return [node for node in roots if node['type'] != 'section' or any(child['type'] == 'item' for child in node['children'])]


def _framework_modules():
    from frappe.desk.doctype.sidebar.sidebar import SidebarContext, get_navigable_modules, resolve_sidebar
    from frappe.utils.modules import get_module_placement

    modules = [name for name in get_navigable_modules() if get_module_placement(name) == 'frappe']
    if not modules:
        return []
    context = SidebarContext.for_modules(modules, frappe.session.user)
    visible = {}
    for shell in context.bases:
        sidebar = resolve_sidebar(shell, frappe.session.user, context)
        if not sidebar or sidebar.app != 'frappe':
            continue
        module = visible.setdefault(sidebar.module, {'name': sidebar.module, 'title': frappe._(sidebar.module), 'items': [], 'navigation': []})
        module['navigation'].extend(_sidebar_navigation(sidebar.items, shell))
        seen = {item['id'] for item in module['items']}
        for row in sidebar.items:
            if row.get('type') in ('Section Break', 'Spacer') or not (row.get('link_to') or row.get('url')):
                continue
            item_id = sha256(row['key'].encode()).hexdigest()
            if item_id in seen:
                continue
            seen.add(item_id)
            module['items'].append({'id': item_id, 'title': row.get('label') or row.get('link_to') or frappe._('Link')})
    return [module for module in visible.values() if module['items']]


@frappe.whitelist(allow_guest=True, methods=['GET'])
def get_application(app_name):
    """Project only applications and module navigation allowed for the session user."""
    _staff()
    app = next((app for app in get_apps() if app.get('name') == app_name), None)
    if not app:
        frappe.throw('当前账号无法访问该应用。', frappe.PermissionError)
    return {
        'app': {key: app.get(key) for key in ('name', 'title', 'logo')},
        'supported': app_name == 'frappe',
        'modules': _framework_modules() if app_name == 'frappe' else [],
    }


def no_cache_response(response, request=None):
    request = request or getattr(frappe.local, 'request', None)
    if request and (request.path == '/console' or request.path.startswith('/console/')):
        response.headers['Cache-Control'] = 'private, no-store'
        response.headers['Pragma'] = 'no-cache'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'same-origin'
