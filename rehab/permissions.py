from rehab.role_catalog import JOBS
import frappe

ROLES = {"Rehab Manager", "Rehab Physician", "Rehab Clinical Reviewer", "Rehab Therapist", "Rehab Auditor", "Rehab Nurse"}


def validate_share(doc, method=None):
    if (doc.get('share_doctype') or '').startswith('Rehab Operations Workspace'):
        frappe.throw('科室运营与设备业务通过工作台权限访问。', frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Treatment Booking','Rehab Schedule Change','Rehab Schedule Notice'):
        frappe.throw('预约版本和处理记录仅通过当前患者及原任务权限访问，不支持额外共享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Transfer Request','Rehab Transfer Decision','Rehab Handoff Notice'):
        frappe.throw('转派申请及本人责任记录仅通过受控入口访问，不能额外分享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Interruption Handoff','Rehab Interruption Event'):
        frappe.throw('中断交接及医师复核仅按原任务、医嘱和当前参与范围读取，不支持额外共享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Treatment Execution','Rehab Execution Observation','Rehab Execution Draft'):
        frappe.throw('实际执行及过程观察仅按治疗任务和原始患者权限访问，不支持额外共享。',frappe.PermissionError)
    if doc.get('share_doctype')=='Rehab Treatment Check':
        frappe.throw('现场核验仅通过治疗任务及当前来源授权访问，不支持额外共享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Geriatric Assessment','Rehab Geriatric Assessment Event'):
        frappe.throw('老年综合评估仅按患者及就诊授权访问，不支持额外共享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Referral','Rehab Referral Event','Rehab Screening Notice','Rehab Outpatient Screening Case','Rehab Outpatient Screening Event'):
        frappe.throw('转介仅通过来源权限及参与人核对访问，不能额外分享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Home Training Plan','Rehab Home Training Record','Rehab Home Training Event','Rehab Department Entry'):
        frappe.throw('家庭训练资料只按患者与就诊权限访问，不支持额外共享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab MPI Identity','Rehab MPI Merge Request','Rehab MPI Event'):
        frappe.throw('患者主索引和合并审核仅按患者权限访问，不支持共享。',frappe.PermissionError)
    if doc.get('share_doctype') == 'Rehab Treatment Hold':
        frappe.throw('治疗暂停记录只能通过患者及治疗任务授权访问，不能额外分享。', frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Patient Episode','Rehab Patient Episode Link','Rehab Patient Episode Event'):
        frappe.throw('康复诊疗过程及来源关联仅通过患者档案授权访问，不能额外分享。',frappe.PermissionError)
    if doc.get('share_doctype')=='Rehab Quality National Watch Run':frappe.throw('公开来源观察通过质控工作台访问，不支持额外分享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Quality Review Inventory','Rehab Quality Review Inventory Event','Rehab Quality Review Inventory Report'):
        frappe.throw('评审清单及其来源遵守当前报表权限，不支持额外分享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Checkin Station','Rehab Arrival Pass','Rehab Checkin Station Event'):
        frappe.throw('签到终端与本人到诊码不开放通用共享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Video Edit','Rehab Video Edit Event','Rehab Brand Design','Rehab Brand Event','Rehab Brand Output'):
        frappe.throw('设计和视频版本及导出历史按当前项目和原始素材权限读取，不支持额外分享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Scheduling Limit','Rehab Scheduling Limit Event'):
        frappe.throw('跨医嘱规则及审核事件按当前机构权限读取，不支持额外分享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Alert Delivery Binding','Rehab Alert Delivery','Rehab Alert Delivery Event','Rehab Alert Provider Receipt'):
        frappe.throw('通知账号、发送记录及平台回报只按当前来源和接收人权限读取，不支持额外分享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Case Note','Rehab Case Note Event'):
        frappe.throw('病例沟通和康复小结仅按参与范围及当前来源权限访问，不支持额外分享。',frappe.PermissionError)
    if (doc.get('share_doctype') or '').startswith('Rehab Consent '):
        frappe.throw('知情同意及签署记录仅按当前临床来源和本人参与范围读取，不支持额外分享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Assignment Rule', 'Rehab Team Dispatch Item'):
        frappe.throw('永久派工历史只按原医嘱当前权限访问，不支持额外分享。', frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Medical Template', 'Rehab Medical Template Category'):
        frappe.throw('病历模板按个人与科室范围访问，不支持额外共享。', frappe.PermissionError)
    if (doc.get('share_doctype') or '').startswith('Rehab Live '):
        frappe.throw('直播资料通过课程审核及当前观看名单访问，不支持额外共享。',frappe.PermissionError)
    if (doc.get('share_doctype') or '').startswith('Rehab Discipline '):
        frappe.throw('学科运营资料只按当前团队、机构及原始依据权限访问，不支持额外分享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab AI Policy','Rehab AI Session','Rehab AI Turn','Rehab AI Event'):
        frappe.throw('助手私有会话及模型处理授权仅按本人和当前原始权限访问，不支持额外分享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Economics Policy','Rehab Economics Close','Rehab Economics Event'):
        frappe.throw('运营核算口径及冻结核对仅按原生财务和机构权限访问，不支持额外分享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Insurance Enforcement','Rehab Insurance Action Check','Rehab Insurance Action Ack','Rehab Insurance Action Use'):
        frappe.throw('实时医保核验及机构审核不能通过共享改变访问范围。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Funding Control','Rehab Funding Binding','Rehab Funding Allocation','Rehab Funding Event'):
        frappe.throw('支付分类、机构管控及实际服务分配只按当前原生来源权限访问，不能分享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Insurance Posting','Rehab Insurance Reservation','Rehab Insurance Reservation Event','Rehab Insurance History','Rehab Insurance Repricing','Rehab Insurance Check','Rehab Insurance Check Ack'):
        frappe.throw('保障过账回执仅按当前原始财务来源权限访问，不能分享。',frappe.PermissionError)
    if doc.get('share_doctype')=='Rehab Insurance Coverage Link':
        frappe.throw('项目保障关联仅通过受控入口按当前原生来源权限访问，不能额外分享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Insurance Scope','Rehab Insurance Case'):
        frappe.throw('医保适用分类仅通过受控入口按当前原生就诊及机构权限访问，不能额外分享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Insurance Policy','Rehab Insurance Credential','Rehab Insurance Event'):
        frappe.throw('医保版本及核验依据仅通过受控入口按当前机构和原生来源权限访问，不能额外分享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Visit Code','Rehab Visit Checkin','Rehab Feedback Form','Rehab Feedback Response','Rehab Patient Service Event'):
        frappe.throw('本人签到与评价仅按当前服务来源和机构权限访问，不支持额外分享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Patient Access','Rehab Patient Access Event','Rehab Patient Message','Rehab Patient Contact Change','Rehab Patient Message Receipt','Rehab Patient Identity Recovery'):
        frappe.throw('患者服务资料仅按本人授权及医院当前临床范围访问，不支持额外分享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Quality Resource Ledger','Rehab Quality Dataset','Rehab Quality Data Event'):
        frappe.throw('资源核验及冻结队列须遵守原始范围权限，不支持额外分享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Quality Diagnosis Map','Rehab Quality Diagnosis Event','Rehab Quality Scale Map','Rehab Quality Scale Event'):
        frappe.throw('病种映射及审核记录仅按原生诊断与机构权限访问，不支持额外分享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Quality Case','Rehab Quality Case Event','Rehab Quality Case Batch'):
        frappe.throw('病例证据须遵守原始住院和归档量表当前权限，不能额外分享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Screening Census','Rehab Quality Report','Rehab Quality Event','Rehab Quality Source Check','Rehab Quality Candidate','Rehab Quality Candidate Review','Rehab Quality Watch Run','Rehab Quality Regional Watch Run','Rehab Quality Auto Batch','Rehab Quality Auto Evidence','Rehab Quality Catalog Version','Rehab Quality Catalog Event','Rehab Quality Operand Mapping','Rehab Quality Operand Mapping Event','Rehab Quality Exchange Format','Rehab Quality Exchange Event','Rehab Quality Exchange Package'):
        frappe.throw('统计快照与质控资料遵守原始范围权限，不支持额外分享。',frappe.PermissionError)
    if (doc.get('share_doctype') or '').startswith('Rehab Screening '):
        frappe.throw('筛查及分派记录须遵守原始临床来源权限，不支持额外分享。',frappe.PermissionError)
    if (doc.get('share_doctype') or '').startswith('Rehab Protocol'):
        frappe.throw('方案、组套及分派记录仅按机构和原生患者权限访问，不支持额外分享。', frappe.PermissionError)
    if (doc.get('share_doctype') or '').startswith('Rehab Knowledge '):
        frappe.throw('知识资料和私有素材仅按当前用途、机构及审核状态访问，不支持额外分享。',frappe.PermissionError)
    if doc.get('share_doctype') in ('Rehab Alert Rule', 'Rehab Alert', 'Rehab Alert Event','Rehab Alert Delivery Binding','Rehab Alert Delivery','Rehab Alert Delivery Event'):
        frappe.throw('预警仅按当前接收对象及原业务权限访问，不支持额外分享。', frappe.PermissionError)
    if (doc.get('share_doctype') or '').startswith('Rehab Followup '):
        frappe.throw('随访资料仅按原生患者、住院字段权限和业务委派访问，不支持额外分享。', frappe.PermissionError)
    if doc.get("share_doctype") in ("Rehab Order", "Rehab Order Event", "Rehab Assessment Task",
                                   "Rehab Treatment Task", "Rehab Treatment Event", "Rehab Staff Shift", "Rehab Resource",
                                   "Rehab Clinical Record", "Rehab Nursing Task", "Rehab Nursing Event", "Rehab Clinical Template",
                                   "Rehab TCM Category", "Rehab Acupoint","Rehab Care Course","Rehab Course Evaluation","Rehab Course Event","Rehab Course Node",
                                   'Rehab Equipment Plan','Rehab Equipment Inspection','Rehab Equipment Hold','Rehab Equipment Event',
                                   'Rehab Therapy Team','Rehab Treatment Area','Rehab Display Scope','Rehab Scheduling Run'):
        frappe.throw("康复医嘱、评估及流程记录仅按业务角色和指定人员授权，不支持额外分享。", frappe.PermissionError)


def is_manager(user=None):
    user = user or frappe.session.user
    return user == "Administrator" or "Rehab Manager" in frappe.get_roles(user)


def has_app_permission():
    return frappe.session.user != "Guest" and (
        is_manager() or bool((ROLES | JOBS.keys() | {'System Manager','Rehab Operations Display','Rehab System Administrator','Rehab Security Reviewer','Rehab Operations Engineer','Rehab Business Approver','Rehab Security Responsible'}).intersection(frappe.get_roles()))
    )


def _access_condition(user, table):
    from rehab.execution_charge_scope import companies, completed_source
    if companies(user):
        return completed_source("Rehab Order")
    if is_manager(user):
        return ""
    from rehab.dispatch_permissions import order_scope
    dispatch = order_scope(table, user)
    roles = set(frappe.get_roles(user))
    if not ROLES.intersection(roles):
        return dispatch
    if "Rehab Auditor" in roles:
        return ""
    escaped = frappe.db.escape(user)
    task_access = ""
    if "Rehab Therapist" in roles:
        from rehab.team_lead_scope import condition
        task_access = (f" or exists (select 1 from `tabRehab Treatment Task` rt "
                       f"where rt.rehab_order={table}.name and (rt.assigned_to={escaped} or "
                       f"(rt.patient={table}.patient and rt.company={table}.company and "
                       f"rt.department={table}.clinical_department and {condition('rt',user)})))")
        from rehab.therapy_resources import order_condition
        task_access += " or " + order_condition(table, user)
        from rehab.transfer_rules import reading
        scope=reading(user)
        if scope:task_access+=f" or {table}.name in ("+','.join(frappe.db.escape(n) for n in scope['orders'])+')'
    if "Rehab Nurse" in roles:
        task_access += (f" or exists (select 1 from `tabRehab Nursing Task` nt "
                        f"where nt.rehab_order={table}.name and nt.assigned_to={escaped})")
        from rehab.ward_nursing_scope import condition
        ward=condition(table,user,'Rehab Order')
        if ward:task_access+=' or '+ward
    return f"({table}.requested_by={escaped} or {table}.clinical_reviewer={escaped} or {table}.assigned_therapist={escaped}{task_access} or ({dispatch}))"


def order_query(user=None):
    user=user or frappe.session.user
    base=_access_condition(user, "`tabRehab Order`")
    if base=='1=0':return base
    from rehab.order_encounter import query
    context=query(user)
    return f'({base}) and ({context})' if base and context else base or context


def order_permission(doc, ptype=None, user=None, permission_type=None, **kwargs):
    user = user or frappe.session.user
    action = ptype or permission_type or "read"
    if user == "Guest":
        return False
    if doc and doc.get('patient_encounter'):
        from rehab.order_encounter import access
        if not access(doc,user):return False
    from rehab.execution_charge_scope import companies, readable
    if action in ("read", "select") and companies(user):
        return readable(doc, user)
    if is_manager(user):
        return True  # controller hooks may only deny; base role/User Permission checks still apply
    if action in ("read", "select"):
        from rehab.dispatch_permissions import allows_order
        if allows_order(doc, user):return True
    roles = set(frappe.get_roles(user))
    if not ROLES.intersection(roles):
        return False
    if action == "create":
        return "Rehab Physician" in roles
    if action in ("write", "delete", "cancel", "submit"):
        return user in (doc.requested_by, doc.clinical_reviewer)
    if "Rehab Auditor" in roles or user in (
        doc.requested_by, doc.clinical_reviewer, doc.assigned_therapist
    ):
        return True
    if "Rehab Therapist" in roles and action in ("read", "select", "print", "report"):
        if action in ("read", "select"):
            from rehab.therapy_resources import can_read_order
            if can_read_order(doc, user):return True
        if action in ("read", "select"):
            from rehab.team_dispatch import can_read_source
            if can_read_source(doc):return True
        from rehab.transfer_rules import reading
        scope=reading(user)
        if scope and doc.name in scope['orders'] and (doc.patient,doc.company)==(scope['patient'],scope['company']):return True
        if frappe.db.exists("Rehab Treatment Task", {"rehab_order": doc.name, "assigned_to": user}):return True
        from rehab.team_lead_scope import allows_order
        if action in ("read", "select") and allows_order(doc,user):return True
    if "Rehab Nurse" in roles and action in ("read", "select", "print", "report"):
        from rehab.ward_nursing_scope import allows
        if allows(doc.company,doc.clinical_department,user,'Rehab Order'):return True
        return bool(frappe.db.exists("Rehab Nursing Task", {"rehab_order": doc.name, "assigned_to": user}))
    return False


def event_query(user=None):
    # Parent get_list applies both this app's access policy and Frappe User Permissions.
    query = frappe.get_list("Rehab Order", fields=["name"], limit_page_length=0,
                            user=user or frappe.session.user, run=False)
    return "`tabRehab Order Event`.`rehab_order` in (" + query.get_sql() + ")"


def event_permission(doc, ptype=None, user=None, permission_type=None, **kwargs):
    action = ptype or permission_type or "read"
    if action not in ("read", "select", "print", "report"):
        return False
    if not doc.rehab_order:
        return False
    parent = frappe.get_doc("Rehab Order", doc.rehab_order)
    return bool(frappe.has_permission("Rehab Order", "read", doc=parent, user=user))

