"""Actual nonbillable bed allocation and source-bound ward sheet demo outputs."""
import argparse,fcntl,json
from pathlib import Path
from uuid import uuid5,NAMESPACE_URL
import frappe
from frappe.utils import now_datetime
from demo_nursing_workspace_seed import Seed as Nursing,DAY,COMPANY,DEPARTMENT
from demo_personal_workspace_seed import acting

DATASET='REHAB_DEMO_NURSING_SHEET_20261109_V1'
NOTE='【演示】虚构患者的原生床位与治疗单软件样本，不代表真实住院、诊疗、执业资质、医院CA签章或费用。'
READER='Rehab Demo Nursing Sheet Reader'


class Seed:
    def __init__(self):
        self.base=Nursing();self.folder=Path(frappe.get_site_path('private/files/rehab-demo-nursing-sheet')).absolute();assert not self.folder.is_symlink();self.folder.mkdir(mode=0o700,exist_ok=True);self.folder.chmod(0o700)
        self.path=self.folder/(DATASET+'-state.json');assert not self.path.is_symlink()
        self.state=json.loads(self.path.read_text()) if self.path.exists() else dict(site=frappe.local.site,dataset=DATASET,day=DAY,objects={})
        assert self.state['site']==frappe.local.site and self.state['dataset']==DATASET
    def token(self,key):return str(uuid5(NAMESPACE_URL,DATASET+':'+key))
    def name(self,key):return self.state['objects'].get(key)
    def save(self):
        frappe.db.commit();p=self.path.with_suffix('.tmp');assert not p.is_symlink();p.write_text(json.dumps(self.state,ensure_ascii=False,indent=2));p.chmod(0o600);p.replace(self.path)
    def remember(self,key,value):self.state['objects'][key]=value;self.save();return value
    def output_body(self,i):
        return dict(treatment_task=self.base.name('treatment-verify-'+str(i)),copies=1,purpose=NOTE+' 治疗单完整字段、扫码来源与软件输出验证。',reprint_reason=NOTE+' 独立软件输出样本，保留原文件与历史。')
    def verify_cohort(self):
        recipients={user for key,user in self.base.state['users'].items() if key.startswith('nurse-') or key in ('lead','relief','manager')}|{user for key,user in self.base.billing['users'].items() if key.startswith('therapist-')}
        for user in recipients:
            account=frappe.db.get_value('User',user,['enabled','user_type','full_name'],as_dict=True)
            assert user.endswith('@example.invalid') and account.enabled and account.user_type=='System User' and account.full_name.startswith('【演示】')
            for dt,value in (('Company',COMPANY),('Medical Department',DEPARTMENT)):
                rows=frappe.get_all('User Permission',filters={'user':user,'allow':dt},fields=['for_value','apply_to_all_doctypes'])
                assert {r.for_value for r in rows}=={value} and any(r.apply_to_all_doctypes for r in rows),'Unexpected demo staff scope'
        for i in range(60):
            person=frappe.get_doc('Patient',self.base.original('patient-'+str(i)));doc=frappe.get_doc('Inpatient Record',self.base.original('admission-'+str(i)))
            assert person.patient_name.startswith('【演示】') and person.inpatient_record==doc.name and doc.patient==person.name and doc.company==COMPANY and doc.medical_department==DEPARTMENT and doc.status=='Admitted'
        return recipients
    def provision(self):
        from frappe.permissions import add_permission,get_rights
        from rehab.install import ensure_roles
        from rehab.ward_nursing_scope import ROLE
        recipients=self.verify_cohort()
        assert not frappe.get_all('DocPerm',filters={'role':READER},pluck='name',limit_page_length=1),'Unexpected standard demo reader grant'
        for row in frappe.get_all('Custom DocPerm',filters={'role':READER},fields=['name','parent']):
            assert row.parent in ('Inpatient Record','Healthcare Service Unit'),'Unexpected demo reader doctype'
            existing=frappe.get_doc('Custom DocPerm',row.name)
            assert not any(existing.get(right) for right in get_rights(row.parent) if right not in ('read','select','print')) and not existing.mask,'Unexpected demo reader right'
        ensure_roles()
        if not frappe.db.exists('Role',READER):frappe.get_doc(dict(doctype='Role',role_name=READER,desk_access=1)).insert()
        assert set(frappe.get_all('Has Role',filters={'role':READER,'parenttype':'User'},pluck='parent'))<=recipients
        for dt,fields in {'Inpatient Record':{'patient','company','status','inpatient_occupancies'},'Healthcare Service Unit':{'company','healthcare_service_unit_name'}}.items():
            for level in {0}|{f.permlevel or 0 for f in frappe.get_meta(dt).fields if f.fieldname in fields}:
                if not frappe.db.exists('Custom DocPerm',{'parent':dt,'role':READER,'permlevel':level}):
                    created=add_permission(dt,READER,level,'read');permission=frappe.get_doc('Custom DocPerm',created)
                    for right in get_rights(dt):permission.set(right,int(right in ('read','select')))
                    permission.mask=0;permission.save()
            name=frappe.db.get_value('Custom DocPerm',{'parent':dt,'role':READER,'permlevel':0},'name');doc=frappe.get_doc('Custom DocPerm',name)
            if not doc.print:doc.print=1;doc.save()
        for key,user in self.base.state['users'].items():
            if key.startswith('nurse-') or key in ('lead','relief'):frappe.get_doc('User',user).add_roles(ROLE,READER)
            elif key=='manager':frappe.get_doc('User',user).add_roles(READER)
        for key,user in self.base.billing['users'].items():
            if key.startswith('therapist-'):frappe.get_doc('User',user).add_roles(READER)
        self.save()
    def beds(self):
        from rehab.inpatient_context import current_admission
        title='【演示】康复治疗单虚拟床位（不计费）'
        if not frappe.db.exists('Healthcare Service Unit Type',title):frappe.get_doc(dict(doctype='Healthcare Service Unit Type',service_unit_type=title,inpatient_occupancy=1,is_billable=0,allow_appointments=0,description=NOTE)).insert()
        kind=frappe.get_doc('Healthcare Service Unit Type',title);assert kind.inpatient_occupancy and not kind.is_billable
        for i in range(60):
            patient=self.base.original('patient-'+str(i));admission=self.base.original('admission-'+str(i))
            person=frappe.get_doc('Patient',patient);doc=frappe.get_doc('Inpatient Record',admission)
            assert person.patient_name.startswith('【演示】') and person.inpatient_record==admission and doc.patient==patient and doc.company==COMPANY and doc.status=='Admitted'
            admitted=doc.admitted_datetime;current=current_admission(patient,COMPANY,admission)
            if current['state']=='current':
                assert current['bed_name'].startswith('【演示】');self.remember('bed-'+str(i),current['bed'])
            else:
                assert current['state']=='no_current_bed',current
                label='【演示】康复治疗单床位 '+str(i+1).zfill(3);bed=self.name('bed-'+str(i)) or frappe.db.get_value('Healthcare Service Unit',{'healthcare_service_unit_name':label,'company':COMPANY},'name')
                if not bed:bed=frappe.get_doc(dict(doctype='Healthcare Service Unit',healthcare_service_unit_name=label,company=COMPANY,service_unit_type=title,is_group=0,inpatient_occupancy=1,service_unit_capacity=1,occupancy_status='Vacant')).insert().name
                unit=frappe.get_doc('Healthcare Service Unit',bed);assert unit.company==COMPANY and unit.service_unit_type==title and unit.occupancy_status=='Vacant'
                doc.transfer(bed,str(now_datetime()));doc.reload()
                actual=current_admission(patient,COMPANY,admission);assert actual['state']=='current' and actual['bed']==bed,actual
                assert doc.admitted_datetime==admitted and person.inpatient_record==admission
                self.remember('bed-'+str(i),bed)
            if i%10==9:print(json.dumps(dict(stage='native_nonbillable_bed_allocations',cases=i+1)),flush=True)
    def outputs(self):
        from rehab import nursing_workspace_api as W
        manager=self.base.state['users']['manager']
        with acting(manager):
            for i in range(60):
                label='sheet-'+str(i)
                if self.name(label):continue
                request=self.token(label);old=W.receipt('nursing_sheet_print',request)
                if old['found']:result=old['result']
                else:
                    body=self.output_body(i)
                    preview=W.sheet_preview(body)
                    result=W.command('nursing_sheet_print',request,dict(body,token=preview['token'],confirmed=True))['result']
                assert result['barcode'].startswith('RHB-SHEET:');self.remember(label,result['name'])
                if i%10==9:print(json.dumps(dict(stage='source_bound_full_treatment_sheets',cases=i+1)),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--site',required=True,choices=['test_rehab_adminv11_20261106','rehab.myyr.top']);p.add_argument('--apply',action='store_true');p.add_argument('--phase',choices=['all','foundations','outputs'],default='all');args=p.parse_args()
    assert (args.site=='rehab.myyr.top')==args.apply
    frappe.init(args.site);assert frappe.conf.db_name==('rehab_20261022' if args.apply else args.site)
    if not args.apply:assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
    frappe.connect()
    try:
        frappe.set_user('Administrator');seed=Seed();path=seed.folder/'seed.lock';assert not path.is_symlink()
        with path.open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);path.chmod(0o600)
            if args.phase in ('all','foundations'):seed.provision();seed.beds()
            if args.phase in ('all','outputs'):seed.outputs()
        print(json.dumps(dict(passed=True,site=args.site,dataset=DATASET,phase=args.phase,demonstration=True,original_admission_dates_retained=True,new_treatment_executions=False,new_fees=False,hospital_ca=False)),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
