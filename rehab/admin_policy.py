"""Administration invariants; configuration does not manufacture clinical facts."""
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import json
import re

RECORD = 'Rehab Admin Record'
EVENT = 'Rehab Admin Event'
COMMAND = 'Rehab Admin Command'
TECH_ROLES = {'System Manager', 'Rehab System Administrator'}
REVIEW_ROLES = {'Rehab Security Reviewer', 'Rehab Business Approver'}
OPS_ROLES = {'Rehab Operations Engineer'}
RESPONSIBLE_ROLES = {'Rehab Operations Engineer','Rehab Security Responsible'}
CLINICAL_ROLES = {'Rehab Physician', 'Rehab Clinical Reviewer'}
MODULES = {'01': '组织与人员', '02': '角色与权限', '03': '基础字典', '04': '流程与排程规则', '05': '接口与数据', '06': '安全与审计', '07': '运行维护'}
KINDS = {
    'organization': '01', 'onboarding': '01', 'identity': '01', 'qualification': '01', 'staff_change': '01',
    'role_profile': '02', 'temporary_access': '02', 'cover_access': '02', 'export_permission': '02',
    'dictionary': '03', 'code_mapping': '03', 'dictionary_import': '03',
    'rule': '04', 'connection': '05', 'interface_mapping': '05', 'protocol_test': '05', 'migration': '05',
    'security_check': '06', 'security_issue': '06', 'export_request': '06', 'remote_session': '06',
    'incident': '07', 'inspection': '07', 'backup_policy': '07', 'restore_drill': '07', 'release': '07', 'knowledge': '07', 'handover': '07',
}
STATUSES = ('Draft', 'Pending Review', 'Approved', 'Returned', 'Active', 'In Progress', 'Pending Verification', 'Completed', 'Revoked')
SAFE_ROLES = {'Rehab Manager', 'Rehab Physician', 'Rehab Clinical Reviewer', 'Rehab Therapist', 'Rehab Nurse', 'Rehab Ward Nurse', 'Rehab Auditor', 'Rehab System Administrator', 'Rehab Security Reviewer', 'Rehab Operations Engineer', 'Rehab Business Approver','Rehab Security Responsible'}
SECRET = re.compile(r'(password|passwd|secret|token|private.?key|authorization|cookie|credential_value)', re.I)
_writing = ContextVar('rehab_admin_writing', default=False)

@contextmanager
def controlled():
    token = _writing.set(True)
    try: yield
    finally: _writing.reset(token)

def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), default=str)

def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()

def identifier(value,label='关联编号',optional=False):
    if optional and value in (None,''):return None
    if not isinstance(value,str) or not value.strip() or len(value)>140 or any(ord(c)<32 for c in value):raise ValueError(label+'无效。')
    return value

def safe_payload(value):
    if not isinstance(value, dict): raise ValueError('表单内容必须为对象。')
    if len(canonical(value)) > 160000: raise ValueError('表单内容过大，请分批处理。')
    def check(item, depth=0):
        if depth > 10: raise ValueError('表单层级过深。')
        if isinstance(item, dict):
            for key, val in item.items():
                if SECRET.search(str(key)): raise ValueError('此表单不能保存密码、密钥或令牌；请使用服务器凭据配置。')
                check(val, depth + 1)
        elif isinstance(item, list):
            if len(item) > 500: raise ValueError('每批最多处理500行。')
            for val in item: check(val, depth + 1)
        elif item is not None and not isinstance(item, (str, bool, int, float)):
            raise ValueError('字段类型无效。')
    check(value)
    return value

def required(data, *keys):
    missing = [key for key in keys if data.get(key) is None or (isinstance(data.get(key),str) and not data[key].strip()) or (isinstance(data.get(key),(list,dict)) and not data[key])]
    if missing: raise ValueError('请完整填写必填项：' + '、'.join(missing))

def validate_role_boundaries(data):
    """DocPerm is real; free-text scopes must never masquerade as a guard."""
    if data.get('scope_mode') not in (None,'','existing_native'):raise ValueError('岗位数据范围仅支持沿用已生效的原生权限及康复业务守卫。')
    for key in ('grant_scope','team','cross_department','sensitive_fields','field_scope','output_scope','print_scope'):
        if data.get(key):raise ValueError('此岗位不能通过说明文字或角色矩阵应用自定义范围：'+key+'。请沿用原生字段与数据范围，跨科室申请须另走受控临时或代班授权。')
    if data.get('output_matrix') and data['output_matrix']!=data.get('matrix'):raise ValueError('输出动作必须来自同一实际权限矩阵，不能另存未生效的输出矩阵。')

def validate_payload(kind, data, *, draft=False):
    def need(*keys):
        if not draft:required(data,*keys)
    safe_payload(data)
    if kind not in KINDS: raise ValueError('不支持的管理业务类型。')
    for key in ('company','department','staff','user','reviewer','responsible','business_approver','it_approver','therapy_type','target_doctype','target_name','check_record','copy_from','item_code','item_group','role_code','target_department','employee','employee_number'):
        identifier(data.get(key),key,optional=True)
    required(data,'title')
    if not isinstance(data['title'],str) or len(data['title'])>140:raise ValueError('名称须为140字以内的文字。')
    if kind in {'qualification', 'staff_change', 'identity'}: need('staff')
    if kind=='organization':need('target_doctype','label')
    if kind=='onboarding':need('email','full_name','employee_number','company','department')
    if kind=='identity':need('user','evidence_reference','expected_source_version')
    if kind=='staff_change':need('change_type','reason')
    if kind == 'qualification':
        need('company','department','therapy_type', 'valid_from', 'valid_to', 'evidence_reference', 'reviewer')
        if data.get('valid_to') and data.get('valid_from') and data['valid_to'] < data['valid_from']: raise ValueError('资质截止时间不能早于开始时间。')
    if kind in {'temporary_access', 'cover_access'}:
        need('staff', 'purpose', 'valid_from', 'valid_to', 'company', 'scope')
        if data.get('valid_to') and data.get('valid_from') and data['valid_to'] <= data['valid_from']: raise ValueError('授权结束时间须晚于开始时间。')
    if not draft and kind in {'temporary_access','cover_access','export_permission'}:
        if any(data.get(key) for key in ('sensitive_fields','field_scope','output_scope','print_scope')):raise ValueError('此申请不能以文字应用自定义敏感字段、脱敏或输出内容限制；请沿用原生字段及输出守卫。')
    if kind == 'rule' and (not draft or 'configuration' in data):
        need('domain', 'company', 'configuration')
        cfg = data['configuration']
        if not isinstance(cfg, dict): raise ValueError('规则配置须为JSON对象。')
        if cfg.get('bypass_signature') or cfg.get('bypass_qualification') or cfg.get('ignore_hard_conflicts'):
            raise ValueError('规则不得绕过签章、专业资质或资源硬冲突。')
        for key,maximum in [('max_per_day',1000),('window_days',90)]:
            if cfg.get(key) is not None and (type(cfg[key]) is not int or not 1<=cfg[key]<=maximum):raise ValueError('次数与日期窗口须在允许范围内填写正整数。')
    if kind == 'connection':
        need('provider', 'system', 'authority')
        if data.get('endpoint') and not str(data['endpoint']).startswith('https://'):
            raise ValueError('正式接口地址须使用HTTPS。')
    if kind == 'dictionary': need('target_doctype', 'code', 'label', 'authority')
    if kind=='dictionary' and data.get('target_doctype')=='Therapy Type' and data.get('operation','Create')=='Create':need('duration','item_code','item_group')
    if kind == 'code_mapping': need('system', 'external_code', 'target_doctype', 'target_name', 'authority')
    if kind in {'dictionary','code_mapping'} and data.get('target_doctype') and data['target_doctype'] not in {'Therapy Type','Medical Department','Rehab Acupoint','Rehab Resource','Healthcare Service Unit','Diagnosis'}:raise ValueError('此类型不属于基础字典管理范围。')
    if kind == 'role_profile':
        need('role_name','role_code','matrix','scope')
        if data.get('role_code'):
            data['role_code']=data['role_code'].strip().upper()
            if not re.fullmatch(r'[A-Z0-9_.:-]{2,64}',data['role_code']):raise ValueError('角色编码须为2至64位字母、数字或 . _ : -，编码提交后保留历史。')
        if not draft:validate_role_boundaries(data)
        identifier(data.get('role_name'),'角色名称',optional=draft)
        if (not draft or 'matrix' in data) and (not isinstance(data.get('matrix'),list) or len(data['matrix'])>500):raise ValueError('角色矩阵需包含1至500个业务对象。')
        seen=set()
        for row in data.get('matrix') or []:
            if not isinstance(row,dict) or not isinstance(row.get('doctype'),str):raise ValueError('角色矩阵业务对象无效。')
            level=row.get('permlevel',0)
            if type(level) is not int or not 0<=level<=9:raise ValueError('字段权限级须为0至9的整数，并对应业务实际字段层级。')
            for key in ('read','write','create','print','export','submit','cancel','delete','share','if_owner'):
                if key in row and type(row[key]) is not bool:raise ValueError('权限各项须明确勾选，不能使用字符串代替权限结论。')
            if level and any(row.get(key) for key in ('create','print','export','submit','cancel','delete','share','if_owner')):raise ValueError('高层字段权限仅支持读取和写入；本人范围及输出动作在0级文档权限核验。')
            key=(row['doctype'],level,row.get('if_owner',False))
            if key in seen:raise ValueError('同一业务对象和本人范围存在重复行，请合并后重新核对。')
            seen.add(key)
    if kind == 'migration': need('source_system', 'scope', 'rollback_plan')
    if kind == 'security_check': need('scope', 'responsible', 'scheduled_on')
    if kind == 'security_issue': need('responsible', 'scope', 'due_on', 'evidence_reference','check_record')
    if kind == 'release': need('app_version', 'window_start', 'window_end', 'rollback_plan', 'business_approver', 'it_approver')
    if kind == 'restore_drill': need('isolated_target', 'backup_reference', 'scope')
    if kind == 'remote_session':
        need('company','provider','responsible','purpose','scope','access_mode','valid_from','valid_to','related_incident')
        for key in ('provider','related_incident'):identifier(data.get(key),key,optional=draft)
        for key in ('purpose','scope'):
            if key in data and (not isinstance(data[key],str) or len(data[key])>4000):raise ValueError('远程会话用途和授权范围须为4000字以内的文字。')
        if data.get('access_mode') not in (None,'','ReadOnly','Repair'):raise ValueError('远程会话须分别选择只读诊断或配置修复授权。')
        if data.get('valid_from') and data.get('valid_to'):
            from datetime import datetime
            try:start=datetime.fromisoformat(str(data['valid_from']));end=datetime.fromisoformat(str(data['valid_to']))
            except (TypeError,ValueError):raise ValueError('远程会话批准窗口无效。')
            if start.tzinfo or end.tzinfo or end<=start:raise ValueError('远程会话批准结束时间须晚于开始时间，使用站点本地时间。')
    if kind=='export_permission':
        need('staff','company','target_doctype','purpose','valid_from','valid_to','output_actions')
        if data.get('output_actions') is not None and (not isinstance(data['output_actions'],list) or not data['output_actions'] or any(not isinstance(action,str) for action in data['output_actions']) or set(data['output_actions'])-{'print','export'}):raise ValueError('输出权限仅支持明确的打印或导出。')
        if data.get('valid_from') and data.get('valid_to') and data['valid_to']<=data['valid_from']:raise ValueError('输出授权结束时间须晚于开始时间。')
    if kind=='staff_change' and data.get('change_type') not in (None,'','停用','调岗'):raise ValueError('人员变更类型无效。')
    if kind in {'dictionary','organization'}:
        if data.get('operation') not in (None,'','Create','Update','Disable'):raise ValueError('主数据操作类型无效。')
        if data.get('operation') in {'Update','Disable'}:need('target_name','expected_source_version','reason')
    return data


def validate_draft(kind,data):
    """Validate a partial step without pretending it is ready for approval."""
    return validate_payload(kind,data,draft=True)

def transition(status, action):
    transitions = {
        'save': {'Draft': 'Draft', 'Returned': 'Draft'},
        'submit': {'Draft': 'Pending Review', 'Returned': 'Pending Review'},
        'approve': {'Pending Review': 'Approved'},
        'return': {'Pending Review': 'Returned', 'Pending Verification': 'In Progress'},
        'activate': {'Approved': 'Active'},
        'start': {'Approved': 'In Progress', 'Active': 'In Progress'},
        'feedback': {'In Progress': 'Pending Verification'},
        'verify': {'Pending Verification': 'Completed'},
        'revoke': {'Approved': 'Revoked', 'Active': 'Revoked', 'In Progress': 'Revoked'},
    }
    if status not in transitions.get(action, {}): raise ValueError('当前状态不能执行此操作，请刷新后核对。')
    return transitions[action][status]

def import_preview(rows):
    if not isinstance(rows, list) or not rows or len(rows) > 500: raise ValueError('导入需包含1至500行。')
    seen = set(); result = []
    for index, row in enumerate(rows, 1):
        errors = []
        if not isinstance(row, dict): row = {}; errors.append('行格式无效')
        code = str(row.get('code') or '').strip(); label = str(row.get('label') or '').strip()
        key = (str(row.get('system') or 'Local'), code)
        if not code or not label: errors.append('编码与名称必填')
        if key in seen: errors.append('批内来源编码重复')
        seen.add(key)
        result.append({'row': index, 'code': code, 'label': label, 'valid': not errors, 'errors': errors})
    return result

def simulate_rule(data, cases):
    """Deterministic simulator for the supported bounded rule vocabulary."""
    if not isinstance(cases, list) or not cases or len(cases) > 100: raise ValueError('需提供1至100条实际测试样例。')
    cfg = data.get('configuration') or {}; results = []
    for index, case in enumerate(cases, 1):
        if not isinstance(case, dict): raise ValueError('测试样例格式无效。')
        inp = case.get('input') or {}; expected = case.get('expected')
        if expected not in {'Allow', 'Block', 'Review'}: raise ValueError('每个样例须明确预期：Allow、Block或Review。')
        # Signature, credential and capacity gates cannot be weakened by configuration.
        if any(inp.get(key) is False for key in ('signature_valid', 'qualification_valid', 'capacity_available')):
            actual = 'Block'
        elif data.get('domain') == '筛查' and inp.get('risk_complete') is not True:
            actual = 'Review'
        elif inp.get('excluded') is True:
            actual = 'Block'
        elif cfg.get('max_per_day') and int(inp.get('count', 0)) >= int(cfg['max_per_day']):
            actual = 'Block'
        elif cfg.get('window_days') and int(inp.get('days_ahead',0))>int(cfg['window_days']):
            actual = 'Block'
        elif data.get('domain') == '消息' and inp.get('same_business_key') is True:
            actual = 'Block' if cfg.get('deduplicate') is True else 'Allow'
        else: actual = 'Allow'
        results.append({'row': index, 'input': inp, 'expected': expected, 'actual': actual, 'passed': actual == expected})
    return results
