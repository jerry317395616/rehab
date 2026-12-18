"""Site-owned organization/clinical department correspondence, without role shortcuts."""

import frappe
from frappe.model.document import Document

from rehab import charge_access as A

TYPE = "Rehab Department Mapping"
FIELDS = ("company", "department", "medical_department", "disabled")
SOURCES = (
    ("company", "Company"),
    ("department", "Department"),
    ("medical_department", "Medical Department"),
)


def query_condition(user=None):
    from rehab.roster_permissions import source_sql

    user = user or frappe.session.user
    if user == "Guest":
        return "1=0"
    return " and ".join(
        f"`tab{TYPE}`.`{field}` in ({source_sql(doctype, user)})" for field, doctype in SOURCES
    )


def permission(doc, ptype=None, user=None, permission_type=None, **kwargs):
    user = user or frappe.session.user
    right = ptype or permission_type or "read"
    if right == "delete":
        return False
    for field, doctype in SOURCES:
        name = doc.get(field)
        if field == "company" and doc.is_new() and doc.get("department"):
            # Native insert may apply the user's default Company. The parent
            # organization, rather than that default or a client value, owns it.
            name = frappe.db.get_value("Department", doc.department, "company")
        if not name:
            if doc.is_new():
                continue  # The controller validates all links before insertion.
            return False
        target = frappe.get_lazy_doc(doctype, name)
        if not frappe.has_permission(doctype, "read", doc=target, user=user):
            return False
        if (
            field == "department"
            and right in ("create", "write")
            and not frappe.has_permission(doctype, "write", doc=target, user=user)
        ):
            return False
    # Frappe continues to the native role and record checks only when the hook
    # returns true. Passing these source checks does not itself grant access.
    return True


def parent(department, write=False, lock=False):
    doc = A.checked("Department", department, "write" if write else "read", lock=lock)
    if "company" not in A.fields("Department", ["company"]):
        A.fail("缺少部门所属机构字段读取权限。", frappe.PermissionError)
    if not doc.company:
        A.fail("公共根节点不能关联医疗科室。")
    A.checked("Company", doc.company, lock=lock)
    return doc


def lock_company(company):
    # Mapping/state changes and new selections serialize on the existing company.
    frappe.db.get_value("Company", company, "name", for_update=True)


class RehabDepartmentMapping(Document):
    def validate(self):
        old = self.get_doc_before_save()
        self.disabled = A.switch(self.disabled or 0)
        dept = parent(self.department, write=True, lock=True)
        lock_company(dept.company)
        A.checked("Medical Department", self.medical_department, lock=True)
        if old and not old.disabled and self.disabled:
            from rehab.department_clinical import ensure_unused
            ensure_unused(old.medical_department, dept.company)
        if old and self.company != dept.company:
            A.fail("对应关系的机构必须与组织部门所属公司一致。")
        self.company = dept.company
        if old and any(self.get(f) != old.get(f) for f in FIELDS if f != "disabled"):
            A.fail("机构、组织部门与医疗科室创建后不能改绑，请停用原关系后另建。")
        if (not old or (old.disabled and not self.disabled)) and dept.disabled:
            A.fail("只能为启用的组织部门建立或启用对应关系。")
        if not self.disabled and (not old or old.disabled):
            from rehab.medical_departments import assert_enabled
            assert_enabled(self.medical_department)
        if frappe.db.exists(
            TYPE,
            {
                "company": self.company,
                "department": self.department,
                "medical_department": self.medical_department,
                "name": ["!=", self.name or ""],
            },
        ):
            A.fail("该对应关系已存在，请维护原记录的启停状态。")

    def on_trash(self):
        A.fail("科室对应关系保留历史，请使用停用，不能删除。")


def guard_department(doc, method=None):
    old = doc.get_doc_before_save()
    if (
        not old
        or not frappe.db.exists("DocType", TYPE)
        or not frappe.db.exists(TYPE, {"department": doc.name})
    ):
        return
    lock_company(old.company)
    if doc.company != old.company:
        A.fail("部门已有医疗科室对应关系，不能更换所属公司。")


def configured(company, lock=False):
    # Includes disabled records: stopping the last relation must not reopen all
    # clinical departments. Only existence/eligibility, no organization data leaks.
    return bool(
        frappe.db.exists("DocType", TYPE)
        and frappe.db.get_value(TYPE, {"company": company}, "name", for_update=lock)
    )


def active_query(company, medical_department=None, lock=False):
    mapping = frappe.qb.DocType(TYPE)
    dept = frappe.qb.DocType("Department")
    query = (
        frappe.qb.from_(mapping)
        .join(dept)
        .on(dept.name == mapping.department)
        .select(mapping.medical_department)
        .where(
            (mapping.company == company)
            & (dept.company == company)
            & (mapping.disabled == 0)
            & (dept.disabled == 0)
        )
    )
    if medical_department:
        query = query.where(mapping.medical_department == medical_department)
    if lock:
        query = query.for_update()
    return query


def assert_scope(company, medical_department):
    from rehab.medical_departments import assert_enabled
    assert_enabled(medical_department)
    if not company or not medical_department or not frappe.db.exists("DocType", TYPE):
        return
    lock_company(company)
    if (
        configured(company, lock=True)
        and not active_query(company, medical_department, lock=True).run()
    ):
        A.fail("所选医疗科室未配置此机构下的启用部门对应关系，请先核实科室配置。")


def guard_selection(doc, method=None):
    field = "clinical_department" if doc.doctype == "Rehab Order" else "department"
    old = doc.get_doc_before_save()
    # Existing signed records and unchanged historical links remain intact.
    if old and (doc.company, doc.get(field)) == (old.company, old.get(field)):
        return
    if doc.doctype == "Rehab Order" and doc.status == "Cancelled":
        return
    assert_scope(doc.company, doc.get(field))


def choices(company="", keyword="", current="", scoped=True):
    from rehab.medical_departments import enabled, STATE
    readable = A.can("Medical Department", "read")
    if not readable and not A.can("Medical Department", "select"):
        A.fail("缺少医疗科室读取或选择权限。", frappe.PermissionError)
    if company:
        A.checked("Company", company)
    if not readable:
        result = A.link_options(
            "Medical Department", keyword, "Rehab Therapy Department", "department"
        )
        restricted = scoped and company and configured(company)
        if restricted:
            eligible = set(active_query(company).run(pluck=True))
            result = [row for row in result if row["value"] in eligible]
        result = [row for row in result if enabled(row["value"])]
        if current and current not in {row["value"] for row in result}:
            extra = A.link_options(
                "Medical Department", current, "Rehab Therapy Department", "department", exact=True
            )
            if extra:
                allowed = enabled(current) and (not restricted or current in eligible)
                result.append(
                    dict(
                        value=current,
                        label=current + ("（当前不可新选）" if not allowed else ""),
                        disabled=not allowed,
                    )
                )
        return result
    medical = frappe.qb.DocType("Medical Department")
    filters = medical.name.like(A.like(keyword))
    if frappe.get_meta("Medical Department").has_field(STATE):
        filters &= medical[STATE] == 0
    if scoped and company and configured(company):
        filters &= medical.name.isin(active_query(company))
    rows = A.query(
        "Medical Department", fields=["name"], filters=filters, order_by="name", limit=50
    )
    result = [dict(value=r.name, label=r.name) for r in rows]
    if current and current not in {r.name for r in rows}:
        visible = A.query(
            "Medical Department", fields=["name"], filters={"name": A.text(current)}, limit=1
        )
        if visible:
            eligible = enabled(current) and (not (scoped and company and configured(company)) or bool(
                active_query(company, current).run()
            ))
            result.append(
                dict(
                    value=current,
                    label=current + ("（当前不可新选）" if not eligible else ""),
                    disabled=not eligible,
                )
            )
    return result


@frappe.whitelist(allow_guest=True, methods=["GET"])
def medical_options(company="", keyword="", current=""):
    return A.no_store(choices(company, keyword, current))


@frappe.whitelist(allow_guest=True, methods=["GET"])
def search_medical_departments(department, keyword=""):
    dept = parent(department, write=True)
    A.require(TYPE, "create")
    return A.no_store(choices(dept.company, keyword, scoped=False))


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_mappings(department="", medical_department="", current=1, page_size=20, disabled=None):
    from rehab.medical_departments import enabled
    if bool(department) == bool(medical_department):
        A.fail("请选择组织部门或医疗科室中的一个作为入口。")
    dept = parent(department) if department else None
    if medical_department:
        A.checked("Medical Department", medical_department)
    A.require("Medical Department", "read")
    A.require(TYPE, "read")
    if not set(FIELDS).issubset(A.fields(TYPE, FIELDS)):
        A.fail("缺少对应关系字段读取权限。", frappe.PermissionError)
    filters = {"department": dept.name} if dept else {"medical_department": medical_department}
    if disabled not in (None, ""):
        filters["disabled"] = A.integer(disabled, 0, 1)
    rows = A.query(
        TYPE,
        fields=["name", "modified", *FIELDS],
        filters=filters,
        order_by="modified desc,name",
        limit=A.integer(page_size),
        offset=(A.integer(current, 1, 1000000) - 1) * A.integer(page_size),
    )
    for row in rows:
        row["can_edit"] = A.can(
            TYPE, "write", frappe.get_lazy_doc(TYPE, row.name)
        ) and "disabled" in A.fields(TYPE, ["disabled"], "write")
        row["can_enable"] = enabled(row.medical_department) and not frappe.db.get_value("Department", row.department, "disabled")
    count = A.query(
        TYPE, fields=[{"COUNT": "name", "as": "total"}], filters=filters, order_by=None, limit=1
    )
    return A.no_store(
        dict(
            data=rows,
            total=int(count[0].total) if count else 0,
            success=True,
            company=dept.company if dept else "",
            can_create=bool(
                A.can(TYPE, "create")
                and A.can("Department", "write", dept)
                and (not dept.disabled if dept else enabled(medical_department))
                and {"department", "medical_department", "disabled"}.issubset(
                    A.fields(TYPE, FIELDS, "write")
                )
            ),
            organization_active=not dept.disabled if dept else True,
            company_configured=configured(dept.company) if dept else False,
        )
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def search_organizations(medical_department, keyword=""):
    A.checked("Medical Department", medical_department)
    A.require(TYPE, "create")
    A.require("Department", "write")
    if not {"company", "disabled"}.issubset(A.fields("Department", ["company", "disabled"])):
        A.fail("缺少组织部门机构或状态字段权限。", frappe.PermissionError)
    dept = frappe.qb.DocType("Department")
    # Native query carries user/owner limits, not just global DocPerm.
    companies = A.ReadQuery().get_query(table="Company", fields=["name"],
        ignore_permissions=False, db_query_compat=True)
    filters = ((dept.disabled == 0) & dept.name.like(A.like(keyword))
               & dept.company.isin(companies))
    rows = A.query("Department", fields=["name", "company"], filters=filters, order_by="name", limit=50)
    return A.no_store([dict(value=r.name, label=f"{r.name} · {r.company}") for r in rows
                       if r.company and A.can("Department", "write", frappe.get_lazy_doc("Department", r.name))])


@frappe.whitelist(allow_guest=True, methods=["POST"])
def save_mapping(data):
    data = A.payload(data, {"name", "modified", "department", "medical_department", "disabled"})
    if "disabled" not in data:
        A.fail("请明确对应关系的启停状态。")
    dept = parent(data.get("department"), write=True, lock=True)
    if data.get("name"):
        doc = A.checked(TYPE, data["name"], "write", lock=True)
        A.version(doc, data.get("modified"))
        if (
            doc.department != dept.name
            or data.get("medical_department", doc.medical_department) != doc.medical_department
        ):
            A.fail("不能改绑已有对应关系。")
    else:
        A.require(TYPE, "create")
        doc = frappe.new_doc(TYPE)
        doc.department = dept.name
        doc.company = dept.company
        doc.medical_department = A.text(data.get("medical_department"))
    editable = (
        {"disabled"} if not doc.is_new() else {"department", "medical_department", "disabled"}
    )
    if not editable.issubset(A.fields(TYPE, FIELDS, "write")):
        A.fail("缺少对应关系字段修改权限。", frappe.PermissionError)
    doc.disabled = A.switch(data.get("disabled", 0))
    doc.save()
    A.audit(doc, "停用医疗科室对应关系" if doc.disabled else "启用医疗科室对应关系")
    return A.no_store(dict(name=doc.name, modified=str(doc.modified)))
