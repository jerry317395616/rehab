"""Business navigation enabled in the new console, independent of authorization."""
import json
from pathlib import Path

from rehab.role_catalog import BILLING, BOOKING, LEAD, PHYSICIAN, THERAPIST, workstation_jobs

INTAKE_VISITS = (("Report", "Rehab Patient Visits"), ("DocType", "Patient Encounter"))
INTAKE_PROFILES = (("Report", "Rehab Patient Registration"), ("DocType", "Patient"))
DOCTOR_WORKSTATION = ("Report", "Rehab Doctor Workstation")
TREATMENT_BOOKING = ("DocType", "Rehab Treatment Task")
THERAPIST_STATION = ("Page", "rehab-treatment-workstation")
ASSESSMENT = ("Page", "rehab-assessments")
ROSTER_PLAN = ("DocType", "Rehab Staff Roster Plan")
ROSTER_SLOT = ("DocType", "Rehab Staff Roster Slot")
DISPATCH = ("DocType", "Rehab Team Dispatch Item")
CHARGING = ("DocType", "Sales Invoice")
WORKSTATION_TARGETS = {
    PHYSICIAN: (DOCTOR_WORKSTATION, *INTAKE_VISITS, *INTAKE_PROFILES),
    BOOKING: (*INTAKE_VISITS, *INTAKE_PROFILES, TREATMENT_BOOKING),
    THERAPIST: (THERAPIST_STATION, ASSESSMENT),
    BILLING: (CHARGING,),
    LEAD: (DISPATCH, ROSTER_PLAN, ROSTER_SLOT, TREATMENT_BOOKING,
           ("DocType", "Rehab Therapy Team"), ("DocType", "Rehab Resource")),
}


def require_workstation(target):
    """Narrow dedicated console entry points. Native access is checked separately."""
    import frappe
    from rehab.charge_access import roles

    if frappe.session.user == "Administrator":
        return
    # A dispatch list may call order access once per row. Only reuse the
    # job projection within this HTTP request and for this actor.
    request = getattr(getattr(frappe, "local", None), "request", None)
    cached = getattr(request, "_rehab_workstation_jobs", None)
    if cached and cached[0] == frappe.session.user:
        jobs = cached[1]
    else:
        jobs = workstation_jobs(roles())
        if request is not None:
            request._rehab_workstation_jobs = (frappe.session.user, jobs)
    if jobs and not any(target in WORKSTATION_TARGETS[job] for job in jobs):
        frappe.throw("当前岗位无权使用此康复工作台。", frappe.PermissionError)


def definition():
    return json.loads(Path(__file__).with_name('setup_defaults').joinpath('console_menu.json').read_text(encoding='utf-8'))


def filter_sidebars(sidebars):
    # Keep native site/user arrangement, names and order. This is only the app's
    # feature availability boundary; Ione applies the existing permission policy.
    allowed = {(item['link_type'], item['link_to'])
               for section in definition()['sections'] for item in section['items']}
    result = {}
    changed = False
    for shell, sidebar in sidebars.items():
        if sidebar.get('app') != 'rehab':
            result[shell] = sidebar
            continue
        rows = [row for row in sidebar.get('items', [])
                if row.get('type') in ('Section Break', 'Spacer')
                or (row.get('link_type'), row.get('link_to')) in allowed]
        # A native section owns child rows until the next Section Break; root
        # entries do not end that section. Preserve that exact state machine.
        section = None
        populated = set()
        for index, row in enumerate(rows):
            if row.get('type') == 'Section Break':
                section = index
            elif section is not None and row.get('child') and row.get('type') != 'Spacer':
                populated.add(section)
        rows = [row for index, row in enumerate(rows)
                if row.get('type') != 'Section Break' or index in populated]
        if rows == sidebar.get('items', []):
            result[shell] = sidebar
            continue
        changed = True
        if any(row.get('type') == 'Link' for row in rows):
            result[shell] = {**sidebar, 'items': rows}
    return result if changed else sidebars


def filter_doctor_navigation(module, show_workstation):
    excluded = set()
    for item in module["items"]:
        target = item.get("target") or {}
        if (target.get("type"), target.get("name")) == DOCTOR_WORKSTATION:
            excluded.add(item["id"])
    if not excluded or show_workstation():
        return
    remove_entries(module, excluded)


def workstation_navigation(module, job, *other_jobs):
    """Keep authorized workstation targets and both underlying intake forms."""
    priorities = tuple(target for role in (job, *other_jobs) for target in WORKSTATION_TARGETS[role])
    excluded = set()
    allowed_ids = {}
    for item in module["items"]:
        target = item.get("target") or {}
        key = target.get("type"), target.get("name")
        if key not in priorities:
            excluded.add(item["id"])
        else:
            allowed_ids.setdefault(key, item["id"])
    remove_entries(module, excluded)
    default = next((allowed_ids[key] for key in priorities if key in allowed_ids), None)
    if default:
        module["default_item_id"] = default
    else:
        module.pop("default_item_id", None)


def remove_entries(module, excluded):
    def visible(nodes):
        for node in nodes:
            if node.get("id") in excluded:
                continue
            if node.get("type") == "section":
                children = list(visible(node.get("children", ())))
                if any(child["type"] in ("section", "item") for child in children):
                    yield {**node, "children": children}
            else:
                yield node

    module["items"] = [item for item in module["items"] if item["id"] not in excluded]
    module["navigation"] = list(visible(module["navigation"]))


def personnel_navigation(module, rights):
    """Show one console entry and keep readable native item IDs for bookmarks."""
    sources = {"User": "user", "I-ONE Employee Directory": "employee", "Healthcare Practitioner": "practitioner"}
    aliases = {}
    for item in module["items"]:
        target = item.get("target", {})
        if target.get("type") == "DocType" and target.get("name") in sources:
            aliases[item["id"]] = sources[target["name"]]

    readable = {source for source in sources.values() if rights["can_read_" + source]}
    items = [item for item in module["items"] if item["id"] not in aliases or aliases[item["id"]] in readable]
    entry = dict(id="personnel", title="人员管理", target={"type": "Console", "name": "Personnel"})
    link = dict(entry, type="item", key="rehab-personnel", icon="users")
    navigation = []
    placed = False
    for node in module["navigation"]:
        if node["type"] != "section":
            if node.get("id") not in aliases:
                navigation.append(node)
            continue
        children = []
        home = node["title"] == "基础数据" and readable and not placed
        for child in node["children"]:
            if child.get("id") not in aliases:
                children.append(child)
            elif home and not placed:
                children.append(link)
                placed = True
        if home and not placed:
            children.append(link)
            placed = True
        if any(child["type"] == "item" for child in children):
            navigation.append({**node, "children": children})
    if readable:
        items.append(entry)
        if not placed:
            navigation.append(dict(type="section", key="rehab-personnel-section", title="基础数据", icon="database",
                                   indent=True, collapsible=True, show_arrow=True, keep_closed=False, children=[link]))
    return dict(items=items, navigation=navigation)


def install():
    import frappe

    if 'ione_core' not in frappe.get_installed_apps():
        return
    from ione_core.sidebar_defaults import install as install_defaults
    config = definition()
    install_defaults(config['module'], config['sections'], config['version'], label=config['label'])
    install_link(config["module"], "assessment_workstation", "rehab-assessments", "评估工作站", "Rehab Doctor Workstation", link_type="Page")
    install_link(config["module"], "treatment_booking", "Rehab Treatment Task", "治疗预约", "Rehab Team Dispatch Item")
    install_link(config["module"], "therapist_console", "rehab-treatment-workstation", "治疗师工作站", "Rehab Treatment Task", link_type="Page")
    install_link(config["module"], "treatment_resources", "Rehab Resource", "治疗资源档案", "Healthcare Practitioner")
    install_link(config["module"], "scale_bank", "rehab-assessment-library", "量表题库管理", "Therapy Type", link_type="Page")
    install_link(config["module"], "medical_templates", "rehab-medical-templates", "病历模板管理", "Therapy Type", link_type="Page")
    install_link(config["module"], "medical_template_categories", "rehab-medical-template-categories",
                 "病历文档分类", "rehab-medical-templates", link_type="Page")


def install_link(module, feature, target, label, after, link_type="DocType"):
    """Extend existing site menus while retaining their arrangement."""
    import frappe
    from frappe.desk.doctype.custom_sidebar.custom_sidebar import get_customization, save_site_sidebar

    marker = f"rehab.console_menu.{feature}:v1"
    if frappe.db.exists("Patch Log", {"patch": marker}):
        return
    current = get_customization(module, None)
    if not current:
        return
    sidebar = frappe.get_doc("Custom Sidebar", current.name)
    rows = [row.as_dict() for row in sidebar.sidebar_items]
    existing = next((row for row in rows if row.get("link_type") == link_type
                    and row.get("link_to") == target
                    and not row.get("route") and not row.get("filters") and not row.get("route_options")), None)
    anchor = next((row for row in rows if row.get("link_to") == after
                     and not row.get("hidden")), None)
    if not anchor:
        return
    if not existing or existing.get("hidden"):
        if existing:
            rows.remove(existing)
        item = {**(existing or {}), "type": "Link", "label": label, "link_type": link_type,
                "link_to": target, "child": anchor.get("child"), "hidden": 0}
        item.setdefault("added", 1)
        rows.insert(rows.index(anchor) + 1, item)
        save_site_sidebar(module, items=rows, label=sidebar.get("label"))
    frappe.get_doc({"doctype": "Patch Log", "patch": marker}).insert(ignore_permissions=True)
