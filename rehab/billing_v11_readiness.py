"""Authorized source readiness. These rows never represent fees or HIS receipts."""
import frappe
from urllib.parse import quote
from frappe.utils import nowdate
from rehab import billing_v11_store as S


def queue(menu,company,page):
    S.policy.require('read',company)
    if menu not in S.policy.menus(company):S.deny()
    if not company:frappe.throw('请先选择授权机构。')
    rows=[]
    if menu in ('01','02'):
        from rehab.treatment_v9_execution import all_tasks
        from rehab.treatment_workstation_api import access
        from rehab.protocol_permissions import fields_allowed
        if not fields_allowed('Rehab Treatment Task',{'company','department'}):S.deny('缺少治疗来源的机构与科室字段权限。')
        access()
        tasks,_=all_tasks(dict(scope='visible',date=nowdate()))
        # The native list and each task's document permission were checked above.
        names=[task['name'] for task in tasks]
        scope={row.name:row for row in frappe.get_list('Rehab Treatment Task',filters={'name':['in',names or ['__none__']],'company':company},
            fields=['name','company','department'],limit_page_length=3001)}
        for task in tasks:
            if task['name'] not in scope:continue
            run=task.get('actual_execution')
            if menu=='01' and run:continue
            reason=('预约已取消；需按原始记录核对外部账务，不能推断已收费或已退费。' if task['status']=='Cancelled' else
                '尚无已核验的实际执行来源，不能生成正式费用。' if not run else '须取得当前有效的费用来源和 HIS 账单后进行对账。')
            if task.get('execution',{}).get('reason'):reason+=' '+task['execution']['reason']
            rows.append(dict(name=task['name'],label=task['therapy_type'],patient_name=task['patient_name'],
                source_doctype='Rehab Treatment Task',source_name=task['name'],status=task['status'],starts_at=task['starts_at'],
                readiness='待费用来源核对' if menu=='01' else '待账务来源核对',reason=reason,
                source_url='/rehab/04/03?task='+quote(task['name'],safe='')))
        basis='当前授权范围内的当日原生治疗任务；计划、取消及待核对来源均不计作完成治疗或正式账务。'
    else:
        fields={'therapy_type','item','is_billable','disabled'}
        from rehab.protocol_permissions import fields_allowed
        if not fields_allowed('Therapy Type',fields):S.deny('没有读取原生治疗项目字典的完整字段权限。')
        projects=frappe.get_list('Therapy Type',fields=['name',*sorted(fields)],order_by='therapy_type,name',limit_page_length=1001)
        if len(projects)>1000:frappe.throw('原生项目字典超过完整在线范围，请通过项目目录缩小范围。')
        for project in projects:
            S.policy.native('Therapy Type',project.name,fields)
            rows.append(dict(name=project.name,label=project.therapy_type or project.name,item=project.item,
                source_doctype='Therapy Type',source_name=project.name,status='Disabled' if project.disabled else 'Enabled',
                readiness='待收费目录关联' if menu=='03' else '待医保编码及规则关联',
                reason=('请核对本机构已导入的有效收费目录及项目映射；此共享项目字典不提供价格。' if menu=='03' else
                    '请核对本机构支付方、适用范围、编码和独立审核版本；此清单不表示医保待遇或结算授权。'),
                source_url='/desk/therapy-type/'+quote(project.name,safe='')))
        basis='当前原生读取权限内的共享治疗项目字典；不是已发布收费目录或医保规则，不提供单价和报销结论。'
    return dict(rows=rows[(page-1)*20:page*20],total=len(rows),page=page,has_more=page*20<len(rows),
        readiness_only=True,basis=basis,date=nowdate())
