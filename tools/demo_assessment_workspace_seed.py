"""Independent fictional bedside assessment cases using actual source APIs."""
import argparse,fcntl,json
from pathlib import Path
from uuid import NAMESPACE_URL,uuid5
import frappe
from frappe.utils import nowdate,now_datetime,add_days
from demo_nursing_workspace_seed import Seed as Nursing,COMPANY,DEPARTMENT
from demo_personal_workspace_seed import acting

DATASET='REHAB_DEMO_ASSESSMENT_20261109_V1'
NOTE='【演示】虚构患者的自定义软件评估样本，不是临床量表、真实诊疗意见、执业证明、医院CA签章或收费凭据。'
READER='Rehab Demo Bedside Assessment Reader'


class Seed:
    def __init__(self):
        self.base=Nursing();self.folder=Path(frappe.get_site_path('private/files/rehab-demo-assessment')).absolute();assert not self.folder.is_symlink();self.folder.mkdir(mode=0o700,exist_ok=True);self.folder.chmod(0o700)
        self.path=self.folder/(DATASET+'-state.json');assert not self.path.is_symlink()
        self.state=json.loads(self.path.read_text()) if self.path.exists() else dict(site=frappe.local.site,dataset=DATASET,day=nowdate(),objects={})
        assert self.state['site']==frappe.local.site and self.state['dataset']==DATASET
    def name(self,key):return self.state['objects'].get(key)
    def token(self,key):return str(uuid5(NAMESPACE_URL,DATASET+':'+key))
    def save(self):
        frappe.db.commit();p=self.path.with_suffix('.tmp');assert not p.is_symlink();p.write_text(json.dumps(self.state,ensure_ascii=False,indent=2));p.chmod(0o600);p.replace(self.path)
    def remember(self,key,value):self.state['objects'][key]=value;self.save();return value
    def provision(self):
        from frappe.permissions import add_permission,get_rights
        from rehab.assessment_profile_sources import TEMPLATE_FIELDS,FIELDS,EVENT_FIELDS
        from rehab.assessment_profile_rules import PROFILE,EVENT
        from rehab.assessment_workbench_api import DETAIL_FIELDS
        from rehab.assessment_api import TASK,SCORE_FIELDS
        recipients=set(self.base.state['users'].values())
        for user in recipients:
            account=frappe.db.get_value('User',user,['enabled','user_type','full_name'],as_dict=True)
            assert user.endswith('@example.invalid') and account.enabled and account.user_type=='System User' and account.full_name.startswith('【演示】')
            for dt,value in (('Company',COMPANY),('Medical Department',DEPARTMENT)):
                rows=frappe.get_all('User Permission',filters={'user':user,'allow':dt},fields=['for_value','apply_to_all_doctypes']);assert {r.for_value for r in rows}=={value} and any(r.apply_to_all_doctypes for r in rows)
        for i in range(60):
            p=frappe.get_doc('Patient',self.base.original('patient-'+str(i)));ip=frappe.get_doc('Inpatient Record',self.base.original('admission-'+str(i)))
            assert p.patient_name.startswith('【演示】') and p.inpatient_record==ip.name and ip.patient==p.name and ip.status=='Admitted' and ip.company==COMPANY
        sources={'Patient Assessment Template':set(TEMPLATE_FIELDS),'Patient Assessment Parameter':set(),PROFILE:set(FIELDS),EVENT:set(EVENT_FIELDS),TASK:set(DETAIL_FIELDS)|{'responses','scoring_profile_json'},'Rehab Assessment Phrase':set(),'Rehab Clinical Workspace':set(),'Rehab Clinical Workspace Event':set()}
        if not frappe.db.exists('Role',READER):frappe.get_doc(dict(doctype='Role',role_name=READER,desk_access=1)).insert()
        assert not frappe.db.exists('DocPerm',{'role':READER})
        assert set(frappe.get_all('Has Role',filters={'role':READER,'parenttype':'User'},pluck='parent'))<=recipients
        for row in frappe.get_all('Custom DocPerm',filters={'role':READER},fields=['name','parent']):
            assert row.parent in sources
            p=frappe.get_doc('Custom DocPerm',row.name);assert not any(p.get(k) for k in get_rights(row.parent) if k not in ('read','select')) and not p.mask
        for dt,fields in sources.items():
            if dt.startswith('Rehab Clinical Workspace'):fields={f.fieldname for f in frappe.get_meta(dt).fields}
            levels={0}|{f.permlevel or 0 for f in frappe.get_meta(dt).fields if f.fieldname in fields}
            if dt==TASK:levels|={f.permlevel or 0 for f in frappe.get_meta('Rehab Assessment Score').fields if f.fieldname in SCORE_FIELDS}
            for level in levels:
                if not frappe.db.exists('Custom DocPerm',{'parent':dt,'role':READER,'permlevel':level}):
                    name=add_permission(dt,READER,level,'read');p=frappe.get_doc('Custom DocPerm',name)
                    for right in get_rights(dt):p.set(right,int(right in ('read','select')))
                    p.mask=0;p.save()
        for user in recipients:frappe.get_doc('User',user).add_roles(READER);frappe.clear_cache(user=user)
        self.save()
    def templates(self):
        from rehab import assessment_profile_api as P
        for key in ('A','B'):
            label='template-'+key;title='【演示】床旁录入软件条目 '+key+'（20261109）'
            if not self.name(label):
                with acting('Administrator'):
                    if not frappe.db.exists('Patient Assessment Template',title):
                        parameters=[]
                        for i in range(3):
                            name=title+' 项目 '+str(i+1)
                            if not frappe.db.exists('Patient Assessment Parameter',name):frappe.get_doc(dict(doctype='Patient Assessment Parameter',assessment_parameter=name)).insert()
                            parameters.append(dict(assessment_parameter=name))
                        frappe.get_doc(dict(doctype='Patient Assessment Template',assessment_name=title,assessment_description=NOTE,scale_min=0,scale_max=4,parameters=parameters)).insert()
                    self.remember(label,title)
            with acting(self.base.state['users']['manager']):
                if not self.name('profile-'+key):
                    source=P.template_version(self.name(label));items=[]
                    for row in source['base_snapshot']['parameters']:
                        r=dict(idx=row['idx'],parameter=row['parameter'],description=NOTE+' 仅用于输入范围、未评、零分及选项传输测试。',kind='Range',minimum=0,maximum=4,options=[])
                        if row['idx']==2:r.update(kind='Choices',minimum=None,maximum=None,options=[dict(score=x,label='【演示】软件选项 '+str(x)) for x in (0,2,4)])
                        items.append(r)
                    value=P.create_profile(self.name(label),source['base_digest'],title,NOTE,items,self.base.state['users']['reviewer'],self.token('profile-'+key));self.remember('profile-'+key,value['profile']['name'])
            with acting(self.base.state['users']['reviewer']):
                doc=frappe.get_doc('Rehab Assessment Profile',self.name('profile-'+key))
                if doc.status=='Pending Review':P.review_profile(doc.name,str(doc.modified),'approve',NOTE+' 独立核对软件字段及传输规则，不是医学效度认证。',True,True);self.save()
                assert frappe.db.get_value('Rehab Assessment Profile',doc.name,'status')=='Published'
            with acting('Administrator'):
                for kind in ('Conclusion','Recommendation'):
                    for i in range(60):
                        text=NOTE+f' {key} 软件'+('结论' if kind=='Conclusion' else '建议')+f'样例 {i+1:03}：请由医护本人重新评估及核对。'
                        title=f'【演示】床旁软件{key} '+kind+f' {i+1:03}'
                        if not frappe.db.exists('Rehab Assessment Phrase',{'title':title,'assessment_template':self.name(label),'kind':kind}):frappe.get_doc(dict(doctype='Rehab Assessment Phrase',title=title,content=text,assessment_template=self.name(label),kind=kind,enabled=1)).insert()
                self.save()
    def command(self,action,data,key):
        from rehab import assessment_workspace_api as W
        request=self.token(key);old=W.receipt(action,request)
        result=old['result'] if old['found'] else W.command(action,request,data)['result'];self.save();return result
    def bedside(self,name):
        from rehab import assessment_workspace_api as W
        return dict(entry_mode='bedside',identity_confirmed=True,bedside_token=W.identity(name)['token'])
    def task(self,i,kind,template,stage):
        from rehab import assessment_workspace_api as W,patient_episode_api as E
        key=kind+'-'+str(i)
        if self.name(key):return self.name(key)
        patient=self.base.original('patient-'+str(i));encounter='ip:'+self.base.original('admission-'+str(i));episode=self.base.original('episode-'+str(i))
        with acting(self.base.state['users']['manager']):
            data=dict(company=COMPANY,patients=[dict(patient=patient,encounter=encounter,episode=episode)],stage=stage,due_date=add_days(nowdate(),2),assignments=[dict(template=self.name('template-'+template),assignee=self.base.state['users']['nurse-'+str(i)],role='Rehab Nurse')],remarks=NOTE+' '+DATASET+' '+key)
            p=W.preview('assignment',data);result=self.command('assessment_assign',dict(data,token=p['token']),key)
            tasks=[t for row in result['results'] if row['status']=='Assigned' for t in row['tasks']];assert len(tasks)==1
            name=tasks[0]['name'];self.remember(key,name)
        return name
    def contents(self,i,complete):
        return dict(answers=[dict(idx=1,state='Answered',score=0,reason=''),dict(idx=2,state='Answered',score=2 if complete else None,reason=''),dict(idx=3,state='Answered' if complete else 'Unable',score=i%5 if complete else None,reason='' if complete else NOTE+' 独立无法评估状态的软件案例')],
            observed_at=str(now_datetime()),problem=NOTE+' 软件输入及流程核对',conclusion=NOTE+' 本记录没有临床诊断效力',recommendations=NOTE+' 请使用院内认可量表重新评估',review_on=add_days(nowdate(),7),goal='',notes=NOTE+' '+DATASET)
    def cases(self):
        from rehab import assessment_workspace_api as W,assessment_api as A
        for i in range(60):
            if all(self.name(kind+'-'+str(i)) for kind in ('baseline','progress','cancelled','planned','signing')) and self.name('submitted-'+str(i)) and frappe.db.get_value(A.TASK,self.name('cancelled-'+str(i)),'status')=='Cancelled':continue
            for kind,template,stage in (('baseline','A','Initial'),('progress','A','Interim'),('cancelled','A','Final'),('planned','A','Final'),('signing','B','Initial')):
                name=self.task(i,kind,template,stage)
                with acting(self.base.state['users']['nurse-'+str(i)]):
                    if kind=='baseline':
                        doc=A._read_task(name)
                        if doc.status!='Completed':A.submit_assessment(name,[dict(idx=j+1,answered=1,score=[0,2,i%5][j]) for j in range(3)],NOTE+' 初始软件基线，不代表医院CA签署。',NOTE,str(doc.modified),str(now_datetime()));self.save()
                    elif kind in ('progress','signing'):
                        if not self.name('saved-'+kind+'-'+str(i)):
                            self.command('assessment_start',dict(name=name,episode=self.base.original('episode-'+str(i)),**self.bedside(name)),'start-'+kind+'-'+str(i))
                            d=W.detail(name);content=self.contents(i,kind=='signing');self.command('assessment_save',dict(name=name,expected_modified=d['workspace_record']['modified'],native_modified=d['task']['modified'],content=content,**self.bedside(name)),'save-'+kind+'-'+str(i));self.remember('saved-'+kind+'-'+str(i),True)
                        if kind=='signing' and not self.name('submitted-'+str(i)):
                            d=W.detail(name);content={k:v for k,v in d['content'].items() if k in ('answers','observed_at','problem','conclusion','recommendations','review_on','goal','notes')};content['answers']=[{k:r.get(k) for k in ('idx','state','score','reason')} for r in content['answers']]
                            p=W.preview('entry',dict(name=name,content=content));assert p['ready'],p
                            self.command('assessment_submit',dict(name=name,expected_modified=d['workspace_record']['modified'],native_modified=d['task']['modified'],content=content,token=p['token'],**self.bedside(name)),'submit-'+str(i));self.remember('submitted-'+str(i),True)
                if kind=='cancelled':
                    with acting(self.base.state['users']['manager']):
                        if frappe.db.get_value(A.TASK,name,'status')!='Cancelled':
                            d=W.detail(name);self.command('assessment_cancel',dict(name=name,native_modified=d['task']['modified'],reason=NOTE+' 独立取消软件案例，保留历史，不表示退费。'),'cancel-'+str(i))
            if i%5==4:print(json.dumps(dict(stage='native_assessment_cases',patients=i+1,tasks=(i+1)*5)),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--site',required=True,choices=['test_rehab_adminv11_20261106','rehab.myyr.top']);p.add_argument('--apply',action='store_true');p.add_argument('--phase',choices=['all','foundations','cases'],default='all');args=p.parse_args();assert (args.site=='rehab.myyr.top')==args.apply
    frappe.init(args.site);assert frappe.conf.db_name==('rehab_20261022' if args.apply else args.site)
    if not args.apply:assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
    frappe.connect()
    try:
        frappe.set_user('Administrator');s=Seed();path=s.folder/'seed.lock';assert not path.is_symlink()
        with path.open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);path.chmod(0o600)
            if args.phase in ('all','foundations'):s.provision();s.templates()
            if args.phase in ('all','cases'):s.cases()
        print(json.dumps(dict(passed=True,site=args.site,dataset=DATASET,phase=args.phase,demonstration=True,new_fees=False,new_treatment_executions=False,hospital_ca=False)),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
