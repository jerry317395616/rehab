"""Date-owned nursing cases created only through the original clinical workflows."""
import argparse,fcntl,json,secrets,time
from pathlib import Path
from datetime import timedelta
from uuid import uuid5,NAMESPACE_URL
import frappe
from frappe.utils import nowdate,now_datetime,get_datetime,add_days
from demo_personal_workspace_seed import acting,COMPANY,DEPARTMENT

DAY='2026-11-09';DATASET='REHAB_DEMO_NURSING_20261109_V1'
ROLE='Rehab Demo Nursing Source Reader'
NOTE='【演示】虚构患者、软件护士及软件流程案例；不是实际医疗、自然人执业资质、医院CA签章、HIS交易或资金收付。'
GROUPS={'verify':'12:00:00','mismatch':'12:45:00','execution':'13:30:00','checked':'14:15:00','draft':'15:00:00','cancelled':'15:45:00','not_completed':'16:30:00','unassigned':'17:15:00'}


class Seed:
    def __init__(self):
        self.folder=Path(frappe.get_site_path('private/files/rehab-demo-nursing')).absolute();assert not self.folder.is_symlink();self.folder.mkdir(mode=0o700,exist_ok=True);self.folder.chmod(0o700)
        self.path=self.folder/(DATASET+'-state.json');assert not self.path.is_symlink()
        self.state=json.loads(self.path.read_text()) if self.path.exists() else dict(site=frappe.local.site,dataset=DATASET,day=DAY,objects={},users={})
        assert self.state['site']==frappe.local.site and self.state['dataset']==DATASET
        self.billing=json.loads(Path(frappe.get_site_path('private/files/rehab-demo-billing/REHAB_DEMO_BILLING_20261108_V1-state.json')).read_text());assert self.billing['site']==frappe.local.site
    def name(self,key):return self.state['objects'].get(key)
    def original(self,key):
        value=self.billing['objects'][key];return value['name'] if isinstance(value,dict) else value
    def token(self,key):return str(uuid5(NAMESPACE_URL,DATASET+':'+key))
    def save(self):
        frappe.db.commit();temp=self.path.with_suffix('.tmp');assert not temp.is_symlink();temp.write_text(json.dumps(self.state,ensure_ascii=False,indent=2),encoding='utf-8');temp.chmod(0o600);temp.replace(self.path)
    def remember(self,key,value):self.state['objects'][key]=value;self.save();return value
    def permit(self,user,dt,value):
        with acting('Administrator'):
            if not frappe.db.exists('User Permission',{'user':user,'allow':dt,'for_value':value}):frappe.get_doc(dict(doctype='User Permission',user=user,allow=dt,for_value=value,apply_to_all_doctypes=1)).insert()
    def account(self,key,name):
        path=self.folder/(DATASET+'-credentials.json');assert not path.is_symlink();credentials=json.loads(path.read_text()) if path.exists() else {}
        user='rehab.demo.nursing.'+key+'.20261109@example.invalid'
        if not frappe.db.exists('User',user):
            password=secrets.token_urlsafe(32);before=frappe.flags.in_import
            try:
                frappe.flags.in_import=True
                frappe.get_doc(dict(doctype='User',email=user,first_name='【演示】'+name,enabled=1,user_type='System User',send_welcome_email=0,new_password=password,roles=[dict(role=r) for r in (ROLE,'Rehab Nurse')])).insert()
            finally:frappe.flags.in_import=before
            credentials[key]=dict(user=user,password=password);path.write_text(json.dumps(credentials),encoding='utf-8');path.chmod(0o600)
        else:
            doc=frappe.get_doc('User',user);assert doc.enabled and doc.full_name=='【演示】'+name;doc.add_roles(ROLE,'Rehab Nurse')
        self.state['users'][key]=user
        for dt,value in [('Company',COMPANY),('Medical Department',DEPARTMENT)]:self.permit(user,dt,value)
        self.save();return user
    def provision(self):
        from frappe.permissions import add_permission
        from rehab import nursing_api as N,assessment_api as A
        from rehab.assessment_context import INPATIENT_FIELDS
        from rehab.care_workbench_api import BODY,META,TBODY
        sources={N.TASK:set(N.PUBLIC),N.EVENT:set(),A.TASK:set(A.PUBLIC_FIELDS),'Patient':{'patient_name','first_name','inpatient_record'},'Inpatient Record':INPATIENT_FIELDS,
            'Rehab Clinical Record':set(BODY)|set(META),'Rehab Clinical Template':set(TBODY),'Rehab Treatment Task':set(),'Rehab Order':set(),
            'Company':set(),'Medical Department':set(),'Therapy Type':set(),'Item':set(),'Healthcare Practitioner':set(),'Rehab Patient Episode':set(),'Rehab Patient Episode Link':set(),
            'Rehab Resource':set(),'Patient Assessment Template':set(),'Patient Assessment Parameter':set(),'Rehab Acupoint':set()}
        if not frappe.db.exists('Role',ROLE):frappe.get_doc(dict(doctype='Role',role_name=ROLE,desk_access=1)).insert()
        for dt,fields in sources.items():
            if dt in ('Rehab Treatment Task','Rehab Order','Rehab Patient Episode','Rehab Patient Episode Link','Rehab Clinical Template','Rehab Clinical Record'):fields={f.fieldname for f in frappe.get_meta(dt).fields}
            for level in {0}|{f.permlevel or 0 for f in frappe.get_meta(dt).fields if f.fieldname in fields}:
                if not frappe.db.exists('Custom DocPerm',{'parent':dt,'role':ROLE,'permlevel':level}):add_permission(dt,ROLE,level,'read')
            if dt in ('Patient','Rehab Order','Rehab Treatment Task',N.TASK):
                name=frappe.db.get_value('Custom DocPerm',{'parent':dt,'role':ROLE,'permlevel':0},'name');doc=frappe.get_doc('Custom DocPerm',name)
                if not doc.get('print'):doc.set('print',1);doc.save()
        manager=self.billing['users']['doctor'];reviewer=self.billing['users']['clinical_reviewer']
        for user in (manager,reviewer):frappe.get_doc('User',user).add_roles(ROLE)
        self.state['users'].update(manager=manager,reviewer=reviewer)
        old=json.loads(Path(frappe.get_site_path('private/files/rehab-demo-billing/REHAB_DEMO_BILLING_20261108_V1-credentials.json')).read_text())
        path=self.folder/(DATASET+'-credentials.json');values=json.loads(path.read_text()) if path.exists() else {};values.update(manager=old['doctor'],reviewer=old['clinical_reviewer']);path.write_text(json.dumps(values),encoding='utf-8');path.chmod(0o600)
        lead=self.account('lead','沈清宁');relief=self.account('relief','周语安')
        surnames='林陈王李周赵许吴郑孙何宋梁唐高谢冯蔡程苏'
        for i in range(60):
            nurse=self.account('nurse-'+str(i),surnames[i%20]+['语宁','清婉','知夏'][i//20])
            for user in (nurse,lead,relief):
                for dt,value in [('Patient',self.original('patient-'+str(i))),('Inpatient Record',self.original('admission-'+str(i))),('Therapy Type',self.original('therapy-'+str(i)))]:self.permit(user,dt,value)
            if i%10==9:print(json.dumps(dict(stage='nursing_accounts',cases=i+1)),flush=True)
        for user in self.state['users'].values():frappe.clear_cache(user=user)
        self.save()
    def foundations(self):
        from rehab import workflow,api,care_catalog as C,patient_episode_api as E
        from rehab.demo_adapter_scope import assert_subject,PROVIDER
        from rehab.eligibility import assert_authorized_order
        manager=self.state['users']['manager']
        for i in range(60):
            patient=self.original('patient-'+str(i));therapy=self.original('therapy-'+str(i));admission=self.original('admission-'+str(i));nurse=self.state['users']['nurse-'+str(i)]
            assert frappe.db.get_value('Patient',patient,'patient_name').startswith('【演示】') and frappe.db.get_value('Patient',patient,'inpatient_record')==admission
            with acting(manager):
                assert_subject(COMPANY,patient,manager,signing=True)
                label='order-'+str(i)
                if not self.name(label):
                    assert nowdate()==DAY
                    note=NOTE+' '+DATASET+f' 护理软件状态案例 {i+1:03}（九种独立预约，不是临床疗程建议）'
                    found=frappe.get_all('Rehab Order',filters={'company':COMPANY,'patient':patient,'clinical_notes':note},pluck='name',limit_page_length=2);assert len(found)<=1
                    if found:doc=frappe.get_doc('Rehab Order',found[0])
                    else:
                        old=frappe.get_doc('Rehab Order',self.original('order-'+str(i)));prescription=json.loads(old.prescription_json);prescription['period_limit']=9;prescription['risk']['assessed_at']=str(now_datetime());prescription['risk']['precautions']=NOTE
                        doc=frappe.get_doc(dict(doctype='Rehab Order',patient=patient,company=COMPANY,clinical_department=DEPARTMENT,clinical_reviewer=manager,care_setting='Inpatient',inpatient_record=admission,therapy_type=therapy,
                            start_date=DAY,end_date=add_days(DAY,30),sessions_planned=9,frequency='【演示】九种软件护理预约状态',clinical_notes=note,prescription_json=json.dumps(prescription,ensure_ascii=False))).insert()
                    if doc.status=='Draft':workflow.submit_order(doc.name);doc.reload()
                    if doc.status=='Pending Review':workflow.review_order(doc.name,'accept',NOTE);doc.reload()
                    if doc.status=='Awaiting Signature':api.request_signature(doc.name);doc.reload()
                    assert assert_authorized_order(doc.name).signature_provider==PROVIDER;self.remember(label,doc.name)
                label='plan-'+str(i)
                if not self.name(label):
                    matches=frappe.get_all('Therapy Plan',filters={'rehab_order':self.name('order-'+str(i))},pluck='name',limit_page_length=2);assert len(matches)<=1
                    doc=frappe.get_doc('Therapy Plan',matches[0]) if matches else frappe.get_doc(dict(doctype='Therapy Plan',company=COMPANY,patient=patient,rehab_order=self.name('order-'+str(i)),start_date=DAY,practitioner=self.original('doctor-person'),therapy_plan_details=[dict(therapy_type=therapy,no_of_sessions=9)])).insert()
                    if frappe.get_meta('Therapy Plan').is_submittable and doc.docstatus==0:doc.submit()
                    self.remember(label,doc.name)
                E.add_source(self.original('episode-'+str(i)),'orders',self.name('order-'+str(i)),self.token('order-link-'+str(i)),NOTE,True);self.save()
                label='template-'+str(i)
                if not self.name(label):
                    title=f'【演示】护理软件记录表 {i+1:03}（{DATASET}）';found=frappe.get_all('Rehab Clinical Template',filters={'company':COMPANY,'therapy_type':therapy,'template_title':title},pluck='name',limit_page_length=2);assert len(found)<=1
                    doc=frappe.get_doc('Rehab Clinical Template',found[0]) if found else frappe.get_doc(dict(doctype='Rehab Clinical Template',company=COMPANY,therapy_type=therapy,kind='Nursing',template_title=title,clinical_reference=NOTE+' 自定义软件字段及传输边界，不是院内医学规范。',form_fields=[dict(field_key='f001',field_label='【演示】软件流程核对',value_type='Check',is_required=1),dict(field_key='f002',field_label='【演示】软件记录计数',value_type='Number',is_required=1,use_bounds=1,minimum_value=0,maximum_value=99),dict(field_key='f003',field_label='【演示】软件流程说明',value_type='Text',is_required=1)])).insert()
                    if doc.status=='Draft':
                        with acting(self.state['users']['reviewer']):C.publish_template(doc.name,str(doc.modified),NOTE+' 已核对软件字段与版本，不是医学标准或医院资质认证。')
                    assert frappe.db.get_value('Rehab Clinical Template',doc.name,'status')=='Published';self.remember(label,doc.name)
                label='night-shift-'+str(i)
                if not self.name(label):self.remember(label,frappe.get_doc(dict(doctype='Rehab Staff Shift',therapist=self.billing['users'][f'therapist-{i+1:03}'],company=COMPANY,department=DEPARTMENT,therapy_type=therapy,starts_at=DAY+' 00:00:00',ends_at=DAY+' 07:45:00',credential_reference=NOTE+' 虚拟软件身份的夜间测试可用时段；不是自然人出勤或执业证明。',enabled=1)).insert().name)
                label='assessment-template-'+str(i)
                if not self.name(label):
                    with acting('Administrator'):
                        title=f'【演示】护理协同软件条目 {i+1:03}（{DATASET}）';parameter=frappe.get_doc(dict(doctype='Patient Assessment Parameter',assessment_parameter=title)).insert()
                        form=frappe.get_doc(dict(doctype='Patient Assessment Template',assessment_name=title,assessment_description=NOTE+' 自定义0至1软件条目，不是临床量表。',scale_min=0,scale_max=1,parameters=[dict(assessment_parameter=parameter.name)])).insert();self.remember(label,form.name)
                label='assessment-'+str(i)
                if not self.name(label):
                    from rehab import assessment_api as A
                    value=A.assign_assessments(patient,COMPANY,'Inpatient',DEPARTMENT,'Initial',DAY,[dict(template=self.name('assessment-template-'+str(i)),assignee=nurse,role='Rehab Nurse')],remarks=NOTE,request_id=self.token(label),inpatient_record=admission)
                    self.remember(label,value['tasks'][0]['name'])
                E.add_source(self.original('episode-'+str(i)),'assessments',self.name(label),self.token('link-'+label),NOTE,True);self.save()
            if i%5==4:print(json.dumps(dict(stage='nursing_native_foundations',cases=i+1)),flush=True)
    def command(self,action,data,label):
        from rehab import nursing_workspace_api as W
        value=W.command(action,self.token(label),data);assert value['accepted'];self.save();return value['result']
    def observe(self,i,phase):
        key=f'observation-{phase}-{i}'
        if self.name(key):return self.name(key)
        value=self.command('nursing_observation_submit',dict(task=self.name('nursing-completed-'+str(i)),phase=phase,observed_at=str(now_datetime()),
            facts=NOTE+' '+{'Before':'软件病例核对准备阶段的虚构观察样本','During':'软件护理记录操作期间的虚构观察样本','After':'软件护理记录归档后的虚构观察样本'}[phase],
            vitals=dict(temperature=36.4+i%5/10,pulse=68+i%10,respiration=16+i%3,systolic=118+i%8,diastolic=72+i%5,spo2=97+i%3),late_reason=''),'submit-'+key)
        return self.remember(key,value['name'])
    def schedule(self,i,kind):
        from rehab import scheduling_api as T
        from rehab.assessment_rules import digest
        label=f'treatment-{kind}-{i}'
        if self.name(label):return self.name(label)
        found=frappe.db.get_value(T.TASK,{'request_key':digest({'actor':frappe.session.user,'request_id':self.token(label)})},'name')
        if found:return self.remember(label,found)
        assert nowdate()==DAY
        start=(now_datetime()+timedelta(minutes=2)).replace(second=0,microsecond=0) if kind=='completed' else get_datetime(DAY+' '+GROUPS[kind]);end=start+timedelta(minutes=120 if kind=='completed' else 20)
        assert start>now_datetime() and str(end)[:10]==DAY and (kind!='completed' or end<get_datetime(DAY+' 07:45:00'))
        result=T.schedule(self.name('order-'+str(i)),self.billing['users'][f'therapist-{i+1:03}'],str(start),str(end),self.original('room-'+str(i)),notes=NOTE+' '+kind,risk_acknowledged=1,request_id=self.token(label))
        return self.remember(label,result['task']['name'])
    def tasks(self):
        from rehab import nursing_api as N,scheduling_api as T
        for i in range(60):
            nurse=self.state['users']['nurse-'+str(i)]
            for kind in (*GROUPS,'completed'):
                with acting(self.state['users']['manager']):
                    parent=self.schedule(i,kind)
                    if kind=='unassigned':continue
                    label=f'nursing-{kind}-{i}'
                    if not self.name(label):self.remember(label,N.assign(parent,nurse,requires_execution=int(kind!='checked'),request_id=self.token(label))['task']['name'])
                with acting(nurse):
                    doc=N.read_task(self.name(label))
                    if kind not in ('verify','cancelled','not_completed') and doc.status=='Assigned':
                        self.command('nursing_check',dict(nursing_task=doc.name,expected_modified=str(doc.modified),identity_checked=1,project_checked=int(kind!='mismatch'),frequency_checked=1,note=NOTE+' 已实际操作软件核对；异常样本不进入执行。'),'check-'+label)
                    if kind in ('cancelled','not_completed') and doc.status=='Assigned':
                        actor=self.state['users']['manager'] if kind=='cancelled' else nurse
                        with acting(actor):self.command('nursing_close',dict(task=doc.name,expected_modified=str(doc.modified),mode='cancel' if kind=='cancelled' else 'not_completed',reason=NOTE+' 独立关闭软件案例，治疗及费用历史不变。'),'close-'+label)
                if kind in ('draft','completed'):
                    with acting(self.billing['users'][f'therapist-{i+1:03}']):
                        task=T._read(parent)
                        if task.status=='Scheduled':T.change_task(parent,'accept',str(task.modified));self.save()
                    with acting(nurse):
                        label=f'record-{kind}-{i}'
                        if not self.name(label):self.remember(label,self.command('nursing_record_create',dict(task=self.name(f'nursing-{kind}-{i}')),'create-'+label)['record']['name'])
                        if kind=='completed':self.observe(i,'Before')
            if i%5==4:print(json.dumps(dict(stage='nursing_tasks_and_drafts',cases=i+1)),flush=True)
    def complete(self):
        from rehab import nursing_workspace_api as W,care_api as C
        from rehab.assessment_rules import digest
        for i in range(60):
            nurse=self.state['users']['nurse-'+str(i)];task=self.name('nursing-completed-'+str(i));record=self.name('record-completed-'+str(i))
            with acting(nurse):
                doc=C.read_record(record)
                if doc.status=='Draft':
                    parent=frappe.get_doc('Rehab Treatment Task',self.name('treatment-completed-'+str(i)))
                    while now_datetime()<get_datetime(parent.starts_at):
                        delay=min(1,(get_datetime(parent.starts_at)-now_datetime()).total_seconds());time.sleep(max(.02,delay))
                    assert now_datetime()<get_datetime(parent.ends_at)
                    key='start-'+str(i)
                    if key not in self.state:self.state[key]=str(now_datetime());self.save()
                    start=self.state[key]
                    if not doc.actual_start:
                        self.command('nursing_record_save',dict(task=task,name=record,expected_modified=str(doc.modified),answers={'f001':1,'f002':i%2,'f003':NOTE+' 软件记录操作开始。'},outcome='',adverse_event=None,adverse_notes='',actual_start=start,actual_end=None),'begin-record-'+str(i));doc.reload()
                    self.observe(i,'During')
                    if now_datetime()<=get_datetime(start):time.sleep(.1)
                    end=str(now_datetime())
                    self.command('nursing_record_submit',dict(task=task,name=record,expected_modified=str(doc.modified),answers={'f001':1,'f002':i%2,'f003':NOTE+' 软件护士已实际完成本次记录操作。'},outcome=NOTE+' 护理软件流程已提交；不表示治疗师执行或费用完成。',adverse_event='No',adverse_notes='',actual_start=start,actual_end=end),'complete-'+str(i))
                self.observe(i,'After')
                key='observation-draft-'+str(i)
                if not self.name(key):self.remember(key,self.command('nursing_observation_save',dict(task=self.name('nursing-verify-'+str(i)),phase='Before',facts=NOTE+' 观察草稿，未测量项保持空值。',vitals={}),key)['name'])
                for state,steps in [('Pending',()),('Accepted',('accept',)),('Reviewed',('accept','review')),('Rechecked',('accept','review','recheck'))]:
                    key=f'handover-{state}-{i}'
                    if not self.name(key):self.remember(key,self.command('nursing_handover',dict(task=task,observation=self.name('observation-After-'+str(i)),occurred_at=str(now_datetime()),facts=NOTE+' 独立的软件交接状态样本 '+state,handling=NOTE+' 仅核对软件资料，未声明真实患者发生风险。',recipient=self.state['users']['reviewer']),key)['name'])
                    for step in steps:
                        with acting(nurse if step=='recheck' else self.state['users']['reviewer']):
                            from rehab import treatment_v9_store as S
                            current=S.read(self.name(key));expected={'accept':'Pending','review':'Accepted','recheck':'Reviewed'}[step]
                            if current.status==expected:self.command('nursing_handover_'+step,dict(name=current.name,task=task,expected_modified=str(current.modified),note=NOTE+' 当前软件身份本人实际办理 '+step,acknowledged=1),key+'-'+step)
            with acting(self.state['users']['manager']):
                key='output-'+str(i)
                if not self.name(key):
                    body=dict(task=self.name('nursing-verify-'+str(i)),purpose=NOTE+' 软件核对单输出样本',copies=1,mask='code_only',reprint_reason=NOTE+' 独立样本重打依据')
                    from rehab import treatment_v9_api as V
                    preview=V.preview('05','nursing_print',body);self.remember(key,self.command('nursing_print',dict(body,token=preview['token']),key)['name'])
            if i%5==4:print(json.dumps(dict(stage='completed_nursing_observations_handoffs_outputs',cases=i+1)),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--site',required=True,choices=['test_rehab_adminv11_20261106','rehab.myyr.top']);p.add_argument('--apply',action='store_true');p.add_argument('--phase',choices=['all','foundations','tasks','complete'],default='all');args=p.parse_args()
    assert (args.site=='rehab.myyr.top')==args.apply
    frappe.init(args.site);assert frappe.conf.db_name==('rehab_20261022' if args.apply else args.site)
    if not args.apply:assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
    frappe.connect()
    try:
        frappe.set_user('Administrator');seed=Seed();path=seed.folder/'seed.lock';assert not path.is_symlink()
        with path.open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);path.chmod(0o600)
            if args.phase in ('all','foundations'):seed.provision();seed.foundations()
            if args.phase in ('all','tasks'):seed.tasks()
            if args.phase in ('all','complete'):seed.complete()
        print(json.dumps(dict(passed=True,site=args.site,dataset=DATASET,phase=args.phase,demonstration=True,hospital_ca=False,outbound_messages=False,forced_historical_dates=False)),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
