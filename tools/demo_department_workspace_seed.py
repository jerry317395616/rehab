"""Native, date-owned teaching cases for departmental workbench acceptance."""
import argparse,fcntl,json,secrets
from datetime import timedelta
from pathlib import Path
from uuid import NAMESPACE_URL,uuid5
import frappe
from frappe.utils import now_datetime,nowdate,get_datetime,add_days
from demo_personal_workspace_seed import acting,COMPANY,DEPARTMENT

DAY='2026-11-09';DATASET='REHAB_DEMO_DEPARTMENT_20261109_V1'
NOTE='【演示】科室工作台软件流程案例；虚构人员与患者，不代表真实医疗、医院CA签章、实际设备故障、HIS计费或资金收付。'
READER='Rehab Demo Department Assessment Reader';BOARD='Rehab Demo Department Board Reader'


class Seed:
    def __init__(self):
        self.folder=Path(frappe.get_site_path('private/files/rehab-demo-department')).absolute();assert not self.folder.is_symlink()
        self.folder.mkdir(mode=0o700,exist_ok=True);self.folder.chmod(0o700)
        self.path=self.folder/(DATASET+'-state.json');assert not self.path.is_symlink()
        self.state=json.loads(self.path.read_text()) if self.path.exists() else dict(site=frappe.local.site,dataset=DATASET,day=DAY,objects={},users={},sources={})
        assert self.state['site']==frappe.local.site and self.state['dataset']==DATASET
        self.original=json.loads(Path('/tmp/REHAB_MENU_DATA_20261107_V1-'+frappe.local.site+'.json').read_text())['objects']
        self.billing=json.loads(Path(frappe.get_site_path('private/files/rehab-demo-billing/REHAB_DEMO_BILLING_20261108_V1-state.json')).read_text())
        assert self.billing['site']==frappe.local.site
    def token(self,key):return str(uuid5(NAMESPACE_URL,DATASET+':'+key))
    def name(self,key):return self.state['objects'].get(key)
    def billing_name(self,key):
        value=self.billing['objects'][key];return value['name'] if isinstance(value,dict) else value
    def save(self):
        frappe.db.commit();temp=self.path.with_suffix('.tmp');assert not temp.is_symlink()
        temp.write_text(json.dumps(self.state,ensure_ascii=False,indent=2),encoding='utf-8');temp.chmod(0o600);temp.replace(self.path)
    def remember(self,key,value):self.state['objects'][key]=value;self.save();return value
    def permit(self,user,dt,value):
        if not frappe.db.exists('User Permission',dict(user=user,allow=dt,for_value=value)):
            frappe.get_doc(dict(doctype='User Permission',user=user,allow=dt,for_value=value,apply_to_all_doctypes=1)).insert()
    def account(self,key,name,roles):
        path=self.folder/(DATASET+'-credentials.json');assert not path.is_symlink()
        credentials=json.loads(path.read_text()) if path.exists() else {};user='rehab.demo.department.'+key+'.20261109@example.invalid'
        if not frappe.db.exists('User',user):
            password=secrets.token_urlsafe(32);old=frappe.flags.in_import
            try:
                frappe.flags.in_import=True
                frappe.get_doc(dict(doctype='User',email=user,first_name='【演示】'+name,user_type='System User',enabled=1,new_password=password,send_welcome_email=0,roles=[dict(role=r) for r in roles])).insert()
            finally:frappe.flags.in_import=old
            credentials[key]=dict(user=user,password=password);path.write_text(json.dumps(credentials),encoding='utf-8');path.chmod(0o600)
        else:
            doc=frappe.get_doc('User',user);assert doc.enabled and doc.full_name=='【演示】'+name;doc.add_roles(*roles)
        self.state['users'][key]=user
        for dt,value in [('Company',COMPANY),('Medical Department',DEPARTMENT)]:self.permit(user,dt,value)
        self.save();return user
    def provision(self):
        from frappe.permissions import add_permission
        from rehab import assessment_api as A,workbench_v15_tasks as T
        from rehab.assessment_context import INPATIENT_FIELDS,ENCOUNTER_FIELDS
        from rehab.assessment_profile_sources import TEMPLATE_FIELDS
        from rehab.operations_v13_metrics import RUN_FIELDS,TASK_FIELDS
        for role in (READER,BOARD):
            if not frappe.db.exists('Role',role):frappe.get_doc(dict(doctype='Role',role_name=role,desk_access=1)).insert()
        sources=[('Patient',{'patient_name','first_name'}),('Company',set()),('Medical Department',set()),('Healthcare Practitioner',set()),
            ('Inpatient Record',INPATIENT_FIELDS),('Patient Encounter',ENCOUNTER_FIELDS),('Patient Assessment Template',TEMPLATE_FIELDS),
            ('Patient Assessment Parameter',set()),(A.TASK,set(A.PUBLIC_FIELDS)|set(T.AF))]
        for dt,fields in sources:
            for level in {0}|{f.permlevel or 0 for f in frappe.get_meta(dt).fields if f.fieldname in fields}:
                if not frappe.db.exists('Custom DocPerm',dict(parent=dt,role=READER,permlevel=level)):add_permission(dt,READER,level,'read')
        for dt in ('Rehab Resource','Rehab Equipment Hold','Rehab Inspection Plan','Rehab Equipment Inspection','Rehab Equipment Event','Rehab Operations Workspace',
                'Rehab Treatment Execution','Rehab Treatment Task','Rehab Nursing Task','Rehab Staff Shift','Rehab Patient Episode','Rehab Patient Episode Link','Rehab Order','Therapy Type'):
            if not frappe.db.exists('DocType',dt):continue
            for level in {0}|{f.permlevel or 0 for f in frappe.get_meta(dt).fields}:
                if not frappe.db.exists('Custom DocPerm',dict(parent=dt,role=BOARD,permlevel=level)):add_permission(dt,BOARD,level,'read')
        manager=self.billing['users']['doctor'];doc=frappe.get_doc('User',manager)
        assert doc.enabled and manager.startswith('rehab.demo.billing.') and 'Rehab Manager' in frappe.get_roles(manager)
        doc.add_roles(READER,BOARD);self.state['users']['manager']=manager
        credentials=json.loads(Path(frappe.get_site_path('private/files/rehab-demo-billing/REHAB_DEMO_BILLING_20261108_V1-credentials.json')).read_text())
        path=self.folder/(DATASET+'-credentials.json');values=json.loads(path.read_text()) if path.exists() else {};values['manager']=credentials['doctor']
        assert values['manager']['user']==manager;path.write_text(json.dumps(values),encoding='utf-8');path.chmod(0o600)
        self.account('reviewer','沈清婉',[READER,'Rehab Clinical Reviewer'])
        surnames='林陈王李周赵许吴郑孙何宋梁唐高谢冯蔡程苏'
        for i in range(60):
            for label,role,given in [('physician','Rehab Physician',['明哲','知远','清和']),('therapist','Rehab Therapist',['语宁','景行','予安'])]:
                self.account(label+'-'+str(i),surnames[i%20]+given[i//20],[READER,role])
            if i%10==9:print(json.dumps(dict(stage='department_accounts',cases=i+1)),flush=True)
        for i in range(60):
            self.permit(manager,'Patient',self.billing_name('patient-'+str(i)))
            self.permit(manager,'Inpatient Record',self.billing_name('admission-'+str(i)))
        self.save()
    def sources(self):
        from rehab import patient_episode_api as E
        for i in range(60):
            original=self.original['patient-'+str(i)];patient=original['name'];entry=original['encounter']
            assert frappe.db.get_value('Patient',patient,'patient_name').startswith('【演示】')
            users=[self.state['users'][key] for key in ('manager','reviewer','physician-'+str(i),'therapist-'+str(i))]
            for user in users:self.permit(user,'Patient',patient)
            manager=self.state['users']['manager'];old_order=frappe.get_doc('Rehab Order',self.original['patient-'+str(i)+'-order']['name'])
            self.permit(manager,'Therapy Type',old_order.therapy_type)
            item=frappe.db.get_value('Therapy Type',old_order.therapy_type,'item')
            if item:self.permit(manager,'Item',item)
            if entry.startswith('ip:'):
                doc=frappe.get_doc('Inpatient Record',entry[3:]);assert doc.patient==patient and doc.company==COMPANY and doc.status=='Admitted'
                assert frappe.db.get_value('Patient',patient,'inpatient_record')==doc.name
                encounter=entry;episode=self.original['patient-'+str(i)+'-episode']['name']
            else:
                previous=frappe.get_doc('Patient Encounter',entry[3:]);assert previous.patient==patient and previous.company==COMPANY
                if previous.practitioner:self.permit(manager,'Healthcare Practitioner',previous.practitioner)
                key='visit-'+str(i)
                if not self.name(key):
                    assert nowdate()==DAY,'Create new date-owned cases; do not move old visit dates.'
                    doc=frappe.get_doc(dict(doctype='Patient Encounter',patient=patient,company=COMPANY,practitioner=previous.practitioner,
                        medical_department=DEPARTMENT,appointment_type=previous.appointment_type,encounter_date=DAY,encounter_time=str(now_datetime())[11:19],notes=NOTE)).insert()
                    self.remember(key,doc.name)
                encounter='pe:'+self.name(key);key='episode-'+str(i)
                for user in users:self.permit(user,'Patient Encounter',encounter[3:])
                with acting(self.state['users']['manager']):
                    if not self.name(key):self.remember(key,E.create_episode(patient,encounter,'【演示】科室工作台软件接诊 '+DAY,self.token(key))['episode']['name'])
                episode=self.name(key)
            for user in users:self.permit(user,'Inpatient Record' if encounter.startswith('ip:') else 'Patient Encounter',encounter[3:])
            self.state['sources'][str(i)]=dict(patient=patient,encounter=encounter,episode=episode);self.save()
        for user in self.state['users'].values():frappe.clear_cache(user=user)
    def assessments(self):
        from rehab import assessment_api as A,patient_episode_api as E,workflow
        for i in range(60):
            source=self.state['sources'][str(i)];entry=source['encounter'];binding=dict(inpatient_record=entry[3:]) if entry.startswith('ip:') else dict(patient_encounter=entry[3:])
            for label,role,owner_kind in [('physician-completed','Rehab Physician','physician'),('therapist-completed','Rehab Therapist','therapist'),('in-progress','Rehab Physician','physician'),('assigned','Rehab Physician','physician')]:
                key='template-'+label+'-'+str(i)
                if not self.name(key):
                    caption={'physician-completed':'医师已完成','therapist-completed':'治疗师已完成','in-progress':'待评分','assigned':'待办理'}[label]
                    title=f'【演示】科室{caption}软件条目 {i+1:03}（{DAY}）'
                    p=frappe.get_doc(dict(doctype='Patient Assessment Parameter',assessment_parameter=title)).insert()
                    doc=frappe.get_doc(dict(doctype='Patient Assessment Template',assessment_name=title,assessment_description=NOTE+' 自定义0至1测试，不是标准临床量表。',
                        scale_min=0,scale_max=1,parameters=[dict(assessment_parameter=p.name)])).insert();self.remember(key,doc.name)
                key='assessment-'+label+'-'+str(i);actor=self.state['users'][owner_kind+'-'+str(i)]
                if not self.name(key):
                    with acting(self.state['users']['manager']):
                        result=A.assign_assessments(source['patient'],COMPANY,'Inpatient' if entry.startswith('ip:') else 'Outpatient',DEPARTMENT,'Initial',DAY,
                            [dict(template=self.name('template-'+label+'-'+str(i)),assignee=actor,role=role)],remarks=NOTE+' 独立教学任务，不表示患者需要重复临床初评。',request_id=self.token(key),**binding)
                    self.remember(key,result['tasks'][0]['name'])
                task=self.name(key)
                with acting(self.state['users']['manager']):E.add_source(source['episode'],'assessments',task,self.token('link-'+key),NOTE,True)
                with acting(actor):
                    doc=A._read_task(task)
                    if label.endswith('completed') and doc.status!='Completed':
                        assert nowdate()==DAY
                        A.submit_assessment(task,[dict(idx=1,answered=True,score=i%2)],NOTE+' 软件条目提交完成，不形成临床诊断。',NOTE,expected_modified=str(doc.modified),assessed_at=str(now_datetime()));self.save()
                    elif label=='in-progress' and doc.status=='Assigned':
                        A.save_assessment(task,[dict(idx=1,answered=False,score=None)],NOTE+' 已打开并暂存，等待软件评分。',expected_modified=str(doc.modified));self.save()
            key='review-'+str(i)
            if not self.name(key):
                with acting(self.state['users']['manager']):
                    old=frappe.get_doc('Rehab Order',self.original['patient-'+str(i)+'-order']['name']);prescription=json.loads(old.prescription_json)
                    prescription['risk']['assessed_at']=str(now_datetime());prescription['risk']['precautions']=NOTE
                    doc=frappe.get_doc(dict(doctype='Rehab Order',patient=source['patient'],company=COMPANY,clinical_department=DEPARTMENT,
                        clinical_reviewer=self.state['users']['reviewer'],therapy_type=old.therapy_type,care_setting='Inpatient' if entry.startswith('ip:') else 'Outpatient',
                        start_date=DAY,end_date=add_days(DAY,30),sessions_planned=1,frequency='【演示】科室软件签收教学',clinical_notes=NOTE,prescription_json=json.dumps(prescription,ensure_ascii=False),**binding)).insert()
                    workflow.submit_order(doc.name);self.remember(key,doc.name)
            with acting(self.state['users']['manager']):E.add_source(source['episode'],'orders',self.name(key),self.token('link-'+key),NOTE,True)
            self.save()
            if i%5==4:print(json.dumps(dict(stage='department_assessments_reviews',cases=i+1)),flush=True)
    def create_appointment_order(self,i):
        """Create a fresh native plan when an older demonstration plan is full.

        No commit occurs here, so the same path can be exercised and rolled
        back by QA. Only the existing individually registered local-demo
        patient and signing actor are used; no CA/HIS settings are changed.
        """
        from rehab import workflow,api,patient_episode_api as E
        from rehab.demo_adapter_scope import assert_subject,PROVIDER
        from rehab.eligibility import assert_authorized_order
        manager=self.state['users']['manager'];assert frappe.session.user==manager
        patient=self.billing_name('patient-'+str(i));admission=self.billing_name('admission-'+str(i))
        old=frappe.get_doc('Rehab Order',self.billing_name('order-'+str(i)))
        assert old.company==COMPANY and old.patient==patient and old.inpatient_record==admission
        assert_subject(COMPANY,patient,manager,signing=True)
        note=NOTE+' '+DATASET+f' 独立预约计划 {i+1:03}；既有计划和历史执行不变。'
        found=frappe.get_all('Rehab Order',filters={'company':COMPANY,'patient':patient,'clinical_notes':note},pluck='name',limit_page_length=2)
        assert len(found)<=1
        if found:doc=frappe.get_doc('Rehab Order',found[0])
        else:
            assert nowdate()==DAY
            prescription=json.loads(old.prescription_json);prescription['risk']['assessed_at']=str(now_datetime());prescription['risk']['precautions']=NOTE
            doc=frappe.get_doc(dict(doctype='Rehab Order',patient=patient,company=COMPANY,clinical_department=DEPARTMENT,
                clinical_reviewer=manager,therapy_type=old.therapy_type,care_setting='Inpatient',inpatient_record=admission,
                start_date=DAY,end_date=add_days(DAY,30),sessions_planned=1,frequency='【演示】独立预约与停机观察',clinical_notes=note,
                prescription_json=json.dumps(prescription,ensure_ascii=False))).insert()
        assert (doc.patient,doc.company,doc.clinical_department,doc.inpatient_record,doc.therapy_type,doc.sessions_planned,doc.requested_by,doc.clinical_reviewer)==(
            patient,COMPANY,DEPARTMENT,admission,old.therapy_type,1,manager,manager)
        if doc.status=='Draft':workflow.submit_order(doc.name);doc.reload()
        if doc.status=='Pending Review':workflow.review_order(doc.name,'accept',NOTE+' 本地软件身份核对，不是医院CA签章。');doc.reload()
        if doc.status=='Awaiting Signature':api.request_signature(doc.name);doc.reload()
        checked=assert_authorized_order(doc.name);assert checked.signature_provider==PROVIDER and checked.status=='Authorized'
        plans=frappe.get_all('Therapy Plan',filters={'rehab_order':doc.name},pluck='name',limit_page_length=2);assert len(plans)<=1
        plan=frappe.get_doc('Therapy Plan',plans[0]) if plans else frappe.get_doc(dict(doctype='Therapy Plan',patient=patient,company=COMPANY,
            rehab_order=doc.name,start_date=DAY,practitioner=self.billing_name('doctor-person'),
            therapy_plan_details=[dict(therapy_type=doc.therapy_type,no_of_sessions=1)])).insert()
        assert plan.patient==patient and plan.company==COMPANY and len(plan.therapy_plan_details)==1 and plan.therapy_plan_details[0].no_of_sessions==1
        if frappe.get_meta('Therapy Plan').is_submittable and plan.docstatus==0:plan.submit()
        assert plan.docstatus!=2
        E.add_source(self.billing_name('episode-'+str(i)),'orders',doc.name,self.token('appointment-order-link-'+str(i)),NOTE,True)
        return doc.name,plan.name

    def treatment_order(self,i):
        task=self.name('treatment-'+str(i))
        if not task:
            from rehab.assessment_rules import digest
            original=frappe.db.get_value('Rehab Treatment Task',{'request_key':digest({'actor':frappe.session.user,'request_id':self.token('treatment-'+str(i))})},
                ['name','rehab_order','company','patient','scheduled_by','assigned_to','starts_at','equipment','status'],as_dict=True)
            if original:
                assert (original.company,original.patient,original.scheduled_by,original.assigned_to,original.equipment,original.status)==(
                    COMPANY,self.billing_name('patient-'+str(i)),self.state['users']['manager'],self.billing['users'][f'therapist-{i+1:03}'],self.name('equipment-'+str(i)),'Scheduled')
                assert str(original.starts_at)[:10]==DAY
                task=self.remember('treatment-'+str(i),original.name)
        if task:return frappe.db.get_value('Rehab Treatment Task',task,'rehab_order')
        old=self.billing_name('order-'+str(i));doc=frappe.get_doc('Rehab Order',old)
        used=frappe.db.count('Rehab Treatment Task',{'rehab_order':old,'status':['in',['Scheduled','Accepted','Completed']]})
        assert doc.company==COMPANY and doc.clinical_department==DEPARTMENT and doc.status=='Authorized' and used<=doc.sessions_planned
        if used<doc.sessions_planned:return old
        order,plan=self.create_appointment_order(i)
        self.state['objects']['appointment-plan-'+str(i)]=plan
        self.remember('appointment-order-'+str(i),order)
        return order

    def treatment_impacts(self):
        from rehab import scheduling_api as A,operations_v13_api as O,operations_v13_equipment as E
        for i in range(60):
            with acting(self.state['users']['manager']):
                order=self.treatment_order(i);old=frappe.get_doc('Rehab Order',order)
                assert old.company==COMPANY and old.clinical_department==DEPARTMENT and old.status=='Authorized'
                actor=self.billing['users'][f'therapist-{i+1:03}'];room=self.billing_name('room-'+str(i))
                key='equipment-'+str(i)
                if not self.name(key):self.remember(key,frappe.get_doc(dict(doctype='Rehab Resource',resource_name=f'【演示】科室停机观测设备 {i+1:03}',resource_type='Equipment',company=COMPANY,department=DEPARTMENT,enabled=1)).insert().name)
                key='shift-'+str(i)
                if not self.name(key):
                    assert nowdate()==DAY
                    self.remember(key,frappe.get_doc(dict(doctype='Rehab Staff Shift',therapist=actor,company=COMPANY,department=DEPARTMENT,therapy_type=old.therapy_type,
                        starts_at=DAY+' 08:00:00',ends_at=DAY+' 18:00:00',credential_reference=NOTE+' 独立软件角色排班，不是自然人执业资质。',enabled=1)).insert().name)
                key='treatment-'+str(i)
                if not self.name(key):
                    assert nowdate()==DAY and frappe.db.count('Rehab Treatment Task',{'rehab_order':order,'status':['!=','Cancelled']})<old.sessions_planned
                    start=max(get_datetime(DAY+' 09:00:00'),now_datetime()+timedelta(minutes=30));end=start+timedelta(minutes=30)
                    assert str(end)[:10]==DAY and end<=get_datetime(DAY+' 18:00:00')
                    result=A.schedule(order,actor,str(start),str(end),room,self.name('equipment-'+str(i)),notes=NOTE+' 预约原计划剩余时段或独立新演示计划；尚未执行、无收费。',risk_acknowledged=1,request_id=self.token(key))
                    self.remember(key,result['task']['name'])
                key='work-order-'+str(i)
                if not self.name(key):
                    args=dict(device=self.name('equipment-'+str(i)),planned=False,stop=True,reason=NOTE+' 隔离虚拟设备的软件停机案例，请通过工单复核后恢复。',priority='Safety',assignee=self.state['users']['manager'],confirmed=True)
                    resource=E.device(args['device'],'10/02');preview=E.impacts(resource,args);assert preview['complete'] and not preview['started'] and self.name('treatment-'+str(i)) in {r.name for r in preview['rows']}
                    result=O.command('10/02','work_order',self.token(key),COMPANY,DEPARTMENT,dict(args,impact_token=preview['token']))
                    self.remember(key,result['name'])
            self.save()
            if i%5==4:print(json.dumps(dict(stage='scheduled_unstarted_impacted_cases',cases=i+1)),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--site',required=True,choices=['test_rehab_adminv11_20261106','rehab.myyr.top']);parser.add_argument('--apply',action='store_true');args=parser.parse_args()
    assert (args.site=='rehab.myyr.top')==args.apply
    frappe.init(args.site);assert frappe.conf.db_name==('rehab_20261022' if args.apply else args.site)
    if not args.apply:assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
    frappe.connect()
    try:
        frappe.set_user('Administrator');seed=Seed();lock=seed.folder/'seed.lock';assert not lock.is_symlink()
        with lock.open('a') as stream:
            lock.chmod(0o600);fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB);seed.provision();seed.sources();seed.assessments();seed.treatment_impacts()
        print(json.dumps(dict(passed=True,site=args.site,dataset=DATASET,day=DAY,patients_reused=120,assessment_tasks=240,actual_assessment_submissions=120,
            pending_review_orders=60,scheduled_not_started_treatments=60,actual_device_work_orders=60,forced_historical_dates=False,new_treatment_executions=False,outbound_messages=False,demonstration=True)),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
