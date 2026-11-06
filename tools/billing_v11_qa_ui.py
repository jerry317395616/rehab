"""UI fixtures on real read-only clinical sources, synthetic HIS receipt only."""
import sys,os,json
from pathlib import Path
from contextlib import ExitStack
from unittest.mock import patch
from uuid import uuid4
base=Path('/home/zyd/frappe/operations/rehab-v11-20261106');candidate=base/'candidate'
sys.path.insert(0,str(candidate));os.chdir('/home/zyd/frappe/rehab-bench/sites')
import frappe
from frappe.utils import now_datetime,nowdate
frappe.init('test_rehab_v11_20261106');frappe.connect();frappe.set_user('Administrator')
assert Path(__file__).resolve().is_relative_to(candidate) and frappe.conf.pause_scheduler and frappe.conf.mute_emails
from rehab import billing_v11_api as A,billing_v11_store as S,billing_v11_provider as H
from rehab.billing_v11_sources import candidates,execution
from rehab.assessment_rules import digest
def switch(user):frappe.set_user(user);frappe.local.session.data.csrf_token='isolated-v11-ui-fixture'
def cmd(action,data):return A.command(action,str(uuid4()),data)
try:
    fixture=json.loads((base/'v11-fixture.json').read_text());users=fixture['users'];company=fixture['company'];tag=uuid4().hex[:8]
    switch(users['billing']);sources=[]
    for task in candidates(dict(company=company)):
        try:source=execution(task)
        except (frappe.ValidationError,frappe.PermissionError):continue
        if source['execution_status']=='Ended':sources.append(source)
        if len(sources)==2:break
    assert len(sources)==2,'Need two independently recorded completed actual executions'
    originals={s['task']:str(frappe.db.get_value('Rehab Treatment Task',s['task'],'modified')) for s in sources}
    class SyntheticHIS:
        def query(self,payload):return dict(status='Unknown',message='【演示】接口模拟仍待核对')
    service=SyntheticHIS();records={}
    with ExitStack() as stack:
        stack.enter_context(patch.object(H,'provider',return_value=service));stack.enter_context(patch.object(frappe,'enqueue',return_value=None))
        for label,source,state in [('posted',sources[0],'Posted'),('unknown',sources[1],'Unknown')]:
            mapping=dict(mapping='',amount_precision=2,rounding='HALF_UP',code='QA-CONTRACT',name='【演示】隔离HIS事务合约',currency='CNY')
            body=dict(qa_only=True,task=source['task'],execution=source['execution'],source=source,mapping=mapping,quantity='2',amount='16.80',currency='CNY',business_date=nowdate(),expected_digest=digest([source,mapping]),simulation_notice='仅隔离QA的HIS财务回执模拟；原治疗事实只读、未通过CA、未建原生发票。')
            fee=S.create('Fee','【演示】财务UI合约 · '+label,body,company,source['patient'],source['encounter_key'],source['patient_episode'],'Rehab Treatment Task',source['task'],status='Prepared',department=source['department'],identity_key='qa-ui:'+tag+':'+label)
            p=dict(fee=fee.name,execution=source['execution'],quantity='2',amount='16.80',currency='CNY',company=company,patient=source['patient'])
            request=H.prepare(fee,'charge',p,str(uuid4()));req=S.read(request['request_name']);response=dict(S.value(req)['payload'],status=state,provider_receipt='SIMULATED-UI-'+tag,occurred_at=str(now_datetime()),final=True) if state=='Posted' else dict(status='Unknown')
            H.apply(req,response);records[label]=fee.name;records[label+'_request']=req.name
        refund=cmd('refund.save',dict(fee=records['posted'],quantity='1',reason='【演示】UI独立退费审批',reviewer=users['refund_review']))
        records['refund']=refund['name'];cmd('refund.submit',dict(name=refund['name'],expected_modified=str(S.read(refund['name']).modified),confirmed=True))
        for label in ('unknown','posted'):
            fee=S.read(records[label]);difference=cmd('difference.manual',dict(name=fee.name,expected_modified=str(fee.modified),reason='【演示】UI原流水核查',responsible=users['billing'],confirmed=True));records[label+'_difference']=difference['name']
        receipt=frappe.db.get_value(S.RECORD,{'kind':'FeeReceipt','source_name':records['posted_request']},'name')
        diff=S.read(records['posted_difference']);review=cmd('difference.conclude',dict(name=diff.name,expected_modified=str(diff.modified),conclusion='Resolved',reason='【演示】完整原回执供独立主管核对',reviewer=users['reconcile'],evidence=[dict(doctype=S.RECORD,name=receipt)],confirmed=True));records['difference_review']=review['name']
    for name in (records['posted'],records['unknown']):A.detail('01',name)
    for name in (records['refund'],records['difference_review'],records['unknown_difference']):A.detail('02',name)
    assert originals=={task:str(frappe.db.get_value('Rehab Treatment Task',task,'modified')) for task in originals}
    assert H.status()['his']=='Not Configured';frappe.db.commit()
    result=dict(records=records,company=company,users=users,sources=[dict(task=s['task'],execution=s['execution'],patient=s['patient'],signature_status=s['signature_status']) for s in sources],clinical_sources_unchanged=True,synthetic_his_only=True,real_adapter='Not Configured')
    (base/'v11-finance-ui-fixture.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps(result,ensure_ascii=False,indent=2))
finally:frappe.destroy()
