"""Persist native software-only insurance cases, source captures and V11 workflows.

No clinical execution, real payer approval, CA receipt, invoice or payment is
created. All samples belong exclusively to the explicitly named demo company.
"""
import argparse
from contextlib import contextmanager
from datetime import timedelta
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import time
from types import SimpleNamespace
from uuid import NAMESPACE_URL,uuid5

import frappe
from frappe.utils import add_days,get_datetime,now_datetime,nowdate

COMPANY='【演示】康复业务中心'
DEPARTMENT='【演示】康复医学科'
DATASET='REHAB_DEMO_INSURANCE_20261108_V1'
NOTE='【演示】虚构的软件规则、支付方及患者场景；不是医院政策、参保待遇或医保结算批准，不授权临床治疗或收费。'
PEOPLE={'officer':('杨清月',['Rehab Insurance Officer']),
        'reviewer':('赵敬文',['Rehab Insurance Reviewer']),
        'governance':('任书衡',['Rehab Manager','Rehab Insurance Reviewer','Rehab Clinical Reviewer'])}


def key(value):return str(uuid5(NAMESPACE_URL,DATASET+':'+value))


@contextmanager
def acting(user):
    original=frappe.session.user;frappe.set_user(user)
    try:yield
    finally:frappe.set_user(original)


class Seed:
    def __init__(self):
        assert frappe.local.site in ('rehab.myyr.top','test_rehab_adminv11_20261106')
        assert frappe.db.exists('Company',COMPANY) and frappe.db.exists('Medical Department',DEPARTMENT)
        root=Path(frappe.get_site_path('private','files')).resolve();self.folder=root/'rehab-demo-insurance'
        assert not self.folder.is_symlink();self.folder.mkdir(mode=0o700,exist_ok=True);self.folder.chmod(0o700)
        self.path=self.folder/(DATASET+'-state.json');assert not self.path.is_symlink()
        self.state=json.loads(self.path.read_text()) if self.path.exists() else dict(dataset=DATASET,site=frappe.local.site,date=nowdate(),objects={},users={})
        assert (self.state['dataset'],self.state['site'])==(DATASET,frappe.local.site)
        self.first=self.state['date'];self.last=add_days(self.first,365);self.due=add_days(self.first,180)
    def save(self):
        frappe.db.commit();tmp=self.path.with_suffix('.tmp');assert not tmp.is_symlink()
        tmp.write_text(json.dumps(self.state,ensure_ascii=False,indent=2),encoding='utf-8');tmp.chmod(0o600);tmp.replace(self.path)
    def name(self,k):
        value=self.state['objects'].get(k)
        if value:assert frappe.db.exists(value['doctype'],value['name']),'Original demo source is missing: '+k
        return value['name'] if value else None
    def remember(self,k,dt,name):self.state['objects'][k]=dict(doctype=dt,name=name);self.save();return name
    def insert(self,k,dt,**values):
        if self.name(k):return self.name(k)
        return self.remember(k,dt,frappe.get_doc(dict(doctype=dt,**values)).insert(ignore_permissions=True).name)
    def permit(self,user,dt,name):
        if not frappe.db.exists('User Permission',dict(user=user,allow=dt,for_value=name)):
            frappe.get_doc(dict(doctype='User Permission',user=user,allow=dt,for_value=name,apply_to_all_doctypes=1)).insert(ignore_permissions=True)
    def provision(self):
        from frappe.permissions import add_permission
        role='Rehab Demo Insurance Source Reader'
        if not frappe.db.exists('Role',role):frappe.get_doc(dict(doctype='Role',role_name=role,desk_access=1)).insert(ignore_permissions=True)
        sources=['Company','Medical Department','Patient','Inpatient Record','Patient Insurance Policy',
          'Insurance Payor','Insurance Payor Eligibility Plan','Insurance Payor Contract','Code System','Code Value',
          'Therapy Type','Item','UOM','Currency','Healthcare Practitioner','Rehab Order','Rehab Treatment Task',
          'Therapy Session','Sales Invoice','Sales Invoice Item','Rehab Clinical Record','Rehab Nursing Task',
          'Rehab Treatment Execution','Rehab Execution Observation','Rehab Treatment Check']
        for dt in sources:
            meta=frappe.get_meta(dt)
            for level in {0}|{f.permlevel or 0 for f in meta.fields}:
                if not frappe.db.exists('Custom DocPerm',dict(parent=dt,role=role,permlevel=level)):add_permission(dt,role,level,'read')
        secret=self.folder/(DATASET+'-credentials.json');assert not secret.is_symlink()
        credentials=json.loads(secret.read_text()) if secret.exists() else {}
        for actor,(name,roles) in PEOPLE.items():
            account='rehab.demo.insurance.'+actor+'.20261108@example.invalid'
            if not frappe.db.exists('User',account):
                password=secrets.token_urlsafe(32)
                frappe.get_doc(dict(doctype='User',email=account,first_name='【演示】'+name,enabled=1,user_type='System User',
                    send_welcome_email=0,new_password=password,roles=[dict(role=r) for r in [role,*roles]])).insert(ignore_permissions=True)
                credentials[actor]=dict(user=account,password=password)
            else:
                user=frappe.get_doc('User',account);assert user.enabled and user.full_name.startswith('【演示】');user.add_roles(role,*roles)
            self.state['users'][actor]=account;self.permit(account,'Company',COMPANY)
        secret.write_text(json.dumps(credentials),encoding='utf-8');secret.chmod(0o600);self.save()
        person=self.insert('demo-person','Healthcare Practitioner',first_name='【演示】任书衡（医保软件目录身份）',
            user_id=self.state['users']['governance'],department=DEPARTMENT,status='Active')
        for user in self.state['users'].values():self.permit(user,'Healthcare Practitioner',person)
        self.system=self.insert('system','Code System',code_system='【演示】康复软件虚构医保编码系统',uri='https://example.invalid/rehab/demo-insurance/v1')
        customer=self.insert('payer-customer','Customer',customer_name='【演示】软件测试支付方',customer_type='Company',
            customer_group=frappe.db.get_value('Customer Group',{'is_group':0},'name'),territory=frappe.db.get_value('Territory',{'is_group':0},'name'))
        company=frappe.get_doc('Company',COMPANY)
        receivable=company.default_receivable_account or frappe.db.get_value('Account',{'company':COMPANY,'is_group':0,'account_type':'Receivable'},'name')
        expense=company.default_expense_account or frappe.db.get_value('Account',{'company':COMPANY,'is_group':0,'root_type':'Expense'},'name')
        assert receivable and expense
        self.payor=self.insert('payor','Insurance Payor',insurance_payor_name='【演示】康复规则软件测试支付方',customer=customer,code_system=self.system,
            claims_receivable_accounts=[dict(company=COMPANY,account=receivable)],rejected_claims_expense_accounts=[dict(company=COMPANY,account=expense)])
        self.contract=self.insert('contract','Insurance Payor Contract',insurance_payor=self.payor,company=COMPANY,is_active=1,
            start_date=self.first,end_date=self.last,posting_date=self.first)
        contract=frappe.get_doc('Insurance Payor Contract',self.contract)
        if contract.docstatus==0:contract.submit();self.save()
    def catalog(self,index):
        rows=[]
        for category in ('REHAB','TCM'):
            code=f'DEMO-BILL-{category}-{index+1:03}';therapy=frappe.db.get_value('Therapy Type',{'item':code},'name');assert therapy and therapy.startswith('【演示】')
            native=self.insert(f'code-{category}-{index}','Code Value',code_system=self.system,code_value=f'DEMO-INS-{category}-{index+1:03}',
                display=f'【演示】软件编码 {category} {index+1:03}',definition=NOTE,official_url='https://example.invalid/rehab/demo-insurance')
            for user in self.state['users'].values():
                for dt,name in [('Therapy Type',therapy),('Item',code),('Code System',self.system),('Code Value',native),('Insurance Payor',self.payor)]:self.permit(user,dt,name)
            rows.append(dict(key=category.lower()+'_'+str(index+1),therapy_type=therapy,item_code=code,code_system=self.system,code_value=native,
                unit='次',source_uom='次',unit_basis='Session',units_per_basis='1',care_settings=['Inpatient','Outpatient','Bedside']))
        return rows
    def policy(self,index):
        rows=self.catalog(index);entries=[r['key'] for r in rows]
        def rule(k,kind,params,stages=None,enabled=True,**other):
            return dict(key=k,title='【演示】'+k,kind=kind,entries=entries,stages=stages or ['Schedule'],severity='Warn',params=params,enabled=enabled,**other)
        period=dict(period='CalendarDay',time_basis='Service',include_planned=True)
        rules=[rule('daily_units','max_units',dict(period,maximum='0.5',financial_basis='NotApplicable')),
          rule('yearly_units','max_units',dict(period,period='CalendarYear',maximum='100',financial_basis='NotApplicable'),ahead=dict(remaining='2')),
          rule('treatment_days','max_days',dict(period,period='RollingCalendarDays',days=30,maximum=20),ahead=dict(remaining='2')),
          rule('interval','min_gap',dict(minutes=60,include_planned=True,gap_basis='StartToStart')),
          rule('exclusive_group','combination',dict(period,mode='AnyPair',presence_basis='PerformedServices')),
          rule('department','department',dict(departments=[DEPARTMENT])),
          rule('order_limit','order_total',dict(maximum='10'),['Order']),
          rule('yearly_amount','max_amount',dict(period='CalendarYear',time_basis='Posting',include_planned=False,maximum='1000',currency=frappe.db.get_value('Company',COMPANY,'default_currency'),financial_basis='NetCharges',amount_basis='InsuranceAmount'),['Billing']),
          rule('qualification','qualification',dict(roles=['therapist'],codes=['DEMO_SOFTWARE_CREDENTIAL'],match='All'),['Execution'],enabled=False)]
        return dict(schema='rehab-insurance-policy-v2',title=f'【演示】医保软件规则 {index+1:03}',company=COMPANY,payor=self.payor,
            jurisdiction=f'【演示】虚构统筹区 {index+1:03}',source_reference=NOTE,valid_from=self.first,valid_to=self.last,review_due_on=self.due,catalog=rows,rules=rules,excluded_items=[])
    def approve(self,api,kind,value,k):
        if self.name(k):return self.name(k)
        frappe.set_user('Administrator');result=getattr(api,'create_'+kind)(value,key(k));document=result['document'];name=document['name']
        dt={'policy':'Rehab Insurance Policy','scope':'Rehab Insurance Scope','case':'Rehab Insurance Case'}[kind]
        doc=frappe.get_doc(dt,name)
        if doc.status=='Draft':getattr(api,'submit_'+kind)(name,str(doc.modified),self.state['users']['governance'],True);self.save()
        doc.reload()
        if doc.status=='Pending Review':
            with acting(self.state['users']['governance']):getattr(api,'review_'+kind)(name,str(doc.modified),'approve',NOTE,True)
        return self.remember(k,dt,name)
    def foundations(self):
        from rehab import insurance_api as policies,insurance_case_api as cases,funding_api as funding
        from rehab.scheduling_rules import scheduling_operation
        from rehab.patient_portal_rules import canonical,digest
        if not self.name('scope'):
            existing=frappe.get_all('Rehab Insurance Scope',filters={'company':COMPANY,'status':'Published'},pluck='name')
            assert not existing,'An existing published demo scope must be reconciled before adding a new source scope.'
        definitions=[]
        for index in range(60):
            value=self.policy(index);definitions.append(value)
            self.approve(policies,'policy',value,f'anchor-{index}')
            if index%10==9:print(json.dumps(dict(stage='policy_sources',completed=index+1)),flush=True)
        scope=dict(schema='rehab-insurance-scope-v1',company=COMPANY,title='【演示】康复医保软件适用范围',source_reference=NOTE,
            valid_from=self.first,valid_to=self.last,review_due_on=self.due,bindings=[dict(payor=self.payor,jurisdiction=v['jurisdiction'],policy_anchor=self.name(f'anchor-{i}')) for i,v in enumerate(definitions)])
        self.approve(cases,'scope',scope,'scope')
        for index,value in enumerate(definitions):
            patient=self.insert(f'patient-{index}','Patient',first_name=f'【演示】医保软件患者 {index+1:03}',sex='Male' if index%2 else 'Female')
            for user in self.state['users'].values():self.permit(user,'Patient',patient)
            admission=self.insert(f'admission-{index}','Inpatient Record',patient=patient,company=COMPANY,medical_department=DEPARTMENT,
                status='Admitted',scheduled_date=self.first,admitted_datetime=self.first+' 00:00:00')
            if frappe.db.get_value('Patient',patient,'inpatient_record')!=admission:frappe.db.set_value('Patient',patient,'inpatient_record',admission)
            insurance=self.insert(f'patient-policy-{index}','Patient Insurance Policy',patient=patient,insurance_payor=self.payor,
                policy_number=f'DEMO-SOFTWARE-{index+1:03}',policy_expiry_date=self.last,date=self.first)
            policy=frappe.get_doc('Patient Insurance Policy',insurance)
            if policy.docstatus==0:policy.submit();self.save()
            self.approve(cases,'case',dict(schema='rehab-insurance-case-v1',company=COMPANY,patient=patient,episode_type='Inpatient Record',episode=admission,
                mode='Insured',jurisdiction=value['jurisdiction'],scope=self.name('scope'),insurance_policy=insurance,contract=self.contract,
                valid_from=self.first,valid_to=self.last,reference=NOTE),f'case-{index}')
            room=self.insert(f'room-{index}','Rehab Resource',resource_name=f'【演示】医保规则软件计划区 {index+1:03}',resource_type='Room',company=COMPANY,department=DEPARTMENT,enabled=1)
            for offset,entry in enumerate(value['catalog']):
                suffix=f'{index}-{offset}'
                order=self.insert('order-'+suffix,'Rehab Order',patient=patient,company=COMPANY,care_setting='Inpatient',inpatient_record=admission,
                    therapy_type=entry['therapy_type'],clinical_department=DEPARTMENT,clinical_reviewer=self.state['users']['governance'],sessions_planned=2,
                    start_date=self.first,end_date=self.last,frequency='【演示】仅软件排程及规则核验',clinical_notes=NOTE)
                binding_key='binding-'+suffix
                if not self.name(binding_key):
                    result=funding.create('binding',dict(schema='rehab-funding-binding-v1',company=COMPANY,patient=patient,rehab_order=order,
                        insurance_case=self.name(f'case-{index}'),valid_from=self.first,valid_to=self.last,reference=NOTE),key(binding_key))
                    doc=frappe.get_doc('Rehab Funding Binding',result['document']['name'])
                    if doc.status=='Draft':funding.submit('binding',doc.name,str(doc.modified),self.state['users']['governance'],True);self.save()
                    doc.reload()
                    if doc.status=='Pending Review':
                        with acting(self.state['users']['governance']):funding.review('binding',doc.name,str(doc.modified),'approve',NOTE,True)
                    self.remember(binding_key,'Rehab Funding Binding',doc.name)
                task_key='task-'+suffix
                if not self.name(task_key):
                    start=get_datetime(self.first+' 10:00:00')+timedelta(minutes=30*offset)
                    with scheduling_operation('schedule'):
                        task=frappe.get_doc(dict(doctype='Rehab Treatment Task',rehab_order=order,patient=patient,patient_name=frappe.db.get_value('Patient',patient,'patient_name'),
                            company=COMPANY,department=DEPARTMENT,therapy_type=entry['therapy_type'],room=room,assigned_to=self.state['users']['governance'],
                            scheduled_by=frappe.session.user,status='Scheduled',starts_at=str(start),ends_at=str(start+timedelta(minutes=20)),clinical_notes_snapshot=NOTE,
                            request_key=key(task_key),request_payload_digest=digest([task_key,order]))).insert(ignore_permissions=True)
                    self.remember(task_key,'Rehab Treatment Task',task.name)
            if index%10==9:print(json.dumps(dict(stage='patient_source_cases',completed=index+1)),flush=True)
        self.save()
    def check(self,index,suffix):
        from rehab import insurance_history_api as history,insurance_check_api as checks
        from rehab.billing_v11_readcache import request as source_read_request
        label=f'check-{suffix}-{index}'
        if self.name(label):return self.name(label)
        with acting('Administrator'),source_read_request():
            captured=history.capture('task',self.name(f'task-{index}-0'),key('history-'+label),True)['document']['name']
            result=checks.run(captured,key(label),True)
            assert result['document']['status']=='Risk',result
            return self.remember(label,'Rehab Insurance Check',result['document']['name'])
    def command(self,action,data,label):
        from rehab import billing_v11_api as A
        return A.command(action,key(label),dict(company=COMPANY,**data))
    def renew_bindings(self,index):
        from rehab import funding_api as funding
        for offset in range(2):
            label=f'published-policy-binding-{index}-{offset}'
            if self.name(label):continue
            with acting('Administrator'):
                value=dict(schema='rehab-funding-binding-v1',company=COMPANY,patient=self.name(f'patient-{index}'),
                    rehab_order=self.name(f'order-{index}-{offset}'),insurance_case=self.name(f'case-{index}'),
                    valid_from=self.first,valid_to=self.last,reference=NOTE+' 规则发布后重新独立核对支付来源。')
                result=funding.create('binding',value,key(label));doc=frappe.get_doc('Rehab Funding Binding',result['document']['name'])
                if doc.status=='Draft':funding.submit('binding',doc.name,str(doc.modified),self.state['users']['governance'],True);self.save()
                doc.reload()
                if doc.status=='Pending Review':
                    with acting(self.state['users']['governance']):funding.review('binding',doc.name,str(doc.modified),'approve',NOTE,True)
                self.remember(label,'Rehab Funding Binding',doc.name)
    def business(self):
        from rehab import billing_v11_store as S
        def fresh(name):return dict(name=name,expected=str(S.read(name).modified))
        for index in range(60):
            value=self.policy(index);check=self.check(index,'baseline')
            with acting(self.state['users']['officer']):
                code_key=f'workspace-code-{index}'
                if not self.name(code_key):
                    content={k:value[k] for k in ('title','payor','jurisdiction','source_reference','valid_from','valid_to','catalog')};content['source_version']=DATASET
                    result=self.command('insurance.code.save',dict(content=content),code_key)
                    self.remember(code_key,S.RECORD,result['name'])
                code=S.read(self.name(code_key))
                if code.status=='Draft':self.command('insurance.code.submit',dict(fresh(code.name),reviewer=self.state['users']['reviewer']),code_key+'-submit');self.save()
            with acting(self.state['users']['reviewer']):
                code=S.read(self.name(code_key))
                if code.status=='PendingReview':self.command('insurance.code.review',dict(fresh(code.name),decision='approve',confirmed=True,reason=NOTE),code_key+'-review');self.save()
            with acting(self.state['users']['officer']):
                rule_key=f'workspace-rule-{index}'
                if not self.name(rule_key):
                    content={k:v for k,v in value.items() if k not in ('schema','catalog','company','excluded_items')};content.update(codes=[self.name(code_key)],scope_anchor=self.name('scope'),excluded_items=[])
                    result=self.command('insurance.rule.save',dict(content=content),rule_key)
                    self.remember(rule_key,S.RECORD,result['name'])
                trial_key=rule_key+'-trial'
                if not self.name(trial_key):
                    result=self.command('insurance.rule.trial',dict(fresh(self.name(rule_key)),checks=[check]),trial_key)
                    assert not result['content']['rows'][0]['changed'] and not result['content']['rows'][0]['missing'],result
                    self.remember(trial_key,S.RECORD,result['name'])
                rule=S.read(self.name(rule_key))
                if rule.status=='Draft':self.command('insurance.rule.submit',dict(fresh(rule.name),reviewer=self.state['users']['reviewer'],trial=self.name(trial_key)),rule_key+'-submit');self.save()
            with acting(self.state['users']['reviewer']):
                rule=S.read(self.name(rule_key))
                if rule.status=='PendingReview':self.command('insurance.rule.review',dict(fresh(rule.name),decision='approve',confirmed=True,reason=NOTE),rule_key+'-review');self.save()
            self.renew_bindings(index)
            self.check(index,'current')
            if index%10==9:print(json.dumps(dict(stage='native_rule_publication',completed=index+1)),flush=True)
        print(json.dumps(dict(passed=True,site=frappe.local.site,institution=COMPANY,codes=60,rules=60,trials=60,
            known_risk_checks=120,planned_services=120,physical_executions=0,real_payer_approval=False),ensure_ascii=False),flush=True)

    def evidence(self,record,index):
        """One passive, clearly marked trial evidence PDF per software case."""
        label=f'trial-evidence-{index}'
        if self.name(label):return self.name(label)
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer
        from werkzeug.datastructures import FileStorage
        from rehab import billing_v11_store as S,billing_v11_files as files
        pdfmetrics.registerFont(UnicodeCIDFont('STSong-Light'))
        folder=self.folder/'evidence';folder.mkdir(mode=0o700,exist_ok=True);assert not folder.is_symlink()
        path=folder/f'{DATASET}-{index+1:03}.pdf';assert not path.is_symlink()
        if not path.exists():
            row=S.read(record);value=S.value(row);trial=value['rows'][0]
            body=ParagraphStyle('body',fontName='STSong-Light',fontSize=11,leading=19,wordWrap='CJK',spaceAfter=10)
            title=ParagraphStyle('title',parent=body,fontSize=18,leading=26,spaceAfter=20,textColor=colors.black)
            story=[Paragraph('【演示】医保规则软件验证记录',title)]
            for text in [NOTE,'本附件仅用于验证私有上传、原业务关联及独立审核流程，不构成真实医院政策或医疗签署。',
                f'机构：{COMPANY}',f'软件场景：{index+1:03}',f'原生试算记录：{record}',f'封存校验记录：{trial["check"]}',
                f'规则内容摘要：{value["rule_digest"]}',f'原版结论：{trial["before"]["status"]}；候选版结论：{trial["after"]["status"]}。',
                '差异：候选规则调整了虚构的按日数量阈值；既有治疗、费用与原结论保持不变。',
                '软件处理方案：保留原始证据及风险，不以本附件直接解除任何临床或财务阻断。',f'原业务创建时间：{row.creation}']:
                story.append(Paragraph(text,body))
            story.extend([Spacer(1,16),Paragraph('【演示】无真实参保待遇、支付承诺、CA签章或治疗执行事实。',body)])
            SimpleDocTemplate(str(path),pagesize=A4,rightMargin=48,leftMargin=48,topMargin=46,bottomMargin=46,
                title='DEMONSTRATION - Rehab insurance software evidence',author='Rehab software demonstration').build(story)
            path.chmod(0o600)
        previous=getattr(frappe.local,'request',None)
        try:
            frappe.local.request=SimpleNamespace(files={'file':FileStorage(stream=BytesIO(path.read_bytes()),filename=f'【演示】规则试算证据_{index+1:03}.pdf')},path='/api/method/rehab.billing_v11_files.upload')
            result=files.upload(record,str(S.read(record).modified),key(label))
        finally:frappe.local.request=previous
        return self.remember(label,'File',result['file'])

    def exercises(self):
        from rehab import billing_v11_store as S
        def fresh(name):return dict(name=name,expected=str(S.read(name).modified))
        for index in range(60):
            with acting(self.state['users']['officer']):
                code_key=f'workspace-code-{index}'
                label=f'code-draft-{index}'
                if not self.name(label):
                    content=dict(S.value(S.read(self.name(code_key)))['definition']);content.update(title=f'【演示】可编辑编码草稿 {index+1:03}',source_version=DATASET+'-NEXT')
                    result=self.command('insurance.code.save',dict(previous=self.name(code_key),content=content),label)
                    self.remember(label,S.RECORD,result['name'])
                source=self.name(f'workspace-rule-{index}');label=f'rule-draft-{index}'
                if not self.name(label):
                    content=json.loads(json.dumps(S.value(S.read(source))['definition']));content['title']=f'【演示】差异待核对规则 {index+1:03}'
                    next(row for row in content['rules'] if row['key']=='daily_units')['params']['maximum']='10'
                    result=self.command('insurance.rule.save',dict(previous=source,content=content),label)
                    self.remember(label,S.RECORD,result['name'])
                trial=f'difference-trial-{index}'
                if not self.name(trial):
                    result=self.command('insurance.rule.trial',dict(fresh(self.name(label)),checks=[self.name(f'check-current-{index}')]),trial)
                    assert result['content']['rows'][0]['changed'] and not result['content']['rows'][0]['missing']
                    self.remember(trial,S.RECORD,result['name'])
                file=self.evidence(self.name(trial),index)
                plan=f'disposition-{index}'
                if not self.name(plan):
                    result=self.command('insurance.trial.disposition',dict(fresh(self.name(trial)),check=self.name(f'check-current-{index}'),reason=NOTE,
                        plan='【演示】保留原来源及既有风险；本软件附件不解除临床或财务阻断。',file=file,reviewer=self.state['users']['reviewer']),plan)
                    self.remember(plan,S.RECORD,result['name'])
                retirement=f'retirement-{index}'
                if not self.name(retirement):
                    result=self.command('insurance.rule.retire',dict(fresh(source),reason=NOTE,impact='【演示】仅登记待审核申请，当前规则继续有效。',reviewer=self.state['users']['reviewer']),retirement)
                    self.remember(retirement,S.RECORD,result['name'])
            with acting(self.state['users']['reviewer']):
                plan=S.read(self.name(f'disposition-{index}'))
                if plan.status=='PendingReview':self.command('insurance.disposition.review',dict(fresh(plan.name),decision='approve',confirmed=True,reason=NOTE),f'disposition-review-{index}');self.save()
                refresh=f'current-recheck-{index}'
                if not self.name(refresh):
                    result=self.command('insurance.exception.current_check',dict(check=self.name(f'check-baseline-{index}')),refresh)
                    self.remember(refresh,S.RECORD,result['name'])
            if index%10==9:print(json.dumps(dict(stage='native_editable_trials_and_evidence',completed=index+1)),flush=True)
        print(json.dumps(dict(passed=True,phase='exercises',editable_codes=60,editable_rules=60,difference_trials=60,private_trial_pdfs=60,
            independently_reviewed_dispositions=60,pending_retirement_requests=60,current_source_rechecks=60,clinical_or_financial_release=False)),flush=True)

    def reviews(self):
        """Actual private, source-bound review annotations; no risk downgrade."""
        from werkzeug.datastructures import FileStorage
        from rehab import billing_v11_files as files,billing_v11_store as S
        for index in range(60):
            record=self.name(f'check-current-{index}');assert record
            with acting(self.state['users']['reviewer']):
                label=f'exception-evidence-{index}'
                if not self.name(label):
                    path=self.folder/'evidence'/f'{DATASET}-{index+1:03}.pdf'
                    assert path.is_file() and not path.is_symlink()
                    previous=getattr(frappe.local,'request',None)
                    try:
                        frappe.local.request=SimpleNamespace(files={'file':FileStorage(stream=BytesIO(path.read_bytes()),filename=f'【演示】异常复核软件证据_{index+1:03}.pdf')},path='/api/method/rehab.billing_v11_files.upload')
                        result=files.upload(record,str(frappe.db.get_value('Rehab Insurance Check',record,'checked_at')),key(label))
                    finally:frappe.local.request=previous
                    self.remember(label,'File',result['file'])
                label=f'exception-review-{index}'
                if not self.name(label):
                    result=self.command('insurance.exception.review',dict(check=record,conclusion='MaintainBlock',reason=NOTE+' 保留原封存风险，继续核对原始业务；本意见不解除任何阻断。',file=self.name(f'exception-evidence-{index}')),label)
                    assert result['content']['billing_authorized'] is False
                    self.remember(label,S.RECORD,result['name'])
            if index%10==9:print(json.dumps(dict(stage='source_bound_exception_reviews',completed=index+1)),flush=True)
        print(json.dumps(dict(passed=True,phase='reviews',private_source_bound_review_files=60,actual_review_annotations=60,original_risks_preserved=True)),flush=True)

    def encounters(self):
        """Sixty editable visit-scoped native drafts and source-backed trials.

        Deliberately unpublished: the hospital's actual policies are unknown.
        Existing reviewed demo versions and their payment bindings stay intact.
        """
        from rehab import billing_v11_store as S
        for index in range(60):
            with acting(self.state['users']['officer']):
                label=f'encounter-rule-{index}';source=self.name(f'workspace-rule-{index}')
                if not self.name(label):
                    content=json.loads(json.dumps(S.value(S.read(source))['definition']))
                    content['title']=f'【演示】单次就诊限定规则 {index+1:03}'
                    entries=[r['key'] for r in S.value(S.read(source))['policy']['catalog']]
                    common=dict(period='Encounter',time_basis='Service',include_planned=True)
                    content['rules'].extend([
                        dict(key='encounter_units',title='【演示】同次就诊数量条件',kind='max_units',entries=entries,stages=['Schedule','Execution'],severity='Warn',enabled=True,
                            params=dict(common,maximum='1',financial_basis='NotApplicable')),
                        dict(key='encounter_days',title='【演示】同次就诊日期条件',kind='max_days',entries=entries,stages=['Schedule','Execution'],severity='Block',enabled=True,
                            params=dict(common,maximum=10)),
                        dict(key='encounter_combination',title='【演示】同次就诊组合条件',kind='combination',entries=entries,stages=['Schedule','Execution'],severity='Warn',enabled=True,
                            params=dict(common,mode='AnyPair',presence_basis='PerformedServices'))])
                    result=self.command('insurance.rule.save',dict(previous=source,content=content),label)
                    self.remember(label,S.RECORD,result['name'])
                trial=f'encounter-trial-{index}'
                if not self.name(trial):
                    doc=S.read(self.name(label))
                    result=self.command('insurance.rule.trial',dict(name=doc.name,expected=str(doc.modified),checks=[self.name(f'check-current-{index}')]),trial)
                    row=result['content']['rows'][0]
                    assert row['changed'] and not row['missing'] and row['encounter_source_digest']
                    assert next(r for r in row['after']['findings'] if r['rule']=='encounter_units')['observed']=='2'
                    self.remember(trial,S.RECORD,result['name'])
            if index%10==9:print(json.dumps(dict(stage='native_encounter_drafts_and_trials',completed=index+1)),flush=True)
        print(json.dumps(dict(passed=True,phase='encounters',editable_native_rules=60,source_backed_trials=60,
            actual_admission_lineage=True,published_new_policies=0,physical_executions=0,fees=0)),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--site',required=True,choices=['rehab.myyr.top','test_rehab_adminv11_20261106']);parser.add_argument('--apply',action='store_true');parser.add_argument('--phase',choices=['baseline','exercises','reviews','encounters'],default='baseline');args=parser.parse_args()
    if (args.site=='rehab.myyr.top')!=args.apply:raise RuntimeError('正式站须明确使用 --apply')
    frappe.init(args.site);frappe.connect()
    try:
        from rehab.billing_v11_api import BillingRetryError
        for attempt in range(5):
            try:
                frappe.set_user('Administrator');seed=Seed()
                if args.phase=='baseline':seed.provision();seed.foundations();seed.business()
                elif args.phase=='exercises':seed.exercises()
                elif args.phase=='reviews':seed.reviews()
                else:seed.encounters()
                break
            except Exception as error:
                retryable=isinstance(error,(frappe.QueryDeadlockError,frappe.QueryTimeoutError,BillingRetryError)) or str(error)=='当前记录正被其他操作处理，本次操作已回滚，请刷新后重试。'
                if not retryable or attempt==4:raise
                frappe.db.rollback();frappe.clear_messages()
                print(json.dumps(dict(stage='resume_after_transaction_conflict',attempt=attempt+1,phase=args.phase)),flush=True)
                time.sleep(1)
    finally:frappe.db.rollback();frappe.destroy()
