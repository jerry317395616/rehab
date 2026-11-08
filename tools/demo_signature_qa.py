"""Native clinical transitions and actual Ed25519 verification, scratch QA only."""
import json,os
from pathlib import Path
from uuid import uuid4
import frappe
from frappe.utils import add_days,nowdate,now_datetime


def run():
    from rehab import api,workflow
    from rehab.demo_adapter_scope import root,SCHEMA,COMPANY
    from rehab.eligibility import assert_authorized_order
    from rehab.integrations import signature_provider_error
    from rehab.patient_portal_rules import canonical
    state=json.loads(Path(frappe.get_site_path('private/files/rehab-demo-insurance/REHAB_DEMO_INSURANCE_20261108_V1-state.json')).read_text())
    user=state['users']['governance'];objects=state['objects'];checks=[]
    def name(key):return objects[key]['name']
    def check(label,value=True):
        assert value,label
        checks.append(label);print(json.dumps(dict(verified=label)),flush=True)
    def reject(label,fn):
        point='sig_qa_'+uuid4().hex[:10];frappe.db.savepoint(point)
        try:fn()
        except (frappe.PermissionError,frappe.ValidationError,ValueError):
            frappe.db.rollback(save_point=point);frappe.clear_messages();check(label)
        else:raise AssertionError('Expected rejection: '+label)
    folder=root();assert not folder.is_symlink();folder.mkdir(mode=0o700,exist_ok=True);folder.chmod(0o700)
    path=folder/'config.json';assert not path.is_symlink();old=path.read_bytes() if path.exists() else None
    def configuration(enabled=True):
        data=dict(schema=SCHEMA,site=frappe.local.site,company=COMPANY,software_only=True,enabled=enabled,patients=[name('patient-0')],actors=[user])
        temporary=folder/'config-qa.tmp';assert not temporary.is_symlink()
        temporary.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8');temporary.chmod(0o600);temporary.replace(path)
    try:
        configuration();frappe.set_user(user)
        def order(index):
            p=dict(schema='rehab-prescription-v1',duration_min=1,duration_max=120,period_kind='Calendar',period_days=1,period_limit=2,gap_minutes=0,weekdays=list(range(7)),equipment='Optional',
                risk=dict(disposition='Clear',assessed_at=str(now_datetime()),checks=[dict(key='demo_only',label='【演示】软件场景核对',result='Clear',finding='')],precautions='【演示】无真实医疗行为'))
            doc=frappe.get_doc(dict(doctype='Rehab Order',patient=name(f'patient-{index}'),company=COMPANY,care_setting='Inpatient',inpatient_record=name(f'admission-{index}'),
                therapy_type=frappe.db.get_value('Rehab Order',name(f'order-{index}-0'),'therapy_type'),clinical_department='【演示】康复医学科',clinical_reviewer=user,sessions_planned=2,
                start_date=nowdate(),end_date=add_days(nowdate(),1),frequency='【演示】软件签署接口验证',clinical_notes='【演示】软件场景，不构成真实医院医嘱或 CA 签章。',prescription_json=canonical(p))).insert()
            workflow.submit_order(doc.name);workflow.review_order(doc.name,'accept','【演示】指定账号临床流程软件回归');return doc.name
        one=order(0);check('native order reaches Awaiting Signature after submit and designated clinical review',frappe.db.get_value('Rehab Order',one,'status')=='Awaiting Signature')
        result=api.request_signature(one);check('actual actor signs the frozen native order with a persisted software proof',result['status']=='Authorized' and result['scope']=='Demonstration')
        proof=frappe.db.get_value('Rehab Order',one,'signature_reference')
        check('clinical authorization validates actual cryptographic proof',assert_authorized_order(one).name==one)
        second=api.request_signature(one)
        check('repeated signing reuses the original immutable proof',second['reused'] and frappe.db.get_value('Rehab Order',one,'signature_reference')==proof and frappe.db.count('Rehab Adapter Proof',{'source_name':one})==1)
        point='before_corruption';frappe.db.savepoint(point)
        frappe.db.set_value('Rehab Adapter Proof',proof,'signature','AAAA',update_modified=False)
        reject('verified flags and native Authorized status cannot replace a valid signature',lambda:assert_authorized_order(one))
        frappe.db.rollback(save_point=point)
        point='before_header_change';frappe.db.savepoint(point)
        frappe.db.set_value('Rehab Adapter Proof',proof,'scope','Clinical',update_modified=False)
        reject('a forged proof header cannot convert a software receipt to clinical CA',lambda:assert_authorized_order(one))
        frappe.db.rollback(save_point=point)
        configuration(False)
        reject('an absent or disabled site registry cannot be replaced by row flags',lambda:assert_authorized_order(one))
        configuration()
        other=order(1)
        reject('another demo patient not explicitly registered cannot use this adapter',lambda:api.request_signature(other))
        check('a source outside the sandbox still reports no configured CA',signature_provider_error(frappe._dict(company='NOT_THE_DEMO_COMPANY')) is not None)
        reject('generic proof API writes cannot insert verification evidence',lambda:frappe.get_doc(dict(doctype='Rehab Adapter Proof')).insert(ignore_permissions=True))
        check('the unchanged original proof remains valid after rejected changes',assert_authorized_order(one).name==one)
        return dict(passed=True,checks=checks,count=len(checks),site=frappe.local.site,actual_Ed25519_verified=True,hospital_CA_claimed=False,scratch_database_changes_rolled_back=True)
    finally:
        if old is None:
            if path.exists():path.unlink()
        else:
            path.write_bytes(old);path.chmod(0o600)


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--site',required=True,choices=['test_rehab_adminv11_20261106']);args=p.parse_args()
    frappe.init(args.site);frappe.connect()
    try:print(json.dumps(run(),ensure_ascii=False),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
