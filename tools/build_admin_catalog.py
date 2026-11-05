"""Build a reviewed state crosswalk from the extracted V6 reference index."""
import json
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
NAMES=['组织与人员','角色与权限','基础字典','流程与排程规则','接口与数据','安全与审计','运行维护']
KINDS=[
 ['organization','organization','onboarding','identity','qualification','qualification','staff_change','history','authentication'],
 ['role_profile','role_profile','role_profile','temporary_access','export_permission','temporary_access','cover_access','temporary_access','temporary_access','role_profile','cover_access'],
 ['dictionary','dictionary','dictionary','dictionary','code_mapping','dictionary_import','dictionary','history'],
 ['rule']*10,
 ['connection','connection','interface_mapping','interface_log','interface_retry','archive','reference','connection','protocol_test','migration','migration','migration'],
 ['audit_log','audit_evidence','export_request','remote_session','security_check','security_issue','security_issue','audit_evidence','security_issue'],
 ['incident','incident','incident','incident','inspection','backup_policy','restore_drill','release','release','release','handover','release','release'],
]
PURPOSES=[
 '复用医院组织与人员主数据。资质审核、账号绑定和未来任务影响分别核对，历史责任人持续保留。',
 '菜单、操作、数据范围与输出权限分别管理。申请审批不等于自动获得临床签署或患者访问权限。',
 '按分类与权威来源维护主数据。外部权威字段只读，导入先逐行校验，保留版本和引用。',
 '按业务域维护版本，先模拟再独立审核。签章、专业资质和资源硬冲突不能被配置绕过。',
 '分别查看技术接收与业务处理。固定原请求及业务键；未知回执先查询，不能直接重试。',
 '实际操作者、来源和变更前后值只读留痕。整改由责任人反馈，并由独立岗位复核。',
 '工单、巡检、备份和发布分别管理。计划获批与实际执行分开记录，生产操作须有真实执行证据。',
]

def build(reference):
    images=json.loads(Path(reference).read_text(encoding='utf-8')); menus=[]
    for i,name in enumerate(NAMES,1):
        module=f'{i:02}'; entries=[x for x in images if x['id'].startswith('12-'+module+'-')]; states=[]
        for j,kind in enumerate(KINDS[i-1],1):
            code=f'12-{module}-{j:02}'; views=[x for x in entries if x['id']==code]
            assert views,code
            states.append(dict(id=code,title=views[0]['title'],kind=kind,views=[dict(title=x['title'],reference=Path(x['target']).name) for x in views]))
        menus.append(dict(module=module,title=name,purpose=PURPOSES[i-1],states=states))
    assert sum(len(m['states']) for m in menus)==72
    assert sum(len(s['views']) for m in menus for s in m['states'])==114
    (ROOT/'rehab/admin_catalog.json').write_text(json.dumps(menus,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    out=ROOT/'frontend/src/spec';out.mkdir(parents=True,exist_ok=True)
    (out/'catalog.json').write_text(json.dumps(menus,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

if __name__=='__main__':build(sys.argv[1])
