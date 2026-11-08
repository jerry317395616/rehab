"""Native encounter identity regression. All scratch writes are rolled back."""
import argparse
import copy
import json
import sys
from pathlib import Path
from uuid import uuid4
import frappe


def run():
    from rehab import billing_v11_insurance as I,billing_v11_store as S
    from rehab.insurance_current import current_sources
    from rehab.insurance_encounter_sources import assemble_facts
    from rehab.insurance_history_sources import collect
    from rehab.billing_v11_sources import insurance_sources
    from rehab.insurance_rules import evaluate
    state=json.loads(Path(frappe.get_site_path('private/files/rehab-demo-insurance/REHAB_DEMO_INSURANCE_20261108_V1-state.json')).read_text())
    user=state['users']['officer'];company='【演示】康复业务中心';checks=[]
    def name(key):return state['objects'][key]['name']
    def check(label,condition=True):
        assert condition,label
        checks.append(label);print(json.dumps(dict(verified=label)),flush=True)
    def rejected(label,fn):
        point='qa_enc_'+uuid4().hex[:10];frappe.db.savepoint(point)
        try:fn()
        except (frappe.PermissionError,frappe.ValidationError,ValueError):
            frappe.db.rollback(save_point=point);frappe.clear_messages();check(label)
        else:raise AssertionError('Expected native rejection: '+label)
    frappe.set_user(user)
    # Observe real calls, without replacing reads, authorization or responses.
    rule=S.read(name('rule-draft-0'));trial=S.read(name('difference-trial-0'));read_names=[]
    def observe(frame,event,arg):
        if event=='call' and frame.f_code is S.read.__code__:read_names.append(frame.f_locals.get('name'))
    try:
        sys.setprofile(observe);approvals=I.trial_approvals(rule,trial)
    finally:sys.setprofile(None)
    others={name(f'disposition-{index}') for index in range(1,60)}
    check('approval lookup reads only the exact trial and retains full source authority',approvals==[name('check-current-0')] and not others.intersection(read_names))
    original=name('check-current-0');definition=S.value(S.read(name('workspace-rule-0')))
    candidate=copy.deepcopy(definition['policy']);daily=next(r for r in candidate['rules'] if r['key']=='daily_units')
    daily['params'].update(period='Encounter',maximum='1');daily['severity']='Block'
    _,_,facts,proof=I.trial_sample(candidate,original)
    result=evaluate(candidate,facts)
    finding=next(r for r in result['findings'] if r['rule']=='daily_units')
    check('native inpatient lineage counts both planned services',finding['observed']=='2' and result['status']=='Blocked')
    check('all native facts use the actual original admission',all(e['encounter']['name']==name('admission-0') for e in facts['current']+facts['history']))
    _,_,_,again=I.trial_sample(candidate,original)
    check('source and fact digests remain stable across repeated collection',proof==again)
    row=dict(check=original,input_digest=frappe.db.get_value('Rehab Insurance Check',original,'payload_digest'),**proof)
    I.trial_sources_current(candidate,dict(rows=[row]));check('unchanged native sources validate the sealed trial')
    with insurance_sources(company),current_sources():
        raw=collect('task',name('task-0-0'))
        ordinary=assemble_facts(definition['policy'],raw)
        check('calendar-only native checks keep their legacy fact shape',all('encounter' not in e for e in ordinary['facts']['current']+ordinary['facts']['history']))
        orders=[frappe.get_doc('Rehab Order',name(f'order-0-{offset}')) for offset in range(2)]
        peer=assemble_facts(definition['policy'],raw,clinical=True,orders=orders,force=True)
        check('calendar peers can contribute native identity to an encounter batch',all(e['encounter']['name']==name('admission-0') for e in peer['facts']['current']+peer['facts']['history']))
        private=assemble_facts(candidate,raw,clinical=True,orders=orders)
        public=assemble_facts(candidate,raw)
        check('private clinical and public financial compilers preserve identical visit facts',private['facts']==public['facts'])
    def built():
        with insurance_sources(company),current_sources():return assemble_facts(candidate,collect('task',name('task-0-0')))
    frappe.db.savepoint('qa_native_identity')
    # A new same-patient admission is a distinct visit, even on the same date.
    frappe.set_user('Administrator')
    parent=frappe.get_doc('Inpatient Record',name('admission-0')).as_dict()
    for k in ('name','creation','modified','owner','modified_by','amended_from'):parent.pop(k,None)
    parent.update(docstatus=0,status='Discharged')
    frappe.db.set_value('Inpatient Record',name('admission-0'),'status','Discharged')
    other=frappe.get_doc(parent).insert(ignore_permissions=True)
    frappe.db.set_value('Inpatient Record',name('admission-0'),'status','Admitted')
    frappe.db.set_value('Rehab Order',name('order-0-1'),'inpatient_record',other.name)
    frappe.set_user(user)
    fresh=built();result=evaluate(candidate,fresh['facts']);finding=next(r for r in result['findings'] if r['rule']=='daily_units')
    check('same patient different admission is excluded from this visit count',finding['observed']=='1')
    rejected('an old trial cannot be reused after encounter reassociation',lambda:I.trial_sources_current(candidate,dict(rows=[row])))
    frappe.db.rollback(save_point='qa_native_identity')
    frappe.db.savepoint('qa_foreign_parent')
    frappe.db.set_value('Inpatient Record',name('admission-0'),'patient',name('patient-1'))
    rejected('a parent reassigned to another patient cannot supply identity',built)
    frappe.db.rollback(save_point='qa_foreign_parent')
    check('legacy policy and check remain fresh after scratch rollback',I.detail(original)['source_current'])
    if frappe.local.site.startswith('test_'):
        # Patient Encounter is a genuine native record; no performed treatment,
        # signature, insurer approval or fee is invented by this regression.
        frappe.db.savepoint('qa_outpatient')
        frappe.set_user('Administrator')
        from frappe.permissions import add_permission
        role='Rehab Demo Insurance Source Reader'
        if not frappe.db.exists('Custom DocPerm',dict(parent='Patient Encounter',role=role,permlevel=0)):add_permission('Patient Encounter',role,0,'read')
        appointment_type=frappe.db.get_value('Appointment Type',{},'name')
        def encounter():
            return frappe.get_doc(dict(doctype='Patient Encounter',patient=name('patient-0'),company=company,
                appointment_type=appointment_type,practitioner=name('demo-person'),medical_department='【演示】康复医学科',
                encounter_date=state['date'],encounter_time='08:00:00')).insert(ignore_permissions=True).name
        first,second=encounter(),encounter()
        for offset in range(2):frappe.db.set_value('Rehab Order',name(f'order-0-{offset}'),dict(care_setting='Outpatient',inpatient_record=None,patient_encounter=first))
        frappe.set_user(user);fresh=built();check('native outpatient encounter is collected without a guessed visit',all(e['encounter']['doctype']=='Patient Encounter' and e['encounter']['name']==first for e in fresh['facts']['current']+fresh['facts']['history']))
        check('two services in one real outpatient visit accumulate',next(r for r in evaluate(candidate,fresh['facts'])['findings'] if r['rule']=='daily_units')['observed']=='2')
        frappe.db.set_value('Rehab Order',name('order-0-1'),'patient_encounter',second)
        check('different native outpatient visits do not accumulate',next(r for r in evaluate(candidate,built()['facts'])['findings'] if r['rule']=='daily_units')['observed']=='1')
        frappe.db.set_value('Rehab Order',name('order-0-1'),'patient_encounter',None)
        try:missing=built()
        except frappe.PermissionError:
            frappe.clear_messages();check('missing outpatient visit is blocked by complete native source authority')
        else:check('missing outpatient visit remains unknown and blocked',any(r['status']=='Unknown' for r in evaluate(candidate,missing['facts'])['findings']))
        frappe.set_user('Administrator');frappe.db.rollback(save_point='qa_outpatient');frappe.clear_cache(doctype='Patient Encounter')
    frappe.set_user(user)
    check('original active policy and check remain usable',I.detail(original)['source_current'])
    print(json.dumps(dict(passed=True,site=frappe.local.site,checks=checks,count=len(checks),all_scratch_writes_rolled_back=True)),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--site',required=True,choices=['test_rehab_adminv11_20261106','rehab.myyr.top']);args=parser.parse_args()
    frappe.init(args.site);frappe.connect()
    try:run()
    finally:frappe.db.rollback();frappe.destroy()
