"""Persist operational virtual follow-up cases inside the existing demo company.

Only already discharged, individually checked demonstration patients are used.
All contacts and answers are explicit software fiction, with no actual patient
contact, outbound message, clinical conclusion or hospital CA verification.
"""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import secrets
from uuid import NAMESPACE_URL,uuid5

import frappe
from frappe.utils import get_datetime,nowdate,now_datetime
from rehab.followup_rules import RECORD_FIELDS

DATASET='REHAB_DEMO_FOLLOWUP_WORKSPACE_20261108_V1'
COMPANY='【演示】康复业务中心'
NOTE='【演示】虚构患者的软件流程演练，无真实患者联系、医疗结论、短信发送或医院CA签章。'
ROLE='Rehab Demo Followup Source Reader'
ACTORS={'doctor':('陈明远','Rehab Physician'),'reviewer':('周清和','Rehab Clinical Reviewer'),
        'nurse':('林静宜','Rehab Nurse'),'second_nurse':('许安宁','Rehab Nurse'),'manager':('顾文博','Rehab Manager')}


@contextmanager
def acting(user):
    before=frappe.session.user;frappe.set_user(user)
    try:yield
    finally:frappe.set_user(before)


class Seed:
    def __init__(self):
        self.folder=Path(frappe.get_site_path('private/files/rehab-demo-followup-workspace')).absolute()
        assert not self.folder.is_symlink();self.folder.mkdir(mode=0o700,exist_ok=True);self.folder.chmod(0o700)
        self.path=self.folder/(DATASET+'-state.json')
        assert not self.path.is_symlink()
        self.state=json.loads(self.path.read_text()) if self.path.exists() else dict(site=frappe.local.site,dataset=DATASET,objects={},users={},date=nowdate())
        assert self.state['site']==frappe.local.site and self.state['dataset']==DATASET
    def save(self):
        frappe.db.commit();temporary=self.path.with_suffix('.tmp');assert not temporary.is_symlink()
        temporary.write_text(json.dumps(self.state,ensure_ascii=False,indent=2),encoding='utf-8');temporary.chmod(0o600);temporary.replace(self.path)
    def name(self,label):return self.state['objects'].get(label)
    def command(self,action,data,label):
        from rehab.followup_workspace_api import command
        return command(action,str(uuid5(NAMESPACE_URL,DATASET+':'+label)),data)['result']
    def remember(self,label,name):self.state['objects'][label]=name;self.save();return name
    def permission(self,user,dt,name):
        if not frappe.db.exists('User Permission',dict(user=user,allow=dt,for_value=name)):
            frappe.get_doc(dict(doctype='User Permission',user=user,allow=dt,for_value=name,apply_to_all_doctypes=1)).insert()
    def sources(self):
        from rehab.followup_api import episode
        patients=frappe.get_all('Patient',filters={'patient_name':['like','%演示%']},pluck='name',limit_page_length=0)
        rows=frappe.get_all('Inpatient Record',filters={'company':COMPANY,'status':'Discharged','patient':['in',patients or ['__none__']]},
            fields=['name','patient','medical_department','admitted_datetime','discharge_datetime'],order_by='name',limit_page_length=0)
        rows=[r for r in rows if r.admitted_datetime and r.discharge_datetime and get_datetime(r.admitted_datetime)<=get_datetime(r.discharge_datetime)<=now_datetime()]
        assert len(rows)>=60,'Need sixty intact discharged demonstration sources; do not fabricate or discharge billing patients'
        if not self.state.get('admissions'):
            self.state['admissions']=[r.name for r in rows[:60]];self.save()
        for name in self.state['admissions']:episode(name)
    def provision(self):
        from frappe.permissions import add_permission
        from rehab.followup_permissions import NATIVE_FIELDS
        self.sources()
        if not frappe.db.exists('Role',ROLE):frappe.get_doc(dict(doctype='Role',role_name=ROLE,desk_access=1)).insert()
        for dt,fields in [('Patient',{'patient_name','first_name'}),('Company',set()),('Medical Department',set()),('Inpatient Record',NATIVE_FIELDS)]:
            for level in {0}|{f.permlevel or 0 for f in frappe.get_meta(dt).fields if f.fieldname in fields}:
                if not frappe.db.exists('Custom DocPerm',dict(parent=dt,role=ROLE,permlevel=level)):add_permission(dt,ROLE,level,'read')
        path=self.folder/(DATASET+'-credentials.json');assert not path.is_symlink()
        credentials=json.loads(path.read_text()) if path.exists() else {}
        for key,(name,role) in ACTORS.items():
            user=f'rehab.demo.followup.{key}.20261108@example.invalid'
            if not frappe.db.exists('User',user):
                password=secrets.token_urlsafe(32);prior=frappe.flags.in_import
                try:
                    frappe.flags.in_import=True
                    frappe.get_doc(dict(doctype='User',email=user,first_name='【演示】'+name,enabled=1,user_type='System User',send_welcome_email=0,new_password=password,
                        roles=[dict(role=r) for r in (ROLE,role,*(['Rehab Physician'] if key=='manager' else []))])).insert()
                finally:frappe.flags.in_import=prior
                credentials[key]=dict(user=user,password=password)
                path.write_text(json.dumps(credentials),encoding='utf-8');path.chmod(0o600)
            else:
                doc=frappe.get_doc('User',user);assert doc.enabled and doc.full_name=='【演示】'+name;doc.add_roles(ROLE,role,*(['Rehab Physician'] if key=='manager' else []))
            self.state['users'][key]=user;self.permission(user,'Company',COMPANY)
            for admission in self.state['admissions']:
                source=frappe.get_doc('Inpatient Record',admission)
                self.permission(user,'Patient',source.patient);self.permission(user,'Inpatient Record',source.name)
                if source.medical_department:self.permission(user,'Medical Department',source.medical_department)
            self.save();frappe.clear_cache(user=user)
    def config(self,i):
        return dict(schema='rehab-followup-v1',mode='Fixed',interval_days=1,repeat_count=3,nodes=[],questions=[
            dict(key='qsoftware_note',label=f'【演示】软件输入核对 {i+1:03}',kind='Text',required=True,choices=[]),
            dict(key='qsoftware_yes',label='【演示】虚拟对象是否看见软件演练提示',kind='YesNo',required=True,choices=[]),
            dict(key='qsoftware_choice',label='【演示】虚构场景选项',kind='Choice',required=True,choices=['【演示】选项甲','【演示】选项乙']),
        ])
    def seed(self):
        from rehab import followup_api as F
        for i in range(60):
            with acting(self.state['users']['doctor']):
                label=f'template-{i}';template=self.name(label)
                if not template:
                    result=self.command('create_template',dict(company=COMPANY,title=f'【演示】软件随访规则 {i+1:03}',followup_type=DATASET,rules=self.config(i),reference=NOTE+' 间隔和问题仅为软件测试参数，不作为医疗随访建议。'),label)
                    template=self.remember(label,result['template']['name'])
            with acting(self.state['users']['reviewer']):
                doc=F.read(F.TEMPLATE,template)
                if doc.status=='Draft':self.command('change_template',dict(name=doc.name,expected_modified=str(doc.modified),action='publish',reason=NOTE+' 独立核对软件测试用途及规则。'),f'publish-{i}');self.save()
            with acting('Administrator'):
                label=f'draft-template-{i}'
                if not self.name(label):
                    value=self.command('create_template',dict(company=COMPANY,title=f'【演示】可编辑随访模板 {i+1:03}',followup_type=DATASET+'-DRAFT',rules=self.config(i),reference=NOTE+' 供原生表单编辑及停用测试。'),label)
                    self.remember(label,value['template']['name'])
            with acting(self.state['users']['doctor']):
                for prefix in ('draft-plan','active-plan'):
                    label=f'{prefix}-{i}';name=self.name(label)
                    if not name:
                        value=self.command('create_plan',dict(inpatient_record=self.state['admissions'][i],title=f'【演示】'+('待配置计划' if prefix=='draft-plan' else '软件闭环随访')+f' {i+1:03}',
                            followup_type=DATASET+':'+prefix,starts_on=self.state['date'],assigned_to=self.state['users']['nurse'],assigned_role='Rehab Nurse',rules=self.config(i),reference=NOTE,
                            contact_basis=NOTE+' 仅限虚拟身份的软件输入。',template=template),label)
                        name=self.remember(label,value['plan']['name'])
                    if prefix=='active-plan':
                        doc=F.read(F.PLAN,name)
                        if doc.status=='Draft':self.command('activate_plan',dict(name=name,expected_modified=str(doc.modified),confirmation=NOTE+' 已确认演练范围，不进行真实联系。',contact_confirmed=1),f'activate-{i}');self.save()
                        tasks=F.get_plan(name)['tasks'];assert len(tasks)==3
                        tasks=sorted(tasks,key=lambda r:str(r['original_due_on']))
                        for index,task in enumerate(tasks):self.remember(f'task-{i}-{index}',task['name'])
            with acting(self.state['users']['nurse']):
                task=self.name(f'task-{i}-0')
                for success in (False,True):
                    label=('completed-record-' if success else 'unanswered-record-')+str(i)
                    if not self.name(label):
                        values=dict(performed_at=str(now_datetime()),method='Other',outcome='Completed' if success else 'NoAnswer',respondent='Patient' if success else 'NotReached',relationship='',identity_confirmed=True if success else False,
                            answers=dict(qsoftware_note=NOTE,qsoftware_yes=False,qsoftware_choice='【演示】选项甲') if success else {},summary=NOTE+(' 虚拟对象按脚本应答。' if success else ' 软件模拟未接通，无患者回答。'),needs_action='No' if success else 'NotAssessed',action_plan='',early_reason='')
                        value=self.command('save_record',dict(followup_task=task,values=values),label);self.remember(label,value['record']['name'])
                    doc=F.read(F.RECORD,self.name(label))
                    if not success and doc.status=='Draft':
                        current=F.get_record(doc.name)
                        if current['values']['identity_confirmed'] is None:
                            self.command('save_record',dict(followup_task=task,name=doc.name,expected_modified=str(doc.modified),values=dict(current['values'],identity_confirmed=False)),label+'-explicit-unverified-identity');self.save();doc.reload()
                    if doc.status=='Draft':self.command('submit_record',dict(name=doc.name,expected_modified=str(doc.modified)),label+'-submit');self.save()
                label=f'editable-record-{i}'
                if not self.name(label):
                    values={k:None for k in RECORD_FIELDS};values['answers']={}
                    for field in ('relationship','summary','action_plan','early_reason'):values[field]=''
                    value=self.command('save_record',dict(followup_task=self.name(f'task-{i}-1'),values=values),label);self.remember(label,value['record']['name'])
            with acting(self.state['users']['manager']):
                label=f'manager-review-{i}'
                if not self.name(label):
                    doc=F.read(F.TEMPLATE,self.name(f'draft-template-{i}'))
                    self.command('update_template',dict(name=doc.name,expected_modified=str(doc.modified),title=doc.title,followup_type=doc.followup_type,rules=self.config(i),reference=doc.reference+' '+NOTE+' 管理岗核对演示配置，仍保持草稿。'),label)
                    self.remember(label,doc.name)
            if i%10==9:print(json.dumps(dict(stage='operational_followup_demo',completed=i+1)),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--site',required=True,choices=['test_rehab_adminv11_20261106','rehab.myyr.top']);parser.add_argument('--apply',action='store_true');args=parser.parse_args()
    assert (args.site=='rehab.myyr.top')==args.apply,'Formal demonstration writes require --apply'
    frappe.init(args.site);frappe.connect()
    try:
        import fcntl
        frappe.set_user('Administrator');seed=Seed();lock=seed.folder/'seed.lock';assert not lock.is_symlink()
        with lock.open('a') as stream:
            lock.chmod(0o600);fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB);seed=Seed();seed.provision();seed.seed()
        print(json.dumps(dict(passed=True,site=args.site,count=60,demonstration=True,actual_patient_contact=False,outbound_messages=False)),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
