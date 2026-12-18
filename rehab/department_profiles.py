"""Organization metadata. The native nested set remains the sole source of hierarchy."""

import json
import frappe
from frappe.model.naming import make_autoname
from rehab import charge_access as A

PROFILE = "Rehab Department Profile"
CHANGE = "Rehab Department Change"
CATEGORIES = ("临床", "康复治疗", "医技", "护理", "行政", "财务", "后勤", "其他")
SCOPES = ("本人", "本部门", "本部门及下级", "指定部门", "本机构")
LABELS = dict(
    short_name="简称",
    category="分类",
    manager="负责人",
    phone="电话",
    office="办公地点",
    established="成立日期",
    sort_order="显示顺序",
    notes="说明",
    default_medical="默认医疗科室",
    scope="人员查看范围",
    managed="指定部门",
)


def installed():
    return frappe.db.table_exists(PROFILE) and frappe.db.table_exists(CHANGE)


def record(code, action, summary):
    # Only the service appends events. Frappe's owner/creation are set on insertion.
    frappe.get_doc(
        dict(
            doctype=CHANGE,
            name=frappe.generate_hash(length=20),
            department_code=code,
            action_label=action,
            summary=summary,
        )
    ).db_insert()


def profiles(names):
    if not names:
        return {}
    return {
        r.organization: dict(code=r.name, **json.loads(r.profile_json))
        for r in frappe.get_all(
            PROFILE,
            filters={"organization": ["in", list(names)]},
            fields=["name", "organization", "profile_json"],
            limit=None,
        )
    }


def ensure(name):
    existing = frappe.db.get_value(PROFILE, {"organization": name}, "name", for_update=True)
    if existing:
        return existing
    code = make_autoname("BM-.#####")
    frappe.get_doc(
        dict(doctype=PROFILE, name=code, organization=name, profile_json="{}")
    ).db_insert()
    return code


def install():
    if not installed():
        return
    for name in frappe.get_all(
        "Department",
        filters={"company": ["is", "set"]},
        pluck="name",
        order_by="creation asc, name asc",
    ):
        ensure(name)


def write(name, updates):
    code = ensure(name)
    data = json.loads(frappe.db.get_value(PROFILE, code, "profile_json", for_update=True))
    fields = [
        label for key, label in LABELS.items() if key in updates and updates[key] != data.get(key)
    ]
    if fields:
        data.update(updates)
        frappe.db.set_value(PROFILE, code, "profile_json", json.dumps(data, ensure_ascii=False))
        record(code, "更新部门资料", "、".join(fields))
    return code


def on_insert(doc, method=None):
    if doc.company and installed():
        record(ensure(doc.name), "新增部门", doc.name)


def on_update(doc, method=None):
    old = doc.get_doc_before_save()
    if old and doc.company and installed():
        changes = []
        if doc.disabled != old.disabled:
            changes.append("停用" if doc.disabled else "启用")
        if doc.parent_department != old.parent_department:
            changes.append("调整上级部门")
        if doc.is_group != old.is_group:
            changes.append("调整分组类型")
        if changes:
            record(ensure(doc.name), "变更组织结构", "、".join(changes))


def renamed(doc, method, old, new, merge=False, *args, **kwargs):
    if not installed():
        return
    code = frappe.db.get_value(PROFILE, {"organization": old}, "name", for_update=True)
    if code:
        if merge:
            A.fail("已建立部门档案，不能直接合并。")
        frappe.db.set_value(PROFILE, code, "organization", new)
        record(code, "部门重命名", f"{old} → {new}")


def removed(doc, method=None):
    if installed():
        code = frappe.db.get_value(PROFILE, {"organization": doc.name}, "name", for_update=True)
        if code:
            record(code, "删除空部门", doc.name)
            frappe.db.delete(PROFILE, {"name": code})


def guard(doc, method=None):
    old = doc.get_doc_before_save()
    if not old or not installed():
        return
    if old.company and old.company != doc.company:
        A.fail("组织部门不能跨机构变更归属。")
    if not doc.company or old.disabled or not doc.disabled:
        return
    from rehab import department_mapping as links

    links.lock_company(doc.company)
    blocks = disable_blocks(doc.name, lock=True)
    if blocks:
        A.fail("请先处理" + "、".join(blocks) + "后再停用。")


def disable_blocks(name, lock=False):
    # Never disclose names/counts for sources outside the caller's data scope.
    from rehab import department_mapping as links

    return [
        label
        for dt, filters, label in [
            ("Department", dict(parent_department=name, disabled=0), "启用的下级部门"),
            ("Employee", dict(department=name, status="Active"), "在职人员"),
            (links.TYPE, dict(department=name, disabled=0), "启用的医疗科室关联"),
        ]
        if frappe.db.get_value(dt, filters, "name", for_update=lock)
    ]


def mapping_change(doc, method=None):
    if not installed():
        return
    old = doc.get_doc_before_save()
    if old and old.disabled == doc.disabled:
        return
    if doc.disabled:
        info = profiles([doc.department]).get(doc.department, {})
        if info.get("default_medical") == doc.medical_department:
            write(doc.department, dict(default_medical=""))
    record(
        ensure(doc.department),
        "停用科室关联" if doc.disabled else "启用科室关联",
        "医疗科室关联已调整",
    )


def default_for(name):
    return profiles([name]).get(name, {}).get("default_medical") if installed() else None
