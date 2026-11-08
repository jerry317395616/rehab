"""Persist explicit in-app demonstration notices and native reading history."""
import argparse,fcntl,json
from pathlib import Path
from uuid import NAMESPACE_URL,uuid5
import frappe
from demo_personal_workspace_seed import COMPANY,DEPARTMENT,acting

DATASET='REHAB_DEMO_MESSAGES_20261108_V1'
SOURCE='REHAB_DEMO_PERSONAL_20261108_V1'
NOTE='【演示】消息中心软件操作案例；仅院内演示消息，不代表临床操作或外部渠道送达。'


class Seed:
    def __init__(self):
        self.folder=Path(frappe.get_site_path('private/files/rehab-demo-messages')).absolute()
        assert not self.folder.is_symlink();self.folder.mkdir(mode=0o700,exist_ok=True);self.folder.chmod(0o700)
        self.path=self.folder/(DATASET+'-state.json');assert not self.path.is_symlink()
        source=Path(frappe.get_site_path('private/files/rehab-demo-personal',SOURCE+'-state.json'))
        assert not source.is_symlink();self.personal=json.loads(source.read_text())
        assert self.personal['site']==frappe.local.site and self.personal['dataset']==SOURCE and len(self.personal['sources'])==60
        self.state=json.loads(self.path.read_text()) if self.path.exists() else dict(site=frappe.local.site,dataset=DATASET,source_dataset=SOURCE,objects={},users=self.personal['users'])
        assert self.state['site']==frappe.local.site and self.state['dataset']==DATASET

    def token(self,key):return str(uuid5(NAMESPACE_URL,DATASET+':'+key))
    def save(self):
        frappe.db.commit();temp=self.path.with_suffix('.tmp');assert not temp.is_symlink()
        temp.write_text(json.dumps(self.state,ensure_ascii=False,indent=2),encoding='utf-8');temp.chmod(0o600);temp.replace(self.path)

    def run(self):
        from rehab import workbench_v15_messages as M,message_workspace_api as W
        for i in range(60):
            for case,task,label in [('unread','pending','【演示】消息中心待阅读'),('read','completed','【演示】消息中心阅读留痕')]:
                key=case+'-'+str(i);name=self.personal['objects']['task-'+task+'-'+str(i)]
                with acting(self.state['users']['manager']):
                    doc=frappe.get_doc('Rehab Assessment Task',name)
                    assert doc.company==COMPANY and doc.department==DEPARTMENT and doc.assigned_to==self.state['users']['doctor']
                    assert frappe.db.get_value('Patient',doc.patient,'patient_name').startswith('【演示】')
                    row=M.event(self.token(key),doc.assigned_to,'assessment',doc.name,COMPANY,DEPARTMENT,label,self.state['users']['manager'])
                self.state['objects'][key]=row.name;self.save()
            if i%10==9:print(json.dumps(dict(stage='in_app_messages',cases=i+1)),flush=True)
        ids=[self.state['objects']['read-'+str(i)] for i in range(60)]
        with acting(self.state['users']['doctor']):
            result=W.command('read',self.token('read-baseline'),dict(ids=ids,confirmed=True))
            assert len(result['result']['items'])==60 and all(r['message']['read_at'] for r in result['result']['items'])
        self.save()


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--site',required=True,choices=['test_rehab_adminv11_20261106','rehab.myyr.top']);parser.add_argument('--apply',action='store_true');args=parser.parse_args()
    assert (args.site=='rehab.myyr.top')==args.apply
    frappe.init(args.site);assert frappe.conf.db_name==('rehab_20261022' if args.apply else args.site)
    if not args.apply:assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
    frappe.connect()
    try:
        frappe.set_user('Administrator');seed=Seed();lock=seed.folder/'seed.lock';assert not lock.is_symlink()
        with lock.open('a') as stream:
            lock.chmod(0o600);fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB);seed.run()
        print(json.dumps(dict(passed=True,site=args.site,dataset=DATASET,notices=120,read_markers=60,demonstration=True,
            clinical_sources_unchanged=True,outbound_messages=False,external_provider_receipts_created=False)),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
