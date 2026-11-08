"""Native bank and clinical-snapshot regression. QA scratch writes roll back."""
import copy
import json
from uuid import uuid4

import frappe
from frappe.utils import now_datetime,nowdate
from demo_followup_bank_seed import BankSeed,COMPANY,NOTE,acting


def run():
    from rehab import followup_bank_api as B,followup_workspace_api as A,followup_api as F
    seed=BankSeed();users=seed.state['users'];checks=[]
    def check(label,valid=True):
        assert valid,label
        checks.append(label);print(json.dumps(dict(verified=label)),flush=True)
    def reject(label,callback):
        point='bank_reject_'+uuid4().hex[:12];frappe.db.savepoint(point)
        try:callback()
        except (frappe.ValidationError,frappe.PermissionError,frappe.LinkExistsError):
            frappe.db.rollback(save_point=point);frappe.clear_messages();check(label)
        else:raise AssertionError('Expected rejection: '+label)
    def command(action,values,request=None):return A.command(action,request or str(uuid4()),values)
    common=dict(company=COMPANY,department=seed.state['department'],diagnoses=[seed.name('diagnosis-0')],reference=NOTE)
    parents={}
    with acting(users['doctor']):
        request=str(uuid4());data=dict(common,definition=seed.definition('MultiChoice',0))
        first=command('create_question',data,request);multi=first['result']['question']
        before=frappe.db.count(B.QUESTION)
        repeated=command('create_question',data,request)
        check('original creation retry returns the same persisted question',repeated['target_name']==multi['name'] and frappe.db.count(B.QUESTION)==before)
        reject('same request cannot substitute another question definition',lambda:command('create_question',dict(data,reference=NOTE+' changed'),request))
        parents['MultiChoice']=multi
        for kind in ('Text','Choice','Scale','YesNo'):
            parents[kind]=command('create_question',dict(common,definition=seed.definition(kind,0)))['result']['question']
    with acting(users['nurse']):
        reject('another department worker cannot read a private author draft',lambda:B.get_question(multi['name']))
        check('native generic draft list respects ownership',not frappe.get_list(B.QUESTION,filters={'name':multi['name']},fields=['name']))
    with acting(users['reviewer']):
        for kind,row in parents.items():
            parents[kind]=command('change_question',dict(name=row['name'],expected_modified=str(row['modified']),action='publish',reason=NOTE))['result']['question']
        check('clinical reviewer publishes actual immutable question versions',all(r['status']=='Published' for r in parents.values()))
    with acting(users['doctor']):
        q=parents['MultiChoice']
        reject('published question cannot be edited in place',lambda:command('update_question',dict(name=q['name'],expected_modified=str(q['modified']),definition=seed.definition('MultiChoice',0),diagnoses=common['diagnoses'],reference=NOTE)))
        reject('published question cannot be physically deleted',lambda:command('delete_question',dict(name=q['name'],expected_modified=str(q['modified']),reason=NOTE)))
        doc=B.read(B.QUESTION,q['name'])
        reject('native document save cannot bypass the bank controller',lambda:doc.save(ignore_permissions=True))
        child=frappe.get_doc('Rehab Followup Disease',doc.diagnoses[0].name)
        reject('native child save cannot broaden a published diagnosis scope',lambda:child.save(ignore_permissions=True))
        reject('generic event insert cannot manufacture publication evidence',lambda:frappe.get_doc(dict(doctype=B.EVENT)).insert(ignore_permissions=True))
        forms=[]
        for index in (0,1):
            items=[dict(question=row['name'],required=kind!='Text' and (kind!='MultiChoice' or bool(index))) for kind,row in parents.items()]
            row=command('create_questionnaire',dict(common,title='【演示】原生问卷校验 '+str(index),items=items))['result']['questionnaire'];forms.append(row)
    with acting(users['reviewer']):
        for i,row in enumerate(forms):forms[i]=command('change_questionnaire',dict(name=row['name'],expected_modified=str(row['modified']),action='publish',reason=NOTE))['result']['questionnaire']
    with acting(users['doctor']):
        composed=B.compose(COMPANY,questionnaire_names=[r['name'] for r in forms])
        check('combining two questionnaires deduplicates the same five question versions',len(composed['questions'])==5)
        check('combined provenance retains both questionnaire versions',all(len(q['source']['questionnaires'])==2 for q in composed['questions']))
        B.validate_sources(composed,COMPANY);check('composed question sources pass current version and scope checks')
        direct=B.compose(COMPANY,[q['name']],[forms[0]['name']]);B.validate_sources(direct,COMPANY)
        check('direct required question is not weakened by optional questionnaire use',next(r for r in direct['questions'] if r['kind']=='MultiChoice')['required'])
        forged=copy.deepcopy(composed);forged['questions'][0]['label']='【演示】伪改原题'
        reject('sourced question content cannot be silently rewritten',lambda:B.validate_sources(forged,COMPANY))
        rules=dict(schema='rehab-followup-v2',mode='Nodes',interval_days=None,repeat_count=None,
            nodes=[dict(key='nfirst',offset_days=0,label='【演示】原生校验')],questions=composed['questions'])
        params=dict(inpatient_record=seed.state['admissions'][0],title='【演示】原生结构化随访校验',followup_type='【演示】临时校验'+uuid4().hex[:10],
            starts_on=nowdate(),assigned_to=users['nurse'],assigned_role='Rehab Nurse',rules=rules,reference=NOTE,contact_basis=NOTE)
        plan=command('create_plan',params)['result']['plan']
        active=command('activate_plan',dict(name=plan['name'],expected_modified=str(plan['modified']),confirmation=NOTE,contact_confirmed=1))['result']
        task=active['tasks'][0]
        check('native plan activation materializes the frozen structured questionnaire',F.get_task(task['name'])['snapshot']['questions']==rules['questions'])
        blocked=command('create_plan',dict(params,followup_type='【演示】待确认校验'+uuid4().hex[:10]))['result']['plan']
        template=command('create_template',dict(company=COMPANY,title='【演示】新版类型校验',followup_type='【演示】新版题型',rules=rules,reference=NOTE))['result']['template']
        legacy=dict(rules,schema='rehab-followup-v1',questions=[dict(key='qlegacy',label='旧版字段',kind='Text',required=False,choices=[])])
        reject('old clients cannot downgrade and drop a new questionnaire schema',lambda:command('update_template',dict(name=template['name'],expected_modified=str(template['modified']),title=template['title'],followup_type=template['followup_type'],rules=legacy,reference=NOTE)))
    with acting(users['nurse']):
        answers={r['key']:False if r['kind']=='YesNo' else 0 if r['kind']=='Scale' else [r['choices'][0]] if r['kind']=='MultiChoice' else r['choices'][0] if r['kind']=='Choice' else NOTE for r in rules['questions']}
        values=dict(performed_at=str(now_datetime()),method='Other',outcome='Completed',respondent='Patient',relationship='',identity_confirmed=True,
            answers=answers,summary=NOTE,needs_action='No',action_plan='',early_reason='')
        scale=next(r['key'] for r in rules['questions'] if r['kind']=='Scale')
        reject('boolean cannot masquerade as a numeric score in a draft',lambda:command('save_record',dict(followup_task=task['name'],values=dict(values,answers=dict(answers,**{scale:True})))))
        saved=command('save_record',dict(followup_task=task['name'],values=values))['result']['record']
        final=command('submit_record',dict(name=saved['name'],expected_modified=str(saved['modified'])))['result']
        check('structured answers archive through native clinical validation',final['record']['status']=='Submitted')
        check('zero score is retained as an actual answer',final['values']['answers'][scale]==0)
        check('questionnaire sources remain in the original archived snapshot',final['snapshot']['questions']==rules['questions'])
        check('manual record does not claim hospital CA verification',final['record']['signature_status']=='Not Connected')
        frozen=F.get_record(final['record']['name'])
    with acting(users['doctor']):
        doc=B.get_question(parents['Scale']['name'])['question']
        command('change_question',dict(name=doc['name'],expected_modified=str(doc['modified']),action='retire',reason=NOTE))
        reject('retired question cannot enter a new composition',lambda:B.compose(COMPANY,[doc['name']]))
        reject('retired source prevents a previously drafted plan from activating',lambda:command('activate_plan',dict(name=blocked['name'],expected_modified=str(blocked['modified']),confirmation=NOTE,contact_confirmed=1)))
        check('retirement preserves the prior archive and original answers',F.get_record(frozen['record']['name'])==frozen)
        draft_request=str(uuid4());draft_body=dict(common,definition=seed.definition('Text',1))
        draft=command('create_question',draft_body,draft_request)['result']['question']
        draft=command('update_question',dict(name=draft['name'],expected_modified=str(draft['modified']),
            definition=seed.definition('Text',1),diagnoses=[seed.name('diagnosis-1')],reference=NOTE))['result']['question']
        history=frappe.get_all(B.EVENT,filters=dict(target_doctype=B.QUESTION,target_name=draft['name'],action='Updated'),pluck='name')
        proof=B.read(B.EVENT,history[0])
        check('changing disease tags keeps both old and new history scopes',set(B.diagnosis_names(proof))==set(common['diagnoses']+[seed.name('diagnosis-1')]))
        deleted=command('delete_question',dict(name=draft['name'],expected_modified=str(draft['modified']),reason=NOTE))
        check('unreferenced draft is actually deleted with a durable tombstone',not frappe.db.exists(B.QUESTION,draft['name']) and deleted['result']['after']['deleted'])
        receipt=A.receipt(draft_request)
        check('original creation receipt resolves to the retained deletion history',receipt['found'] and receipt['target_doctype']==B.EVENT and receipt['original_target']['name']==draft['name'])
        queue=A.queue('commands',dict(company=COMPANY))
        check('deleted bank target remains discoverable in original actor operations',any(r['request_id']==draft_request for r in queue['rows']))
        check('old deep link resolves to real deletion history',A.detail(B.QUESTION,draft['name'])['after']['deleted'])
        draft=command('create_question',dict(common,definition=seed.definition('Choice',2)))['result']['question']
        command('create_question',dict(common,definition=seed.definition('Choice',2),copy_from=draft['name']))
        reject('native references block deletion of a referenced draft',lambda:command('delete_question',dict(name=draft['name'],expected_modified=str(draft['modified']),reason=NOTE)))
        check('failed deletion leaves the original draft and no false tombstone',frappe.db.exists(B.QUESTION,draft['name']) and not frappe.db.exists(B.EVENT,dict(target_doctype=B.QUESTION,target_name=draft['name'],action='Deleted')))
    return dict(passed=True,count=len(checks),checks=checks,site=frappe.local.site,scratch_changes_rolled_back=True,actual_patient_contact=False,outbound_messages=False)


if __name__=='__main__':
    frappe.init('test_rehab_adminv11_20261106')
    assert frappe.conf.db_name=='test_rehab_adminv11_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    frappe.connect()
    try:
        frappe.set_user('Administrator');print(json.dumps(run(),ensure_ascii=False),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
