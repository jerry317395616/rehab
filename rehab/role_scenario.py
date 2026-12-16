"""Account-level diagnostics only. No impersonation or patient lookups."""

import frappe
from rehab import role_scope as S, physician_intake
from rehab.role_catalog import BILLING, PHYSICIAN, LEAD, THERAPIST, workstation_jobs


def evaluate(actions, person, active, company, department, relation):
    user = person.user
    limits = S.limits_for(user)
    identity = S.identity(user) if LEAD in workstation_jobs(active) else None
    grants = frappe.get_all(
        "User Permission",
        filters={"user": user, "allow": ["in", ["Company", "Medical Department"]]},
        fields=["allow", "for_value", "applicable_for", "apply_to_all_doctypes"],
    )
    for action in actions:
        dt, role = action["doctype"], action["role"]
        source = {
            "Sales Invoice": "Therapy Session",
            "Payment Entry": "Therapy Session",
            "Therapy Plan": "Patient Encounter",
        }.get(dt, dt)
        notes = action["notes"]
        if source in S.TARGETS:
            for limit in limits:
                if not limit:
                    notes.append("岗位范围无法解析，请核对员工、医务人员和机构科室映射")
                elif company and limit["company"] != company:
                    notes.append("所选机构超出岗位数据范围，请核对人员归属")
                elif (
                    department and "departments" in limit and department not in limit["departments"]
                ):
                    notes.append("所选科室超出岗位数据范围，请核对部门映射或指定科室")
                elif "actor" in limit and relation == "other":
                    notes.append("岗位限定仅本人，请核对接诊或任务责任人")
        for kind, target in (("Company", company), ("Medical Department", department)):
            if not target:
                continue
            for obj in {dt, source} | ({"Sales Invoice"} if role == BILLING else set()):
                allowed = {
                    g.for_value
                    for g in grants
                    if g.allow == kind
                    and (g.apply_to_all_doctypes or not g.applicable_for or g.applicable_for == obj)
                }
                if (allowed and target not in allowed) or (
                    not allowed and role == BILLING and obj == "Sales Invoice" and kind == "Company"
                ):
                    label = "机构" if kind == "Company" else "医疗科室"
                    notes.append(f"所选{label}未获授权，请核对用户权限的适用单据")
        if role == LEAD and LEAD in workstation_jobs(active):
            if not identity or not identity.get("medical"):
                notes.append("负责人缺少唯一有效的机构与医疗科室绑定")
            elif (company and identity["company"] != company) or (
                department and identity["medical"] != department
            ):
                notes.append("负责人限本人机构及医疗科室，请核对医务人员档案")
        if relation == "other":
            if (
                role == PHYSICIAN
                and dt != "Patient"
                and physician_intake.scope(user, "read") is not None
            ):
                notes.append("他人接诊受限，请核对接诊医师及单独授权")
            if role == THERAPIST:
                notes.append("非本人任务，请核对治疗分派或评估责任人")
        action["notes"] = list(dict.fromkeys(notes))
