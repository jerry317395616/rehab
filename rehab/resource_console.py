"""Maintain treatment rooms through the existing scheduling resource controller."""

from contextvars import ContextVar

import frappe

from rehab import charge_access as A
from rehab.assessment_rules import validate_note
from rehab.scheduling_writes import atomic_task_action, controlled_write

RESOURCE = "Rehab Resource"
ROOM = "Room"
EDIT = ("resource_name", "display_label", "company", "department", "area",
        "native_service_unit", "notes", "enabled")
REQUIRED = ("resource_name", "company", "department")
LINKS = {
    "company": "Company",
    "department": "Medical Department",
    "area": "Rehab Treatment Area",
    "native_service_unit": "Healthcare Service Unit",
}
_saving_room = ContextVar("resource_console_saving_room", default=None)


def managing_room(doc):
    return doc.doctype == RESOURCE and doc.resource_type == ROOM and _saving_room.get() is doc


def checked_room(name, right="read", lock=False):
    doc = A.checked(RESOURCE, name, right, lock)
    if doc.resource_type != ROOM:
        A.fail("请从设备台账维护治疗设备。", frappe.PermissionError)
    A.checked("Company", doc.company)
    A.checked("Medical Department", doc.department)
    return doc


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_options():
    A.require(RESOURCE, "read")
    fields = A.fields(RESOURCE, EDIT, "write")
    link_fields = [field for field, source in LINKS.items() if A.can(source, "read")]
    return A.no_store(dict(
        can_create=A.can(RESOURCE, "create") and set(REQUIRED).issubset(fields)
        and {"company", "department"}.issubset(link_fields),
        read_fields=A.fields(RESOURCE, EDIT), write_fields=fields,
        link_fields=link_fields,
    ))


@frappe.whitelist(allow_guest=True, methods=["GET"])
def list_rooms(current=1, page_size=20, keyword="", company="", department="", enabled=None):
    A.require(RESOURCE, "read")
    fields = A.fields(RESOURCE, EDIT)
    filters = {"resource_type": ROOM}
    for key in ("company", "department"):
        source = LINKS[key]
        A.require(source, "read")
        value = company if key == "company" else department
        if value:
            A.checked(source, value)
        filters[key] = value or ["in", [r.name for r in A.query(source, fields=["name"], limit=None)]]
    if enabled not in (None, ""):
        if "enabled" not in fields:
            A.fail("当前账号缺少场地状态读取权限。", frappe.PermissionError)
        filters["enabled"] = A.switch(int(enabled) if enabled in ("0", "1") else enabled)
    keyword = A.text(keyword, 120, empty=True)
    searchable = set(fields) & {"resource_name", "display_label"}
    match = {field: ["like", A.like(keyword)] for field in searchable} if keyword else None
    size = A.integer(page_size)
    offset = (A.integer(current, 1, 1000000) - 1) * size
    rows = A.query(RESOURCE, filters=filters, or_filters=match, fields=["name", "modified", *fields],
                   order_by="modified desc,name", limit=size, offset=offset)
    if A.can(RESOURCE, "write"):
        for row in rows:
            row.can_edit = A.can(RESOURCE, "write", frappe.get_lazy_doc(RESOURCE, row.name))
    counts = A.query(RESOURCE, filters=filters, or_filters=match,
                     fields=[{"COUNT": "name", "as": "total"}], order_by=None, limit=1)
    return A.no_store(dict(data=rows, total=counts[0].total if counts else 0, success=True))


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_room(name):
    doc = checked_room(name)
    return A.no_store(dict(
        room={field: doc.get(field) for field in ("name", "modified", *A.fields(RESOURCE, EDIT))},
        can_edit=A.can(RESOURCE, "write", doc),
    ))


@frappe.whitelist(allow_guest=True, methods=["GET"])
def search_options(field, keyword="", company="", department=""):
    A.require(RESOURCE, "read")
    if field not in LINKS or field not in A.fields(RESOURCE, EDIT):
        A.fail("没有场地关联字段读取权限。", frappe.PermissionError)
    source = LINKS[field]
    A.require(source, "read")
    filters = {}
    if field == "department" and company:
        from rehab.department_mapping import choices
        return A.no_store(choices(company,keyword))
    if field == "area":
        if not company or not department:
            return A.no_store([])
        A.checked("Company", company)
        A.checked("Medical Department", department)
        filters = dict(company=company, department=department, enabled=1)
    if field == "native_service_unit":
        if not company:
            return A.no_store([])
        A.checked("Company", company)
        filters = dict(company=company, is_group=0, allow_appointments=1)
    label = {"area": "area_name", "native_service_unit": "healthcare_service_unit_name"}.get(field, "name")
    if label not in A.fields(source, [label]):
        label = "name"
    columns = list(dict.fromkeys(("name", label)))
    keyword = A.text(keyword, 120, empty=True)
    rows = A.query(source, fields=columns, filters=filters,
                   or_filters={key: ["like", A.like(keyword)] for key in columns} if keyword else None,
                   order_by=label, limit=30)
    return A.no_store([dict(value=row.name, label=row.get(label) or row.name) for row in rows])


@frappe.whitelist(allow_guest=True, methods=["POST"])
@atomic_task_action
@controlled_write
def save_room(data):
    from rehab import department_mapping, room_policy
    data = A.payload(data, ("name", "modified", "values", "profile"))
    A.require(RESOURCE, "read")
    if data.get("name"):
        doc = checked_room(data["name"], "write", lock=True)
        A.version(doc, data.get("modified"))
    else:
        A.require(RESOURCE, "create")
        doc = frappe.new_doc(RESOURCE)
        doc.resource_type = ROOM
        doc.enabled = 1
    values = A.payload(data.get("values"), A.fields(RESOURCE, EDIT, "write"))
    for field, value in values.items():
        if field == "enabled":
            value = A.switch(value)
        elif field == "notes":
            try:
                value = validate_note(value, "资源说明", maximum=2000)
            except ValueError as error:
                A.fail(str(error))
        else:
            value = A.text(value, 140, empty=field not in REQUIRED)
            if value and field in LINKS:
                A.checked(LINKS[field], value)
        doc.set(field, value)
    if not all(doc.get(field) for field in REQUIRED):
        A.fail("请填写场地名称、所属机构和医疗科室。")
    if "profile" in data:
        from rehab.resource_workspace import access,check_scope
        check_scope(doc.company,doc.department,access())
        if "enabled" not in A.fields(RESOURCE, EDIT, "write"):
            A.fail("缺少场地预约设置权限。",frappe.PermissionError)
    if doc.enabled:
        department_mapping.assert_scope(doc.company,doc.department)
    if not doc.is_new() and "profile" not in data:
        profile = room_policy.policy(doc.name,True)
        if profile.get("projects") and {"company","department"}.intersection(values):
            A.fail("请在治疗资源管理重新核对场地适用项目后调整归属。")
    token = _saving_room.set(doc)
    try:
        doc.save()
        if "profile" in data:
            room_policy.save(doc,data["profile"])
    finally:
        _saving_room.reset(token)
    A.audit(doc, "维护治疗场地")
    return A.no_store(dict(name=doc.name, modified=str(doc.modified)))
