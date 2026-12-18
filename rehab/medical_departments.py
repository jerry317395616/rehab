"""Clinical department masters: native authorization, shared identity and history."""

import frappe

from rehab import charge_access as A

TYPE = "Medical Department"
STATE = "rehab_disabled"
FIELDS = ("department", "patient_care_type", STATE)


def enabled(name, lock=False):
    if not name or not frappe.get_meta(TYPE).has_field(STATE):
        return True  # Upstream dependency installation precedes our custom field.
    return not frappe.db.get_value(TYPE, name, STATE, for_update=lock)


def assert_enabled(name):
    if not enabled(name, lock=True):
        A.fail("医疗科室已全局停用，不能用于新的科室选择。")


def state_right(doc):
    if not A.can(TYPE, "write", doc) or STATE not in A.fields(TYPE, [STATE], "write"):
        return False
    if frappe.session.user == "Administrator":
        return True
    active = A.roles()
    return any(row.permlevel == 1 and row.role in active and row.write
               and (not row.if_owner or (doc and doc.owner == frappe.session.user))
               for row in frappe.get_meta(TYPE).permissions)


def validate(doc, method=None):
    old = doc.get_doc_before_save()
    if old and doc.department != old.department:
        A.fail("科室名称同时是记录编号，请通过改名操作维护。")
    if doc.is_new():
        doc.department = A.text(doc.department)
    if not frappe.get_meta(TYPE).has_field(STATE):
        return
    doc.set(STATE, A.switch(doc.get(STATE) or 0))
    if doc.get(STATE) != (old.get(STATE) if old else 0):
        if not state_right(doc):
            A.fail("缺少医疗科室全局启停权限（第 1 级写入）。", frappe.PermissionError)
        if old and doc.get(STATE):
            from rehab.department_clinical import ensure_unused
            frappe.db.get_value(TYPE, old.name, "name", for_update=True)
            ensure_unused(old.name)


def protect_identity(doc, method=None, *args, **kwargs):
    # Includes child rows and dynamic links. Do not expose protected source names.
    frappe.db.get_value(TYPE, doc.name, "name", for_update=True)
    if A.linked(doc):
        A.fail("医疗科室已被引用，不能改名或删除，请使用停用。")
    if method == "before_rename" and (kwargs.get("merge") or (len(args) > 2 and args[2])):
        A.fail("医疗科室不能合并。")


def guard_selection(doc, method=None):
    """Protect newly selected links; never reinterpret unchanged historical data."""
    if doc.docstatus == 2:
        return
    old = doc.get_doc_before_save()
    old_rows = {r.name: r for r in old.get_all_children()} if old else {}
    for row, prior in [(doc, old), *[(r, old_rows.get(r.name)) for r in doc.get_all_children()]]:
        for field in row.meta.fields:
            if field.fieldtype != "Link" or field.options != TYPE:
                continue
            name = row.get(field.fieldname)
            if name and (not prior or prior.get(field.fieldname) != name):
                assert_enabled(name)


def capabilities(doc=None):
    return dict(
        can_create=A.can(TYPE, "create"),
        can_edit=A.can(TYPE, "write", doc),
        can_delete=A.can(TYPE, "delete", doc),
        can_state=state_right(doc),
        read_fields=A.fields(TYPE, FIELDS),
        write_fields=A.fields(TYPE, FIELDS, "write"),
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_entries(current=1, page_size=20, keyword="", patient_care_type="", disabled=None):
    A.require(TYPE, "read")
    fields = A.fields(TYPE, FIELDS)
    filters = {"name": ["like", A.like(keyword)]}
    if patient_care_type:
        if "patient_care_type" not in fields:
            A.fail("缺少照护类型字段权限。", frappe.PermissionError)
        filters["patient_care_type"] = A.text(patient_care_type)
    if disabled not in (None, ""):
        if STATE not in fields:
            A.fail("缺少全局状态字段权限。", frappe.PermissionError)
        filters[STATE] = A.integer(disabled, 0, 1)
    rows = A.query(TYPE, fields=["name", "modified", *fields], filters=filters,
                   order_by="modified desc,name", limit=A.integer(page_size),
                   offset=(A.integer(current, 1, 1000000) - 1) * A.integer(page_size))
    for row in rows:
        doc = frappe.get_lazy_doc(TYPE, row.name)
        row.update(can_edit=A.can(TYPE, "write", doc), can_delete=A.can(TYPE, "delete", doc),
                   can_state=state_right(doc))
    total = A.query(TYPE, fields=[{"COUNT": "name", "as": "total"}], filters=filters,
                    order_by=None, limit=1)
    return A.no_store(dict(data=rows, total=int(total[0].total) if total else 0,
                           success=True, **capabilities()))


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_entry(name):
    doc = A.checked(TYPE, name)
    fields = A.fields(TYPE, FIELDS)
    return A.no_store(dict(doc={k: doc.get(k) for k in ("name", "modified", *fields)},
                           **capabilities(doc)))


@frappe.whitelist(allow_guest=True, methods=["GET"])
def care_options(keyword=""):
    A.require(TYPE, "read")
    return A.no_store(A.link_options("Patient Care Type", keyword, TYPE, "patient_care_type"))


@frappe.whitelist(allow_guest=True, methods=["POST"])
def save_entry(data):
    data = A.payload(data, {"name", "modified", "values"})
    if data.get("name"):
        doc = A.checked(TYPE, data["name"], "write", lock=True)
        A.version(doc, data.get("modified"))
        allowed = ["patient_care_type"]
    else:
        A.require(TYPE, "create")
        doc = frappe.new_doc(TYPE)
        allowed = ["department", "patient_care_type"]
    values = A.payload(data.get("values"), A.fields(TYPE, allowed, "write"))
    if values.get("patient_care_type") and values["patient_care_type"] != doc.patient_care_type:
        A.validate_link("Patient Care Type", values["patient_care_type"], TYPE, "patient_care_type")
    doc.update(values)
    doc.save()
    A.audit(doc, "维护医疗科室基础资料")
    return A.no_store(dict(name=doc.name, modified=str(doc.modified)))


@frappe.whitelist(allow_guest=True, methods=["GET"])
def preview_action(name, action):
    if action not in ("state", "rename", "delete"):
        A.fail("未知科室操作。")
    doc = A.checked(TYPE, name, "delete" if action == "delete" else "write")
    if action == "state" and not state_right(doc):
        A.fail("缺少医疗科室全局启停权限。", frappe.PermissionError)
    if action != "state":
        protect_identity(doc)
    blocked = []
    if action == "state" and not doc.get(STATE):
        from rehab.department_clinical import blockers
        blocked = blockers(doc.name)
    # Only an integrity flag, never counts/names from unreadable clinical records.
    return A.no_store(dict(name=doc.name, modified=str(doc.modified),
        disabled=int(doc.get(STATE) or 0), blocked=blocked,
        message=("全局状态适用于所有机构。停用后，该科室不能被新的基础资料或临床开立选择；"
                 "已有记录和组织部门对应关系仍保留。重新启用不会启用已停用的对应关系。"
                 if action == "state" else "仅未被引用的科室可执行此操作，提交时会再次检查。")))


@frappe.whitelist(allow_guest=True, methods=["POST"])
def run_action(data):
    data = A.payload(data, {"name", "modified", "action", "disabled", "new_name", "confirmed"})
    action = data.get("action")
    if action not in ("state", "rename", "delete") or data.get("confirmed") is not True:
        A.fail("请先核实并确认科室操作。")
    doc = A.checked(TYPE, data.get("name"), "delete" if action == "delete" else "write", lock=True)
    A.version(doc, data.get("modified"))
    if action == "state":
        if not state_right(doc):
            A.fail("缺少医疗科室全局启停权限。", frappe.PermissionError)
        doc.set(STATE, A.switch(data.get("disabled")))
        doc.save()
        A.audit(doc, "全局停用医疗科室" if doc.get(STATE) else "全局启用医疗科室")
    else:
        protect_identity(doc)
        if action == "delete":
            frappe.delete_doc(TYPE, doc.name)
        else:
            if "department" not in A.fields(TYPE, ["department"], "write"):
                A.fail("缺少科室名称修改权限。", frappe.PermissionError)
            name = frappe.rename_doc(TYPE, doc.name, A.text(data.get("new_name")), merge=False)
            doc = frappe.get_doc(TYPE, name)
            A.audit(doc, "医疗科室改名", data["name"])
    return A.no_store(dict(name=doc.name))
