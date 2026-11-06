"""On the live site a teaching company may exercise only internal management actions."""
import frappe

COMPANY = '【演示】V11系统管理演练机构'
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
