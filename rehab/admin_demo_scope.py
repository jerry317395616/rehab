"""On the live site a teaching company may exercise only internal management actions."""
import frappe

COMPANY = '【演示】V11系统管理演练机构'
DEPARTMENT = '【演示】V11演练科'
LOCAL_ACTIONS = frozenset({
    'save', 'submit', 'approve', 'return', 'start', 'feedback', 'verify',
    'save_feedback', 'preview', 'simulate', 'simulate_permissions',
    'resource_impact', 'test_mapping', 'run_migration', 'inspection_issue',
    'record_retest',
})


def demo_company(company):
    return company == COMPANY


def assert_local_action(company, kind, action, data):
    if not demo_company(company):
        return
    # The screening bridge runs a native clinical publication during review.
    clinical_bridge = kind == 'rule' and data.get('domain') == '筛查' and action in {
        'submit', 'approve', 'return', 'revoke',
    }
    # The release/restore path is not a generic feedback workflow.
    if action not in LOCAL_ACTIONS or clinical_bridge:
        frappe.throw('【演示】仅支持本机构内的登记、审核和本地核验；不能发布原生权限或主数据、连接外部系统、执行生产变更。', frappe.PermissionError)
    if action=='submit' and kind=='role_profile' and not str(data.get('role_code') or '').startswith('DEMO-'):
        frappe.throw('【演示】角色编码必须以 DEMO- 开头。')
    if action=='save' and 'title' in data and not str(data['title']).startswith('【演示】'):
        frappe.throw('演练记录标题必须保留「【演示】」标记。')


def project_datasets(value,datasets):
    """Project saved teaching inputs and real local receipts, never an external success."""
    data=value['data'];result=value['result'];kind=value['kind']
    name=value['name'];state=value['status']
    events=datasets.get('events') or []
    if kind in {'connection','interface_mapping','protocol_test'}:
        local=result.get('mapping_test') or {}
        status='本地映射已通过' if local.get('passed') else '待适配器核验'
        datasets['exchange_chain']=[
            dict(name=row['name'],action=row['action'],creation=row['creation'],request_id=row['request_id'],
                 source_name=name,business_type=data.get('business_type') or data.get('system'),
                 business_status=status,allowed_action='仅核对本地记录',next_action='等待正式来源',status=status)
            for row in events
        ]
        if data.get('system')=='CA':
            datasets['archive_receipts']=[dict(source_name=name,signature_status='未接入',archive_status='未收到归档回执',allowed_action='核对演练字段及证据')]
        if data.get('system')=='LIS/PACS':
            datasets['report_references']=[dict(source_name=name,type='本地引用字段校验',reference_mode='未接入正式报告')]
        if not datasets.get('sources') and events:
            datasets['sources']=[dict(name='实际登记单据',value=name,result=status,verification='无外部发送记录')]
    if kind in {'temporary_access','cover_access'}:
        scope=data.get('grant_scope') or []
        datasets['grant_boundary']=[dict(item=row.get('allow'),review=state,scope=row.get('for_value')) for row in scope if isinstance(row,dict)]
        datasets['grant_impact']=[dict(dimension=row.get('allow'),before='当前权限未改变',after='拟核对：'+str(row.get('for_value') or '')) for row in scope if isinstance(row,dict)]
        datasets['grant_records']=[dict(name=name,scope=data.get('scope'),status='未生效 · '+state)]
    if kind=='cover_access':
        label=(value.get('lookup_labels') or {}).get('staff',{}).get('label')
        datasets['cover_responsibility']=[dict(item='代班申请',actor=label or '待核对',requirement=data.get('purpose'))]
        datasets['cover_checks']=[dict(item='本人接收原任务',scope=data.get('scope'),result='尚未关联接收回执')]
    if kind=='role_profile':
        datasets['role_impact']=[dict(dimension=row.get('doctype'),change='拟读取' if row.get('read') else '未勾选读取',assignment='未发布、未分配') for row in data.get('matrix') or []]
        datasets['role_assignment']=[dict(item='拟议岗位',conclusion=data.get('role_name'),next='按实际岗位审核，演练不产生授权')]
    if kind=='code_mapping':
        datasets['mapping_checks']=[dict(object=data.get('target_name'),key=data.get('external_code'),conflict='草稿未发布、未同步')]
    if kind=='dictionary':
        datasets['dictionary_publish_scope']=[dict(type=data.get('target_doctype'),evidence=data.get('code'),scope=COMPANY)]
        if data.get('target_doctype')=='Rehab Acupoint':
            datasets['acupoint_references']=[dict(item='演练来源',reference=data.get('source_reference'),responsible='待专业核验')]
        impact=result.get('resource_impact') or {}
        if impact and not impact.get('tasks'):
            datasets['resource_impact']=[dict(object=impact.get('name'),evaluation='实际查询无受影响预约',handling='保持原资源状态')]
    if kind=='backup_policy':
        datasets['checks']=data.get('checks') or []
    if kind=='remote_session' and not datasets.get('remote_sessions'):
        datasets['remote_sessions']=[dict(name=name,admin_record=name,scope=data.get('scope'),evidence_reference='尚未登记实际录像',related_incident=data.get('related_incident'),provider_status='NotConfigured',status='登记草稿 · 未连接')]
    if kind in {'security_check','incident','inspection'}:
        datasets['receipts']=[dict(stage=key,actor_name=result[key].get('actor_name'),at=result[key].get('at'),status=state,evidence_reference=result[key].get('evidence_reference')) for key in ('feedback','verification') if result.get(key)]
    if kind=='release' and data.get('rollback_plan'):
        datasets['impact']=[dict(name='本次演练计划',evidence=name,strategy=data['rollback_plan'])]
        if not datasets.get('rollback_checks'):
            datasets['rollback_checks']=[dict(name='实际回退记录',evidence='本单仅登记方案，未执行生产回退',passed=False)]
        if not datasets.get('execution_checks'):
            datasets['execution_checks']=[dict(name='实际发布记录',evidence='待隔离环境演练，未执行正式站发布',passed=False)]
        if not datasets.get('release_approvals'):
            datasets['release_approvals']=[dict(name=label,evidence='尚未提交该岗位审核',status='待审核') for label in ('业务审批','信息科审批')]
    if kind=='restore_drill' and not datasets.get('execution_checks'):
        datasets['execution_checks']=[dict(name='隔离目标与备份',evidence=data.get('backup_reference'),passed=False)]
