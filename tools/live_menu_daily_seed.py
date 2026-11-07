"""Create date-owned software scenarios without moving any historical records.

Only the exact isolated demonstration institution and its existing fictitious
identities are accepted. Native APIs still enforce care, resource, signature and
execution rules. No treatment execution, charge, HIS receipt or CA signature is
generated. This command is explicit, not an automatic request-side database write.
"""
import argparse
import copy
from datetime import timedelta
import importlib.util
import json
from pathlib import Path
import frappe
from frappe.utils import get_datetime, nowdate, now_datetime


def prepare(site):
    path=Path(__file__).with_name('live_menu_data_seed.py')
    spec=importlib.util.spec_from_file_location('rehab_date_owned_demo_seed',path)
    seed_module=importlib.util.module_from_spec(spec);spec.loader.exec_module(seed_module)
    source=seed_module.Seed(site)
    day=nowdate()
    # Validate every reused identity before the first mutation; never repurpose
    # a clinical institution or a renamed real patient as a demo cohort.
    for index in range(60):
        patient=source.name(f'patient-{index}')
        assert patient and frappe.db.get_value('Patient',patient,'patient_name').startswith('【演示】')
        actor=source.name(f'teaching-actor-{index}')
        user=frappe.db.get_value('User',actor,['enabled','full_name'],as_dict=True)
        assert actor.endswith('@example.invalid') and user.enabled and user.full_name.startswith('【演示】')
        entry=source.data['objects'][f'patient-{index}']['encounter']
        dt='Patient Encounter' if entry.startswith('pe:') else 'Inpatient Record'
        original=frappe.get_doc(dt,entry[3:])
        assert original.patient==patient and original.company==seed_module.COMPANY
        if dt=='Inpatient Record':assert original.status=='Admitted','不为已出院患者重新生成在治安排'
    daily_path=source.path.with_name(seed_module.DATASET+'-daily-'+day+'-'+site+'.json')
    if daily_path.exists():
        data=json.loads(daily_path.read_text(encoding='utf-8'))
        assert data['dataset']==seed_module.DATASET and data['site']==site and data['business_date']==day
    else:
        data=copy.deepcopy(source.data)
        data.update(business_date=day,stages=[])
        data.pop('schedule_anchor',None)
        for index in range(60):
            key=f'patient-{index}'
            dependent=('order','shift','task','nursing','assessment-report','assessment-pending','plan','personal-task','personal-message')
            for suffix in dependent:data['objects'].pop(key+'-'+suffix,None)
            # Each outpatient day has its own native visit and rehabilitation
            # episode. Existing inpatient visit/episode identities stay intact.
            if data['objects'][key]['encounter'].startswith('pe:'):
                data['objects'].pop(key+'-visit',None);data['objects'].pop(key+'-episode',None)
            data['objects'].pop(f'teaching-actor-{index}-assessment',None)
            data.pop(f'specialty-anchor-{index}',None)
            for domain in ('TCM','PT','Speech','VR'):
                for suffix in ('order','shift','task'):
                    data['objects'].pop(f'specialty-{domain}-{index}-{suffix}',None)
    for index in range(60):
        key=f'cancellation-history-{index}'
        value=data['objects'].get(key+'-task')
        actual=frappe.db.get_value('Rehab Treatment Task',value['name'],'starts_at') if value else None
        if not actual or str(actual)[:10]!=day:
            for suffix in ('order','shift','task'):data['objects'].pop(key+'-'+suffix,None)
        for suffix in ('communication-draft','communication-signing'):
            document=f'patient-{index}-'+suffix
            value=data['objects'].get(document)
            created=frappe.db.get_value('Rehab Document Workspace',value['name'],'creation') if value else None
            if not created or str(created)[:10]!=day:data['objects'].pop(document,None)
    source.original_data=copy.deepcopy(source.data)
    source.path=daily_path;source.data=data;source.runtime=seed_module
    stable=seed_module.stable
    seed_module.stable=lambda key:stable('business-date:'+day+':'+key)
    seed_module.NOTE+=' 业务日期 '+day+'；系统生成的虚构软件业务演练，不表示真实诊疗或人工工作量。'
    seed_module.MARK+='（'+day+'）'
    # Keep a normal same-day demonstration window for all specialist steps; fail
    # before creating visits when there is no same-day demonstration window.
    if 'schedule_anchor' not in source.data:
        anchor=max(now_datetime().replace(second=0,microsecond=0)+timedelta(minutes=10),get_datetime(day+' 08:00:00'))
        if str(anchor)[11:16]>'14:00':
            raise RuntimeError('当前业务日已无足够时间容纳完整教学队列，请在次日工作窗口生成；不得把过去安排改成今天。')
        source.data['schedule_anchor']=str(anchor)
    return source


def clinical(seed):
    """Each fictitious therapist keeps their original one-patient native scope.

    Existing roster slots are not overwritten or bypassed. Sixty independent
    teaching therapists/resources avoid collisions with the hospital roster.
    """
    from frappe import share
    from rehab import workflow,scheduling_api,nursing_api,patient_episode_api as episodes
    m=seed.runtime;anchor=get_datetime(seed.data['schedule_anchor'])
    reviewer='rehab_demo_reviewer_20261025@example.invalid';nurse='rehab_demo_nurse_20261025@example.invalid'
    for index in range(60):
        key=f'patient-{index}';patient=seed.name(key);entry=seed.data['objects'][key]['encounter']
        actor=seed.name(f'teaching-actor-{index}');episode=seed.name(key+'-episode')
        original=frappe.get_doc('Rehab Order',seed.original_data['objects'][key+'-order']['name'])
        assert original.company==m.COMPANY and original.patient==patient
        share.add('Patient Encounter' if entry.startswith('pe:') else 'Inpatient Record',entry[3:],user=actor,read=1,write=0,share=0,notify=0)
        if not seed.name(key+'-order'):
            prescription=json.loads(original.prescription_json)
            prescription['risk']['assessed_at']=str(now_datetime())
            prescription['risk']['precautions']=m.NOTE
            order=frappe.get_doc(dict(doctype='Rehab Order',patient=patient,company=m.COMPANY,clinical_department=m.DEPARTMENT,
                therapy_type=original.therapy_type,clinical_reviewer=reviewer,care_setting=original.care_setting,
                patient_encounter=entry[3:] if entry.startswith('pe:') else None,inpatient_record=entry[3:] if entry.startswith('ip:') else None,
                start_date=nowdate(),end_date=frappe.utils.add_days(nowdate(),30),sessions_planned=30,
                frequency='【演示】当日独立软件场景',clinical_notes=m.NOTE,prescription_json=json.dumps(prescription,ensure_ascii=False))).insert()
            workflow.submit_order(order.name)
            with m.acting(reviewer):workflow.review_order(order.name,'accept',m.NOTE)
            seed.remember(key+'-order','Rehab Order',order.name)
        order=seed.name(key+'-order');start=anchor+timedelta(minutes=(index//20)*5)
        seed.insert(key+'-shift','Rehab Staff Shift',therapist=actor,company=m.COMPANY,department=m.DEPARTMENT,
                    therapy_type=original.therapy_type,starts_at=start-timedelta(minutes=30),ends_at=start+timedelta(minutes=50),credential_reference=m.NOTE,enabled=1)
        if not seed.name(key+'-task'):
            value=scheduling_api.schedule(order,actor,str(start),str(start+timedelta(minutes=20)),seed.name(f'specialty-room-{index}'),
                       notes=m.NOTE,risk_acknowledged=1,request_id=m.stable(key+'-task'))
            seed.remember(key+'-task','Rehab Treatment Task',value['task']['name'])
        if not seed.name(key+'-nursing'):
            value=nursing_api.assign(seed.name(key+'-task'),nurse,request_id=m.stable(key+'-nursing'))
            seed.remember(key+'-nursing','Rehab Nursing Task',value['task']['name'])
        episodes.add_source(episode,'orders',order,m.stable(key+'-link-order'),m.NOTE,True)
        if index%10==9:seed.commit('daily-clinical-'+str(index+1))
    seed.commit('daily_clinical')


def workbench(seed):
    """Remind the original open tasks; never clone overdue pending assessments."""
    from rehab import workbench_v15_api as W
    m=seed.runtime
    for index in range(60):
        key=f'patient-{index}-personal-message'
        if not seed.name(key):
            name=seed.original_data['objects'][f'patient-{index}-personal-task']['name']
            task=frappe.get_doc('Rehab Assessment Task',name)
            assert task.assigned_to=='Administrator' and task.status not in ('Completed','Cancelled')
            result=W.command('nudge',m.stable(key),dict(kind='assessment',name=name,version=str(task.modified),confirmed=True))
            seed.remember(key,'Rehab Workbench Entry',result['name'])
        if index%10==9:seed.commit('daily-workbench-'+str(index+1))
    seed.commit('daily_workbench')


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--site',choices=['rehab.myyr.top','test_rehab_adminv11_20261106'],required=True)
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    if (args.site=='rehab.myyr.top')!=args.apply:raise RuntimeError('正式站须明确使用 --apply')
    frappe.init(args.site);frappe.connect()
    try:
        frappe.set_user('Administrator');seed=prepare(args.site)
        seed.patients();clinical(seed);workbench(seed)
        for method in ('teaching_actors','specialty_tasks','cancellation_history','documents'):
            getattr(seed,method)()
        print(json.dumps(dict(passed=True,business_date=seed.data['business_date'],manifest=str(seed.path),
                              original_history_untouched=True,signature_and_execution_guards_preserved=True),ensure_ascii=False))
    finally:frappe.db.rollback();frappe.destroy()


if __name__=='__main__':main()
