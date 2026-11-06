"""Validate attachment/source version mismatch against real private files on V10 QA."""
import json
from pathlib import Path
from uuid import uuid4
import frappe,rehab
from frappe.utils import nowdate,now_datetime
from frappe.utils.file_manager import save_file
O=Path('/home/zyd/frappe/operations/rehab-v10-20261106')
assert Path(rehab.__file__).resolve().is_relative_to(O/'candidate')
frappe.init('test_rehab_v10_20261106');frappe.connect()
try:
    assert frappe.conf.db_name=='test_rehab_v10_20261106' and frappe.conf.pause_scheduler
    from rehab import assessment_api as A,document_v10_store as S,document_v10_rectification as R
    made=json.loads((O/'v10-quality-results.json').read_text())['created'];frappe.set_user('Administrator')
    old=frappe.get_doc('Rehab Assessment Task',made['task']);issue=S.read(made['issue'])
    result=A.assign_assessments(patient=old.patient,company=old.company,department=old.department,care_setting=old.care_setting,stage='Initial',due_date=nowdate(),assignments=[dict(template=old.assessment_template,assignee=old.assigned_to,role=old.assigned_role)],remarks='【演示】仅附件版本错配接口核验',request_id='v10-file-'+uuid4().hex,inpatient_record=old.inpatient_record,patient_encounter=old.patient_encounter)
    task=result['tasks'][0]['name'];file=save_file('v10-quality-demo-evidence-'+uuid4().hex[:8]+'.txt','【演示】仅工程验证的原始草稿附件。'.encode('utf-8'),'Rehab Assessment Task',task,is_private=1)
    evidence=R.file_evidence(file.name,issue);assert evidence['name']==file.name;print('PASS private evidence captures its actual source version',flush=True);frappe.db.commit()
    frappe.set_user(old.assigned_to);native=A._read_task(task)
    A.submit_assessment(task,[dict(idx=r.idx,answered=1,score=r.minimum_score or 0) for r in native.responses],conclusion='【演示】附件形成后产生新版',expected_modified=str(native.modified),assessed_at=str(now_datetime()));frappe.db.commit()
    frappe.set_user('Administrator')
    try:R.file_evidence(file.name,S.read(made['issue']),evidence)
    except frappe.ValidationError:frappe.clear_messages();print('PASS V0 attachment is rejected against later V1 source',flush=True)
    else:raise AssertionError('Old attachment incorrectly rebound to new source')
    (O/'v10-quality-attachments-results.json').write_text(json.dumps(dict(checks=['private evidence captures its actual source version','V0 attachment rejected against later V1 source'],failures=[])))
    print('RESULT 2 passed 0 failed',flush=True)
finally:frappe.db.rollback();frappe.destroy()
