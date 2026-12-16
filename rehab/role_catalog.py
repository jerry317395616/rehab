"""Rehabilitation jobs and individually delegated functions. Keys in historical records are stable."""

PHYSICIAN = "Rehab Physician"
BOOKING = "登记与预约员"
THERAPIST = "Rehab Therapist"
BILLING = "Rehab Billing Clerk"
LEAD = "康复科负责人"
TREATMENT_EXECUTION_ROLES = ("Rehab Therapist", PHYSICIAN, "Rehab Nurse")

JOBS = {
    "康复系统管理员": "康复系统管理员",
    LEAD: "康复科负责人",
    PHYSICIAN: "开单医师",
    THERAPIST: "康复治疗师",
    BOOKING: "登记与预约员",
    BILLING: "康复收费员",
}

FUNCTIONS = {
    "Rehab Audit Exporter": "审计导出",
    "Rehab Auditor": "康复审计",
    "Rehab Billing Compensation Reviewer": "收费补偿复核",
    "Rehab Business Approver": "业务审批",
    "Rehab Checkin Terminal": "签到终端身份",
    "Rehab Clinical Reviewer": "临床复核",
    "Rehab Chart Reviewer": "病历审核",
    "Rehab Device Engineer": "设备工程",
    "Rehab Device Gateway": "设备网关",
    "Rehab Discipline Operator": "学科运营",
    "Rehab Equipment Operator": "设备操作",
    "Rehab Insurance Officer": "医保经办",
    "Rehab Insurance Reviewer": "医保审核",
    "Rehab Intern": "康复实习",
    "Rehab Message Operations": "消息运营",
    "Rehab Nurse": "康复护理",
    "Rehab Nutritionist": "营养业务",
    "Rehab Operations Analyst": "运营分析",
    "Rehab Operations Display": "运营展示",
    "Rehab Operations Engineer": "运维",
    "Rehab Patient Portal": "患者门户身份",
    "Rehab Performance Reviewer": "绩效审核",
    "Rehab Price Administrator": "价格维护",
    "Rehab Price Clinical Reviewer": "价格临床复核",
    "Rehab Price Reviewer": "价格审核",
    "Rehab Reconciliation Supervisor": "对账主管",
    "Rehab Refund Reviewer": "退款审批",
    "Rehab Report Detail Exporter": "报表明细导出",
    "Rehab Report Exporter": "报表导出",
    "Rehab Report Operator": "报表操作",
    "Rehab Report Printer": "报表打印",
    "Rehab Research Custodian": "科研数据保管",
    "Rehab Research Reviewer": "科研审核",
    "Rehab Research Technician": "科研技术",
    "Rehab Researcher": "科研项目",
    "Rehab Security Responsible": "安全责任",
    "Rehab Security Reviewer": "安全复核",
    "Rehab Speech Therapist": "言语治疗专项",
    "Rehab Staff Account": "员工服务",
    "Rehab Ward Nurse": "病区护理",
    "Rehab Workbench Dispatcher": "工作台分派",
    "Rehab Workbench Summary": "工作台汇总",
}
WEBSITE_IDENTITIES = frozenset(("Rehab Patient Portal", "Rehab Checkin Terminal"))

def workstation_jobs(roles):
    """In a stable landing order, narrow only operational Rehab jobs."""
    active = set(roles)
    if active.intersection({"System Manager", "康复系统管理员"}):
        return ()
    return tuple(job for job in (PHYSICIAN, THERAPIST, BOOKING, LEAD, BILLING) if job in active)


def workstation_job(roles):
    """Return the focused workstation for staff with a single dedicated job."""
    jobs = workstation_jobs(roles)
    return jobs[0] if len(jobs) == 1 else None


def physician_only(roles):
    return workstation_job(roles) == PHYSICIAN
