"""Explicit native order-to-task/course episode propagation, never date inference."""
import json,traceback
from pathlib import Path
from uuid import uuid4
import frappe,rehab
O=Path('/home/zyd/frappe/operations/rehab-v10-20261106')
assert Path(rehab.__file__).resolve().is_relative_to(O/'candidate')
frappe.init('test_rehab_v10_20261106');frappe.connect();checks=[]
def check(label,value=True):
    assert value,label
    checks.append(label);print('PASS',label,flush=True)
def denied(fn):
    try:fn()
    except (frappe.PermissionError,frappe.ValidationError):frappe.clear_messages();return True
    raise AssertionError('Expected explicit scope rejection')
try:
    assert frappe.conf.db_name=='test_rehab_v10_20261106' and frappe.conf.pause_scheduler
    from rehab import document_v10_sources as Src,document_v10_documents as D,document_v10_signing as G,document_v10_store as S,patient_episode_api as E
    f=json.loads(Path('/home/zyd/frappe/operations/rehab-discharge-20261102/v9-treatment-fixture.json').read_text())
    frappe.set_user('Administrator');frappe.local.session.data.csrf_token='v10-qa-only'
    native=Src.read_source('Rehab Treatment Task',f['v9_browser_task']);assert not native['patient_episode']
    bound=Src.read_source('Rehab Treatment Task',f['v9_browser_task'],f['patient'],f['encounter'],f['episode'])
    check('task without execution episode inherits only its explicitly linked native order',bound['patient_episode']==f['episode'] and bound['company']==f['company'])
    execution=Src.read_source('Rehab Treatment Task',f['v9_ended_task'],f['patient'],f['encounter'],f['episode'])
    check('actual execution keeps its exact documented episode',execution['patient_episode']==f['episode'])
    course=None
    for name in frappe.get_all('Rehab Care Course',filters={'patient':f['patient']},pluck='name',limit_page_length=100):
        try:
            source=Src.read_source('Rehab Care Course',name)
            if source['encounter_key']==f['encounter'] and source['company']==f['company']:course=source;break
        except (frappe.PermissionError,frappe.ValidationError):frappe.clear_messages()
    assert course,'No isolated native care-course fixture in the selected visit'
    order=frappe.db.get_value('Rehab Care Course',course['name'],'rehab_order');frappe.db.savepoint('episode_scope_fixture')
    link=frappe.db.get_value(E.LINK,{'episode':f['episode'],'section':'orders','source_name':order,'status':'Active'},'name')
    if not link:link=E.add_source(f['episode'],'orders',order,str(uuid4()),'【演示】明确原生医嘱关系的独立QA',True)['link']['name']
    scoped=Src.read_source('Rehab Care Course',course['name'],f['patient'],f['encounter'],f['episode'])
    check('native course inherits an explicitly linked order in same patient visit company',scoped['patient_episode']==f['episode'])
    detail=D.detail('Rehab Care Course|'+course['name'],f['episode'])
    check('source detail retains selected explicit episode and scope digest',detail['patient_episode']==f['episode'] and detail['source']['digest']==scoped['digest'])
    link_doc=frappe.get_doc(E.LINK,link);E.withdraw_source(link,str(link_doc.modified),'【演示】验证撤回原链接后范围失效')
    check('withdrawn explicit order link denies course in that episode',denied(lambda:Src.read_source('Rehab Care Course',course['name'],f['patient'],f['encounter'],f['episode'])))
    check('wrong patient cannot borrow valid explicit order linkage',denied(lambda:Src.read_source('Rehab Care Course',course['name'],'INVALID-PATIENT',f['encounter'],f['episode'])))
    frappe.db.rollback(save_point='episode_scope_fixture')
    (O/'v10-episode-source-qa.json').write_text(json.dumps(dict(checks=len(checks),task=f['v9_browser_task'],course=course['name'],mutations='rolled back native episode test links')))
    print('V10_EPISODE_SOURCE_QA_OK '+str(len(checks)))
except Exception:frappe.db.rollback();traceback.print_exc();raise
finally:frappe.db.rollback();frappe.destroy()
