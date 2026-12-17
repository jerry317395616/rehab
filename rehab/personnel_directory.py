"""Read the staff directory through the same permission scopes as its three source directories."""

import frappe
from frappe.query_builder.terms import NamedParameterWrapper
from rehab.console import console_employees as hr
from rehab.console.console_user_creation import creation_access
from rehab.console.console_user_roles import access as role_access
from rehab.console.console_users import UserReadQuery
from rehab.console.navigation import NavigationPolicy, require_staff

from rehab import charge_access as access
from rehab import department_mapping, medical_staff as clinical

USER_FIELDS = ("full_name", "username", "enabled", "user_type")
EMPLOYEE_FIELDS = ("employee_name", "employee_number", "company", "department", "status", "user_id")
PRACTITIONER_FIELDS = ("practitioner_name", clinical.COMPANY, clinical.KIND, "department", "status", "employee", "user_id")
EMPLOYEE_REQUIRED = {"first_name", "gender", "date_of_birth", "company", "date_of_joining"}
PRACTITIONER_REQUIRED = {"first_name", clinical.KIND, clinical.COMPANY, "department"}


def _read_rights():
    policy = NavigationPolicy()
    return dict(
        can_read_user=bool(policy.administrator or policy.allows("DocType", "User")),
        can_read_employee=bool(hr.can(hr.ACCESS) and (hr.can(hr.TYPE) or hr.can(hr.TYPE, "select")) and hr.can("Company")),
        can_read_practitioner=bool(access.can(clinical.TYPE, "read")),
    )


@frappe.whitelist(methods=["GET"])
def get_console_application():
    from rehab.console.navigation import get_application
    from rehab.console_menu import filter_doctor_navigation, personnel_navigation, workstation_navigation
    from rehab.role_catalog import workstation_jobs
    from rehab.clinical_v8_store import doctor
    from rehab.intake_navigation import add_forms
    from rehab.patient_visit_console import has_readable_visit_source

    app = get_application("rehab")
    jobs = workstation_jobs(access.roles()) if frappe.session.user != "Administrator" else ()
    if jobs:
        app["modules"] = [module for module in app["modules"] if module["name"] == "Rehab"]
    for module in app["modules"]:
        if module["name"] == "Rehab":
            add_forms(module)
            if jobs:
                workstation_navigation(module, *jobs)
                continue
            module.update(personnel_navigation(module, _read_rights()))
            # Issuing physicians retain the setup guidance when a native source grant is missing.
            filter_doctor_navigation(module, lambda: doctor() or has_readable_visit_source())
    return access.no_store(app)


def _rights():
    from rehab.personnel_center import enabled as center_enabled
    reads = _read_rights()
    create_employee = reads["can_read_employee"] and hr.can(hr.ACCESS, "create")
    create_practitioner = reads["can_read_practitioner"] and access.can(clinical.TYPE, "create")
    employee_fields = sorted(set(hr.fields(hr.EDIT)) & set(hr.fields(hr.EDIT, write=True))) if create_employee else []
    practitioner_fields = sorted(set(access.fields(clinical.TYPE, clinical.EDIT)) &
                                 set(access.fields(clinical.TYPE, clinical.EDIT, "write"))) if create_practitioner else []
    operator_roles = set(frappe.get_roles())
    return dict(
        **reads, center=center_enabled(), can_edit_user_roles=bool(reads["can_read_user"] and role_access()["can_edit"]),
        can_create_user=creation_access()[0], can_create_employee=EMPLOYEE_REQUIRED.issubset(employee_fields),
        can_create_practitioner=PRACTITIONER_REQUIRED.issubset(practitioner_fields),
        employee_account_roles=None if "System Manager" in operator_roles else sorted(operator_roles | {"Employee"}),
        employee_write_fields=employee_fields, practitioner_write_fields=practitioner_fields,
    )


def _source(doctype, columns, readable, ids, params):
    # Source IDs come exclusively from Frappe's owner/share/user-permission query.
    # All SQL identifiers below are constants. Only project readable, unmasked fields.
    fields = ["name", *columns]
    if ids is None:
        return "SELECT " + ", ".join(f"NULL AS `{f}`" for f in fields) + " WHERE 1=0"
    projection = ", ".join(f"`{f}`" if f == "name" or f in readable else f"NULL AS `{f}`" for f in fields)
    visible = ids.get_sql(param_wrapper=params)
    return f"SELECT {projection} FROM `tab{doctype}` WHERE name IN ({visible})"


def _staff_accounts(receipts, patient_access):
    # This predicate only narrows the IDs approved by UserReadQuery. The receipt
    # may establish staff origin, but confers no access to either the account or receipt.
    account = "`tabUser`"
    kind = f"{account}.user_type = 'System User'"
    if receipts:
        kind += f""" OR ({account}.user_type = 'Website User' AND EXISTS (
            SELECT 1 FROM `tabRehab Personnel Onboarding Receipt` r
            WHERE r.account = {account}.name AND r.creation >= {account}.creation
        ) AND NOT EXISTS (
            SELECT 1 FROM `tabHas Role` r WHERE r.parenttype = 'User' AND r.parent = {account}.name
            AND r.role = 'Patient'
        ))"""
    dedicated = f"""NOT EXISTS (SELECT 1 FROM `tabHas Role` pr WHERE pr.parenttype = 'User'
        AND pr.parent = {account}.name AND pr.role = 'Rehab Patient Portal')"""
    if frappe.db.table_exists("Rehab Individual Authorization"):
        dedicated += f""" AND NOT EXISTS (SELECT 1 FROM `tabRehab Individual Authorization` identity_grant
            WHERE identity_grant.account = {account}.name
            AND identity_grant.function_key IN ('Rehab Patient Portal', 'Rehab Checkin Terminal'))"""
    if patient_access:
        dedicated += f" AND NOT EXISTS (SELECT 1 FROM `tabRehab Patient Access` pa WHERE pa.portal_user = {account}.name)"
    return f" AND ({kind}) AND {dedicated}"


def _staff_source(ids, fields, params):
    sql = _source("User", USER_FIELDS, fields, ids, params)
    if ids is not None:
        sql += _staff_accounts(frappe.db.table_exists("Rehab Personnel Onboarding Receipt"),
                               frappe.db.table_exists("Rehab Patient Access"))
    return sql


def require_staff_account(name):
    policy = NavigationPolicy()
    if name in ("Administrator", "Guest") or not (policy.administrator or policy.allows("DocType", "User")):
        access.fail("当前账号无权维护此人员的康复岗位。", frappe.PermissionError)
    params = NamedParameterWrapper()
    ids = UserReadQuery().get_query(table="User", fields=["name"], filters={"name": name},
                                    ignore_permissions=False, db_query_compat=True, order_by=None, limit=None)
    sql = _staff_source(ids, [], params)
    if not frappe.db.sql(sql, params.get_parameters()):
        access.fail("当前账号无权维护此人员的康复岗位。", frappe.PermissionError)


def _queries(rights, params):
    user_ids = employee_ids = practitioner_ids = None
    user_fields, employee_fields, practitioner_fields = [], [], []
    opts = dict(fields=["name"], order_by=None, limit=None)
    if rights["can_read_user"]:
        user_fields = access.fields("User", USER_FIELDS)
        user_ids = UserReadQuery().get_query(
            table="User", ignore_permissions=False, db_query_compat=True,
            filters={"name": ["not in", ["Guest", "Administrator"]]}, **opts,
        )
    if rights["can_read_employee"]:
        employee_fields = hr.fields(EMPLOYEE_FIELDS)
        employee_ids = hr.query(hr.TYPE, filters=hr.scope(), **opts)
    if rights["can_read_practitioner"]:
        practitioner_fields = access.fields(clinical.TYPE, PRACTITIONER_FIELDS)
        practitioner_ids = clinical.directory_select(
            clinical._directory_profile(), filters=clinical.directory_scope(), **opts,
        )
    users = _staff_source(user_ids, user_fields, params)
    return (
        users,
        _source(hr.TYPE, EMPLOYEE_FIELDS, employee_fields, employee_ids, params),
        _source(clinical.TYPE, PRACTITIONER_FIELDS, practitioner_fields, practitioner_ids, params),
    )


def _directory_sql(users, employees, practitioners):
    # Prefer an explicit employee binding. For legacy unlinked records a visible
    # shared account can identify the same person only when both sides are unique.
    # A hidden record/link must never cause visible records to be correlated.
    return f"""
    WITH accounts AS ({users}), employees AS ({employees}), clinicians AS ({practitioners}),
    single_employee AS (
        SELECT user_id, MIN(name) AS name FROM employees
        WHERE user_id IS NOT NULL AND user_id <> '' GROUP BY user_id HAVING COUNT(*) = 1
    ), single_clinician AS (
        SELECT user_id, MIN(name) AS name FROM clinicians
        WHERE user_id IS NOT NULL AND user_id <> '' GROUP BY user_id HAVING COUNT(*) = 1
    ), bindings AS (
        SELECT p.name AS practitioner, COALESCE(explicit_hr.name, account_hr.name) AS employee
        FROM clinicians p
        LEFT JOIN employees explicit_hr ON explicit_hr.name = p.employee
            AND (NULLIF(explicit_hr.user_id, '') IS NULL OR NULLIF(p.user_id, '') IS NULL
                 OR explicit_hr.user_id = p.user_id)
        LEFT JOIN accounts u ON u.name = p.user_id AND NULLIF(p.employee, '') IS NULL
        LEFT JOIN single_clinician one_p ON one_p.user_id = u.name AND one_p.name = p.name
        LEFT JOIN single_employee one_e ON one_e.user_id = one_p.user_id
        LEFT JOIN employees account_hr ON account_hr.name = one_e.name
            AND (NULLIF(p.{clinical.COMPANY}, '') IS NULL OR account_hr.company = p.{clinical.COMPANY})
    ), pairs AS (
        SELECT e.name AS employee, b.practitioner FROM employees e LEFT JOIN bindings b ON b.employee = e.name
        UNION ALL SELECT NULL, practitioner FROM bindings WHERE employee IS NULL
    ), identities AS (
        SELECT x.employee, x.practitioner, u.name AS account
        FROM pairs x LEFT JOIN employees e ON e.name = x.employee LEFT JOIN clinicians p ON p.name = x.practitioner
        LEFT JOIN accounts u ON u.name = COALESCE(NULLIF(e.user_id, ''), NULLIF(p.user_id, ''))
        UNION ALL SELECT NULL, NULL, u.name FROM accounts u
        WHERE NOT EXISTS (SELECT 1 FROM employees e WHERE e.user_id = u.name)
          AND NOT EXISTS (SELECT 1 FROM clinicians p WHERE p.user_id = u.name)
    ), people AS (
        SELECT COALESCE(CONCAT('practitioner:',p.name), CONCAT('employee:',e.name), CONCAT('user:',u.name)) AS `key`,
            COALESCE(NULLIF(e.employee_name, ''), NULLIF(p.practitioner_name, ''), NULLIF(u.full_name, ''),
                     e.name, p.name, u.name) AS display_name,
            u.name AS user, u.username, u.enabled AS user_enabled, u.user_type, e.name AS employee, e.status AS employee_status,
            e.employee_number, COALESCE(NULLIF(e.company, ''), p.{clinical.COMPANY}) AS company,
            e.department, p.name AS practitioner, p.status AS practitioner_status,
            p.department AS medical_department, p.{clinical.KIND} AS kind,
            e.employee_name, p.practitioner_name, u.full_name
        FROM identities i LEFT JOIN accounts u ON u.name = i.account
            LEFT JOIN employees e ON e.name = i.employee LEFT JOIN clinicians p ON p.name = i.practitioner
    )
    """


@frappe.whitelist(methods=["GET"])
def list_people(current=1, page_size=20, view="all", keyword=""):
    require_staff()
    page = access.integer(current, 1, 1000000)
    size = access.integer(page_size)
    keyword = access.text(keyword, 120, empty=True)
    rights = _rights()
    views = {"user", "employee", "practitioner"}
    if view != "all" and view not in views:
        access.fail("未知人员筛选条件。")
    if not any(rights["can_read_" + v] for v in views) or (view in views and not rights["can_read_" + view]):
        access.fail("当前账号无权查看该人员目录。", frappe.PermissionError)
    collector = NamedParameterWrapper()
    sql = _directory_sql(*_queries(rights, collector))
    filters = ["1=1" if view == "all" else f"`{view}` IS NOT NULL"]
    params = collector.get_parameters()
    if keyword:
        params["search"] = access.like(keyword)
        fields = ("employee_name", "practitioner_name", "full_name", "username", "user", "employee", "employee_number", "practitioner")
        filters.append("(" + " OR ".join(f"`{f}` LIKE %(search)s" for f in fields) + ")")
    where = " FROM people WHERE " + " AND ".join(filters)
    total = frappe.db.sql(sql + "SELECT COUNT(*)" + where, params)[0][0]
    params.update(limit=size, offset=(page-1)*size)
    rows = frappe.db.sql(sql + "SELECT *" + where + " ORDER BY display_name, `key` LIMIT %(limit)s OFFSET %(offset)s",
                         params, as_dict=True)
    for row in rows:
        for helper in ("employee_name", "practitioner_name", "full_name"):
            row.pop(helper)
    return access.no_store(dict(data=rows, total=int(total), success=True, rights=rights))


@frappe.whitelist(methods=["GET"])
def mapped_departments(company, department):
    require_staff()
    # Without mapping visibility, the clinical field can still offer its normal scoped choices.
    if not access.can(clinical.TYPE, "read") or not access.can(department_mapping.TYPE, "read"):
        return access.no_store([])
    if not {"company", "department", "medical_department", "disabled"}.issubset(
        access.fields(department_mapping.TYPE, department_mapping.FIELDS)
    ) or not access.can("Department", "read") or not access.can("Medical Department", "read"):
        return access.no_store([])
    dept = department_mapping.parent(department)
    if dept.company != access.text(company) or dept.disabled:
        return access.no_store([])
    permitted = clinical._scope("Medical Department")
    company_scope = clinical._scope("Company")
    if company_scope and company not in company_scope:
        return access.no_store([])
    from rehab.medical_departments import enabled
    rows = access.query(department_mapping.TYPE, fields=["medical_department"],
                        filters={"company": company, "department": dept.name, "disabled": 0},
                        order_by="medical_department", limit=None)
    from rehab.department_profiles import default_for
    default = default_for(dept.name)
    if not default:
        from rehab.organization_profiles import settings_for
        default = settings_for(company)["default_medical"]
    return access.no_store([dict(value=row.medical_department, label=row.medical_department,
                                 **({"is_default": True} if default == row.medical_department else {})) for row in rows
                            if (not permitted or row.medical_department in permitted) and enabled(row.medical_department)])
