"""Reviewable minimum dependencies, never installed as automatic grants."""

from rehab.role_catalog import BILLING, BOOKING, LEAD, PHYSICIAN, THERAPIST

ADMIN = "康复系统管理员"
VERSION = "2026.12.1"
DESCRIPTION = {
    ADMIN: ("维护机构、人员、岗位与业务配置", "按站点授予的模块和机构管理，专项审批独立授权"),
    LEAD: (
        "统筹科室排班、治疗分派与资源",
        "已绑定的本机构医疗科室。人员目录另受部门负责人范围限制",
    ),
    PHYSICIAN: ("接诊、书写病历、开立医嘱与跟踪疗程", "本人接诊、关联疗程与获授权病例"),
    THERAPIST: ("执行治疗任务、记录过程与完成评估", "本人任务和已授权的治疗、评估记录"),
    BOOKING: ("登记患者、安排接诊与治疗预约", "授权机构内的患者、接诊及预约资源"),
    BILLING: ("核对已完成治疗，办理收费与收款", "授权机构内的收费来源及单据。退款审批独立授权"),
}

# One object can support several workflows. The role editor merges these at level 0 only.
FEATURES = {
    ADMIN: [
        ("人员管理", "Healthcare Practitioner", "read create write"),
        ("医疗科室", "Medical Department", "read create write"),
        ("治疗项目", "Therapy Type", "read create write"),
        ("排班计划", "Rehab Staff Roster Plan", "read create write"),
        ("治疗分派", "Rehab Team Dispatch Item", "read create write"),
    ],
    LEAD: [
        ("排班计划", "Rehab Staff Roster Plan", "read create write"),
        ("排班明细", "Rehab Staff Roster Slot", "read create write"),
        ("治疗分派", "Rehab Team Dispatch Item", "read create write"),
        ("责任治疗师", "Healthcare Practitioner", "read"),
        ("治疗组", "Rehab Therapy Team", "read create write"),
        ("治疗预约", "Rehab Treatment Task", "read"),
        ("治疗资源", "Rehab Resource", "read"),
    ],
    PHYSICIAN: [
        ("患者登记与接诊", "Patient", "read create"),
        ("医生工作站", "Patient Encounter", "read create write submit"),
        ("康复医嘱", "Rehab Order", "read create write"),
        ("评估医嘱", "Rehab Assessment Task", "read write submit"),
        ("康复病历", "Rehab Clinical Record", "read"),
        ("治疗计划", "Therapy Plan", "read create"),
        ("执行跟踪", "Rehab Treatment Task", "read"),
        ("住院接诊", "Inpatient Record", "read"),
    ],
    THERAPIST: [
        ("治疗师工作站", "Rehab Treatment Task", "read"),
        ("康复医嘱", "Rehab Order", "read"),
        ("评估工作站", "Rehab Assessment Task", "read write submit"),
        ("患者资料", "Patient", "read"),
    ],
    BOOKING: [
        ("患者登记与接诊", "Patient", "read create write"),
        ("门诊登记", "Patient Encounter", "read create write"),
        ("接诊医生", "Healthcare Practitioner", "read"),
        ("治疗预约", "Rehab Treatment Task", "read create write"),
        ("排班查询", "Rehab Staff Roster Slot", "read"),
        ("治疗资源", "Rehab Resource", "read"),
    ],
    BILLING: [
        ("治疗收费", "Rehab Treatment Execution", "read"),
        ("治疗记录", "Therapy Session", "read"),
        ("费用来源", "Rehab Order", "read"),
        ("患者资料", "Patient", "read"),
    ],
}


def template(role):
    description, scope = DESCRIPTION[role]
    return dict(
        version=VERSION,
        description=description,
        scope=scope,
        features=[
            dict(feature=name, doctype=dt, required=rules.split())
            for name, dt, rules in FEATURES[role]
        ],
        external="销售发票和收款单须由财务权限管理员独立核对。" if role == BILLING else "",
    )
