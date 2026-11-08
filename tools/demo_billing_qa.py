"""Native financial/scope/cryptographic checks against persisted QA demo cases."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
from uuid import uuid4
import frappe


def run():
    from rehab import billing_v11_api as A,billing_v11_store as S,billing_v11_billing as B,billing_v11_reconciliation as C
    from rehab.demo_his_provider import ENTRY,verify_entry,DemoHISProvider
    from rehab.demo_adapter_scope import COMPANY
    from rehab.eligibility import assert_authorized_order
    path=Path(frappe.get_site_path('private/files/rehab-demo-billing/REHAB_DEMO_BILLING_20261108_V1-state.json'))
    state=json.loads(path.read_text());users=state['users'];objects=state['objects'];checks=[]
    name=lambda key:objects[key]['name']
    @contextmanager
    def acting(user):
        original=frappe.session.user;frappe.set_user(user)
        try:yield
        finally:frappe.set_user(original)
    def check(label,condition=True):
        assert condition,label
        checks.append(label);print(json.dumps(dict(verified=label)),flush=True)
    def reject(label,fn):
        point='demo_bill_'+uuid4().hex[:12];frappe.db.savepoint(point)
        try:fn()
        except (frappe.PermissionError,frappe.ValidationError,ValueError):frappe.db.rollback(save_point=point);frappe.clear_messages();check(label)
        else:raise AssertionError('Expected rejection: '+label)
    with acting(users['clerk']):
        fee=S.read(name('fee-0'));refund=S.read(name('refund-0'));body=S.value(fee)
        check('native fee and partial refund have terminal persisted sandbox receipts',fee.status=='Posted' and refund.status=='Reversed' and body['result']['scope']=='Demonstration')
        fresh=B.check(name('task-0'),strict=True)
        check('normal clinical, native session, party proofs and price mapping remain billable',fresh['eligible'] and fresh['signature_status']=='Demo Verified')
        check('actual software signatures retain their original native CA flags',frappe.db.count('Rehab Consent Signature',{'consent_case':name('consent-0'),'signature_verified':0})==2)
        one=frappe.get_doc(ENTRY,frappe.db.get_value(ENTRY,{'source_name':fee.name},'name'))
        verify_entry(one);check('retained ledger entry passes actual Ed25519 verification')
        reject('generic document insertion cannot manufacture a ledger receipt',lambda:frappe.get_doc(dict(doctype=ENTRY)).insert(ignore_permissions=True))
        point='before_ledger_corruption';frappe.db.savepoint(point)
        frappe.db.set_value(ENTRY,one.name,'signature','AAAA',update_modified=False)
        reject('terminal billing flags cannot replace an authentic ledger signature',lambda:verify_entry(frappe.get_doc(ENTRY,one.name)))
        frappe.db.rollback(save_point=point)
        point='before_scope_corruption';frappe.db.savepoint(point)
        frappe.db.set_value(ENTRY,one.name,'patient',name('patient-1'),update_modified=False)
        reject('a signed receipt cannot be rebound to another patient',lambda:verify_entry(frappe.get_doc(ENTRY,one.name)))
        frappe.db.rollback(save_point=point)
        reject('refund quantity cannot exceed the original remaining amount',lambda:C.refund_values(dict(fee=fee.name,quantity='999999')))
        reject('a completed reversal cannot be cancelled as a draft',lambda:A.command('refund.cancel',str(uuid4()),dict(name=refund.name,expected_modified=str(refund.modified),reason='【演示】拒绝回归',confirmed=True)))
        editable=S.read(name('editable-refund-0'));point='before_draft_cancel';frappe.db.savepoint(point)
        result=A.command('refund.cancel',str(uuid4()),dict(name=editable.name,expected_modified=str(editable.modified),reason='【演示】未提交草稿作废回归',confirmed=True))
        check('draft deletion is an actual controlled cancellation preserving history',result['status']=='Cancelled' and frappe.db.exists(S.RECORD,editable.name) and S.history(S.read(editable.name)))
        reject('a cancelled draft cannot be submitted again',lambda:A.command('refund.submit',str(uuid4()),dict(name=editable.name,expected_modified=str(S.read(editable.name).modified),confirmed=True)))
        frappe.db.rollback(save_point=point)
        check('cancel regression rolls back to the original editable demo draft',S.read(editable.name).status=='Draft')
    with acting(one.actor):
        service=DemoHISProvider(COMPANY);payload=json.loads(one.request_json);count=frappe.db.count(ENTRY,{'request_name':one.request_name})
        response=service.send_charge(payload)
        check('duplicate original sends return the same signed receipt without another charge',response['provider_receipt']==json.loads(one.response_json)['provider_receipt'] and frappe.db.count(ENTRY,{'request_name':one.request_name})==count)
        reject('a repeated request cannot alter its quantity',lambda:service.send_charge(dict(payload,quantity='999')))
    with acting(users['supervisor']):
        original=S.read(name('reconciliation-0'));params=S.value(original)['parameters'];snapshot=C.statement(params)
        check('complete visit statement contains both actual charge and partial reversal',snapshot['comparison']['local_count']==2 and snapshot['comparison']['external_count']==2 and not snapshot['comparison']['differences'])
        reject('scope selector cannot silently substitute another visit',lambda:C.statement(dict(params,encounter='ip:OTHER_VISIT')))
        reject('a creator cannot independently close their own reconciliation',lambda:A.command('reconciliation.close',str(uuid4()),dict(name=original.name,expected_modified=str(original.modified),confirmed=True,reason='【演示】同人复核拒绝回归')))
        report=S.read(name('report-0'));check('independently confirmed report has exactly the scoped original rows',len(S.value(report)['current'])==2)
        check('report confirmation closes the batch while retaining its immutable original snapshot',S.read(name('reconciliation-0')).status=='Closed')
    with acting(users['second_supervisor']):
        report=S.read(name('report-0'));check('report export requires and receives current native patient export authority',C.can_export(report))
        result=A.command('reconciliation.export',str(uuid4()),dict(name=report.name,expected_modified=str(report.modified),confirmed=True,reason='【演示】原生导出权限回归'))
        C.download(result['name']);text=frappe.local.response.filecontent.decode('utf-8-sig')
        check('export contains explicit sandbox marking on each retained fee row','【演示】本地沙盒，非医院结算' in text and len(text.splitlines())==3)
    point='before_scoped_difference_regression';frappe.db.savepoint(point)
    with acting(users['clerk']):
        other=S.read(name('fee-1'));A.command('difference.manual',str(uuid4()),dict(name=other.name,expected_modified=str(other.modified),responsible=users['clerk'],confirmed=True,reason='【演示】其他就诊范围隔离回归'))
    with acting(users['second_supervisor']):
        original=S.read(name('reconciliation-0'))
        result=A.command('reconciliation.close',str(uuid4()),dict(name=original.name,expected_modified=str(original.modified),confirmed=True,reason='【演示】其他就诊核查不混入本就诊报告'))
        check('an unrelated visit investigation cannot mix into this visit report',result['name']==name('report-0') and result.get('already_exists'))
    with acting(users['clerk']):
        original_fee=S.read(name('fee-0'));A.command('difference.manual',str(uuid4()),dict(name=original_fee.name,expected_modified=str(original_fee.modified),responsible=users['clerk'],confirmed=True,reason='【演示】本就诊未关闭核查的完整性回归'))
    with acting(users['second_supervisor']):
        original=S.read(name('reconciliation-0'))
        reject('an unresolved investigation of a scoped fee still blocks report confirmation',lambda:A.command('reconciliation.close',str(uuid4()),dict(name=original.name,expected_modified=str(original.modified),confirmed=True,reason='【演示】不能绕过本就诊未关闭差异')))
    frappe.db.rollback(save_point=point)
    with acting(users['therapist-002']):
        reject('another demo clinician cannot sign a different original order',lambda:__import__('rehab.api',fromlist=['request_signature']).request_signature(name('order-0')))
    with acting(users['doctor']):
        check('unchanged native order proof still authorizes only its own clinical source',assert_authorized_order(name('order-0')).patient==name('patient-0'))
    with acting(users['therapist-001']):
        from rehab.treatment_v9_execution import command
        result,_,_=command('execution_signature_request',dict(name=name('task-0')),str(uuid4()))
        check('the original execution signature action reports the actual bound demo proof',result['verified'] and result['scope']=='Demonstration' and not result['clinical_CA'])
    return dict(passed=True,checks=checks,count=len(checks),site=frappe.local.site,actual_Ed25519=True,actual_native_outbox=True,clinical_CA=False,real_HIS=False,scratch_business_changes_rolled_back=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--site',required=True,choices=['test_rehab_adminv11_20261106']);args=p.parse_args()
    frappe.init(args.site);frappe.connect()
    try:print(json.dumps(run(),ensure_ascii=False),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
