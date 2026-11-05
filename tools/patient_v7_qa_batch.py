"""Actual mixed-result dispatch and multiple risk lines sharing one assessment."""
import json
from pathlib import Path
from uuid import uuid4
import frappe,rehab
from frappe.utils import nowdate,add_days
OPS=Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
assert Path(rehab.__file__).resolve().is_relative_to(OPS/'v6-candidate')
frappe.init('test_rehab_outday_20261101');frappe.connect();checks=[]
try:
    assert frappe.conf.db_name=='test_rehab_outday_20261101' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import patient_v7_api as a,screening_api as S,assessment_api as A
    f=json.loads((OPS/'v7-patient-fixture.json').read_text());doctor=f['users']['doctor']['user'];reviewer=f['users']['receiver']['user'];frappe.set_user(doctor)
    frappe.local.session.data.csrf_token='qa-internal-call-only'
    def cmd(action,data):
        value=a.command(action,str(uuid4()),a.serial(data));frappe.db.commit();return value
    def good(label):checks.append(label);print('PASS',label,flush=True)
    published=S.get_rules(company=f['company'],status='Published')['rules'];base=S.get_rule(published[0]['name'])['content']
    def create_case(confirm):
        frappe.set_user(doctor);content=dict(base,title='【演示】批量去重核验-'+uuid4().hex[:8],recipient=doctor,automatic=False,valid_from=nowdate(),review_due_on=add_days(nowdate(),30),care_setting='Inpatient')
        value=S.create_rule(f['company'],content,str(uuid4()));row=value['rule'];value=S.change_rule(row['name'],str(row['modified']),'submit','【演示】独立审核',assigned_reviewer=reviewer)
        frappe.set_user(reviewer);row=value['rule'];value=S.change_rule(row['name'],str(row['modified']),'publish','【演示】核对规则来源',confirmed=True);frappe.db.commit();frappe.set_user(doctor)
        row=cmd('screen_record',dict(kind='inpatient',source=f['encounter'][3:],rule=value['rule']['name']))
        if confirm:
            detail=a.screening_evidence('inpatient',row['name']);cmd('screen_confirm',dict(kind='inpatient',name=row['name'],expected_modified=detail['case']['modified'],source_digest=detail['current']['source_digest'],reason='【演示】实际核对来源'))
        return dict(kind='inpatient',name=row['name'])
    first=create_case(True);second=create_case(False);template=frappe.db.get_value(A.TASK,f['assessment_task'],'assessment_template');assign=[dict(template=template,assignee=doctor,role='Rehab Physician')]
    query=dict(patient=f['patient'],assigned_to=doctor,assessment_template=template,status=['in',['Assigned','In Progress']],stage='Interim')
    count=frappe.db.count(A.TASK,query);plan=a.screening_assign_preview([first,second],assign,'Interim',add_days(nowdate(),2),f['team'])
    assert plan['rows'][0]['valid'] and not plan['rows'][1]['valid'];good('mixed batch preflight distinguishes eligible and unreviewed cases')
    receipt=cmd('screen_assign',dict(items=[first,second],assignments=assign,stage='Interim',due_date=add_days(nowdate(),2),responsible_team=f['team'],token=plan['token']))
    assert receipt['status']=='Partial' and receipt['rows'][0]['success'] and not receipt['rows'][1]['success'];good('partial result preserves successful patient and reports actual failure')
    assert frappe.db.count(A.TASK,query)==count+plan['rows'][0]['new_count'];assert a.screening_evidence('inpatient',second['name'])['case']['status']=='New';good('failed patient gets no task and original screening state is retained')
    detail=a.screening_evidence('inpatient',second['name']);cmd('screen_confirm',dict(kind='inpatient',name=second['name'],expected_modified=detail['case']['modified'],source_digest=detail['current']['source_digest'],reason='【演示】补齐专业核实'))
    third=create_case(True);query['stage']='Final';count=frappe.db.count(A.TASK,query);plan=a.screening_assign_preview([second,third],assign,'Final',add_days(nowdate(),2),f['team'])
    assert plan['rows'][1]['duplicate_of']==second['name'];good('two risk lines from same visit preview one assessment destination')
    receipt=cmd('screen_assign',dict(items=[second,third],assignments=assign,stage='Final',due_date=add_days(nowdate(),2),responsible_team=f['team'],token=plan['token']))
    assert receipt['status']=='Applied' and all(r['success'] for r in receipt['rows']);assert receipt['rows'][0]['tasks'][0]['name']==receipt['rows'][1]['tasks'][0]['name'];good('same-visit risk lines share the actual created or reused assessment task')
    assert frappe.db.count(A.TASK,query)==count+plan['rows'][0]['new_count'];good('batch never creates a duplicate assessment for repeated patient visit')
    (OPS/'v7-batch-results.json').write_text(json.dumps(dict(checks=checks),ensure_ascii=False));print('RESULT',len(checks),'passed 0 failed',flush=True)
finally:frappe.db.rollback();frappe.destroy()
