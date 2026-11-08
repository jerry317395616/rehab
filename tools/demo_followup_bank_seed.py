"""Operational, explicitly fictional question-bank and structured follow-up cases."""
import argparse
import fcntl
import json
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import frappe
from frappe.utils import nowdate, now_datetime
from demo_followup_workspace_seed import Seed as Sources, COMPANY, ROLE, acting
from rehab.followup_rules import RECORD_FIELDS

DATASET = 'REHAB_DEMO_FOLLOWUP_BANK_20261108_V1'
NOTE = '【演示】虚构身份及脚本回答的软件业务演练；无真实患者联系、短信发送、医学结论或医院CA签章。'
KINDS = ('Choice','MultiChoice','Text','Scale','YesNo')


class BankSeed:
    def __init__(self):
        self.folder = Path(frappe.get_site_path('private/files/rehab-demo-followup-bank')).absolute()
        assert not self.folder.is_symlink();self.folder.mkdir(mode=0o700,exist_ok=True);self.folder.chmod(0o700)
        self.path = self.folder/(DATASET+'-state.json');assert not self.path.is_symlink()
        self.state = json.loads(self.path.read_text()) if self.path.exists() else dict(
            site=frappe.local.site,dataset=DATASET,objects={},date=nowdate())
        assert self.state['site']==frappe.local.site and self.state['dataset']==DATASET

    def save(self):
        frappe.db.commit();temp=self.path.with_suffix('.tmp');assert not temp.is_symlink()
        temp.write_text(json.dumps(self.state,ensure_ascii=False,indent=2),encoding='utf-8');temp.chmod(0o600);temp.replace(self.path)

    def name(self,key):return self.state['objects'].get(key)

    def remember(self,key,name):self.state['objects'][key]=name;self.save();return name

    def command(self,action,body,key):
        from rehab.followup_workspace_api import command
        return command(action,str(uuid5(NAMESPACE_URL,DATASET+':'+key)),body)['result']

    def provision(self):
        from frappe.permissions import add_permission
        sources=Sources();sources.provision()
        self.state['users']=sources.state['users'];self.state['admissions']=sources.state['admissions']
        first=frappe.get_doc('Inpatient Record',self.state['admissions'][0]);assert first.company==COMPANY
        self.state['department']=first.medical_department
        assert self.state['department'] and '演示' in self.state['department']
        if not frappe.db.exists('Custom DocPerm',dict(parent='Diagnosis',role=ROLE,permlevel=0)):
            add_permission('Diagnosis',ROLE,0,'read')
        labels=['脑卒中后功能障碍','颈肩痛','腰痛','膝关节术后功能障碍','髋关节术后功能障碍','外伤后运动功能障碍']
        for i in range(60):
            key=f'diagnosis-{i}'
            if not self.name(key):
                label='【演示】'+labels[i%len(labels)]+f'（随访教学{i+1:03}）'
                name=frappe.db.get_value('Diagnosis',dict(diagnosis=label),'name')
                if not name:name=frappe.get_doc(dict(doctype='Diagnosis',diagnosis=label)).insert().name
                self.remember(key,name)
        for user in self.state['users'].values():frappe.clear_cache(user=user)
        self.save()

    def definition(self,kind,i):
        label=f'【演示】第{i+1:03}组：'
        descriptions=dict(Choice='本周康复活动的主要开展方式',MultiChoice='本次演练涉及的家庭康复活动',
            Text='康复活动感受与需要协助的问题',Scale='本次活动不适程度自评',YesNo='是否已阅读本次家庭康复演练说明')
        choices={'Choice':['【演示】按教学安排开展','【演示】仅模拟填写','【演示】待进一步沟通'],
                 'MultiChoice':['【演示】活动能力训练','【演示】生活能力练习','【演示】宣教内容复习']}.get(kind,[])
        result=dict(label=label+descriptions[kind],kind=kind,required=kind!='Text',choices=choices)
        if kind=='Scale':result['scale']=dict(minimum=0,maximum=10,step=1,unit='分',
            lower_label='【演示】无不适（虚构）',upper_label='【演示】最严重不适（虚构）')
        return result

    def seed_bank(self):
        from rehab import followup_bank_api as B
        for i in range(60):
            diagnoses=[self.name(f'diagnosis-{i}')]
            for kind in KINDS:
                label=f'question-{kind}-{i}'
                with acting(self.state['users']['doctor']):
                    if not self.name(label):
                        r=self.command('create_question',dict(company=COMPANY,department=self.state['department'],
                            definition=self.definition(kind,i),diagnoses=diagnoses,reference=NOTE+' 自定义题目与评分范围仅作输入和流程演练。'),label)
                        self.remember(label,r['question']['name'])
                with acting(self.state['users']['reviewer']):
                    doc=B.read(B.QUESTION,self.name(label))
                    if doc.status=='Draft':
                        self.command('change_question',dict(name=doc.name,expected_modified=str(doc.modified),action='publish',reason=NOTE+' 已核对虚拟演练用途。'),'publish-'+label);self.save()
                with acting(self.state['users']['manager']):
                    draft='draft-'+label
                    if not self.name(draft):
                        r=self.command('create_question',dict(company=COMPANY,department=self.state['department'],copy_from=self.name(label),
                            definition=self.definition(kind,i),diagnoses=diagnoses,reference=NOTE+' 可编辑第二版，发布前不替换原版本。'),draft)
                        self.remember(draft,r['question']['name'])
            with acting(self.state['users']['doctor']):
                label=f'questionnaire-{i}'
                items=[dict(question=self.name(f'question-{k}-{i}'),required=k!='Text' and (k!='MultiChoice' or i%2==0)) for k in KINDS]
                if not self.name(label):
                    r=self.command('create_questionnaire',dict(company=COMPANY,department=self.state['department'],
                        title=f'【演示】康复活动随访问卷 {i+1:03}',items=items,diagnoses=diagnoses,reference=NOTE+' 包含四类结构化题目及是/否题。'),label)
                    self.remember(label,r['questionnaire']['name'])
            with acting(self.state['users']['reviewer']):
                doc=B.read(B.QUESTIONNAIRE,self.name(label))
                if doc.status=='Draft':
                    self.command('change_questionnaire',dict(name=doc.name,expected_modified=str(doc.modified),action='publish',reason=NOTE+' 已核对题目版本、必答设置及病种关联。'),'publish-'+label);self.save()
            with acting('Administrator'):
                label=f'draft-questionnaire-{i}'
                if not self.name(label):
                    r=self.command('create_questionnaire',dict(company=COMPANY,department=self.state['department'],copy_from=self.name(f'questionnaire-{i}'),
                        title=f'【演示】待调整康复随访问卷 {i+1:03}',items=items,diagnoses=diagnoses,reference=NOTE+' 留作问卷增删、排序及保存演练。'),label)
                    self.remember(label,r['questionnaire']['name'])
            if i%5==4:print(json.dumps(dict(stage='native_followup_bank',completed=i+1)),flush=True)

    def seed_followups(self):
        from rehab import followup_api as F,followup_bank_api as B
        for i in range(60):
            with acting(self.state['users']['doctor']):
                for active in (False,True):
                    prefix='active-plan' if active else 'draft-plan';label=f'{prefix}-{i}'
                    if not self.name(label):
                        args=dict(company=COMPANY,questionnaire_names=[self.name(f'questionnaire-{i}')])
                        if active:args['questionnaire_names'].append(self.name(f'questionnaire-{(i+1)%60}'))
                        else:args['question_names']=[self.name(f'question-MultiChoice-{i}')]
                        compiled=B.compose(**args)
                        rules=dict(schema='rehab-followup-v2',mode='Nodes',interval_days=None,repeat_count=None,
                            nodes=[dict(key='ninitial',offset_days=0,label='【演示】首次康复随访'),dict(key='nreview',offset_days=7,label='【演示】后续康复随访')],questions=compiled['questions'])
                        r=self.command('create_plan',dict(inpatient_record=self.state['admissions'][i],
                            title=f'【演示】结构化'+('执行' if active else '待确认')+f'随访 {i+1:03}',
                            followup_type='【演示】结构化随访（'+('执行' if active else '待确认')+'）',starts_on=self.state['date'],
                            assigned_to=self.state['users']['nurse'],assigned_role='Rehab Nurse',rules=rules,reference=NOTE,
                            contact_basis=NOTE+' 仅限虚构身份和问答脚本。'),label)
                        self.remember(label,r['plan']['name'])
                    if active:
                        doc=F.read(F.PLAN,self.name(label))
                        if doc.status=='Draft':
                            self.command('activate_plan',dict(name=doc.name,expected_modified=str(doc.modified),
                                confirmation=NOTE+' 只确认软件演练安排，不进行真实联系。',contact_confirmed=1),'activate-'+label);self.save()
                        tasks=F.get_plan(doc.name)['tasks'];assert len(tasks)==2
                        tasks=sorted(tasks,key=lambda r:str(r['original_due_on']))
                        for idx,row in enumerate(tasks):self.remember(f'task-{i}-{idx}',row['name'])
            with acting(self.state['users']['nurse']):
                label=f'completed-record-{i}';task=self.name(f'task-{i}-0')
                if not self.name(label):
                    detail=F.get_task(task);answers={}
                    for q in detail['snapshot']['questions']:
                        answers[q['key']]={'Choice':q['choices'][0] if q['choices'] else None,
                            'MultiChoice':[q['choices'][0],q['choices'][-1]] if q['choices'] else None,
                            'Text':'【演示】虚拟患者按脚本反馈活动过程顺利，需要继续学习家庭活动安排。',
                            'Scale':0,'YesNo':False}[q['kind']]
                    values=dict(performed_at=str(now_datetime()),method='Other',outcome='Completed',respondent='Patient',
                        relationship='',identity_confirmed=True,answers=answers,summary=NOTE+' 已按虚构脚本填写，未作临床疗效判断。',
                        needs_action='No',action_plan='',early_reason='')
                    r=self.command('save_record',dict(followup_task=task,values=values),label);self.remember(label,r['record']['name'])
                doc=F.read(F.RECORD,self.name(label))
                if doc.status=='Draft':
                    self.command('submit_record',dict(name=doc.name,expected_modified=str(doc.modified)),'submit-'+label);self.save()
                label=f'editable-record-{i}'
                if not self.name(label):
                    values={k:None for k in RECORD_FIELDS};values['answers']={}
                    for field in ('relationship','summary','action_plan','early_reason'):values[field]=''
                    r=self.command('save_record',dict(followup_task=self.name(f'task-{i}-1'),values=values),label)
                    self.remember(label,r['record']['name'])
            if i%5==4:print(json.dumps(dict(stage='structured_followup_cases',completed=i+1)),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--site',required=True,choices=['test_rehab_adminv11_20261106','rehab.myyr.top'])
    parser.add_argument('--apply',action='store_true');args=parser.parse_args()
    assert (args.site=='rehab.myyr.top')==args.apply,'Formal demo writes require --apply'
    frappe.init(args.site)
    assert frappe.conf.db_name==('rehab_20261022' if args.apply else 'test_rehab_adminv11_20261106')
    if not args.apply:assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
    frappe.connect()
    try:
        frappe.set_user('Administrator');seed=BankSeed();lock=seed.folder/'seed.lock';assert not lock.is_symlink()
        with lock.open('a') as handle:
            lock.chmod(0o600);fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
            seed=BankSeed();seed.provision();seed.seed_bank();seed.seed_followups()
        print(json.dumps(dict(passed=True,site=args.site,questions_per_kind=60,published_questionnaires=60,
            editable_questionnaires=60,structured_active_plans=60,structured_draft_plans=60,
            archived_software_records=60,editable_record_drafts=60,demonstration=True,actual_patient_contact=False,outbound_messages=False)),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
