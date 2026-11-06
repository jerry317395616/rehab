"""Standalone blocked-request recovery QA, never mutating the frozen candidate."""
import json,os,sys
from pathlib import Path
from contextlib import ExitStack
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4
ROOT=Path('/home/zyd/frappe/operations/rehab-v11-20261106');CODE=ROOT/'blocked-fix-review'
sys.path.insert(0,str(CODE));os.chdir('/home/zyd/frappe/rehab-bench/sites')
import frappe,rehab
from frappe.utils import now_datetime
assert Path(rehab.__file__).resolve().is_relative_to(CODE)
frappe.init('test_rehab_v11_20261106');frappe.connect()
assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
from rehab import billing_v11_api as A,billing_v11_store as S,billing_v11_billing as B,billing_v11_provider as H,billing_v11_reconciliation as R
from rehab.billing_v11_sources import candidates,execution,billable
from tools.billing_v11_qa_billing import contracts

def run():
    f=json.loads((ROOT/'v11-fixture.json').read_text());users=f['users'];clerk=users['billing'];reviewer=users['refund_review'];checks=[];tag=uuid4().hex[:8];generations={}
    def switch(user):frappe.set_user(user);frappe.local.session.data.csrf_token='isolated-blocked-recovery'
    def ok(condition,label):assert condition,label;checks.append(label)
    def command(action,data,key=None):return A.command(action,key or str(uuid4()),data)
    def version(name):return str(S.read(name).modified)
    def notes(name,action):return frappe.get_all(S.EVENT,filters={'record':name,'action':action},pluck='note')
    def denied(fn,label):
        point='blocked_deny_'+uuid4().hex[:10];frappe.db.savepoint(point)
        try:fn()
        except (frappe.ValidationError,frappe.PermissionError):frappe.db.rollback(save_point=point);frappe.clear_messages();checks.append(label);return
        raise AssertionError(label+' was not rejected')
    switch(clerk);source=next(v for v in (execution(task) for task in candidates({'company':f['company']})) if v['execution_status']=='Ended' and Decimal(str(v['quantity']))>0)
    facts={(dt,name):str(frappe.db.get_value(dt,name,'modified')) for dt,name in [('Rehab Treatment Task',source['task']),('Rehab Order',source['order']),('Rehab Treatment Execution',source['execution'])]}
    denied(lambda:billable(source),'Real CA/document gate remains unavailable before the isolated contract')
    class HIS:
        charges=0;refunds=0;queries=0
        def final(self,payload,status):return dict(payload,status=status,provider_receipt='SIMULATED-BLOCKED-'+payload['request'],occurred_at=str(now_datetime()),final=True)
        def send_charge(self,payload):self.charges+=1;return self.final(payload,'Posted')
        def send_refund(self,payload):self.refunds+=1;return self.final(payload,'Reversed')
        def query(self,payload):self.queries+=1;raise AssertionError('Blocked request must never query HIS')
    service=HIS()
    with contracts(generations,service):
        def new_fee(label):
            checked=B.check(source['task']);price=checked['mapping']
            body=dict(qa_only=True,task=source['task'],execution=source['execution'],source=source,mapping=price,expected_digest=checked['expected_digest'],quantity=str(price['quantity']),amount=str(price['amount']),currency=price['currency'],business_date=str(source['actual_start'])[:10])
            return S.create('Fee','【演示】未发送恢复 '+label,body,source['company'],source['patient'],source['encounter_key'],source['patient_episode'],'Rehab Treatment Task',source['task'],status='Prepared',department=source['department'],identity_key='qa-blocked:'+tag+':'+label)
        def send_fee(fee):return command('billing.send',dict(name=fee.name,expected_modified=version(fee.name),expected_digest=S.value(S.read(fee.name))['expected_digest'],confirmed=True))
        def block_fee(fee):
            result=send_fee(fee);frappe.db.commit()
            with patch.object(B,'billable',side_effect=frappe.ValidationError('【演示】执行签署前置条件暂未满足')):H.dispatch(result['request_name'],clerk)
            return result['request_name']
        fee=new_fee('Fee');req_name=block_fee(fee);req=S.read(req_name);doc=S.read(fee.name);frozen=req.content_json;parent_frozen=doc.content_json
        ok(req.status==doc.status=='Blocked' and service.charges==0,'Actual worker prerequisite failure blocks fee/request before any I/O')
        ok('【演示】执行签署前置条件暂未满足' in notes(req_name,'Dispatch Prerequisite Changed') and '【演示】执行签署前置条件暂未满足' in notes(fee.name,'Not Sent'),'Both prerequisite and business audit notes retain the actual original blocking reason')
        proof=H.unsent_request(doc);ok(proof['verified'],'Current digest and original actor match real prerequisite-failure audit with no attempt or receipt')
        with patch.object(H,'provider',side_effect=AssertionError('No provider lookup allowed')):
            queried=command('billing.query',dict(name=fee.name))
        ok(queried['status']=='Blocked' and queried['unsent_request']['verified'] and service.queries==0,'Blocked fee query returns reason without initializing or querying HIS')
        info=A.detail('01',fee.name);ok(info['unsent_request']['verified'] and info['permissions']['can_resume'],'Detail exposes proven-unsent recovery capability after current fee check')
        denied(lambda:S.update(S.read(req_name),dict(S.value(S.read(req_name)),response={}), 'Blocked','QA Forbidden Body Edit'),'Blocked request body remains frozen; no EDITABLE relaxation')
        for action in ('Dispatch Started','receipt'):
            point='blocked_evidence_'+uuid4().hex[:8];frappe.db.savepoint(point)
            if action=='receipt':S.child(S.read(req_name),'FeeReceipt','【演示】不应忽略的接收证据',dict(response=dict(status='Unknown')),status='Completed')
            else:S.log(S.read(req_name),action,'【演示】发送尝试的反证')
            ok(not H.unsent_request(S.read(fee.name))['verified'],'Recovery rejects '+action+' evidence')
            denied(lambda:send_fee(S.read(fee.name)),'Send cannot bypass '+action+' evidence')
            frappe.db.rollback(save_point=point)
        point='blocked_missing_'+uuid4().hex[:8];frappe.db.savepoint(point)
        unproven=new_fee('NoAudit');unproven_result=send_fee(unproven);unproven_req=S.read(unproven_result['request_name'])
        S.update(unproven_req,dict(S.value(unproven_req),dispatch_blocker='【演示】仅状态不足为证'),'Blocked','QA No Worker Evidence')
        unproven=S.read(unproven.name);S.update(unproven,dict(S.value(unproven),dispatch_blocker='【演示】仅状态不足为证'),'Blocked','QA No Worker Evidence')
        ok(not H.unsent_request(S.read(unproven.name))['verified'],'Blocked status alone does not prove never-sent request')
        denied(lambda:send_fee(S.read(unproven.name)),'Recovery requires actual matching Dispatch Prerequisite Changed audit')
        frappe.db.rollback(save_point=point)
        generations[source['task']]=2
        denied(lambda:send_fee(S.read(fee.name)),'Changed sealed execution/signature/catalog digest cannot rewrite or resume original payload')
        ok(S.read(req_name).content_json==frozen and S.read(req_name).status=='Blocked','Rejected changed source leaves exact original blocked request intact')
        generations[source['task']]=1
        with patch.object(H,'provider',return_value=None):offline=send_fee(S.read(fee.name))
        ok(offline['status']=='Blocked' and S.read(req_name).status=='Blocked','Unavailable adapter preserves blocked state without creating a new request')
        with patch.object(frappe,'enqueue',return_value=None) as enqueue:
            recovered=send_fee(S.read(fee.name));call=enqueue.call_args.kwargs
            ok(recovered['request_name']==req_name and recovered['resumed'] and call['request_name']==req_name and call['actor']==clerk,'Explicit fee recovery queues the identical original HIS request and actor')
            ok(S.read(req_name).content_json==frozen and S.read(fee.name).content_json==parent_frozen,'Recovery changes statuses only; frozen payload, blocker and fee body stay byte-identical')
            ok(all(any('【演示】执行签署前置条件暂未满足' in note for note in notes(name,action)) for name,action in [(req_name,'Unsent Request Resumed'),(fee.name,'Unsent Business Resumed')]),'Both recovery audit notes preserve the original blocking reason')
            send_fee(S.read(fee.name));ok(enqueue.call_count==1,'Repeated recovery does not enqueue another pending request')
        frappe.db.commit();H.dispatch(req_name,clerk);H.dispatch(req_name,clerk)
        ok(service.charges==1 and S.read(fee.name).status=='Posted','Recovered original charge dispatches once and accepts matching final receipt')
        quantity=str(min(Decimal('1'),Decimal(S.value(S.read(fee.name))['quantity'])))
        refund=command('refund.save',dict(fee=fee.name,quantity=quantity,reason='【演示】恢复原冲正',reviewer=reviewer))['name']
        command('refund.submit',dict(name=refund,expected_modified=version(refund),confirmed=True));switch(reviewer)
        original_note='【演示】原审批意见不得改写'
        approved=command('refund.review',dict(name=refund,expected_modified=version(refund),decision='Approve',reason=original_note,confirmed=True));refund_req=approved['request_name'];frappe.db.commit()
        with patch.object(R,'check_refund',side_effect=frappe.ValidationError('【演示】原余额来源暂需重核')):H.dispatch(refund_req,reviewer)
        refund_json=S.read(refund).content_json;refund_req_json=S.read(refund_req).content_json
        ok(S.read(refund).status=='Blocked' and service.refunds==0,'Actual refund worker prerequisite failure preserves original approval before I/O')
        with patch.object(H,'provider',side_effect=AssertionError('No provider lookup allowed')):queried=command('refund.query',dict(name=refund))
        ok(queried['unsent_request']['verified'] and service.queries==0,'Blocked reversal query never reaches provider')
        def resume_refund(note=original_note,decision='Approve'):return command('refund.review',dict(name=refund,expected_modified=version(refund),decision=decision,reason=note,confirmed=True))
        info=A.detail('02',refund);ok(info['permissions']['can_resume'] and Decimal(info['refund_balance']['pending'])==Decimal(quantity),'Original approver sees recovery capability and actual reserved balance')
        switch('v11_pure_refund_review@example.invalid');denied(resume_refund,'Another professional reviewer cannot replace original refund approval');switch(reviewer)
        denied(lambda:resume_refund('【演示】更换意见'),'Recovery cannot rewrite original review note')
        denied(lambda:resume_refund(decision='Return'),'Previously approved blocked reversal cannot be changed into return')
        point='blocked_balance_'+uuid4().hex[:8];frappe.db.savepoint(point)
        extra=dict(S.value(S.read(refund)),quantity=str(Decimal(S.value(S.read(fee.name))['quantity'])+Decimal('1')))
        S.child(S.read(fee.name),'Refund','【演示】异常并行占用对抗样本',extra,status='Pending Review',reviewer=reviewer)
        denied(resume_refund,'Recovery recalculates current original balance and rejects over-reserved history')
        frappe.db.rollback(save_point=point)
        with patch.object(frappe,'enqueue',return_value=None) as enqueue:
            recovered=resume_refund();call=enqueue.call_args.kwargs
            ok(recovered['request_name']==refund_req and call['actor']==reviewer,'Original approver resumes same reversal request after balance recheck')
            ok(S.read(refund).content_json==refund_json and S.read(refund_req).content_json==refund_req_json,'Refund recovery preserves byte-identical approval and original payload')
        frappe.db.commit();H.dispatch(refund_req,reviewer);H.dispatch(refund_req,reviewer)
        ok(service.refunds==1 and S.read(refund).status=='Reversed','Recovered reversal dispatches once and completes only on final matching receipt')
        switch(clerk);unknown=new_fee('Unknown');unknown_result=send_fee(unknown);H.apply(S.read(unknown_result['request_name']),dict(status='Unknown'))
        with patch.object(frappe,'enqueue',return_value=None) as enqueue:
            send_fee(S.read(unknown.name));ok(not enqueue.called,'Unknown request remains non-resendable')
        denied(lambda:H.resume(S.read(unknown.name)),'Never-sent recovery helper rejects Unknown even without a sent marker')
        ui_fee=new_fee('UI-Blocked');ui_req=block_fee(ui_fee)
        send_fee(S.read(ui_fee.name));frappe.db.commit()
        with patch.object(B,'billable',side_effect=frappe.ValidationError('【演示】第二次核对仍缺患者签署')):H.dispatch(ui_req,clerk)
        ok(set(notes(ui_req,'Dispatch Prerequisite Changed'))=={'【演示】执行签署前置条件暂未满足','【演示】第二次核对仍缺患者签署'} and set(notes(ui_fee.name,'Not Sent'))=={'【演示】执行签署前置条件暂未满足','【演示】第二次核对仍缺患者签署'},'Repeated prerequisite failure appends both old and new reasons without erasing either audit')
        ok(H.unsent_request(S.read(ui_fee.name))['verified'] and H.unsent_request(S.read(ui_fee.name))['reason']=='【演示】第二次核对仍缺患者签署','Repeated never-sent failure remains recoverable against its latest sealed blocker')
        ui_parent=new_fee('UI-RefundOriginal');ui_sent=send_fee(ui_parent);frappe.db.commit();H.dispatch(ui_sent['request_name'],clerk)
        ui_refund=command('refund.save',dict(fee=ui_parent.name,quantity=quantity,reason='【演示】Blocked冲正只读核验',reviewer=reviewer))['name']
        command('refund.submit',dict(name=ui_refund,expected_modified=version(ui_refund),confirmed=True));switch(reviewer)
        ui_approved=command('refund.review',dict(name=ui_refund,expected_modified=version(ui_refund),decision='Approve',reason=original_note,confirmed=True));frappe.db.commit()
        with patch.object(R,'check_refund',side_effect=frappe.ValidationError('【演示】等待原余额来源重核')):H.dispatch(ui_approved['request_name'],reviewer)
        switch(clerk)
        all_rows=B.queue(dict(company=f['company'],view='all',search=''),1)
        fees=B.queue(dict(company=f['company'],view='fees'),1);candidates_page=B.queue(dict(company=f['company'],view='candidates'),1)
        ok(all_rows['total']==fees['total']+candidates_page['total'] and all(row['kind'] in ('Fee','Execution') for row in all_rows['rows']),'Main queue total combines only fees and actual execution candidates')
        ok(all_rows['stats']=={key:fees['stats'][key]+candidates_page['stats'][key] for key in all_rows['stats']},'Main queue filtered stats exclude compensation and batch records')
        ok(all(r['kind']=='BillingBatch' for r in B.queue(dict(company=f['company'],view='batches'),1)['rows']) and all(r['kind']=='FeeCorrection' for r in B.queue(dict(company=f['company'],view='corrections'),1)['rows']),'Dedicated batch and correction views retain their own records')
    ok(H.status()['his']=='Not Configured','Provider and CA eligibility substitutions do not persist')
    ok(facts=={key:str(frappe.db.get_value(key[0],key[1],'modified')) for key in facts},'Original task/order/execution versions remain unchanged')
    denied(lambda:billable(execution(source['task'])),'Real unavailable CA/document gate still rejects after recovery QA')
    frappe.db.commit()
    result=dict(count=len(checks),checks=checks,ui=dict(fee=ui_fee.name,fee_request=ui_req,refund=ui_refund,refund_request=ui_approved['request_name'],refund_original_fee=ui_parent.name,reviewer=reviewer,review_note=original_note),source_task=source['task'],clinical_unchanged=True,code_path=str(CODE),real_his='Not Configured')
    (ROOT/'v11-blocked-recovery-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps(result,ensure_ascii=False,indent=2))

try:run()
finally:frappe.destroy()
