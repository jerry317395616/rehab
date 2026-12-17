"""Import staff records only. Never provision users, roles or invitations from a spreadsheet."""

import secrets
from uuid import uuid4
import frappe
from rehab import charge_access as A, personnel_center as C, personnel_onboarding as onboarding
from rehab import medical_staff as M, personnel_directory as D, department_directory as departments
from rehab.console import console_employees as H
from rehab.console.console_role_permissions import digest
from rehab.screening_api import atomic

PREFIX = "rehab-personnel-batch:"
FIELDS = (
    "first_name",
    "gender",
    "date_of_birth",
    "date_of_joining",
    "department",
    "employee_number",
    "kind",
    "medical_department",
)
KINDS = dict(医生="Doctor", 治疗师="Therapist", 护士="Nurse", 其他医务人员="Other")


def prepare(data, lock=False):
    C.require()
    H.access("create")
    data = A.payload(data, {"company", "rows", "token"})
    company = A.text(data.get("company"))
    H._allowed_source("Company", company, lock=lock)
    rows = data.get("rows")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 50:
        A.fail("每次请导入 1 至 50 人。")
    nodes = [n for n in departments._nodes() if n.company == company and not n.get("disabled")]
    results = []
    records = []
    seen = set()
    numbers = set()
    rights = D._rights()
    writable = set(H.fields(H.EDIT, write=True))
    for i, raw in enumerate(rows, 1):
        row = {k: A.text(v, 140, empty=True) for k, v in A.payload(raw, set(FIELDS)).items()}
        name = row.get("first_name")
        try:
            if not all(row.get(k) for k in FIELDS[:5]):
                raise ValueError("姓名、性别、出生日期、入职日期和组织部门必填")
            dob = H._date(row["date_of_birth"])
            start = H._date(row["date_of_joining"])
            if start <= dob:
                raise ValueError("入职日期须晚于出生日期")
            matches = [n for n in nodes if row["department"] in (n.name, n.get("department_name"))]
            if len(matches) != 1:
                raise ValueError("请输入本机构可用且唯一的组织部门名称或编号")
            department = matches[0].name
            H._allowed_source("Department", department, select=True)
            gender = row["gender"]
            if not frappe.db.exists("Gender", gender):
                gender = {"男": "Male", "女": "Female", "其他": "Other"}.get(gender, gender)
            if not frappe.db.exists("Gender", gender):
                raise ValueError("性别与系统字典不符")
            H._allowed_source("Gender", gender, select=True)
            emp = dict(
                first_name=name,
                company=company,
                gender=gender,
                department=department,
                date_of_birth=dob,
                date_of_joining=start,
            )
            number = row.get("employee_number")
            if number:
                if number.casefold() in numbers or frappe.db.get_value(
                    "Employee",
                    dict(company=company, employee_number=number),
                    "name",
                    for_update=lock,
                ):
                    raise ValueError("工号有重复，请核实")
                numbers.add(number.casefold())
                emp["employee_number"] = number
            if set(emp) - writable:
                raise ValueError("含无权维护的员工字段")
            key = (name.casefold(), dob)
            if key in seen or frappe.db.get_value(
                "Employee",
                dict(company=company, first_name=name, date_of_birth=dob),
                "name",
                for_update=lock,
            ):
                raise ValueError("姓名与出生日期重复，请在名册核对后单独办理")
            seen.add(key)
            record = dict(employee=emp)
            if row.get("kind") or row.get("medical_department"):
                kind = KINDS.get(row.get("kind"))
                med = row.get("medical_department")
                if not rights["can_create_practitioner"] or not kind or not med:
                    raise ValueError("请核对医务建档权限、医务类型和医疗科室")
                choices = D.mapped_departments(company, department)
                if not choices and not departments.links.configured(company):
                    choices = M.options("department", keyword=med, company=company)
                if not any(x["value"] == med and not x.get("disabled") for x in choices):
                    raise ValueError("请核对组织部门与医疗科室的对应关系")
                record["practitioner"] = dict(
                    first_name=name,
                    rehab_staff_kind=kind,
                    rehab_staff_company=company,
                    department=med,
                )
            records.append(record)
            msg = ""
        except ValueError as ex:
            msg = str(ex)
        except frappe.ValidationError, frappe.PermissionError, frappe.DoesNotExistError:
            msg = "请检查日期格式、所属部门和建档权限"
        results.append(
            dict(
                index=i,
                name=name,
                department=row.get("department"),
                kind=row.get("kind"),
                error=msg,
            )
        )
    stamp = (
        digest([frappe.session.user, frappe.session.sid, company, rows, records])
        if len(records) == len(rows)
        else None
    )
    return records, results, stamp


@frappe.whitelist(methods=["POST"])
def preview(data):
    records, results, stamp = prepare(data)
    token = secrets.token_hex(32) if stamp else ""
    if token:
        frappe.cache.set_value(PREFIX + token, stamp, expires_in_sec=300)
    return A.no_store(dict(token=token, rows=results, count=len(records)))


@frappe.whitelist(methods=["POST"])
@atomic
def confirm(data):
    records, _, stamp = prepare(data, True)
    token = A.text((frappe.parse_json(data) if isinstance(data, str) else data).get("token"), 64)
    if not stamp or frappe.cache.get_value(PREFIX + token, use_local_cache=False) != stamp:
        A.fail("预览过期或资料已变更，请重新检查。", frappe.TimestampMismatchError)
    for r in records:
        onboarding.save(dict(request_id=str(uuid4()), **r))
    frappe.cache.delete_value(PREFIX + token)
    return A.no_store(dict(count=len(records)))
