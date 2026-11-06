"""Run with bench execute on the explicitly isolated V11 site only.

This validates real private records, API requests, independent roles, outbox,
and refund transactions using an in-process synthetic HIS contract. It does
not simulate hospital clinical facts or claim real HIS/CA acceptance. Optional
task verifies the unchanged real clinical blocking boundary.
"""
import json
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
import frappe
from frappe.utils import now_datetime,nowdate

def run(company,task=None,users=None):
    assert frappe.local.site=='test_rehab_v11_20261106'
    assert str(frappe.conf.db_name).startswith('test_')
    assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import billing_v11_api as A,billing_v11_store as S,billing_v11_provider as H,billing_v11_billing as B
    from rehab.billing_v11_install import install
    from rehab.billing_v11_reconciliation import local_rows
    from rehab.integrations import signature_provider_error
    frappe.set_user('Administrator');install();tag=uuid4().hex[:8];checks=[];fixture_users=users or {};users={}
    department='【演示】V11财务合约-'+tag
    department_doc=frappe.copy_doc(frappe.get_doc('Medical Department',frappe.db.get_value('Medical Department',{},'name')))
    if department_doc.meta.has_field('department'):department_doc.department=department
    department_doc.insert(ignore_permissions=True,set_name=department)
    def user(label,role):
        source={'clerk':'billing','reviewer':'refund_review','supervisor':'reconcile','second':'reconcile_second'}[label]
        if fixture_users.get(source):users[label]=fixture_users[source];return fixture_users[source]
        name='qa_v11_'+tag+'_'+label+'@example.invalid'
        d=frappe.get_doc(dict(doctype='User',email=name,first_name='【演示】V11 '+label,enabled=1,user_type='System User',send_welcome_email=0))
        d.insert(ignore_permissions=True);d.add_roles('Accounts Manager',role);users[label]=name;return name
    clerk=user('clerk','Rehab Billing Clerk');reviewer=user('reviewer','Rehab Refund Reviewer');supervisor=user('supervisor','Rehab Reconciliation Supervisor');second=user('second','Rehab Reconciliation Supervisor')
    frappe.db.commit()
    def switch(who):
        frappe.set_user(who);frappe.local.session.data.csrf_token='isolated-v11-qa-only'
    def ok(condition,label):
        assert condition,label;checks.append(label)
    def reject(fn,label):
        point='qa_'+uuid4().hex[:10];frappe.db.savepoint(point)
        try:fn()
        except (frappe.ValidationError,frappe.PermissionError):
            frappe.db.rollback(save_point=point);frappe.clear_messages();checks.append(label);return
        raise AssertionError(label+' was not rejected')
    def command(action,data,key=None):return A.command(action,key or str(uuid4()),data)
    def modify(name):return str(S.read(name).modified)
    class HIS:
        mode='Pending'
        sends=0
        def send_charge(self,payload):self.sends+=1;return dict(status='Pending')
        def send_refund(self,payload):self.sends+=1;return dict(status='Unknown')
        def query(self,payload):return dict(payload,status='Reversed' if payload.get('refund') else 'Posted',provider_receipt='SIMULATED-HIS-'+payload['request'],occurred_at=str(now_datetime()),final=True)
        def statement(self,data):return dict(data,version='SIMULATED-'+tag,source='Isolated QA contract',complete=True,received_at=str(now_datetime()),rows=local_rows(data))
        def statements(self,data):return [dict(value='SIMULATED-'+tag,label='【演示】完整账单')]
    service=HIS()
    switch('Administrator');ok(not S.policy.can('refund_review',company),'IT-only identity has no professional refund authority')
    switch(clerk);ok('01' in A.bootstrap()['capabilities']['billing_modules'],'Finance-only staff bootstrap')
    ok(bool(signature_provider_error()),'Real CA boundary remains unavailable')
    if task:
        from rehab.billing_v11_sources import execution,billable
        reject(lambda:billable(execution(task)),'Actual execution retains authentic clinical/signature gate')
    fee=S.create('Fee','【演示】V11财务事务合约',dict(qa_only=True,task='QA-SYNTHETIC-'+tag,execution='QA-SYNTHETIC-'+tag,quantity='2',amount='16.80',currency='CNY',expected_digest=tag,mapping=dict(amount_precision=2,rounding='HALF_UP'),business_date=nowdate()),company,source_doctype='Company',source_name=company,status='Prepared',department=department,identity_key='qa-fee:'+tag)
    with ExitStack() as stack:
        stack.enter_context(patch.object(H,'provider',return_value=service))
        stack.enter_context(patch.object(B,'verify_fee',return_value={'qa_only':True}))
        stack.enter_context(patch.object(frappe,'enqueue',return_value=None))
        req=str(uuid4());sent=command('billing.send',dict(name=fee.name,expected_modified=modify(fee.name),expected_digest=tag,confirmed=True),req)
        ok(sent['status']=='Prepared' and service.sends==0,'Prepared outbox persists before external I/O')
        replay=A.receipt(req);ok(replay['operation']==sent['operation'],'Idempotent receipt recovers original operation')
        reject(lambda:command('billing.send',dict(name=fee.name,expected_modified='different',expected_digest=tag,confirmed=True),req),'Same request cannot change payload')
        frappe.db.commit();H.dispatch(sent['request_name'],clerk);ok(service.sends==1,'Durable worker sends once')
        H.dispatch(sent['request_name'],clerk);ok(service.sends==1,'Worker retry never resends attempted request')
        ok(S.read(fee.name).status=='Pending','Gateway acceptance remains pending business receipt')
        manual=command('difference.manual',dict(name=fee.name,expected_modified=modify(fee.name),reason='【演示】原流水人工核查',responsible=clerk,confirmed=True))
        repeat=command('difference.manual',dict(name=fee.name,expected_modified=modify(fee.name),reason='【演示】重复核查保留原单',responsible=clerk,confirmed=True))
        ok(manual['name']==repeat['name'] and S.read(manual['name']).source_name==fee.name,'Manual investigation queries original and reuses open source-linked difference')
        command('billing.query',dict(name=fee.name));ok(S.read(fee.name).status=='Posted','Matching final receipt alone posts fee')
        command('billing.query',dict(name=fee.name));ok(service.sends==1,'Final result query does not resend')
        oldreq=S.read(sent['request_name']);conflict=dict(S.value(oldreq)['payload'],status='Not Posted',provider_receipt='SIMULATED-CONFLICT',occurred_at=str(now_datetime()),final=True)
        result=H.apply(oldreq,conflict);ok(result['conflict'] and S.read(fee.name).status=='Posted' and S.read(oldreq.name).status=='Posted','Conflicting terminal receipts are retained without replacing final business result')
        draft=command('refund.save',dict(fee=fee.name,quantity='1',reason='【演示】退费流程',reviewer=reviewer));refund=draft['name']
        command('refund.submit',dict(name=refund,expected_modified=modify(refund),confirmed=True))
        reject(lambda:command('refund.save',dict(fee=fee.name,quantity='2',reason='【演示】并发',reviewer=reviewer)),'In-flight refund reserves original quantity')
        reject(lambda:command('refund.review',dict(name=refund,expected_modified=modify(refund),decision='Approve',reason='【演示】自己审批',confirmed=True)),'Clerk cannot self-approve refund')
        switch(reviewer);approved=command('refund.review',dict(name=refund,expected_modified=modify(refund),decision='Approve',reason='【演示】独立复核',confirmed=True))
        frappe.db.commit();H.dispatch(approved['request_name'],reviewer);ok(S.read(refund).status=='Unknown','Refund timeout remains unknown and occupies capacity')
        H.dispatch(approved['request_name'],reviewer);ok(service.sends==2,'Unknown refund cannot dispatch twice')
        switch(clerk);command('refund.query',dict(name=refund));ok(S.read(refund).status=='Reversed','Only final matching reversal completes refund')
        ok(S.read(fee.name).status=='Posted','Refund preserves original charge and clinical identity')
        balance=A.preview('02','refund.check',dict(fee=fee.name,quantity='1'));ok(balance['balance']['remaining']=='1','Remaining refund quantity reflects completed reversal')
        switch(supervisor);batch=command('reconciliation.start',dict(company=company,department=department,starts_on=nowdate(),ends_on=nowdate(),basis='Posting Date',statement='SIMULATED-'+tag,confirmed=True))
        ok(batch['difference_count']==0,'Complete statement checks charges and reversals')
        reject(lambda:command('reconciliation.close',dict(name=batch['name'],expected_modified=modify(batch['name']),reason='【演示】本人复核',confirmed=True)),'Batch author cannot confirm own reconciliation')
        switch(second);reject(lambda:command('reconciliation.close',dict(name=batch['name'],expected_modified=modify(batch['name']),reason='【演示】未完成原费用核查',confirmed=True)),'Open original-fee investigations block day close even if statement totals match')
        switch(clerk)
        receipt=frappe.db.get_value(S.RECORD,{'kind':'FeeReceipt','source_name':sent['request_name'],'identity_key':['like','receipt:%']},'name')
        # Select the actual Posted proof, not the conflicting non-posting receipt.
        receipt=next(row['name'] for row in S.complete(['FeeReceipt'],{'source_name':sent['request_name']}) if row['content']['response']['status']=='Posted')
        for row in S.complete(['Difference'],{'source_name':fee.name}):
            if row['status']=='Closed':continue
            review=command('difference.conclude',dict(name=row['name'],expected_modified=row['modified'],conclusion='Resolved',reason='【演示】核对最终原流水',reviewer=second,evidence=[dict(doctype=S.RECORD,name=receipt)],confirmed=True))
            switch(second);command('difference.review',dict(name=review['name'],expected_modified=modify(review['name']),decision='Approve',reason='【演示】独立核对原回执',confirmed=True));switch(clerk)
        switch(second);report=command('reconciliation.close',dict(name=batch['name'],expected_modified=modify(batch['name']),reason='【演示】独立对账',confirmed=True))
        ok(S.read(report['name']).status=='Completed','Independent immutable reconciliation report')
        original=S.read(report['name']);original.content_json='{}'
        reject(lambda:original.save(ignore_permissions=True),'Generic writes cannot overwrite report evidence')
        switch(clerk)
        late=S.create('Fee','【演示】旧请求晚到合约',dict(qa_only=True,task='QA-LATE-'+tag,execution='QA-LATE-'+tag,quantity='1',amount='1.00',currency='CNY',expected_digest=tag,mapping=dict(amount_precision=2,rounding='HALF_UP'),business_date=nowdate()),company,source_doctype='Company',source_name=company,status='Prepared',department=department,identity_key='qa-late:'+tag)
        p=dict(fee=late.name,execution='QA-LATE-'+tag,quantity='1',amount='1.00',currency='CNY');first=H.prepare(late,'charge',p,str(uuid4()));old=S.read(first['request_name'])
        final=dict(S.value(old)['payload'],status='Not Posted',provider_receipt='SIMULATED-NOT-POSTED',occurred_at=str(now_datetime()),final=True)
        H.apply(old,final);late=S.read(late.name);S.update(late,S.value(late),'Prepared','QA Reviewed Compensation Simulation');second_req=H.prepare(late,'charge',p,str(uuid4()))
        result=H.apply(S.read(old.name),dict(final,status='Posted',provider_receipt='SIMULATED-LATE-POSTED'))
        ok(result['conflict'] and S.value(S.read(late.name))['request_name']==second_req['request_name'] and S.read(late.name).status=='Pending Receipt','Old request late receipt cannot overwrite current compensation request')
        ok(S.read(old.name).status=='Not Posted','Every final request state remains immutable on conflict')
        switch(supervisor);pending_batch=command('reconciliation.start',dict(company=company,department=department,starts_on=nowdate(),ends_on=nowdate(),basis='Posting Date',statement='SIMULATED-'+tag,confirmed=True))
        switch(second);reject(lambda:command('reconciliation.close',dict(name=pending_batch['name'],expected_modified=modify(pending_batch['name']),reason='【演示】未知流水不能日结',confirmed=True)),'Matching snapshot cannot close while charge or reversal remains without final receipt')
    switch(clerk);ok(H.status()['his']=='Not Configured','Synthetic adapter exists only inside test process')
    frappe.db.commit()
    result=dict(checks=checks,count=len(checks),users=users,fee=fee.name,refund=refund,batch=batch['name'],report=report['name'],synthetic_his_only=True,clinical_and_native_finance_not_simulated=True)
    print(json.dumps(result,ensure_ascii=False,indent=2));return result
