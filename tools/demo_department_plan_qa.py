"""Rollback-only native alternative for already fully used demonstration plans."""
import json,hashlib
from pathlib import Path
from uuid import uuid4
from datetime import timedelta
import frappe
from frappe.utils import now_datetime,get_datetime
from demo_department_workspace_seed import Seed,COMPANY,DEPARTMENT,DAY,NOTE
from demo_personal_workspace_seed import acting


def run():
    from rehab import scheduling_api as A,billing_v11_store as B
    from rehab.eligibility import assert_authorized_order
    seed=Seed();checks=[];manager=seed.state['users']['manager'];old=seed.billing_name('order-0')
    from rehab.demo_adapter_scope import root
    def registry():return {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in root().iterdir() if p.is_file()}
    registry_before=registry();configuration=Path(frappe.get_site_path('site_config.json')).read_bytes()
    before=frappe.db.get_value('Rehab Order',old,['modified','order_digest','signature_reference','sessions_planned'],as_dict=True)
    old_tasks=frappe.db.count(A.TASK,{'rehab_order':old})
    with acting(manager):
        order,plan=seed.create_appointment_order(0)
        doc=assert_authorized_order(order)
        assert order!=old and doc.company==COMPANY and doc.patient==seed.billing_name('patient-0') and doc.sessions_planned==1
        assert doc.signature_provider=='Rehab Local Demonstration' and doc.status=='Authorized'
        checks.append('fresh plan uses native clinical review and the existing registered local-demo proof')
        assert frappe.db.get_value('Therapy Plan',plan,'rehab_order')==order
        assert seed.create_appointment_order(0)==(order,plan)
        checks.append('repeated preparation reuses the same original order and plan')
        equipment=frappe.get_doc(dict(doctype='Rehab Resource',resource_name='【演示】预约准备回滚设备 '+uuid4().hex,
            resource_type='Equipment',company=COMPANY,department=DEPARTMENT,enabled=1)).insert()
        start=max(get_datetime(DAY+' 09:45:00'),now_datetime()+timedelta(minutes=90));end=start+timedelta(minutes=30)
        assert str(end)[:10]==DAY and end<=get_datetime(DAY+' 18:00:00')
        result=A.schedule(order,seed.billing['users']['therapist-001'],str(start),str(end),seed.billing_name('room-0'),equipment.name,
            notes=NOTE+' 新演示计划预约回滚验证。',risk_acknowledged=1,request_id=str(uuid4()))
        task=result['task']['name'];assert frappe.db.get_value(A.TASK,task,'status')=='Scheduled'
        assert not frappe.db.exists('Rehab Treatment Execution',{'treatment_task':task}) and not frappe.db.exists(B.RECORD,{'kind':'Fee','source_name':task})
        checks.append('fresh plan can be booked through native scheduling without execution or fees')
        assert before==frappe.db.get_value('Rehab Order',old,['modified','order_digest','signature_reference','sessions_planned'],as_dict=True)
        assert old_tasks==frappe.db.count(A.TASK,{'rehab_order':old})
        checks.append('older signed plan session limit and existing tasks remain unchanged')
        remembered=seed.name('treatment-0');seed.state['objects'].pop('treatment-0');save=seed.remember
        seed.remember=lambda key,value:(seed.state['objects'].__setitem__(key,value) or value)
        try:recovered=seed.treatment_order(0)
        finally:seed.remember=save
        assert seed.name('treatment-0')==remembered and recovered==frappe.db.get_value(A.TASK,remembered,'rehab_order')
        checks.append('a committed native request is recovered before considering any additional plan')
        assert registry_before==registry() and configuration==Path(frappe.get_site_path('site_config.json')).read_bytes()
        checks.append('private demo registry keys and site configuration remain byte-identical')
    return dict(passed=True,site=frappe.local.site,count=len(checks),checks=checks,rollback_only=True,
        historical_sources_unchanged=True,ca_settings_changed=False,registry_changed=False,outbound_messages=False)


if __name__=='__main__':
    frappe.init('test_rehab_adminv11_20261106');assert frappe.conf.db_name=='test_rehab_adminv11_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails;frappe.connect()
    try:frappe.set_user('Administrator');print(json.dumps(run(),ensure_ascii=False),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
