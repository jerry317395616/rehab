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
    source.path=daily_path;source.data=data
    stable=seed_module.stable
    seed_module.stable=lambda key:stable('business-date:'+day+':'+key)
    seed_module.NOTE+=' 业务日期 '+day+'；系统生成的虚构软件业务演练，不表示真实诊疗或人工工作量。'
    seed_module.MARK+='（'+day+'）'
    # The existing 3-person cohort needs a normal working-day horizon; fail
    # before creating visits when there is no same-day demonstration window.
    if 'schedule_anchor' not in source.data:
        anchor=max(now_datetime().replace(second=0,microsecond=0)+timedelta(minutes=10),get_datetime(day+' 08:00:00'))
        if str(anchor)[11:16]>'14:00':
            raise RuntimeError('当前业务日已无足够时间容纳完整教学队列，请在次日工作窗口生成；不得把过去安排改成今天。')
        source.data['schedule_anchor']=str(anchor)
    return source


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--site',choices=['rehab.myyr.top','test_rehab_adminv11_20261106'],required=True)
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    if (args.site=='rehab.myyr.top')!=args.apply:raise RuntimeError('正式站须明确使用 --apply')
    frappe.init(args.site);frappe.connect()
    try:
        frappe.set_user('Administrator');seed=prepare(args.site)
        for method in ('patients','clinical','workbench','teaching_actors','specialty_tasks'):
            getattr(seed,method)()
        print(json.dumps(dict(passed=True,business_date=seed.data['business_date'],manifest=str(seed.path),
                              original_history_untouched=True,signature_and_execution_guards_preserved=True),ensure_ascii=False))
    finally:frappe.db.rollback();frappe.destroy()


if __name__=='__main__':main()
