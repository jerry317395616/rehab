"""Operational, individually scoped demo visits using the original public APIs.

No clock, signature flag, execution status, receipt or amount is forced. Starting
and ending are separate phases: the software run must actually elapse. Actors,
patients and local receipts explicitly identify this as software demonstration.
"""
import argparse
from contextlib import contextmanager
from datetime import timedelta
import hashlib
import json
import os
from pathlib import Path
import secrets
import time
from uuid import NAMESPACE_URL,uuid5

import frappe
from frappe.utils import add_days,get_datetime,nowdate,now_datetime

DATASET='REHAB_DEMO_BILLING_20261108_V1'
COMPANY='【演示】康复业务中心'
DEPARTMENT='【演示】康复医学科'
NOTE='【演示】虚构患者及独立软件账号的本地闭环演练；无真实医疗行为、医院CA签章、HIS交易或资金收付。'
READER='Rehab Demo Billing Source Reader'
PEOPLE={
 'doctor':('郑知远',['Rehab Manager','Rehab Physician','Rehab Clinical Reviewer','Physician','Healthcare Administrator']),
 'clinical_reviewer':('许清和',['Rehab Physician','Rehab Clinical Reviewer']),
 'clerk':('沈嘉宁',['Rehab Billing Clerk','Rehab Auditor']),
 'supervisor':('唐明川',['Rehab Reconciliation Supervisor','Rehab Auditor']),
 'second_supervisor':('陆静宜',['Rehab Reconciliation Supervisor','Rehab Billing Compensation Reviewer','Rehab Auditor']),
 'refund_reviewer':('宋文昭',['Rehab Refund Reviewer','Rehab Auditor']),
}


def key(value):return str(uuid5(NAMESPACE_URL,DATASET+':'+value))


@contextmanager
def acting(user):
    old=frappe.session.user;frappe.set_user(user)
    try:yield
    finally:frappe.set_user(old)


class Seed:
    def __init__(self,count=60):
        assert frappe.local.site in ('rehab.myyr.top','test_rehab_adminv11_20261106')
        self.count=count
        self.folder=Path(frappe.get_site_path('private','files','rehab-demo-billing')).absolute()
        assert not self.folder.is_symlink();self.folder.mkdir(mode=0o700,exist_ok=True);self.folder.chmod(0o700)
        self.path=self.folder/(DATASET+'-state.json');assert not self.path.is_symlink()
        self.state=json.loads(self.path.read_text()) if self.path.exists() else dict(dataset=DATASET,site=frappe.local.site,date=nowdate(),objects={},users={})
        assert (self.state['dataset'],self.state['site'])==(DATASET,frappe.local.site)
        self.first=self.state['date'];self.last=add_days(self.first,30)
    def save(self):
        frappe.db.commit();temporary=self.path.with_suffix('.tmp');assert not temporary.is_symlink()
        temporary.write_text(json.dumps(self.state,ensure_ascii=False,indent=2),encoding='utf-8');temporary.chmod(0o600);temporary.replace(self.path)
    def name(self,label):
        value=self.state['objects'].get(label)
        if value:assert frappe.db.exists(value['doctype'],value['name']),'Original demo source missing: '+label
        return value['name'] if value else None
    def remember(self,label,dt,name):self.state['objects'][label]=dict(doctype=dt,name=name);self.save();return name
    def insert(self,label,dt,**values):
        if self.name(label):return self.name(label)
        return self.remember(label,dt,frappe.get_doc(dict(doctype=dt,**values)).insert().name)
    def permit(self,user,dt,name):
        with acting('Administrator'):
            if not frappe.db.exists('User Permission',dict(user=user,allow=dt,for_value=name)):
                frappe.get_doc(dict(doctype='User Permission',user=user,allow=dt,for_value=name,apply_to_all_doctypes=1)).insert()
    def account(self,label,name,roles,website=False):
        account='rehab.demo.billing.'+label+'.20261108@example.invalid'
        credentials_path=self.folder/(DATASET+'-credentials.json');assert not credentials_path.is_symlink()
        credentials=json.loads(credentials_path.read_text()) if credentials_path.exists() else {}
        with acting('Administrator'):
            if not frappe.db.exists('User',account):
                password=secrets.token_urlsafe(32)
                # This offline, administrator-run master import uses Frappe's
                # own bulk-import context only for the dedicated .invalid User.
                # It never applies to a clinical/financial command or proof.
                importing=frappe.flags.in_import
                try:
                    frappe.flags.in_import=True
                    frappe.get_doc(dict(doctype='User',email=account,first_name='【演示】'+name,enabled=1,user_type='Website User' if website else 'System User',
                        send_welcome_email=0,new_password=password,roles=[dict(role=r) for r in roles])).insert()
                finally:frappe.flags.in_import=importing
                credentials[label]=dict(user=account,password=password)
                credentials_path.write_text(json.dumps(credentials),encoding='utf-8');credentials_path.chmod(0o600)
            else:
                doc=frappe.get_doc('User',account);assert doc.enabled and doc.full_name=='【演示】'+name
                assert doc.user_type==('Website User' if website else 'System User')
                doc.add_roles(*roles)
        self.state['users'][label]=account;self.save();return account
    def provision(self):
        from frappe.permissions import add_permission
        with acting('Administrator'):
            if not frappe.db.exists('Role',READER):frappe.get_doc(dict(doctype='Role',role_name=READER,desk_access=1)).insert()
            sources=['Company','Medical Department','Patient','Inpatient Record','Patient Encounter','Healthcare Practitioner',
                'Therapy Type','Item','UOM','Currency','Rehab Order','Rehab Treatment Task','Therapy Plan','Therapy Session',
                'Rehab Staff Shift','Rehab Resource','Rehab Patient Access','Rehab Patient Episode','Rehab Patient Episode Link',
                'Sales Invoice','Sales Invoice Item','Rehab Clinical Record','Rehab Nursing Task','Rehab Treatment Check','Rehab Treatment Execution','Rehab Execution Observation']
            for dt in sources:
                if not frappe.db.exists('DocType',dt):continue
                for level in {0}|{f.permlevel or 0 for f in frappe.get_meta(dt).fields}:
                    if not frappe.db.exists('Custom DocPerm',dict(parent=dt,role=READER,permlevel=level)):add_permission(dt,READER,level,'read')
        for label,(name,roles) in PEOPLE.items():
            account=self.account(label,name,[READER,*roles]);self.permit(account,'Company',COMPANY);self.permit(account,'Medical Department',DEPARTMENT)
        with acting('Administrator'):
            exporter='Rehab Demo Billing Report Exporter'
            if not frappe.db.exists('Role',exporter):frappe.get_doc(dict(doctype='Role',role_name=exporter,desk_access=1)).insert()
            if not frappe.db.exists('Custom DocPerm',dict(parent='Patient',role=exporter,permlevel=0)):add_permission('Patient',exporter,0,'read')
            permission=frappe.get_doc('Custom DocPerm',frappe.db.get_value('Custom DocPerm',dict(parent='Patient',role=exporter,permlevel=0),'name'))
            if not permission.get('export'):permission.set('export',1);permission.save()
            for label in ('supervisor','second_supervisor'):frappe.get_doc('User',self.state['users'][label]).add_roles(exporter)
        with acting('Administrator'):
            person=self.insert('doctor-person','Healthcare Practitioner',first_name='【演示】郑知远',user_id=self.state['users']['doctor'],department=DEPARTMENT,status='Active')
        for account in self.state['users'].values():self.permit(account,'Healthcare Practitioner',person)
        self.save()
    def registry(self):
        from rehab.demo_adapter_scope import root,SCHEMA,configuration
        folder=root();assert not folder.is_symlink();folder.mkdir(mode=0o700,exist_ok=True);folder.chmod(0o700)
        path=folder/'config.json';assert not path.is_symlink()
        previous=configuration(COMPANY) if path.exists() else None
        value=dict(schema=SCHEMA,site=frappe.local.site,company=COMPANY,software_only=True,enabled=True,
            patients=sorted(set((previous or {}).get('patients',[]))|{self.name(f'patient-{i}') for i in range(self.count)}),
            actors=sorted(set((previous or {}).get('actors',[]))|set(self.state['users'].values())))
        assert None not in value['patients']
        temporary=folder/'config.tmp';assert not temporary.is_symlink()
        temporary.write_text(json.dumps(value,ensure_ascii=False),encoding='utf-8');temporary.chmod(0o600);temporary.replace(path)
    def foundations(self):
        self.provision()
        with acting('Administrator'):
            if not frappe.db.exists('UOM','分钟'):frappe.get_doc(dict(doctype='UOM',uom_name='分钟',must_be_whole_number=0)).insert()
        for i in range(self.count):
            suffix=f'{i+1:03}'
            therapist=self.account('therapist-'+suffix,'软件治疗师 '+suffix,[READER,'Rehab Therapist','Physician'])
            portal=self.account('patient-'+suffix,'闭环患者 '+suffix,['Rehab Patient Portal'],True)
            with acting('Administrator'):
                group=frappe.db.get_value('Item Group',{'is_group':0},'name');code='DEMO-BILL-SANDBOXMIN-'+suffix
                therapy=self.insert(f'therapy-{i}','Therapy Type',therapy_type='【演示】闭环计时训练 '+suffix,item_code=code,item_name='【演示】闭环计时训练 '+suffix,
                    item_group=group,is_billable=1,disabled=0,default_duration=120,rate=0,description=NOTE)
                item=frappe.get_doc('Item',frappe.db.get_value('Therapy Type',therapy,'item'))
                assert item.name==code and not item.is_stock_item
                if item.stock_uom!='分钟':item.stock_uom='分钟';item.save()
                patient=self.insert(f'patient-{i}','Patient',first_name='【演示】闭环患者 '+suffix,sex='Male' if i%2 else 'Female',user_id=portal,invite_user=0)
                admission=self.insert(f'admission-{i}','Inpatient Record',patient=patient,company=COMPANY,medical_department=DEPARTMENT,status='Admitted',
                    scheduled_date=self.first,admitted_datetime=self.first+' 00:00:00')
                if frappe.db.get_value('Patient',patient,'inpatient_record')!=admission:frappe.db.set_value('Patient',patient,'inpatient_record',admission)
                practitioner=self.insert(f'practitioner-{i}','Healthcare Practitioner',first_name='【演示】软件治疗师 '+suffix,user_id=therapist,department=DEPARTMENT,status='Active')
            readers=[v for k,v in self.state['users'].items() if not k.startswith(('therapist-','patient-'))]+[therapist]
            price=json.loads(Path('/tmp/REHAB_DEMO_PRICE_20261108_V1-'+frappe.local.site+'.json').read_text())['users']
            for account in set(readers):
                for dt,name in [('Company',COMPANY),('Medical Department',DEPARTMENT),('Patient',patient),('Therapy Type',therapy),('Item',item.name),('Healthcare Practitioner',practitioner)]:self.permit(account,dt,name)
            for account in price.values():
                for dt,name in [('Therapy Type',therapy),('Item',item.name)]:self.permit(account,dt,name)
            with acting(self.state['users']['doctor']):
                self.insert(f'room-{i}','Rehab Resource',resource_name='【演示】软件执行区 '+suffix,resource_type='Room',company=COMPANY,department=DEPARTMENT,enabled=1)
            self.save()
            if i%10==9:print(json.dumps(dict(stage='foundations',completed=i+1)),flush=True)
        self.registry();self.save()
    def command(self,action,data,label):
        from rehab import billing_v11_api as A
        assert data.get('company',COMPANY)==COMPANY
        request=key(label);values=dict(data,company=COMPANY)
        for attempt in range(10):
            try:return A.command(action,request,values)
            except A.BillingRetryError:
                # The server explicitly rolled the whole command back. Query
                # its durable receipt and retry only the original UUID/content.
                frappe.db.rollback();receipt=A.receipt(request)
                if receipt.get('found'):return receipt
                print(json.dumps(dict(stage='native_transaction_retry',action=action,attempt=attempt+1)),flush=True);time.sleep(1)
        raise RuntimeError('Native financial transaction remains busy; resume the same demo phase.')
    def prices(self):
        from frappe.installer import update_site_config
        from rehab import demo_catalog as DC,billing_v11_catalog as C,billing_v11_store as S
        from rehab.billing_v11_catalog_rules import catalogue_row
        price=json.loads(Path('/tmp/REHAB_DEMO_PRICE_20261108_V1-'+frappe.local.site+'.json').read_text())['users']
        folder=Path(frappe.get_site_path('private','files','rehab-demo-catalog')).absolute();path=folder/(DATASET+'.json')
        assert not folder.is_symlink() and not path.is_symlink()
        if not path.exists():
            pack=dict(schema='rehab-demo-catalog-v1',company=COMPANY,version=DATASET,batches=[])
            for i in range(self.count):
                therapy=self.name(f'therapy-{i}');item=frappe.db.get_value('Therapy Type',therapy,'item')
                row=catalogue_row(dict(code=item,label=therapy,native_item=item,uom='分钟',currency=frappe.db.get_value('Company',COMPANY,'default_currency'),source_version=DATASET,
                    rate='0.42',amount_precision=2,rounding='HALF_UP',effective_from=self.first+' 00:00:00',effective_to='',disabled=False))
                pack['batches'].append(dict(key='Minute-'+str(i+1),row=row))
            DC.validate_pack(pack);path.write_text(json.dumps(pack,ensure_ascii=False,sort_keys=True),encoding='utf-8');path.chmod(0o600)
        pack=DC.validate_pack(json.loads(path.read_text()))
        assert len(pack['batches'])==self.count
        existing=DC.settings(COMPANY)
        if existing and existing['filename']!=path.name:
            previous=DC.load(COMPANY)
            assert previous['version']=='REHAB_DEMO_PRICE_20261108_V1','Unrecognized existing demo price source'
        config=dict(enabled=True,company=COMPANY,filename=path.name,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        update_site_config(DC.KEY,config);frappe.local.conf[DC.KEY]=config;self.save()
        with acting(price['editor']):
            for n in range(self.count+1):
                preview=self.command('catalog.import_preview',{},f'price-preview-{n}')
                if preview.get('no_changes'):break
                doc=S.read(preview['name'])
                if doc.status!='Completed':
                    result=self.command('catalog.import_confirm',dict(name=doc.name,expected_modified=str(doc.modified),confirmed=True),f'price-import-{n}')
                    assert result['status']=='Completed';self.save()
                if n%10==9:print(json.dumps(dict(stage='minute_catalog_imports',completed=n+1)),flush=True)
            else:raise AssertionError('Demo source did not finish')
            for i in range(self.count):
                label=f'mapping-{i}';name=self.name(label)
                if not name:
                    item=frappe.db.get_value('Therapy Type',self.name(f'therapy-{i}'),'item')
                    matches=[d for d in C.internal_docs(COMPANY,['CatalogItem']) if S.value(d)['row']['code']==item]
                    assert len(matches)==1
                    result=self.command('catalog.mapping_save',dict(category='Rehab',therapy_type=self.name(f'therapy-{i}'),catalog_record=matches[0].name,
                        source_unit='分钟',units_per_charge='1',department='',valid_from=str(now_datetime()+timedelta(minutes=3)),valid_to='',reason=NOTE+' 按实际整分钟计量，余秒不计费。'),label)
                    name=self.remember(label,S.RECORD,result['name'])
                doc=S.read(name)
                if doc.status=='Pending Review' and get_datetime(S.value(doc)['valid_from'])<now_datetime():
                    with acting(price['reviewer']):self.command('catalog.mapping_review',dict(name=name,expected_modified=str(doc.modified),decision='return',confirmed=True,reason=NOTE+' 生效时点已过，退回重新设定将来时间。'),label+'-return-'+str(doc.modified))
                    self.save();doc=S.read(name)
                if doc.status in ('Draft','Returned') and get_datetime(S.value(doc)['valid_from'])<now_datetime()+timedelta(minutes=1):
                    body=dict(S.value(doc),name=name,expected_modified=str(doc.modified),valid_from=str(now_datetime()+timedelta(minutes=3)))
                    self.command('catalog.mapping_save',body,label+'-reschedule-'+str(doc.modified));self.save();doc=S.read(name)
                if doc.status in ('Draft','Returned'):self.command('catalog.mapping_submit',dict(name=name,expected_modified=str(doc.modified),reviewer=price['reviewer']),label+'-submit-'+str(doc.modified));self.save()
                doc=S.read(name)
                if doc.status=='Pending Review':
                    with acting(price['reviewer']):self.command('catalog.mapping_review',dict(name=name,expected_modified=str(doc.modified),decision='approve',confirmed=True,reason=NOTE+' 独立核对软件样本单位及原价来源。'),label+'-review-'+str(doc.modified))
                    self.save()
                assert S.read(name).status=='Published'
                if i%10==9:print(json.dumps(dict(stage='published_minute_mappings',completed=i+1)),flush=True)
    def orders(self):
        from rehab import workflow,api,patient_episode_api as E,patient_portal_api as P,consent_api as C
        from rehab.patient_portal_rules import canonical
        self.provision()
        doctor=self.state['users']['doctor']
        with acting(doctor):
            if not self.name('template'):
                existing=frappe.db.get_value('Rehab Consent Template',dict(company=COMPANY,family=DATASET,version=1),'name')
                if existing:
                    original=frappe.get_doc('Rehab Consent Template',existing)
                    assert original.created_by==doctor and original.title=='【演示】本地闭环执行确认'
                    self.remember('template','Rehab Consent Template',existing)
                else:
                    result=C.create_template(COMPANY,DATASET,1,dict(title='【演示】本地闭环执行确认',purpose='TreatmentSigning',body=NOTE+' 各专用软件身份分别确认原执行内容，不是自然人的医院电子签名。',parties=['Patient','Therapist']))
                    self.remember('template','Rehab Consent Template',result['template']['name'])
            doc=frappe.get_doc('Rehab Consent Template',self.name('template'))
            if doc.status=='Draft':C.submit_template(doc.name,doc.content_digest,self.state['users']['clinical_reviewer']);self.save();doc.reload()
            if doc.status=='In Review':
                with acting(self.state['users']['clinical_reviewer']):C.review_template(doc.name,doc.content_digest,'Publish',NOTE)
                self.save()
            assert frappe.db.get_value('Rehab Consent Template',doc.name,'status')=='Published'
            for i in range(self.count):
                patient=self.name(f'patient-{i}');admission=self.name(f'admission-{i}');encounter='ip:'+admission
                label=f'order-{i}';name=self.name(label)
                if not name:
                    prescription=dict(schema='rehab-prescription-v1',duration_min=1,duration_max=120,period_kind='Calendar',period_days=1,period_limit=2,gap_minutes=0,weekdays=list(range(7)),equipment='Optional',
                        risk=dict(disposition='Clear',assessed_at=str(now_datetime()),checks=[dict(key='software_only',label='【演示】软件场景核对',result='Clear',finding=NOTE)],precautions=NOTE))
                    name=self.insert(label,'Rehab Order',patient=patient,company=COMPANY,care_setting='Inpatient',inpatient_record=admission,therapy_type=self.name(f'therapy-{i}'),
                        clinical_department=DEPARTMENT,clinical_reviewer=doctor,sessions_planned=2,start_date=self.first,end_date=self.last,frequency='【演示】按分钟的软件闭环',clinical_notes=NOTE,prescription_json=canonical(prescription))
                doc=frappe.get_doc('Rehab Order',name)
                if doc.status=='Draft':workflow.submit_order(name);self.save();doc.reload()
                if doc.status=='Pending Review':workflow.review_order(name,'accept',NOTE);self.save();doc.reload()
                if doc.status=='Awaiting Signature':api.request_signature(name);self.save();doc.reload()
                assert doc.status=='Authorized'
                label=f'plan-{i}'
                if not self.name(label):self.insert(label,'Therapy Plan',patient=patient,company=COMPANY,rehab_order=name,start_date=self.first,practitioner=self.name('doctor-person'),therapy_plan_details=[dict(therapy_type=self.name(f'therapy-{i}'),no_of_sessions=2)])
                plan=frappe.get_doc('Therapy Plan',self.name(label))
                if frappe.get_meta('Therapy Plan').is_submittable and plan.docstatus==0:plan.submit();self.save()
                if not self.name(f'episode-{i}'):
                    result=E.create_episode(patient,encounter,f'【演示】闭环软件疗程 {i+1:03}',key(f'episode-{i}'))
                    self.remember(f'episode-{i}','Rehab Patient Episode',result['episode']['name'])
                if not self.name(f'order-link-{i}'):
                    result=E.add_source(self.name(f'episode-{i}'),'orders',name,key(f'order-link-{i}'),NOTE,True)
                    self.remember(f'order-link-{i}','Rehab Patient Episode Link',result['link']['name'])
                if not self.name(f'access-{i}'):
                    result=P.create_access(patient,COMPANY,self.state['users'][f'patient-{i+1:03}'],doctor,add_days(nowdate(),60),NOTE,key(f'access-{i}'),True)
                    self.remember(f'access-{i}','Rehab Patient Access',result['access']['name'])
                access=frappe.get_doc('Rehab Patient Access',self.name(f'access-{i}'))
                if access.status=='Pending Consent':
                    with acting(access.portal_user):P.accept_consent(access.name,access.consent_digest,True)
                    self.save()
                if i%10==9:print(json.dumps(dict(stage='authorized_orders_plans_episodes',completed=i+1)),flush=True)
    def start(self):
        from rehab import scheduling_api as S,onsite_api as O,execution_api as E
        doctor=self.state['users']['doctor']
        for i in range(self.count):
            therapist=self.state['users'][f'therapist-{i+1:03}'];episode=self.name(f'episode-{i}')
            with acting(doctor):
                if not self.name(f'shift-{i}'):
                    now=now_datetime().replace(second=0,microsecond=0)
                    self.insert(f'shift-{i}','Rehab Staff Shift',therapist=therapist,company=COMPANY,department=DEPARTMENT,therapy_type=self.name(f'therapy-{i}'),
                        starts_at=now-timedelta(minutes=30),ends_at=now+timedelta(hours=4),credential_reference=NOTE+' 仅软件演练身份范围登记。',enabled=1)
                if not self.name(f'task-{i}'):
                    begin=now_datetime().replace(second=0,microsecond=0)
                    result=S.schedule(self.name(f'order-{i}'),therapist,str(begin),str(begin+timedelta(minutes=120)),self.name(f'room-{i}'),notes=NOTE,risk_acknowledged=1,request_id=key(f'task-{i}'))
                    self.remember(f'task-{i}','Rehab Treatment Task',result['task']['name'])
            with acting(therapist):
                task=frappe.get_doc('Rehab Treatment Task',self.name(f'task-{i}'))
                if task.status=='Scheduled':S.change_task(task.name,'accept',str(task.modified));self.save();task.reload()
                run=frappe.db.get_value('Rehab Treatment Execution',{'treatment_task':task.name},'name')
                if not run:
                    identity=O.verify_identity(task.name,episode,str(task.modified),'Manual',key(f'identity-{i}'),patient_id=task.patient,patient_name=frappe.db.get_value('Patient',task.patient,'patient_name'),
                        encounter='ip:'+self.name(f'admission-{i}'),task_id=task.name,episode_id=episode,face_confirmed=1,note=NOTE+' 核对专用演示身份，非真实面诊。')
                    state=O.get_state(task.name,episode)
                    assert state['clinical_ready'],state['reason']
                    risk=O.confirm_risk(task.name,episode,str(task.modified),identity['check']['name'],[r['key'] for r in state['risk']['checks']],True,key(f'risk-{i}'))
                    result=E.start(task.name,episode,str(task.modified),identity['check']['name'],risk['check']['name'],NOTE+' 软件执行区',True,key(f'start-{i}'))
                    run=result['execution']['name']
                self.remember(f'run-{i}','Rehab Treatment Execution',run)
            if i%10==9:print(json.dumps(dict(stage='actual_software_runs_started',completed=i+1)),flush=True)
    def end(self):
        from rehab import treatment_v9_execution as T,consent_api as C,execution_document_api as D
        from rehab.consent_patient_api import capture_signature as patient_capture
        for i in range(self.count):
            actor=self.state['users'][f'therapist-{i+1:03}']
            with acting(actor):
                run=frappe.get_doc('Rehab Treatment Execution',self.name(f'run-{i}'));task=frappe.get_doc('Rehab Treatment Task',self.name(f'task-{i}'))
                if run.status=='Running':
                    elapsed=(now_datetime()-get_datetime(run.actual_start)).total_seconds();assert 120<=elapsed<7100,'Wait for actual two-minute software execution, without altering the clock.'
                    T.command('execution_finish',dict(name=task.name,episode=run.episode,expected_modified=str(run.modified),amount=str(int(elapsed//60)),unit='分钟',
                        result=NOTE+' 已按实际经过的整分钟记录软件执行量，余秒不计费。',reaction=NOTE+' 虚构场景未登记不适。',time_mode='Now'),key(f'finish-{i}'));self.save();run.reload()
                assert run.status=='Ended'
                if not self.name(f'consent-{i}'):
                    result=C.issue(self.name('template'),'Rehab Treatment Execution',run.name,self.name(f'access-{i}'),{'Therapist':actor},key(f'consent-{i}'))
                    self.remember(f'consent-{i}','Rehab Consent Case',result['case']['name'])
                case=frappe.get_doc('Rehab Consent Case',self.name(f'consent-{i}'));snapshot=json.loads(case.snapshot_json)
                for party in ('Therapist','Patient'):
                    who=snapshot['participants'][party]
                    value=dict(decision='Confirm',method='Typed',typed_name=who['name'],strokes=[],reason=NOTE,confirmed=True)
                    with acting(who['user']):
                        if party=='Patient':patient_capture(case.name,case.snapshot_digest,value)
                        else:C.capture_signature(case.name,case.snapshot_digest,value)
                    self.save()
                state=D.get_state(task.name);assert state['can_result'] and state['document']['verification']['scope']=='Demonstration',state
                task.reload();result=D.register_native(task.name,str(task.modified),self.name(f'plan-{i}'),True)
                assert result['status']=='Completed';self.remember(f'session-{i}','Therapy Session',result['therapy_session'])
            if i%10==9:print(json.dumps(dict(stage='signed_native_sessions_completed',completed=i+1)),flush=True)
    def fees(self):
        from rehab import billing_v11_billing as B,billing_v11_store as S
        if frappe.local.site=='test_rehab_adminv11_20261106':
            from frappe.installer import update_site_config
            queue='rehab-demo-sandbox-qa'
            assert not frappe.conf.get('rehab_demo_billing_queue') or frappe.conf.rehab_demo_billing_queue==queue
            update_site_config('rehab_demo_billing_queue',queue);frappe.local.conf.rehab_demo_billing_queue=queue
        with acting(self.state['users']['clerk']):
            for i in range(self.count):
                label=f'fee-{i}';name=self.name(label)
                if not name:
                    task=self.name(f'task-{i}');fresh=B.check(task,strict=True)
                    result=self.command('billing.prepare',dict(task=task,expected_digest=fresh['expected_digest'],confirmed=True),label)
                    name=self.remember(label,S.RECORD,result['name'])
                doc=S.read(name)
                if doc.status=='Prepared':
                    result=self.command('billing.send',dict(name=name,expected_modified=str(doc.modified),expected_digest=S.value(doc)['expected_digest'],confirmed=True),label+'-send')
                    assert result['status'] in ('Prepared','Pending Receipt');self.save()
                assert S.read(name).status in ('Pending Receipt','Posted'),S.read(name).status
                if i%10==9:print(json.dumps(dict(stage='native_charge_outbox_registered',completed=i+1)),flush=True)
    def recover_fee(self):
        """Original unknown receipt lookup, then independently reviewed correction.

        Never resends the attempted request or force-sets its terminal state.
        """
        from rehab import billing_v11_store as S,billing_v11_billing as B
        self.provision()
        for i in range(self.count):
            with acting(self.state['users']['clerk']):
                fee=S.read(self.name(f'fee-{i}'))
                if fee.status in ('Unknown','Pending Receipt'):self.command('billing.query',dict(name=fee.name),f'fee-query-original-{i}');self.save();fee=S.read(fee.name)
                if fee.status in ('Not Posted','Failed') and not self.name(f'correction-{i}'):
                    fresh=B.check(self.name(f'task-{i}'),strict=True)
                    result=self.command('billing.correct',dict(name=fee.name,expected_modified=str(fee.modified),mapping=fresh['mapping']['mapping'],
                        reviewer=self.state['users']['second_supervisor'],confirmed=True,reason=NOTE+' 原沙盒账本确认原请求没有入账；独立审核后创建后续补偿请求，原失败历史保留。'),f'correction-{i}')
                    self.remember(f'correction-{i}',S.RECORD,result['name'])
            if self.name(f'correction-{i}'):
                with acting(self.state['users']['second_supervisor']):
                    doc=S.read(self.name(f'correction-{i}'))
                    if doc.status=='Pending Review':
                        self.command('billing.correction_review',dict(name=doc.name,expected_modified=str(doc.modified),decision='Approve',confirmed=True,reason=NOTE+' 已独立核对原未入账凭据及当前收费映射，允许一次后续沙盒补偿请求。'),f'correction-approve-{i}');self.save()
    def recover_outbox(self):
        """Paused QA scheduler: queue only original never-attempted requests."""
        from rehab import billing_v11_store as S,billing_v11_provider as H
        for i in range(self.count):
            for label in (f'fee-{i}',f'refund-{i}'):
                if not self.name(label):continue
                with acting(self.state['users']['clerk']):
                    doc=S.read(self.name(label));request=S.value(doc).get('request_name')
                    if not request:continue
                    req=S.read(request);body=S.value(req)
                if req.status!='Prepared':continue
                with acting(req.author):
                    req=S.read(req.name,True);doc=S.read(doc.name,True)
                    if req.status!='Prepared':continue
                    assert req.source_name==doc.name and body['actor']==req.author
                    assert not frappe.db.exists(S.EVENT,{'record':req.name,'action':'Dispatch Started'})
                    frappe.enqueue('rehab.billing_v11_provider.dispatch',request_name=req.name,actor=req.author,queue=H.queue_name(COMPANY),enqueue_after_commit=True,
                        job_id='rehab-bill-'+req.name+'-demo-recovery',deduplicate=True)
                    self.save();print(json.dumps(dict(stage='original_unattempted_outbox_requeued',kind=doc.kind,index=i)),flush=True)
    def refunds(self):
        from rehab import billing_v11_store as S
        for i in range(self.count):
            with acting(self.state['users']['clerk']):
                fee=S.read(self.name(f'fee-{i}'));assert fee.status=='Posted','Original native worker receipt must be Posted first'
                assert S.value(fee)['result']['scope']=='Demonstration'
                label=f'refund-{i}';name=self.name(label)
                if not name:
                    result=self.command('refund.save',dict(fee=fee.name,quantity='1',reviewer=self.state['users']['refund_reviewer'],reason=NOTE+' 按一整分钟演练原流水部分冲正，保留其余软件计费量。'),label)
                    name=self.remember(label,S.RECORD,result['name'])
                doc=S.read(name)
                if doc.status=='Draft':self.command('refund.submit',dict(name=name,expected_modified=str(doc.modified),confirmed=True),label+'-submit');self.save()
            with acting(self.state['users']['refund_reviewer']):
                doc=S.read(name)
                if doc.status=='Pending Review':
                    result=self.command('refund.review',dict(name=name,expected_modified=str(doc.modified),decision='Approve',confirmed=True,reason=NOTE+' 独立核对原签名沙盒回执、数量及可退余额。'),label+'-review');self.save()
                    assert result['status'] in ('Prepared','Pending Receipt')
                assert S.read(name).status in ('Pending Receipt','Reversed'),S.read(name).status
            if i%10==9:print(json.dumps(dict(stage='independently_approved_partial_refund_outbox',completed=i+1)),flush=True)
    def investigations(self):
        from rehab import billing_v11_store as S,billing_v11_reconciliation as R
        for i in range(self.count):
            with acting(self.state['users']['clerk']):
                fee=S.read(self.name(f'fee-{i}'));refund=S.read(self.name(f'refund-{i}'))
                assert fee.status=='Posted' and refund.status=='Reversed'
                label=f'difference-{i}';name=self.name(label)
                if not name:
                    result=self.command('difference.manual',dict(name=fee.name,expected_modified=str(fee.modified),responsible=self.state['users']['clerk'],confirmed=True,
                        reason=NOTE+' 主动核对本次软件原收费与部分冲正的一致性；不宣称医院账单存在差错。'),label)
                    name=self.remember(label,S.RECORD,result['name'])
                doc=S.read(name)
                if doc.status!='Closed' and not self.name(f'difference-review-{i}'):
                    requests=[S.value(d)['request_name'] for d in (fee,refund)]
                    receipts=[S.read(n).name for n in frappe.get_all(S.RECORD,filters={'kind':'FeeReceipt','source_name':['in',requests]},pluck='name')]
                    assert receipts
                    result=self.command('difference.conclude',dict(name=name,expected_modified=str(doc.modified),conclusion='Resolved',evidence=[dict(doctype=S.RECORD,name=n) for n in receipts],
                        reviewer=self.state['users']['supervisor'],confirmed=True,reason=NOTE+' 已逐项核对原沙盒收费回执与部分冲正回执，来源、数量、金额及原请求一致。'),f'difference-review-{i}')
                    self.remember(f'difference-review-{i}',S.RECORD,result['name'])
            with acting(self.state['users']['supervisor']):
                review=S.read(self.name(f'difference-review-{i}'))
                if review.status=='Pending Review':
                    self.command('difference.review',dict(name=review.name,expected_modified=str(review.modified),decision='Approve',confirmed=True,reason=NOTE+' 已独立复核原始加密沙盒回执及部分冲正证据。'),f'difference-review-approve-{i}');self.save()
                assert S.read(name).status=='Closed'
            if i%10==9:print(json.dumps(dict(stage='independently_reviewed_manual_investigations',completed=i+1)),flush=True)
    def reports(self):
        from rehab import billing_v11_store as S,billing_v11_reconciliation as R
        for i in range(self.count):
            label=f'reconciliation-{i}'
            with acting(self.state['users']['supervisor']):
                if not self.name(label):
                    fee=S.read(self.name(f'fee-{i}'));refund=S.read(self.name(f'refund-{i}'));assert fee.status=='Posted' and refund.status=='Reversed'
                    dates=[str(S.value(d)['result']['occurred_at'])[:10] for d in (fee,refund)]
                    params=dict(company=COMPANY,department=DEPARTMENT,scope_fee=fee.name,starts_on=min(dates),ends_on=max(dates),basis='Posting Date',statement='DEMO-LOCAL-LEDGER')
                    preview=R.statement(params);assert preview['status']=='Ready' and not preview['comparison']['differences'] and preview['comparison']['local_count']==2,preview
                    result=self.command('reconciliation.start',dict(params,expected_digest=preview['expected_digest'],reason=NOTE+' 仅核对此演示患者同次就诊的收费及部分冲正，范围不为空。',confirmed=True),label)
                    self.remember(label,S.RECORD,result['name'])
            with acting(self.state['users']['second_supervisor']):
                if not self.name(f'report-{i}'):
                    doc=S.read(self.name(label));result=self.command('reconciliation.close',dict(name=doc.name,expected_modified=str(doc.modified),reason=NOTE+' 另一位主管独立核对非空原流水、加密账单、人工核查及部分退费证据。',confirmed=True),f'report-{i}')
                    self.remember(f'report-{i}',S.RECORD,result['name'])
                assert S.read(self.name(f'report-{i}')).status=='Completed'
                batch=S.read(self.name(label))
                if batch.status!='Closed':
                    self.command('reconciliation.close',dict(name=batch.name,expected_modified=str(batch.modified),reason=NOTE+' 重新独立核对原报告与当前非空流水，确认批次已完成。',confirmed=True),f'confirm-existing-batch-{i}');self.save()
                assert S.read(batch.name).status=='Closed'
            with acting(self.state['users']['clerk']):
                if not self.name(f'editable-refund-{i}'):
                    result=self.command('refund.save',dict(fee=self.name(f'fee-{i}'),quantity='1',reviewer=self.state['users']['refund_reviewer'],reason=NOTE+' 供页面编辑、校验及提交测试的未提交草稿，不产生第二笔冲正。'),f'editable-refund-{i}')
                    self.remember(f'editable-refund-{i}',S.RECORD,result['name'])
            if i%10==9:print(json.dumps(dict(stage='nonempty_visit_scoped_reconciliations_reports_and_editable_refunds',completed=i+1)),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--site',required=True,choices=['test_rehab_adminv11_20261106','rehab.myyr.top'])
    p.add_argument('--phase',required=True,choices=['foundations','prices','orders','start','end','fees','recover_fee','recover_outbox','refunds','investigations','reports']);p.add_argument('--count',type=int,default=60);p.add_argument('--apply',action='store_true');args=p.parse_args()
    if not 1<=args.count<=60:raise ValueError('Count must be 1..60')
    if (args.site=='rehab.myyr.top')!=args.apply:raise RuntimeError('Formal site requires explicit --apply')
    frappe.init(args.site);frappe.connect()
    try:
        import fcntl
        frappe.set_user('Administrator');seed=Seed(args.count)
        lock=seed.folder/'seed.lock';assert not lock.is_symlink()
        with lock.open('a') as stream:
            lock.chmod(0o600);fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
            # Re-read after acquiring the single phase lock; concurrent phases
            # must never replace each other's idempotency registry.
            seed=Seed(args.count);getattr(seed,args.phase)()
            print(json.dumps(dict(passed=True,site=args.site,phase=args.phase,count=args.count,demonstration=True,hospital_CA=False,real_HIS=False),ensure_ascii=False),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
