"""Public operational reasons only; underlying protected error text is never returned."""
from datetime import datetime

MESSAGES={
 'STATE':('任务状态','原任务状态不允许直接转派，请核对既有业务。','inspect_task'),
 'RECORDED':('已发生执行','已有执行记录或执行事实，需先按交接流程处理。','inspect_task'),
 'NATIVE_LINK':('原生业务关联','任务关联原生预约或治疗记录，需先核对原业务。','inspect_task'),
 'RECEIVER':('接收人授权','拟接收人缺少该任务所需的账号、岗位或资料授权。','receiver'),
 'OVERLAP':('批内时段重叠','本批任务时段重叠，不能同时转派给同一治疗师。','schedule'),
 'PENDING':('已有待接收交接','该任务已有待接收交接，请先处理原申请。','queue'),
 'PAST':('原定时段已过','原定治疗时段已过，请先调整排程。','schedule'),
 'ORDER_DATE':('医嘱有效期','原任务时段超出当前医嘱有效日期范围。','inspect_task'),
 'ORDER_STATE':('医嘱状态','当前医嘱状态不允许继续安排，请核对原医嘱。','inspect_task'),
 'SHIFT':('班次不足','拟接收治疗师缺少覆盖本时段的已核验班次。','receiver'),
 'OCCUPANCY':('时段占用','患者、拟接收人或资源在该时段已有占用。','schedule'),
 'NATIVE_OCCUPANCY':('原生业务占用','该时段存在原生预约或治疗记录占用，请核对安排。','schedule'),
 'HOLD':('暂停范围','当前暂停或恢复条件尚不满足，请核对原任务。','inspect_task'),
 'ADMISSION':('就诊状态','患者当前就诊状态不允许继续安排，请核对原就诊。','inspect_task'),
 'TEAM':('治疗组条件','拟接收人在该日期不满足当前治疗组安排。','receiver'),
 'RESOURCE':('资源条件','场地、设备或服务单元状态不满足安排要求。','schedule'),
 'PRESCRIPTION':('医嘱约束','医嘱次数、治疗量或间隔条件尚不满足，请核对原任务。','inspect_task'),
 'ACCESS':('配置权限','当前账号不能完整核对相关配置，请联系有权限的管理岗位。','inspect_task'),
 'CONSTRAINT':('安排条件待核对','其他安排条件尚未通过，请在原任务中核对。','inspect_task'),
}

def issue(code):
    label,message,action=MESSAGES[code]
    return dict(code=code,label=label,message=message,action=action)

def classify(error):
    value=str(error)
    for code,fragments in (
        ('PAST',('不能安排过去','治疗时段已过')),
        ('ORDER_DATE',('医嘱有效日期范围',)),
        ('SHIFT',('已核验班次','班次不覆盖')),
        ('OCCUPANCY',('患者、治疗师、场地或设备已有占用',)),
        ('NATIVE_OCCUPANCY',('原生治疗记录','原生预约')),
        ('HOLD',('暂停','恢复后','恢复条件')),
        ('ADMISSION',('出院','当前住院','当前在院','就诊已结束')),
        ('TEAM',('治疗组','组内成员')),
        ('PRESCRIPTION',('剂量','每日次数','每日上限','治疗间隔','最小间隔','医嘱次数','总治疗量','累计治疗')),
        ('RESOURCE',('场地','设备','治疗区域','服务单元','服务单位')),
        ('RECEIVER',('执行人须为','指定执行人没有','治疗师账号')),
    ):
        if any(fragment in value for fragment in fragments):return issue(code)
    return issue('CONSTRAINT')

def overlaps(tasks):
    result={t['name']:[] for t in tasks}
    ordered=sorted(tasks,key=lambda row:(str(row['starts_at']),row['name']))
    for index,left in enumerate(ordered):
        end=datetime.fromisoformat(str(left['ends_at']))
        for right in ordered[index+1:]:
            if datetime.fromisoformat(str(right['starts_at']))>=end:break
            result[left['name']].append(right['name']);result[right['name']].append(left['name'])
    return result

def ready(rows):return bool(rows) and all(not row['issues'] for row in rows)
