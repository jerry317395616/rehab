"""Targeted department/read/reviewer scope checks on the isolated V10 QA site."""
import json
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch
import frappe,rehab
from frappe.utils import nowdate,add_days
O=Path('/home/zyd/frappe/operations/rehab-v10-20261106')
assert Path(rehab.__file__).resolve().is_relative_to(O/'candidate')
frappe.init('test_rehab_v10_20261106');frappe.connect();checks=[]
def check(label,condition=True):
    assert condition,label
    checks.append(label);print('PASS '+label,flush=True)
def denied(fn,message=''):
    mark='scope_'+uuid4().hex[:10];frappe.db.savepoint(mark)
    try:fn()
    except (frappe.PermissionError,frappe.ValidationError) as error:
        if message:assert message in str(error),str(error)
        frappe.db.rollback(save_point=mark);frappe.clear_messages();return True
    raise AssertionError('Expected scope rejection')
try:
    assert frappe.conf.db_name=='test_rehab_v10_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import document_v10_api as A,document_v10_store as S,document_v10_quality as Q,document_v10_metrics as M
    fixture=json.loads(Path('/home/zyd/frappe/operations/rehab-discharge-20261102/v9-treatment-fixture.json').read_text())
    made=json.loads((O/'v10-quality-results.json').read_text())['created']
    doctor=fixture_doctor=fixture['users']['doctor']['user'];frappe.set_user('Administrator')
    original_roles=set(frappe.get_roles(doctor));seed=S.read(made['rule']);definition=S.value(seed)
    company=seed.company;department=definition['department'];suffix=uuid4().hex[:8];label='【演示】科室范围回归 '+suffix
    check('existing fixture doctor has native department access',Q.scope(company,department,doctor))
    other=next(n for n in frappe.get_all('Medical Department',pluck='name') if n!=department)
    limited='qa_v10_scope_'+suffix+'@example.invalid'
    frappe.get_doc(dict(doctype='User',email=limited,first_name=label,enabled=1,user_type='System User',send_welcome_email=0,roles=[dict(role=r) for r in original_roles if r not in ('All','Guest','Rehab Manager','Rehab Auditor','System Manager')])).insert(ignore_permissions=True)
    frappe.get_doc(dict(doctype='User Permission',user=limited,allow='Medical Department',for_value=department,apply_to_all_doctypes=1)).insert(ignore_permissions=True)
    frappe.db.commit();frappe.clear_cache(user=limited)
    check('narrowed role clone has no extra privileges',set(frappe.get_roles(limited))<=original_roles and Q.scope(company,department,limited) and not Q.scope(company,other,limited) and not Q.scope(company,'',limited) and 'Rehab Auditor' not in frappe.get_roles(limited))
    doctor=limited
    from rehab import assessment_api as native_assessment
    source_task=frappe.get_doc('Rehab Assessment Task',made['task'])
    assigned=native_assessment.assign_assessments(patient=fixture['patient'],company=company,care_setting=source_task.care_setting,department=department,stage='Initial',due_date=add_days(nowdate(),-1),assignments=[dict(template=source_task.assessment_template,assignee=doctor,role='Rehab Physician')],remarks=label,request_id='scope-'+suffix,inpatient_record=source_task.inpatient_record,patient_encounter=source_task.patient_encounter)
    own_task=assigned['tasks'][0]['name'];frappe.db.commit()
    cmd=lambda action,data:A.command(action,str(uuid4()),data)
    fresh=lambda name:dict(name=name,expected_modified=str(S.read(name).modified))
    rules={}
    for key,scope in [('department',department),('institution',''),('other',other)]:
        data=dict(definition,company=company,department=scope,title=label+' '+key,rule_code='SCOPE-'+suffix+'-'+key)
        rules[key]=cmd('metric_save',data)['name'];frappe.db.commit()
    frappe.set_user(doctor)
    rows=M.queue(dict(company=company,search=label))['rows'];names={r['name'] for r in rows}
    check('unfiltered doctor queue returns readable department rules',rules['department'] in names and rules['institution'] not in names)
    check('doctor reads department rule without Auditor',M.detail(rules['department'])['record']['name']==rules['department'])
    check('doctor cannot directly read institution rule',denied(lambda:M.detail(rules['institution'])))
    frappe.set_user(limited)
    rows=M.queue(dict(company=company,search=label,department=department))['rows']
    check('explicit department filter retains only matching readable rules',{r['name'] for r in rows}=={rules['department']})
    check('explicit unauthorized department filter is rejected',denied(lambda:M.queue(dict(company=company,department=other))))
    check('quality list applies the same explicit scope gate',denied(lambda:Q.queue(dict(company=company,department=other),1)))
    frappe.set_user('Administrator')
    rows=S.records(['QCRule'],dict(company=company,search=label,department=department))['rows']
    check('shared records filters content department before pagination',{r['name'] for r in rows}=={rules['department']})
    # Exercise the real calculation and submit gates; only queue dispatch is
    # replaced, and the identical production job consumes real source records.
    for key in ('department','institution'):
        with patch('frappe.enqueue',return_value={}):
            trial=cmd('metric_trial',dict(fresh(rules[key]),starts_on=add_days(nowdate(),-1),ends_on=nowdate()))['name']
        frappe.db.commit();M.calculate_job(trial);frappe.set_user('Administrator')
        check('real '+key+' rule trial has valid source denominator',S.read(trial).status=='Succeeded' and S.value(S.read(trial))['denominator']>0)
    check('institution rule rejects department-only reviewer',denied(lambda:cmd('metric_submit',dict(fresh(rules['institution']),reviewer=doctor,note=label,confirmed=True)),'质控范围'))
    check('department scope alone cannot authorize inaccessible trial sources',denied(lambda:cmd('metric_submit',dict(fresh(rules['department']),reviewer=doctor,note=label,confirmed=True))))
    submitted=cmd('metric_submit',dict(fresh(rules['department']),reviewer=fixture_doctor,note=label,confirmed=True));frappe.db.commit()
    frappe.set_user(fixture_doctor);check('legal unchanged fixture role can open assigned rule review',M.detail(submitted['name'])['capabilities']['can_review'])
    with patch('rehab.document_v10_sources.read_source',side_effect=frappe.PermissionError):
        check('approval denies revoked trial-source read access',denied(lambda:cmd('metric_review',dict(fresh(rules['department']),decision='approve',effective_at=add_days(nowdate(),1),note=label,confirmed=True))))
    frappe.set_user('Administrator')
    notification=frappe.get_all('Notification Log',filters={'document_type':S.RECORD,'document_name':rules['department'],'for_user':fixture_doctor},fields=['link'],order_by='creation desc',limit_page_length=1)
    check('rule review notification routes to module 05',bool(notification) and notification[0].link=='/rehab/07/05?record='+rules['department'])
    exclusions={}
    for key,scope in [('department',department),('institution','')]:
        with patch('frappe.enqueue',return_value={}):
            batch=cmd('qc_run',dict(company=company,department=scope,starts_on=add_days(nowdate(),-1),ends_on=nowdate(),rule_names=[made['rule']],patient=fixture['patient']))['name']
        frappe.db.commit();Q.run_batch(batch);frappe.set_user('Administrator')
        hits=Q.detail(batch)['hits'];hit=next(r for r in hits if any(ref['name']==own_task for ref in r['content']['source_refs']))
        exclusions[key]=cmd('qc_exclusion_save',dict(hit=hit['name'],reason=label,evidence=hit['content']['source_refs']))['name'];frappe.db.commit()
    check('institution exclusion rejects department-only reviewer',denied(lambda:cmd('qc_exclusion_submit',dict(fresh(exclusions['institution']),reviewer=doctor,confirmed=True)),'质控机构'))
    cmd('qc_exclusion_submit',dict(fresh(exclusions['department']),reviewer=doctor,confirmed=True));frappe.db.commit()
    frappe.set_user(doctor);check('legal original role can read department exclusion review',Q.detail(exclusions['department'])['capabilities']['can_review'])
    list_rows=Q.queue(dict(company=company,kind='QCExclusion'),1)['rows'];listed={r['name'] for r in list_rows}
    check('quality unfiltered list safely omits institution records',exclusions['department'] in listed and exclusions['institution'] not in listed)
    frappe.set_user('Administrator')
    for key,menu in [(exclusions['department'],'03'),(made['issue'],'04')]:
        notice=S.notify(S.read(key),doctor if menu=='03' else fixture_doctor,label+' 路由核对')
        check('actual notification routes to module '+menu,frappe.db.get_value('Notification Log',notice['name'],'link')=='/rehab/07/'+menu+'?record='+key)
    check('existing doctor roles remain unchanged',set(frappe.get_roles(fixture_doctor))==original_roles)
    frappe.db.commit();(O/'v10-scope-results.json').write_text(json.dumps(dict(checks=checks,failures=[])))
    print('RESULT '+str(len(checks))+' passed 0 failed',flush=True)
finally:frappe.db.rollback();frappe.destroy()
