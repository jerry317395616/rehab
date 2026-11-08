"""Native roles, application-menu visibility, and audited user assignments."""

import re
import uuid

import frappe
from frappe.utils import cint

from rehab import admin_api as admin
from rehab.admin_policy import COMMAND, RECORD, TECH_ROLES, canonical, digest, identifier
from rehab.patient_v7_api import live_roles
from rehab.protocol_api import actor_lock

KIND = "role_menu"
PREFIX = "Rehab Menu - "
SYSTEM_ROLES = {"Administrator", "System Manager", "All", "Guest", "Desk User"}
MENUS = {
    "01": ("我的工作台", "科室工作台", "消息中心"),
    "02": ("患者列表", "全景档案", "疗程管理", "风险筛查", "临床转介"),
    "03": ("康复评估", "评估报告", "目标与方案", "医嘱管理", "临床路径", "多学科协作"),
    "04": ("治疗排程", "签到候诊", "治疗工作站", "交接与异常", "护理工作站", "执行记录"),
    "05": ("中医工作站", "运动与作业治疗", "言语与吞咽康复", "老年综合评估", "VR认知训练", "脑机接口与科研"),
    "07": ("文书中心", "签署与归档", "质控工作台", "问题整改", "指标与规则"),
    "08": ("计费工作台", "对账与退费", "收费目录", "医保规则"),
    "09": ("运营分析", "工作量与绩效", "报表中心", "学科运营"),
    "10": ("设备台账", "设备运维", "设备接入"),
    "12": ("组织与人员", "角色与权限", "基础字典", "流程与排程规则", "接口与数据", "安全与审计", "运行维护",
           "治疗组管理", "医嘱项目管理", "治疗项目管理", "专项字段模板", "穴位字典", "人员项目对照", "病历模板管理", "排班计划管理", "排班明细管理", "智能排程规则"),
}
GROUPS = {"01": "工作台", "02": "患者中心", "03": "诊疗与评估", "04": "治疗管理", "05": "专科与科研",
          "07": "文书与质控", "08": "费用与医保", "09": "科室运营", "10": "设备管理", "12": "系统管理"}
DESK_MENUS = {
    "患者服务": {
        "/desk/rehab-followups": "随访管理",
        "/desk/rehab-followup-bank": "随访题库",
        "/desk/rehab-menu-guide/v3-06-02": "家庭训练",
        "/desk/rehab-menu-guide/v3-06-03": "宣教管理",
        "/desk/rehab-patient-services": "服务与授权",
    },
    "知识与模板": {
        "/desk/rehab-assessment-library": "量表管理",
        "/desk/rehab-menu-guide/v3-11-02": "诊疗模板",
        "/desk/rehab-knowledge": "专业知识库",
        "/desk/rehab-assistant": "AI辅助",
    },
}
MENU_PATHS = (
    {f"/{group}/{idx:02}" for group, titles in MENUS.items() for idx in range(1, len(titles) + 1)}
    | {path for menu in DESK_MENUS.values() for path in menu}
)
CAPABILITIES = {
    "01": "workbench_modules", "02": "patient_modules", "03": "clinical_modules", "04": "treatment_modules",
    "05": "specialty_modules", "07": "document_modules", "08": "billing_modules", "09": "operations_modules",
    "10": "equipment_modules", "12": "modules",
}


def can_manage():
    user = frappe.session.user
    return user == "Administrator" or (
        "System Manager" in frappe.get_roles(user) and frappe.has_permission("Role", "write")
    )


def authority():
    actor = admin.authority("02", write=True)
    if not can_manage():
        admin.deny("仅获准维护原生角色的系统管理人员可以办理。")
    return actor


def config_name(role):
    rows = frappe.db.sql(
        f"""SELECT name FROM `tab{RECORD}`
            WHERE module_code='02' AND kind=%s AND title=%s AND status='Active' LIMIT 2""",
        (KIND, role), pluck=True,
    )
    if len(rows) > 1:
        frappe.throw("存在重复角色配置，请先核对角色记录。")
    return rows[0] if rows else None


def configuration(role):
    name = config_name(role)
    return frappe.get_doc(RECORD, name, for_update=True) if name else None


def restricted_menu_paths():
    if frappe.session.user == "Administrator":
        return None
    roles = sorted(live_roles() - SYSTEM_ROLES)
    if not roles:
        return None
    rows = frappe.get_all(
        RECORD, filters={"module_code": "02", "kind": KIND, "status": "Active", "title": ["in", roles]},
        fields=["data_json"], limit_page_length=0,
    )
    policies = [admin.parsed(row.data_json, {}) for row in rows]
    restricted = [policy for policy in policies if policy.get("restricted") is True]
    return {path for policy in restricted for path in policy.get("menus", []) if path in MENU_PATHS} if restricted else None


def apply_visibility(boot):
    from rehab.acupoint_dictionary_api import can_access as can_access_dictionary
    from rehab.care_template_api import can_access as can_access_templates
    from rehab.permissions import is_manager
    from rehab.medical_templates import can_access as can_access_medical_templates
    caps = boot["capabilities"]
    caps["role_management"] = can_manage()
    caps["team_management"] = is_manager() or "01" in caps.get("modules", [])
    caps["order_item_management"] = "03" in caps.get("modules", []) and (
        boot["user"] == "Administrator" or bool(TECH_ROLES.intersection(boot["roles"]))
    )
    caps["therapy_item_management"] = caps["order_item_management"]
    caps["clinical_template_management"] = can_access_templates()
    caps["acupoint_dictionary_management"] = can_access_dictionary()
    caps["staff_project_management"] = is_manager() or "01" in caps.get("modules", [])
    caps["medical_template_management"] = can_access_medical_templates()
    caps["roster_plan_management"] = is_manager()
    caps["roster_detail_management"] = caps["roster_plan_management"]
    caps["optimization_rule_management"] = is_manager()
    visible = restricted_menu_paths()
    if visible is None:
        return boot
    caps["visible_desk_paths"] = sorted(path for path in visible if path.startswith("/desk/"))
    caps["team_management"] = caps["team_management"] and "/12/08" in visible
    caps["order_item_management"] = caps["order_item_management"] and "/12/09" in visible
    caps["therapy_item_management"] = caps["therapy_item_management"] and "/12/10" in visible
    caps["clinical_template_management"] = caps["clinical_template_management"] and "/12/11" in visible
    caps["acupoint_dictionary_management"] = caps["acupoint_dictionary_management"] and "/12/12" in visible
    caps["staff_project_management"] = caps["staff_project_management"] and "/12/13" in visible
    caps["medical_template_management"] = caps["medical_template_management"] and "/12/14" in visible
    caps["roster_plan_management"] = caps["roster_plan_management"] and "/12/15" in visible
    caps["roster_detail_management"] = caps["roster_detail_management"] and "/12/16" in visible
    caps["optimization_rule_management"] = caps["optimization_rule_management"] and "/12/17" in visible
    for group, capability in CAPABILITIES.items():
        caps[capability] = [code for code in caps.get(capability, []) if f"/{group}/{code}" in visible]
    return boot


def role_row(role, doc=None):
    data = admin.parsed(doc.data_json, {}) if doc else {}
    return dict(
        name=role.name, label=data.get("label") or role.name, code=data.get("code"),
        managed=bool(data.get("managed")), restricted=bool(data.get("restricted")),
        menus=data.get("menus") or [], disabled=bool(role.disabled),
        version=str(doc.modified if doc else role.modified), protected=role.name in SYSTEM_ROLES,
    )


@frappe.whitelist(methods=["GET"])
def list_roles(search="", page=1):
    authority()
    page = max(1, cint(page))
    rows = frappe.get_list("Role", fields=["name", "modified", "disabled"],
                           order_by="name asc", page_length=0)
    config_rows = frappe.get_all(RECORD, filters={"module_code": "02", "kind": KIND, "status": "Active"},
                                 fields=["title", "data_json", "modified"], limit_page_length=0)
    configs = {row.title: row for row in config_rows}
    roles = [role_row(row, configs.get(row.name)) for row in rows]
    term = str(search or "").strip()[:100].casefold()
    roles = [row for row in roles if term in row["name"].casefold() or term in row["label"].casefold()]
    start = (page - 1) * 20
    return dict(rows=roles[start:start + 20], total=len(roles))


@frappe.whitelist(methods=["GET"])
def menu_options():
    authority()
    return [
        dict(label=GROUPS[group], options=[
            dict(value=f"/{group}/{idx:02}", label=title)
            for idx, title in enumerate(titles, 1)
        ]) for group, titles in MENUS.items()
    ] + [
        dict(label=group, options=[dict(value=path, label=label) for path, label in links.items()])
        for group, links in DESK_MENUS.items()
    ]


def log_config(role, doc, data, action, request_id):
    before = admin.project(doc) if doc else {}
    if not doc:
        doc = frappe.get_doc(dict(doctype=RECORD, module_code="02", kind=KIND,
                                  title=role.name, created_by=frappe.session.user, revision=0))
    doc.status = "Revoked" if action == "删除角色" else "Active"
    doc.data_json = canonical(data)
    doc.result_json = canonical({"role": role.name, "operation": action})
    doc.last_edited_by = frappe.session.user
    doc.revision = cint(doc.revision) + 1
    admin.save_doc(doc)
    admin.append_event(doc, action, request_id, before)
    return doc


@frappe.whitelist(methods=["POST"])
@admin.atomic
@admin.validated
def save_role(label, menus, restricted=False, name=None, code=None, expected_version=None):
    authority()
    if not isinstance(label, str) or not 1 <= len(label.strip()) <= 80:
        frappe.throw("角色名称须为 1 至 80 个字符。")
    menus = admin.parsed(menus, [])
    if not isinstance(menus, list) or len(menus) > len(MENU_PATHS) or any(
        not isinstance(path, str) or path not in MENU_PATHS for path in menus
    ):
        frappe.throw("请选择有效的康复菜单。")
    if type(restricted) is not bool:
        frappe.throw("请选择是否按角色限制菜单。")
    if name:
        role = frappe.get_doc("Role", identifier(name), for_update=True)
        role.check_permission("write")
        if role.name in SYSTEM_ROLES:
            admin.deny("此系统角色由原生权限管理维护。")
        doc = configuration(role.name)
        previous = role_row(role, doc)
        if expected_version != previous["version"]:
            frappe.throw("角色配置已更新，请刷新后编辑。")
        managed = previous["managed"]
        code = previous["code"]
        label = label.strip() if managed else role.name
    else:
        code = str(code or "").strip().upper()
        if not re.fullmatch(r"[A-Z0-9_-]{2,40}", code):
            frappe.throw("角色编码须为 2 至 40 位字母、数字、下划线或连字符。")
        role = frappe.get_doc(dict(doctype="Role", role_name=PREFIX + code, desk_access=1)).insert()
        doc, managed = None, True
        label = label.strip()
    data = dict(label=label, code=code, managed=managed, restricted=restricted, menus=sorted(set(menus)))
    saved = log_config(role, doc, data, "修改角色" if name else "新增角色", str(uuid.uuid4()))
    return role_row(role, saved)


@frappe.whitelist(methods=["POST"])
@admin.atomic
@admin.validated
def delete_role(name, expected_version):
    authority()
    role = frappe.get_doc("Role", identifier(name), for_update=True)
    role.check_permission("delete")
    doc = configuration(role.name)
    row = role_row(role, doc)
    if not row["managed"] or not role.name.startswith(PREFIX):
        admin.deny("仅可删除本功能创建的角色。")
    if row["version"] != expected_version:
        frappe.throw("角色配置已更新，请刷新后删除。")
    remove_unused_profile(role.name)
    if frappe.db.exists("Has Role", {"role": role.name}):
        frappe.throw("角色仍有关联用户或角色配置，请先撤销分配。")
    frappe.delete_doc("Role", role.name)
    log_config(role, doc, admin.parsed(doc.data_json, {}), "删除角色", str(uuid.uuid4()))
    return {"deleted": True}


@frappe.whitelist(methods=["GET"])
@admin.validated
def users(search="", role=None):
    actor = authority()
    if not isinstance(search, str):
        frappe.throw("用户搜索词无效。")
    pattern = "%" + search[:100] + "%"
    rows = frappe.get_list("User", fields=["name", "full_name"],
        filters={"enabled": 1, "user_type": "System User", "name": ["not in", ["Administrator", "Guest", actor["user"]]]},
        or_filters={"name": ["like", pattern], "full_name": ["like", pattern]},
        order_by="full_name asc, name asc", page_length=40)
    assigned = set()
    if role and rows:
        role = identifier(role, "角色")
        assigned = set(frappe.get_all("Has Role", filters={"parenttype": "User", "role": role,
                                                           "parent": ["in", [row.name for row in rows]]},
                                      pluck="parent", limit_page_length=0))
    return [dict(value=row.name, label=row.full_name or row.name, assigned=row.name in assigned) for row in rows]


def published_profile(role):
    rows = frappe.db.sql(
        f"""SELECT name FROM `tab{RECORD}` WHERE module_code='02' AND kind='role_profile' AND status='Active'
            AND JSON_UNQUOTE(JSON_EXTRACT(result_json, '$.activation.name'))=%s LIMIT 2""",
        role, pluck=True,
    )
    if len(rows) != 1:
        frappe.throw("未找到该角色唯一有效的已发布版本。")
    profile = frappe.get_doc(RECORD, rows[0], for_update=True)
    admin.authority("02", write=True, company=profile.company)
    from rehab.admin_demo_scope import demo_company
    if demo_company(profile.company):
        admin.deny("演示机构的权限配置不能用于正式授权。")
    if admin.parsed(profile.result_json, {}).get("activation", {}).get("name") != role:
        frappe.throw("角色发布版本已发生变化。")
    return profile


def assignment_profile_name(role):
    return "Rehab Batch - " + digest(role)[:32]


def assignment_profile(role, create=False):
    name = assignment_profile_name(role)
    if frappe.db.exists("Role Profile", name):
        doc = frappe.get_doc("Role Profile", name, for_update=True)
        doc.check_permission("read")
        if [row.role for row in doc.roles] != [role]:
            admin.deny("批量授权角色模板已被修改，请核对原生配置。")
        return doc
    if create:
        return frappe.get_doc(dict(doctype="Role Profile", role_profile=name, roles=[dict(role=role)])).insert()
    return None


def remove_unused_profile(role):
    profile = assignment_profile(role)
    if profile and not frappe.db.exists("User Role Profile", {"role_profile": profile.name}):
        frappe.delete_doc("Role Profile", profile.name)


def change_assignment(target, role, grant=True):
    if target.get("role_profiles"):
        if grant:
            profile = assignment_profile(role, create=True)
            target.append("role_profiles", {"role_profile": profile.name})
        else:
            name = assignment_profile_name(role)
            managed = [row for row in target.role_profiles if row.role_profile == name]
            if not managed:
                frappe.throw("此用户的角色来自已有角色模板，请通过对应模板维护。")
            assignment_profile(role)
            for row in managed:
                target.remove(row)
    if grant:
        target.append("roles", {"role": role})
    else:
        for row in list(target.roles):
            if row.role == role:
                target.remove(row)
    target.save()
    applied = frappe.db.exists("Has Role", {"parenttype": "User", "parent": target.name, "role": role})
    if bool(applied) != grant:
        frappe.throw("此用户的角色仍由其他角色模板控制，请先核对其角色模板。")


@frappe.whitelist(methods=["POST"])
@admin.atomic
@admin.validated
def batch_users(role, users, operation, request_id):
    authority()
    try:
        request_id = str(uuid.UUID(str(request_id)))
    except (TypeError, ValueError):
        frappe.throw("批量请求号无效。")
    users = admin.parsed(users, [])
    if not isinstance(users, list) or not 1 <= len(users) <= 100:
        frappe.throw("每次请选择 1 至 100 位用户。")
    selected = sorted({identifier(user, "用户") for user in users})
    if operation not in ("grant", "revoke"):
        frappe.throw("批量操作类型无效。")
    actor_lock()
    actor = authority()
    if any(user in {"Administrator", "Guest", actor["user"]} for user in selected):
        admin.deny("不能通过批量操作变更本人或系统账号。")
    role_name = identifier(role, "角色")
    key = digest([actor["user"], request_id])
    fingerprint = digest(["role.batch_users", role_name, selected, operation])
    if frappe.db.exists(COMMAND, key):
        old = frappe.get_doc(COMMAND, key)
        if old.request_digest != fingerprint:
            frappe.throw("此请求号已用于另一批授权。")
        return admin.parsed(old.receipt_json, {})
    profile = published_profile(role_name) if operation == "grant" and role_name.startswith("Rehab Custom - ") else None
    role = frappe.get_doc("Role", role_name, for_update=True)
    role.check_permission("write")
    if role.name in SYSTEM_ROLES or operation == "grant" and role.disabled:
        admin.deny("当前角色不允许此批量操作。")
    config = configuration(role.name)
    menu_only = role_row(role, config)["managed"] and role.name.startswith(PREFIX)
    if menu_only and operation == "grant" and any(
        frappe.db.exists(doctype, {"role": role.name}) for doctype in ("DocPerm", "Custom DocPerm")
    ):
        admin.deny("此菜单角色已有原生文档权限，请核对原生角色设置后再分配。")
    if not profile and not menu_only and actor["user"] != "Administrator" and role.name not in actor["roles"]:
        admin.deny("批量分配须核对分配人已持有的岗位角色。")
    changed = []
    for name in selected:
        target = frappe.get_doc("User", name, for_update=True)
        target.check_permission("read")
        target.check_permission("write")
        if not target.enabled or target.user_type != "System User":
            frappe.throw("批量操作只接受已启用的院内账号。")
        roles = [row for row in target.roles if row.role == role.name]
        if profile:
            from rehab.admin_commands import assign_role
            if not assign_role(profile, name, actor, grant=change_assignment)["already_present"]:
                changed.append(name)
            continue
        grant = operation == "grant"
        if grant == bool(roles):
            continue
        change_assignment(target, role.name, grant)
        frappe.clear_cache(user=name)
        changed.append(name)
    if operation == "revoke":
        remove_unused_profile(role.name)
    action = "批量授权" if operation == "grant" else "批量撤权"
    record = profile.name if profile else config.name if config else None
    event = frappe.get_doc(dict(doctype=admin.EVENT, record=record, module_code="02", kind=KIND, action=action,
        actor=actor["user"], request_id=request_id, before_json="{}",
        after_json=canonical(dict(role=role.name, users=changed, requested=len(selected)))))
    admin.save_doc(event)
    receipt = dict(request_id=request_id, changed=len(changed), unchanged=len(selected)-len(changed))
    admin.save_doc(frappe.get_doc(dict(doctype=COMMAND, name=key, actor=actor["user"], record=record,
        request_id=request_id, request_digest=fingerprint, receipt_json=canonical(receipt))))
    return receipt
