"""Create an auditable staff identity without fabricating an HR appointment."""
import frappe

from rehab.admin_policy import COMMAND, canonical, controlled, digest, identifier, required


def onboard(record, data, actor):
    if not actor['admin']:
        frappe.throw('仅账号管理岗位可创建工作人员账号。', frappe.PermissionError)
    required(data, 'email', 'full_name', 'employee_number', 'company', 'department')
    email = data['email'].strip().lower()
    code = data['employee_number'].strip()
    identifier(code, '院内工号')
    company = frappe.get_doc('Company', data['company'])
    company.check_permission('read')
    department = frappe.get_doc('Medical Department', data['department'])
    department.check_permission('read')
    if frappe.db.exists('User', email):
        frappe.throw('此账号已存在，请核对原人员绑定，不得重复创建。')
    if not frappe.db.exists('Role', 'Rehab Staff Account'):
        frappe.throw('请先完成康复系统人员身份角色安装。')
    # Check hospital-owned codes without returning HR dossier contents to IT.
    if frappe.db.has_column('Employee', 'employee_number'):
        matches=frappe.get_all('Employee',filters={'company':company.name,'employee_number':code},pluck='name',limit_page_length=2)
        if matches and (len(matches)!=1 or matches[0]!=data.get('employee')):
            frappe.throw('工号与既有人事来源重复，请由获准人员核对并关联原档案，不能新建第二个人员身份。')
    legacy=frappe.db.sql("""select name from `tabRehab Admin Record` where kind='onboarding'
        and company=%s and name!=%s and status in ('Active','Completed')
        and json_unquote(json_extract(data_json,'$.employee_number'))=%s limit 1""",(company.name,record.name,code))
    if legacy:
        frappe.throw('工号已有历史入职映射，请核对原身份，不能重复创建。')

    employee = None
    if data.get('employee'):
        employee = frappe.get_doc('Employee', data['employee'], for_update=True)
        employee.check_permission('read')
        if employee.status != 'Active' or employee.company != company.name:
            frappe.throw('人事来源须为当前机构的在职人员，不能跨机构绑定。')
        if employee.user_id and employee.user_id != email:
            frappe.throw('人事来源已有其他账号，请先按医院身份纠错流程核对旧关联。')
        if frappe.db.exists('Healthcare Practitioner', {'employee': employee.name}):
            frappe.throw('人事来源已经关联医务人员，不能重复创建。')
        if str(employee.get('employee_number') or '').strip() not in ('', code):
            frappe.throw('工号与权威人事来源不一致，请先核对源档案。')

    # The insert and both native documents share the caller's atomic transaction.
    # A primary key prevents distinct submissions from claiming the same code.
    key = digest(['admin-v11-staff-code', company.name, code])
    if frappe.db.exists(COMMAND, key):
        frappe.throw('当前机构的院内工号已有档案映射，请保留旧标识并核对来源。')
    with controlled():
        claim = frappe.get_doc(dict(doctype=COMMAND, name=key, actor=actor['user'],
            request_id='staff-code:' + key[:32], request_digest=digest([record.name, company.name, code, email]),
            record=record.name, receipt_json=canonical(dict(record=record.name, company=company.name,
                employee_number=code, user=email, employee=employee.name if employee else None))))
        claim.__islocal = 1
        try:
            claim.insert(ignore_permissions=True, set_name=key)
        except frappe.DuplicateEntryError:
            frappe.throw('工号已被另一并发申请登记，请刷新核对原档案。')

    from rehab.admin_commands import native_doc
    parts = data['full_name'].strip().split(' ', 1)
    user = native_doc('User', dict(email=email, first_name=parts[0],
        last_name=parts[1] if len(parts) > 1 else '', enabled=1, user_type='System User',
        send_welcome_email=0, roles=[dict(role='Rehab Staff Account')]))
    values = dict(first_name=parts[0], last_name=parts[1] if len(parts) > 1 else '',
        status='Active', user_id=user.name, department=department.name)
    if employee:
        values['employee'] = employee.name
    practitioner = native_doc('Healthcare Practitioner', values)
    result = dict(doctype='User', name=user.name, practitioner=practitioner.name,
        employee=employee.name if employee else None, employee_number=code,
        company=company.name, department=department.name,
        practitioner_version=str(practitioner.modified),
        hr_link_status='Linked' if employee else 'Pending Source',
        hr_source_version=str(employee.modified) if employee else None,
        notice='账号与医务人员档案已关联；未授予临床角色、执业资质或签署权限。' +
            ('已关联既有人事来源，未修改人事档案。' if employee else '尚未关联权威人事档案，请在身份关联中补全。') +
            '登录凭据由医院身份管理流程处理。')
    return result
