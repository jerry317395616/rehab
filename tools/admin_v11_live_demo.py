"""Idempotent V11 teaching records on the live site. No live patient or billing records."""
import argparse
import json
import os
import uuid
from collections import Counter
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, now_datetime, today

from rehab import admin_api as A
from rehab.admin_demo_scope import COMPANY, DEPARTMENT
from rehab.admin_policy import COMMAND, EVENT, KINDS, RECORD

LIVE = 'rehab.myyr.top'
QA = 'test_rehab_adminv11_20261106'
PREFIX = '【演示】'
DEPT = DEPARTMENT
ABBR = 'RVD11'
USER = {
    'review': 'v11-training-review@rehab-demo.invalid',
    'ops': 'v11-training-ops@rehab-demo.invalid',
    'staff': 'v11-training-staff@rehab-demo.invalid',
}


def user(key='Administrator'):
    frappe.set_user(USER.get(key,key))
    frappe.local.session.data.csrf_token = 'v11-teaching-cli'


def when(**offset):
    return str(add_to_date(now_datetime(), **offset))


def native(dt, **values):
    return frappe.get_doc(dict(doctype=dt,**values)).insert(ignore_permissions=True)


def stable(key):
    return str(uuid.uuid5(uuid.NAMESPACE_URL,'rehab-live-v11-teaching:'+key))


def receipt(name):
    doc=frappe.get_doc(RECORD,name)
    assert doc.company==COMPANY and doc.title.startswith(PREFIX)
    return dict(name=name,version=str(doc.modified),status=doc.status,result=A.project(doc))


def save(key,kind,title,**fields):
    user()
    request=stable('record:'+key)
    if existing:=frappe.db.get_value(COMMAND,{'actor':'Administrator','request_id':request},'record'):
        return receipt(existing)
    return A.command(KINDS[kind],kind,'save',request,data=dict(title=PREFIX+title,company=COMPANY,department=DEPT,**fields))


def act(record,action,**extra):
    return A.command(record['result']['module'],record['result']['kind'],action,str(uuid.uuid4()),
                     name=record['name'],expected_version=record['version'],extra=extra)


def source_status():
    managed=frappe.get_all(RECORD,fields=['module_code','kind','status'],limit_page_length=0)
    return dict(records=Counter(r.module_code for r in managed),kinds=Counter(r.kind for r in managed),
                demo_records=frappe.db.count(RECORD,{'company':COMPANY}),company_exists=bool(frappe.db.exists('Company',COMPANY)))


def setup():
    assert not frappe.db.exists('Company',{'abbr':ABBR}) and not frappe.db.exists('Company',COMPANY)
    assert not frappe.db.exists('Medical Department',DEPT)
    assert not any(frappe.db.exists('User',name) for name in USER.values())
    # Company belongs to a new group. Do not install charts, fiscal defaults, or
    # country fixtures. ERPNext otherwise rewrites the shared currency flag.
    assert frappe.db.get_value('Currency','CNY','enabled')
    original=frappe.db.set_value
    def keep_currency(doctype,name,field,*args,**kw):
        if doctype=='Currency' and name=='CNY' and field=='enabled' and args==(1,) and not kw:
            return
        return original(doctype,name,field,*args,**kw)
    with patch.object(frappe.db,'set_value',side_effect=keep_currency):
        old=frappe.flags.ignore_chart_of_accounts
        try:
            frappe.flags.ignore_chart_of_accounts=True
            native('Company',company_name=COMPANY,abbr=ABBR,country='China',default_currency='CNY',is_group=1)
        finally:frappe.flags.ignore_chart_of_accounts=old
    native('Medical Department',department=DEPT)
    titles={'review':'安全复核演练角色','ops':'运维执行演练角色','staff':'账号状态演练人员'}
    roles={'review':('Rehab Security Reviewer',),'ops':('Rehab Operations Engineer',),'staff':()}
    # Review actors exist only inside this transaction. No password, API key,
    # invitation or session is issued, and the saved accounts have no roles.
    for key in USER:
        enabled=key!='staff'
        native('User',email=USER[key],first_name=PREFIX+titles[key],enabled=int(enabled),user_type='System User',
               send_welcome_email=0,roles=[dict(role=r) for r in roles[key]])
        if enabled:
            native('User Permission',user=USER[key],allow='Company',for_value=COMPANY,apply_to_all_doctypes=1)
    scope=dict(company=COMPANY) if frappe.get_meta('Healthcare Practitioner').has_field('company') else {}
    staff=native('Healthcare Practitioner',first_name=PREFIX+'宋嘉宁',department=DEPT,user_id=USER['staff'],status='Disabled',**scope)
    native('Healthcare Practitioner',first_name=PREFIX+'陈雨岑',department=DEPT,status='Disabled',**scope)
    room=native('Rehab Resource',resource_name=PREFIX+'资源校验室（停用）',company=COMPANY,department=DEPT,resource_type='Room',enabled=0)
    return staff,room


def attach(r, label, lines):
    from reportlab.pdfgen import canvas
    from werkzeug.datastructures import FileStorage
    from rehab.admin_evidence import upload
    buf=BytesIO(); pdf=canvas.Canvas(buf)
    for i,text in enumerate(['TEACHING RECORD / SYNTHETIC ONLY',label,r['name'],*lines]):
        pdf.drawString(35,770-i*21,text[:105])
    pdf.save()
    file=FileStorage(stream=BytesIO(buf.getvalue()),filename='DEMO-V11-'+label+'.pdf',content_type='application/pdf')
    with patch.object(frappe,'request',SimpleNamespace(files={'file':file})):
        return upload(r['result']['module'],r['name'],r['version'],str(uuid.uuid4()))


def approve_local(r):
    user();r=act(r,'submit')
    user('review');r=act(r,'approve',reason=PREFIX+'核对演示对象、机构及原始范围')
    user('ops');return act(r,'start')


def block_proof():
    from rehab.admin_demo_scope import assert_local_action
    attempts=[('role_profile','activate'),('onboarding','apply_master'),('connection','retry'),
              ('migration','verify_migration'),('release','record_execution'),('restore_drill','record_execution')]
    for kind,action in attempts:
        try:assert_local_action(COMPANY,kind,action,{})
        except frappe.PermissionError:continue
        raise AssertionError('Unsafe demo action allowed: '+action)


def seed():
    user()
    if frappe.db.exists('Company',COMPANY):
        raise RuntimeError('Demo company already exists; run the read-only verification before adding records.')
    staff,room=setup()
    out={};sources=dict(staff=staff.name,resources=room.name,departments=DEPT)
    def put(key,kind,title,**data):
        r=save(key,kind,title,**data);out[key]=r['name'];return r
    def keep(key,r):out[key]=r['name'];return r
    def run(r,action,**extra):
        user();return act(r,action,**extra)
    def sample(title):return PREFIX+title+'；仅用于本机构演练'
    start=when(minutes=-5);end=when(days=7)
    group=frappe.db.get_value('Item Group',{'is_group':0},'name')
    therapy=frappe.db.get_value('Therapy Type',{'disabled':0},'name')
    dx=frappe.db.get_value('Diagnosis',{},'name')
    assert group and therapy and dx
    put('organization','organization','演练治疗组与人员归属',target_doctype='Rehab Therapy Team',label=PREFIX+'运动训练组',code='DEMO-V11-TEAM',valid_from=start,reason=sample('核对归属'),members=[dict(therapist=USER['staff'],public_alias='DEMO-01',valid_from=today())])
    put('onboarding','onboarding','入职登记 · 可填写送审资料',email='v11-onboarding@rehab-demo.invalid',full_name=PREFIX+'林知遥',employee_number='DEMO-V11-EMP-01',position='康复行政助理',valid_from=start)
    put('identity','identity','统一身份绑定校验',staff=staff.name,user=USER['staff'],external_id='DEMO-STAFF-01',evidence_reference='DEMO-IDENTITY-CHECK',expected_source_version=str(staff.modified),reason=sample('停用账号的来源核对'))
    put('qualification','qualification','人员资质与排程影响核对',staff=staff.name,therapy_type=therapy,valid_from=start,valid_to=end,evidence_reference='DEMO-QUALIFICATION-01',scope=sample('演练资质不允许临床使用'))
    put('staff_change','staff_change','人员停用与交接核对',staff=staff.name,responsible=USER['ops'],change_type='停用',valid_from=start,reason=sample('核对已停用状态与交接事项'))
    r=put('role_profile','role_profile','资料核对岗权限矩阵',role_name=PREFIX+'资料核对岗',role_code='DEMO-V11-READ',scope_mode='existing_native',scope=sample('本人来源'),matrix=[dict(doctype='Rehab Order',read=True,if_owner=True),dict(doctype='Rehab Treatment Task',read=True,export=False,print=False)])
    window=dict(staff=USER['staff'],valid_from=start,valid_to=end,purpose=sample('授权范围核对'),scope=sample('仅演练科室'),grant_scope=[dict(allow='Medical Department',for_value=DEPT,applicable_for='Rehab Treatment Task')])
    put('temporary_access','temporary_access','跨科协作范围申请',**window)
    put('cover_access','cover_access','代班申请 · 原任务待确认',responsible=USER['ops'],**window)
    put('export_permission','export_permission','打印授权申请',staff=USER['staff'],valid_from=start,valid_to=end,purpose=sample('单份记录打印'),target_doctype='Rehab Order',output_actions=['print'])
    put('dictionary','dictionary','演练康复项目编码',target_doctype='Therapy Type',label=PREFIX+'关节训练编码样例',code='DEMO-V11-THERAPY',authority='Local',item_code='DEMO-V11-ITEM',item_group=group,duration=25)
    put('acupoint','dictionary','中医字典来源核对',target_doctype='Rehab Acupoint',label=PREFIX+'经络词条',code='DEMO-V11-MERIDIAN',authority='Local',entry_kind='Meridian',source_reference=sample('教学词条'),source_version='DEMO-1',location='仅用于字段验证')
    r=put('resource','dictionary','场地与容量影响预查',target_doctype='Rehab Resource',target_name=room.name,expected_source_version=str(room.modified),label=room.resource_name,code=room.name,operation='Update',authority='Local',resource_type='Room',reason=sample('当前资源停用'),impact_acknowledged=True)
    run(r,'resource_impact')
    put('code_mapping','code_mapping','演练项目代码映射',system='DEMO-LOCAL',external_code='LOCAL-001',target_doctype='Therapy Type',target_name=therapy,authority='Local')
    r=put('dictionary_import','dictionary_import','字典导入 · 有效行和重复行',rows=[dict(code='DEMO-V11-BATCH-01',label=PREFIX+'训练字典导入项',duration=20,item_code='DEMO-V11-BATCH-ITEM',item_group=group),dict(code='DEMO-V11-BATCH-01',label=PREFIX+'重复样例',duration=20,item_code='DEMO-V11-BATCH-DUP',item_group=group)])
    run(r,'preview')
    screening=dict(schema='rehab-screening-v1',title=PREFIX+'风险筛查样例',diagnoses=[dx],diagnosis_mode='Any',age_min=None,age_max=None,admission_hours_max=None,vitals=[],vital_max_age_hours=None,risk='Review',region='Other',disease_group=PREFIX+'筛查字段测试',suggestion=sample('仅测试条件'),reference=sample('现有诊断字典引用'),review_due_on=when(days=60)[:10],recipient='Administrator',automatic=False)
    for key,title,domain,cfg,cases in [
        ('order_rule','医嘱门禁本地核验','医嘱',dict(approval_mode='ClinicalAndCA',require_clinical_review=True,require_verified_signature=True),[(dict(clinical_reviewed=True,signature_valid=False),'Block')]),
        ('screen_rule','病种筛查分支核验','筛查',dict(screening_content=screening),[(dict(facts=dict(diagnoses=[dx],admitted_at=str(now_datetime())),as_of=str(now_datetime())),'Allow')]),
        ('message_rule','站内消息去重规则','消息',dict(channels=['In App'],deduplicate=True),[(dict(same_business_key=True),'Block')]),
        ('schedule_rule','排程时窗、资质与冲突','排程',dict(window_days=14,page_size=20,require_qualification=True,require_capacity=True,hard_conflict='Block',soft_conflict='AuthorizedReason'),[(dict(capacity_available=False),'Block'),(dict(days_from_today=45),'Allow')]),
    ]:
        r=put(key,'rule',title,domain=domain,configuration=cfg,test_cases=[dict(name='实际模拟 '+str(i),input=inp,expected=exp) for i,(inp,exp) in enumerate(cases,1)])
        checked=run(r,'simulate');assert checked['result']['result']['simulation_passed']
    put('connection','connection','院内接口配置 · 等待正式适配器',system='HIS',provider=PREFIX+'本地协议样本',authority=sample('患者主索引归HIS'),protocol_version='DEMO-1')
    for key,title,system,field in [('interface_mapping','患者主索引字段映射','HIS','mpi'),('protocol_test','接口版本逐字段核对','HIS','mpi'),('attendance','考勤身份交换 · 本地字段核验','Attendance','staff_code'),('ca','CA与归档来源核验','CA','document_id'),('references','LIS/PACS引用结构核验','LIS/PACS','report_id')]:
        kind='protocol_test' if key=='protocol_test' else 'interface_mapping'
        r=put(key,kind,title,system=system,business_type=title,authority=sample('本地转换'),protocol_version='DEMO-1',mapping=[dict(source=field,target='external_id',required=True)],test_cases=[dict(input={field:'DEMO-001'},expected={'external_id':'DEMO-001'})])
        checked=run(r,'test_mapping');assert checked['result']['result']['mapping_test']['passed']
        if key in ('protocol_test','ca','references'):
            user();attach(checked,key,['Field transform checked locally.','External connection, signature and archive receipt not verified.'])
    rows=[dict(kind='patient',source_id='DEMO-P'),dict(kind='encounter',source_id='DEMO-V',patient_id='DEMO-P'),dict(kind='episode',source_id='DEMO-E',patient_id='DEMO-P',encounter_id='DEMO-V')]
    for key,good in [('migration',True),('migration_failed',False)]:
        r=put(key,'migration','历史索引核对 · '+('通过' if good else '跨就诊冲突'),source_system=PREFIX+'合成档案清单',scope=sample('患者、就诊及疗程索引'),rollback_plan='保存原清单与失败行，不执行生产切换',isolated_target='demo-v11-local-index',source_rows=rows if good else rows+[dict(kind='execution',source_id='DEMO-X',patient_id='DEMO-P',encounter_id='DEMO-W',episode_id='DEMO-E')])
        checked=run(r,'run_migration');assert checked['result']['result']['migration_validation']['index_passed']==good
        user();attach(checked,key,['Source index verified locally; no database migration performed.'])
    block_proof()
    r=put('security_check','security_check','演示隔离门禁检查',scope=sample('六类生产副作用动作拒绝'),responsible=USER['ops'],reviewer=USER['review'],scheduled_on=today())
    r=approve_local(r)
    r=attach(r,'scope-gate',['All six disallowed management operations refused by the teaching-scope guard.'])
    r=act(r,'feedback',reason=PREFIX+'已核对六类生产副作用动作均被拒绝',evidence_reference='DEMO-V11-scope-gate.pdf',report_date=today())
    user('review');check=act(r,'verify',reason=PREFIX+'按真实门禁结果及证据独立复核',evidence_reference='DEMO-V11-scope-gate.pdf')
    assert check['status']=='Completed'
    put('security_issue','security_issue','演示问题整改与复测计划',check_record=check['name'],responsible=USER['ops'],reviewer=USER['review'],scope=sample('输出及数据范围'),due_on=when(days=5)[:10],evidence_reference='DEMO-V11-scope-gate.pdf',severity='中',remediation_plan='分别核对访问、输出、到期和撤销',checks=[dict(key=k,name=n,passed=False) for k,n in [('access','访问范围'),('output','输出范围'),('expiry','到期限制'),('revocation','撤销检查')]])
    put('export_request','export_request','审计证据输出申请',purpose=sample('限定当前演练记录'),scope=sample('不含正文和账号凭据'))
    r=put('incident','incident','演练工单 · 复查阻断原因',scope=sample('已验证生产变更门禁'),responsible=USER['ops'],reviewer=USER['review'],severity='中',channel='院内工单',occurred_at=str(now_datetime()),reason='演练故障申报，不代表正式服务发生故障')
    r=approve_local(r);r=attach(r,'incident-check',['Checked the actual teaching-scope rejection and associated record.'])
    r=act(r,'feedback',reason=PREFIX+'核对门禁提示、回执和原记录',evidence_reference='DEMO-V11-incident-check.pdf')
    user('review');incident=act(r,'verify',reason=PREFIX+'复查演练报告与原始操作',evidence_reference='DEMO-V11-incident-check.pdf')
    put('remote_session','remote_session','远程运维审批 · 等待实际录像',provider=PREFIX+'未连接的录像平台',responsible=USER['ops'],reviewer=USER['review'],purpose=sample('只读核对日志'),scope=sample('仅本机构'),access_mode='ReadOnly',valid_from=start,valid_to=end,related_incident=incident['name'])
    r=put('inspection','inspection','运行巡检 · 演示隔离核验',scheduled_on=today(),responsible=USER['ops'],reviewer=USER['review'],scope=sample('演示角色与生产动作边界'),checks=[dict(key='scope',name='生产动作拒绝'),dict(key='file',name='原证据完整性')])
    r=approve_local(r);r=attach(r,'inspection-check',['Six local guard checks passed. Previous incident evidence available.'])
    r=act(r,'feedback',reason=PREFIX+'逐项核验生产动作门禁与证据',evidence_reference='DEMO-V11-inspection-check.pdf',inspection_checks=[dict(key='scope',state='Pass',evidence='六类生产动作已被实际拒绝'),dict(key='file',state='Pass',evidence=incident['name'])])
    user('review');act(r,'verify',reason=PREFIX+'复核演示巡检原单',evidence_reference='DEMO-V11-inspection-check.pdf')
    put('backup_policy','backup_policy','演练备份策略与范围',scope=sample('管理数据和附件'),responsible=USER['ops'],frequency='每日',retention_days=7,storage_reference='演练备份目录待选',checks=[dict(name='备份计划',evidence='计划已登记，未执行正式站恢复',passed=False)])
    put('restore_drill','restore_drill','隔离恢复演练计划',scope=sample('仅模拟数据'),responsible=USER['ops'],isolated_target='demo-v11-isolated-target',backup_reference='DEMO-PLAN-NO-ACTUAL-RESTORE',checks=[dict(name='备份批次',passed=False,evidence='待选择独立备份')])
    r=put('release','release','版本发布与回退演练计划',scope=sample('仅登记管理流程'),responsible=USER['ops'],app_version='DEMO-V11-PLAN',environment='demo-v11-isolated-target',window_start=start,window_end=end,rollback_plan='在独立演练环境切回上一版本，不执行正式站操作')
    user();attach(r,'release-plan',['Approval and execution evidence are separate.','No production deployment or rollback is represented by this plan.'])
    put('knowledge','knowledge','服务知识 · 演练隔离操作',scope=sample('操作与联系说明'),source_reference=incident['name'])
    put('handover','handover','值班交接与待办复查',scope=sample('原工单及关联证据'),responsible=USER['ops'],contact_person=PREFIX+'运维演练角色',contact_record=sample('工单可通过原链接核对'),source_reference=incident['name'],checks=[dict(name='工单来源',evidence=incident['name'],passed=True)])
    user()
    from rehab import admin_v11_audit as X
    event=frappe.db.get_value(EVENT,{'record':check['name'],'action':'verify'},'name');assert event
    actual=X.read('admin_events',event)
    export=X.export_evidence('admin_events',event,actual['modified'],sample('仅演练安全复核记录'),stable('audit-export'))
    sources.update(admin_events=event,audit_outputs=export['name'])
    for account in USER.values():
        doc=frappe.get_doc('User',account)
        doc.enabled=0;doc.set('roles',[]);doc.send_welcome_email=0;doc.save(ignore_permissions=True)
        frappe.clear_cache(user=account)
    verify()
    return dict(company=COMPANY,records=out,sources=sources,scope_checks=6)


def verify():
    user()
    assert frappe.db.get_value('Company',COMPANY,'is_group')
    assert not frappe.db.exists('Account',{'company':COMPANY})
    assert not frappe.db.exists('Rehab Order',{'company':COMPANY})
    assert not frappe.db.exists('Sales Invoice',{'company':COMPANY})
    for account in USER.values():
        assert frappe.db.get_value('User',account,'enabled')==0
        assert not frappe.db.exists('Has Role',{'parenttype':'User','parent':account})
        assert not frappe.db.exists('Sessions',{'user':account})
    rows=frappe.get_all(RECORD,filters={'company':COMPANY},fields=['kind','status','title'],limit_page_length=0)
    assert all(r.title.startswith(PREFIX) for r in rows)
    assert set(KINDS)=={r.kind for r in rows}
    return dict(count=len(rows),types=len(KINDS),states=dict(Counter(r.status for r in rows)))


def coverage(index, manifest):
    from urllib.parse import urlencode
    from rehab import admin_v11_api as W
    keys=[
        ['', 'organization','onboarding','identity','qualification','qualification','staff_change','staff_change',''],
        ['', 'role_profile','role_profile','role_profile','role_profile','temporary_access','cover_access','temporary_access','temporary_access','role_profile','cover_access'],
        ['', 'dictionary','acupoint','resource','code_mapping','dictionary_import','dictionary','dictionary'],
        ['', 'order_rule','screen_rule','message_rule','schedule_rule','schedule_rule','schedule_rule','schedule_rule','schedule_rule','schedule_rule'],
        ['connection','connection','interface_mapping','interface_mapping','interface_mapping','ca','references','attendance','protocol_test','migration','migration_failed','migration'],
        ['', '', '', 'remote_session','security_check','security_issue','security_issue','','security_issue'],
        ['', 'incident','incident','incident','inspection','backup_policy','restore_drill','release','release','release','handover','release','release'],
    ]
    native_views={'12-06-02':'admin_events','12-06-03':'audit_outputs','12-06-08':'admin_events'}
    list_sources={'12-01-01':'staff','12-03-01':'resources','12-06-01':'admin_events'}
    result=[]
    for s in json.loads(manifest.read_text(encoding='utf-8')):
        ident=s['id'];_,m,n=ident.split('-')
        key=keys[int(m)-1][int(n)-1]
        record=index['records'].get(key)
        native_source=native_views.get(ident)
        native_name=index['sources'].get(native_source)
        source=native_source or list_sources.get(ident) or s.get('source')
        listing=s.get('listTabs') or [{}]
        opts=next((item for item in listing if item.get('key')=='changes'),listing[0]) if ident=='12-06-01' else listing[0]
        mode='native' if source else 'records'
        kinds=opts.get('kinds') or ([s['kind']] if s['kind'] in KINDS else [])
        if s['layout']=='login':
            view_data=None
        else:
            view_data=W.workspace(m,ident,record=record,native=native_name,source=source,
                                 dataset=source or 'rows',mode=mode,kinds=kinds,company=COMPANY)
        for v in s['views']:
            params=dict(view=ident,tab=v['key'],company=COMPANY)
            if record:params['record']=record
            if source:params['source']=source
            if native_name:params['native']=native_name
            if opts.get('key'):params['list']=opts['key']
            panel=v['main'];dataset=panel.get('dataset') or 'context'
            if view_data is None:
                count=1
            elif panel['type']=='form':
                fields=[f.get('key') if isinstance(f,dict) else f for f in panel.get('fields',[])]
                saved=(view_data.get('record') or {}).get('data') or {}
                count=sum((saved.get(f) or view_data['datasets'].get(f)) not in (None,'',[],{}) for f in fields)
            elif s['layout']=='list':
                count=len(view_data['listing']['rows'])
            else:
                count=len(view_data['datasets'].get(dataset) or [])
            context=bool(record or native_name or count)
            result.append(dict(state=ident,title=s['title'],tab=v['title'],items=count,context=context,dataset=dataset,
                               url='/rehab-login-help' if view_data is None else '/rehab/12/'+m+'?'+urlencode(params)))
    assert len(result)==114 and len({r['state'] for r in result})==72
    assert all(r['context'] for r in result), [r['state'] for r in result if not r['context']]
    return result


def main():
    parser=argparse.ArgumentParser();parser.add_argument('mode',choices=['inventory','dry-run','apply','verify'])
    parser.add_argument('--qa',action='store_true');parser.add_argument('--report',type=Path);parser.add_argument('--manifest',type=Path)
    args=parser.parse_args();site=QA if args.qa else LIVE
    frappe.init(site);frappe.connect()
    try:
        assert frappe.local.site==site
        assert frappe.conf.db_name==(QA if args.qa else 'rehab_20261022')
        if args.qa:assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
        user()
        if args.mode=='inventory':
            result=source_status()
        elif args.mode=='verify':
            result=verify()
        else:
            assert args.report and not args.report.exists()
            assert args.qa or args.mode=='apply'
            if not args.qa:
                import rehab
                assert Path(rehab.__file__).resolve().is_relative_to(Path('/home/zyd/frappe/rehab-bench/apps/rehab'))
            assert frappe.db.sql("select get_lock('rehab_v11_teaching_seed',0)")[0][0]==1
            result=seed();result['verified']=verify()
            if args.manifest:
                result['views']=coverage(result,args.manifest)
                result['verified']['views']=len(result['views'])
                result['verified']['populated']=sum(r['items']>0 for r in result['views'])
            if args.mode=='apply':frappe.db.commit()
            else:frappe.db.rollback()
            os.umask(0o077);args.report.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
            result=result['verified']
        print(json.dumps(result,ensure_ascii=True,default=str),flush=True)
    finally:frappe.db.rollback();frappe.destroy()

if __name__=='__main__':main()
