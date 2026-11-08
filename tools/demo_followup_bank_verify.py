"""Read-only, dataset-specific evidence for every bank and structured-answer category."""
import argparse
from collections import Counter
import json

import frappe
from demo_followup_bank_seed import BankSeed,COMPANY,KINDS


def run():
    from rehab import followup_bank_api as B,followup_workspace_api as A,followup_api as F
    seed=BankSeed();objects=seed.state['objects'];totals={};groups={}
    for actor,user in (('administrator','Administrator'),('manager',seed.state['users']['manager'])):
        frappe.set_user(user);totals[actor]={}
        for view in ('questions','questionnaires','events'):
            value=A.bank_queue(view,dict(company=COMPANY))
            assert value['total']>=50 and len(value['rows'])==30 and all(r['company']==COMPANY for r in value['rows'])
            totals[actor][view]=value['total']
    frappe.set_user('Administrator')
    for kind in KINDS:
        for prefix in ('question-','draft-question-'):
            names=[objects[f'{prefix}{kind}-{i}'] for i in range(60)]
            rows=frappe.get_all(B.QUESTION,filters={'name':['in',names]},fields=['name','company','department','status','definition_json'],limit_page_length=0)
            assert len(rows)==60 and all(r.company==COMPANY and r.department==seed.state['department'] for r in rows)
            assert all(json.loads(r.definition_json)['kind']==kind for r in rows)
            assert all('【演示】' in json.loads(r.definition_json)['label'] for r in rows)
            groups[prefix+kind]=dict(Counter(r.status for r in rows))
    for prefix in ('questionnaire-','draft-questionnaire-'):
        names=[objects[f'{prefix}{i}'] for i in range(60)]
        rows=frappe.get_all(B.QUESTIONNAIRE,filters={'name':['in',names]},fields=['name','company','status'],limit_page_length=0)
        assert len(rows)==60 and all(r.company==COMPANY for r in rows)
        groups[prefix.rstrip('-')]=dict(Counter(r.status for r in rows))
    records=[];drafts=[]
    for i in range(60):
        value=F.get_record(objects[f'completed-record-{i}']);record=value['record'];answers=value['values']['answers']
        assert record['company']==COMPANY and record['status']=='Submitted' and record['signature_status']=='Not Connected'
        assert '【演示】' in value['values']['summary']
        assert {q['kind'] for q in value['snapshot']['questions']}==set(KINDS)
        assert all(q['source']['questionnaires'] and not q['source']['direct'] for q in value['snapshot']['questions'])
        assert len({source['name'] for q in value['snapshot']['questions'] for source in q['source']['questionnaires']})==2
        for q in value['snapshot']['questions']:
            if q['kind']=='Scale':assert answers[q['key']]==0 and not isinstance(answers[q['key']],bool)
            if q['kind']=='MultiChoice':assert isinstance(answers[q['key']],list) and len(answers[q['key']])==2
            if q['kind']=='YesNo':assert answers[q['key']] is False
        draft=F.get_record(objects[f'editable-record-{i}'])
        assert draft['record']['status']=='Draft' and draft['values']['performed_at'] is None
        assert all(v is None for v in draft['values']['answers'].values())
        plan=F.get_plan(objects[f'active-plan-{i}'])
        assert plan['plan']['status']=='Active' and plan['progress']['Completed']==1 and plan['progress']['Pending']==1
        assert plan['policy']['rules']['schema']=='rehab-followup-v2'
        pending=F.get_plan(objects[f'draft-plan-{i}'])
        assert pending['plan']['company']==COMPANY and pending['plan']['status']=='Draft'
        assert pending['policy']['rules']['schema']=='rehab-followup-v2' and not pending['tasks']
        assert '【演示】' in pending['plan']['title']
        assert len(pending['policy']['rules']['questions'])==5
        assert any(q['source']['direct'] for q in pending['policy']['rules']['questions'])
        drafts.append(pending['plan']['name'])
        records.append(record['name'])
    return dict(passed=True,site=frappe.local.site,company=COMPANY,demonstration=True,minimum=50,
        totals=totals,persisted_question_groups=groups,structured_archives=len(records),unanswered_record_drafts=60,
        active_structured_plans=len(records),draft_structured_plans=len(drafts),zero_and_false_preserved=True,
        two_questionnaire_sources_preserved=True,actual_patient_contact=False,outbound_messages=False,hospital_ca_connected=False,read_only=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--site',required=True,choices=['test_rehab_adminv11_20261106','rehab.myyr.top']);args=parser.parse_args()
    frappe.init(args.site)
    assert frappe.conf.db_name==('rehab_20261022' if args.site=='rehab.myyr.top' else 'test_rehab_adminv11_20261106')
    frappe.connect()
    try:
        frappe.set_user('Administrator');print(json.dumps(run(),ensure_ascii=False),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
