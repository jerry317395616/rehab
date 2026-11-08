"""Date-owned, operational personal-workbench cases; no old task is moved."""
import argparse,fcntl,json,secrets
from contextlib import contextmanager
from pathlib import Path
from uuid import NAMESPACE_URL,uuid5
import frappe
from frappe.utils import nowdate,now_datetime

COMPANY='【演示】康复业务中心';DEPARTMENT='【演示】康复医学科'
NOTE='【演示】虚构身份与自定义教学条目的软件流程演练，不表示实际评估、临床结论、医院CA验签或对外通知。'
ROLE='Rehab Demo Personal Source Reader'
ACTORS={'manager':('沈清源',['Rehab Manager','Rehab Physician']),
        'doctor':('苏明哲',['Rehab Physician']),'receiver':('陆知遥',['Rehab Physician']),
        'reviewer':('孟知行',['Rehab Clinical Reviewer'])}


@contextmanager
def acting(user):
    previous=frappe.session.user;frappe.set_user(user)
    try:yield
    finally:frappe.set_user(previous)


class Seed:
    def __init__(self):
        self.day=nowdate();self.dataset='REHAB_DEMO_PERSONAL_'+self.day.replace('-','')+'_V1'
        self.folder=Path(frappe.get_site_path('private/files/rehab-demo-personal')).absolute()
        assert not self.folder.is_symlink();self.folder.mkdir(mode=0o700,exist_ok=True);self.folder.chmod(0o700)
        self.path=self.folder/(self.dataset+'-state.json');assert not self.path.is_symlink()
        self.state=json.loads(self.path.read_text()) if self.path.exists() else dict(site=frappe.local.site,dataset=self.dataset,day=self.day,objects={},users={})
        assert self.state['site']==frappe.local.site and self.state['day']==self.day and self.state['dataset']==self.dataset
        source=Path('/tmp')/('REHAB_MENU_DATA_20261107_V1-'+frappe.local.site+'.json')
        self.original=json.loads(source.read_text())['objects']

    def token(self,key):return str(uuid5(NAMESPACE_URL,self.dataset+':'+key))
    def name(self,key):return self.state['objects'].get(key)
    def save(self):
        frappe.db.commit();temp=self.path.with_suffix('.tmp');assert not temp.is_symlink()
        temp.write_text(json.dumps(self.state,ensure_ascii=False,indent=2),encoding='utf-8');temp.chmod(0o600);temp.replace(self.path)
    def remember(self,key,name):self.state['objects'][key]=name;self.save();return name

    def provision(self):
        from frappe.permissions import add_permission
        from rehab.assessment_context import INPATIENT_FIELDS,ENCOUNTER_FIELDS
        from rehab.assessment_profile_sources import TEMPLATE_FIELDS
        from rehab.operations_v13_metrics import RUN_FIELDS,TASK_FIELDS
        if not frappe.db.exists('Role',ROLE):frappe.get_doc(dict(doctype='Role',role_name=ROLE,desk_access=1)).insert()
        for dt,fields in [('Patient',{'patient_name','first_name'}),('Company',set()),('Medical Department',set()),
                ('Inpatient Record',INPATIENT_FIELDS),('Patient Encounter',ENCOUNTER_FIELDS),
                ('Patient Assessment Template',TEMPLATE_FIELDS),('Patient Assessment Parameter',set()),
                ('Rehab Treatment Execution',set(RUN_FIELDS)),('Rehab Treatment Task',set(TASK_FIELDS)),('Healthcare Practitioner',set())]:
            for level in {0}|{f.permlevel or 0 for f in frappe.get_meta(dt).fields if f.fieldname in fields}:
                if not frappe.db.exists('Custom DocPerm',dict(parent=dt,role=ROLE,permlevel=level)):add_permission(dt,ROLE,level,'read')
        path=self.folder/(self.dataset+'-credentials.json');assert not path.is_symlink()
        credentials=json.loads(path.read_text()) if path.exists() else {}
        for key,(name,roles) in ACTORS.items():
            user='rehab.demo.personal.'+key+'.'+self.day.replace('-','')+'@example.invalid'
            if not frappe.db.exists('User',user):
                password=secrets.token_urlsafe(32);prior=frappe.flags.in_import
                try:
                    frappe.flags.in_import=True
                    frappe.get_doc(dict(doctype='User',email=user,first_name='【演示】'+name,enabled=1,user_type='System User',send_welcome_email=0,new_password=password,
                        roles=[dict(role=r) for r in [ROLE,*roles]])).insert()
                finally:frappe.flags.in_import=prior
                credentials[key]=dict(user=user,password=password);path.write_text(json.dumps(credentials),encoding='utf-8');path.chmod(0o600)
            else:
                doc=frappe.get_doc('User',user);assert doc.enabled and doc.full_name=='【演示】'+name;doc.add_roles(ROLE,*roles)
            self.state['users'][key]=user
            for dt,value in [('Company',COMPANY),('Medical Department',DEPARTMENT)]:self.permit(user,dt,value)
        self.save()

    def permit(self,user,dt,value):
        if not frappe.db.exists('User Permission',dict(user=user,allow=dt,for_value=value)):
            frappe.get_doc(dict(doctype='User Permission',user=user,allow=dt,for_value=value,apply_to_all_doctypes=1)).insert()

    def sources(self):
        from rehab import patient_episode_api as E
        for i in range(60):
            original=self.original['patient-'+str(i)];patient=original['name'];entry=original['encounter']
            assert frappe.db.get_value('Patient',patient,'patient_name').startswith('【演示】')
            for user in self.state['users'].values():self.permit(user,'Patient',patient)
            if entry.startswith('ip:'):
                doc=frappe.get_doc('Inpatient Record',entry[3:])
                assert doc.patient==patient and doc.company==COMPANY and doc.status=='Admitted'
                assert frappe.db.get_value('Patient',patient,'inpatient_record')==doc.name
                encounter=entry;episode=self.original['patient-'+str(i)+'-episode']['name']
            else:
                original_visit=frappe.get_doc('Patient Encounter',entry[3:]);assert original_visit.patient==patient and original_visit.company==COMPANY
                label='visit-'+str(i)
                if not self.name(label):
                    doc=frappe.get_doc(dict(doctype='Patient Encounter',patient=patient,company=COMPANY,
                        practitioner=original_visit.practitioner,medical_department=DEPARTMENT,
                        appointment_type=original_visit.appointment_type,encounter_date=self.day,encounter_time=str(now_datetime())[11:19],notes=NOTE)).insert()
                    self.remember(label,doc.name)
                encounter='pe:'+self.name(label)
                label='episode-'+str(i)
                if not self.name(label):self.remember(label,E.create_episode(patient,encounter,'【演示】工作台当日软件接诊 '+self.day,self.token(label))['episode']['name'])
                episode=self.name(label)
            dt='Inpatient Record' if encounter.startswith('ip:') else 'Patient Encounter'
            for user in self.state['users'].values():self.permit(user,dt,encounter[3:])
            self.state.setdefault('sources',{})[str(i)]=dict(patient=patient,encounter=encounter,episode=episode)
            self.save()
        for user in self.state['users'].values():frappe.clear_cache(user=user)

    def tasks(self):
        from rehab import assessment_api as A,patient_episode_api as E,workbench_workspace_api as W
        for i in range(60):
            source=self.state['sources'][str(i)];encounter=source['encounter'];patient=source['patient']
            binding=dict(inpatient_record=encounter[3:]) if encounter.startswith('ip:') else dict(patient_encounter=encounter[3:])
            kinds=[('pending','待评分'),('completed','软件已完成'),('transfer','待交接'),('receiver','接收人待办')]
            if i==0:kinds.append(('extra','额外交接验证'))
            for kind,label in kinds:
                key='template-'+kind+'-'+str(i)
                if not self.name(key):
                    title=f'【演示】工作台{label}条目 {i+1:03}（{self.day}）'
                    parameter=frappe.get_doc(dict(doctype='Patient Assessment Parameter',assessment_parameter=title)).insert()
                    doc=frappe.get_doc(dict(doctype='Patient Assessment Template',assessment_name=title,
                        assessment_description=NOTE+' 自定义0至1软件评分，不是标准临床量表。',scale_min=0,scale_max=1,
                        parameters=[dict(assessment_parameter=parameter.name)])).insert()
                    self.remember(key,doc.name)
                label='task-'+kind+'-'+str(i);owner=self.state['users']['receiver' if kind=='receiver' else 'doctor']
                if not self.name(label):
                    with acting(self.state['users']['manager']):
                        r=A.assign_assessments(patient,COMPANY,'Inpatient' if encounter.startswith('ip:') else 'Outpatient',DEPARTMENT,
                            'Initial',self.day,[dict(template=self.name(key),assignee=owner,role='Rehab Physician')],
                            remarks=NOTE+' 独立软件任务，不表示临床上需要反复初评。',request_id=self.token(label),**binding)
                    self.remember(label,r['tasks'][0]['name'])
                task=self.name(label)
                E.add_source(source['episode'],'assessments',task,self.token('link-'+label),NOTE,True)
                with acting(owner):
                    doc=A._read_task(task)
                    if kind=='pending' and doc.status=='Assigned':
                        A.save_assessment(task,[dict(idx=1,answered=False,score=None)],NOTE+' 已打开并暂存，等待评分。',expected_modified=str(doc.modified));self.save()
                    if kind=='completed' and doc.status!='Completed':
                        A.submit_assessment(task,[dict(idx=1,answered=True,score=i%2)],NOTE+' 仅确认软件脚本评分完成，不输出临床结论。',NOTE,
                            expected_modified=str(doc.modified),assessed_at=str(now_datetime()));self.save()
            with acting(self.state['users']['manager']):
                label='review-'+str(i)
                if not self.name(label):
                    from rehab import workflow
                    old=frappe.get_doc('Rehab Order',self.original['patient-'+str(i)+'-order']['name'])
                    value=json.loads(old.prescription_json);value['risk']['assessed_at']=str(now_datetime());value['risk']['precautions']=NOTE
                    doc=frappe.get_doc(dict(doctype='Rehab Order',patient=patient,company=COMPANY,clinical_department=DEPARTMENT,
                        therapy_type=old.therapy_type,clinical_reviewer=self.state['users']['reviewer'],
                        care_setting='Inpatient' if encounter.startswith('ip:') else 'Outpatient',start_date=self.day,
                        end_date=frappe.utils.add_days(self.day,30),sessions_planned=1,frequency='【演示】工作台签收教学',
                        clinical_notes=NOTE,prescription_json=json.dumps(value,ensure_ascii=False),**binding)).insert()
                    workflow.submit_order(doc.name);self.remember(label,doc.name)
                E.add_source(source['episode'],'orders',self.name(label),self.token('link-'+label),NOTE,True);self.save()
                from rehab import workbench_v15_messages as messages
                notice=messages.event(self.token('review-notice-'+str(i)),self.state['users']['reviewer'],'review',self.name(label),COMPANY,DEPARTMENT,'【演示】临床签收待办',self.state['users']['manager'])
                self.remember('review-message-'+str(i),notice.name)
                label='transfer-'+str(i)
                if not self.name(label):
                    doc=A._read_task(self.name('task-transfer-'+str(i)))
                    result=W.command('transfer',self.token(label),dict(name=doc.name,version=str(doc.modified),receiver=self.state['users']['receiver'],reason=NOTE,notify=True,confirmed=True))
                    self.remember(label,result['result']['transfer']['name'])
                label='message-'+str(i)
                if not self.name(label):
                    doc=A._read_task(self.name('task-pending-'+str(i)))
                    result=W.command('nudge',self.token(label),dict(kind='assessment',name=doc.name,version=str(doc.modified),confirmed=True))
                    self.remember(label,result['result']['message']['name'])
            self.save()
            if i%5==4:print(json.dumps(dict(stage='personal_native_cases',completed=i+1)),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--site',required=True,choices=['test_rehab_adminv11_20261106','rehab.myyr.top']);parser.add_argument('--apply',action='store_true');args=parser.parse_args()
    assert (args.site=='rehab.myyr.top')==args.apply
    frappe.init(args.site);assert frappe.conf.db_name==('rehab_20261022' if args.apply else 'test_rehab_adminv11_20261106')
    if not args.apply:assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
    frappe.connect()
    try:
        frappe.set_user('Administrator');seed=Seed();lock=seed.folder/'seed.lock';assert not lock.is_symlink()
        with lock.open('a') as handle:
            lock.chmod(0o600);fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB);seed.provision();seed.sources();seed.tasks()
        print(json.dumps(dict(passed=True,site=args.site,day=seed.day,patients=60,tasks=241,
            completed_assessments=60,pending_review_orders=60,pending_transfers=60,nudges=60,demonstration=True,original_dates_unchanged=True,hospital_ca_connected=False,outbound_messages=False)),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
