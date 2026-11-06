"""Isolated equipment workflow exercise using synthetic signed-adapter data."""
import json,os,sys
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

root=Path('/home/zyd/frappe/operations/rehab-v13')
bench=Path('/home/zyd/frappe/rehab-bench')
sys.path.insert(0,str(root/'candidate'));os.chdir(bench/'sites')
import frappe,rehab
from frappe.utils import now_datetime
assert Path(rehab.__file__).resolve().is_relative_to(root/'candidate')
frappe.init('test_rehab_v13_20261106');frappe.connect()
assert frappe.conf.db_name=='test_rehab_v13_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
from rehab import operations_v13_api as A, operations_v13_store as S, operations_v13_devices as D, equipment_api as E
from rehab.equipment_availability import availability
result=json.loads((root/'result.json').read_text())
credentials=json.loads((root/'credentials.json').read_text())
company=credentials['company'];department=result['department'];manager=credentials['users']['manager']['user']
checks=[]

def ok(condition,label):
    assert condition,label
    checks.append(label)
    print('PASS',label,flush=True)

def denied(fn,label):
    mark='v13_review_'+uuid4().hex[:10]
    frappe.db.savepoint(mark)
    try:fn()
    except (frappe.PermissionError,frappe.ValidationError):
        frappe.db.rollback(save_point=mark);frappe.clear_messages()
    else:raise AssertionError(label)
    ok(True,label)

def cmd(section,action,data):
    return A.command(section,action,str(uuid4()),company,department,data)

try:
    frappe.set_user('Administrator')
    frappe.get_doc('User',manager).add_roles('Rehab Device Gateway')
    frappe.db.commit()
    frappe.set_user(manager)
    frappe.local.session.data.csrf_token='qa-only'
    resource=E.resource(result['ids']['device'])
    prior=frappe.db.count(S.RECORD,{'kind':'WorkOrder','source_name':resource.name})
    now=now_datetime()
    planned=dict(device=resource.name,planned=True,starts_at=str(now+timedelta(hours=2)),
                 ends_at=str(now+timedelta(hours=3)),assignee=manager,priority='Routine',
                 reason='【演示】预约影响专项验收',confirmed=True)
    impact=A.preview('10/02','impacts',company,department,planned)
    denied(lambda:cmd('10/02','work_order',dict(planned,impact_token='expired')),'Changed impact token cannot create downtime')
    work=cmd('10/02','work_order',dict(planned,impact_token=impact['token']))
    ok(frappe.db.count(S.RECORD,{'kind':'WorkOrder','source_name':resource.name})==prior+1,'One work order and native hold created')
    hold=E._read(E.HOLD,work['content']['hold'])
    gate=availability(resource,planned['starts_at'],planned['ends_at'])
    ok(not gate['available'] and any('计划停用' in x for x in gate['reasons']),
       'Planned hold blocks the original equipment time window')
    denied(lambda:E.close_hold(hold.name,str(hold.modified),'演示直接解除','QA',cancel=1),
           'Legacy action cannot bypass controlled V13 hold verification')
    protocol=A.detail('10/03',result['ids']['protocol'])
    hardware=protocol['content']
    key=uuid4().hex[:12]
    # Deliberately synthetic device bytes and association. Existing clinical rows are read-only.
    sample=dict(id=key+'-1',patient='P-QA',encounter='ip:QA',episode='EP-QA',task='TASK-QA',
                firmware=hardware['firmware'],protocol_version=hardware['version'],captured_at=str(now-timedelta(minutes=2)),
                measurements=dict(duration=dict(unit='min',value='2')))
    session=S.create('Collection','【演示】离线补传合约夹具',company,department,'Ended',dict(
        **{k:sample[k] for k in ('patient','encounter','episode','task','firmware','protocol_version')},
        mapping=hardware['mapping'],opened_at=str(now-timedelta(minutes=4)),ended_at=str(now-timedelta(minutes=1))),
        'Rehab Resource',resource.name)
    raw=[sample,sample,dict(sample,id=key+'-2',measurements=dict(duration=dict(unit='s',value='2')))]
    hook=frappe.get_hooks
    def hooks(name=None,*args,**kwargs):
        return ['rehab.operations_v13_devices.qa_vendor_verifier'] if name=='rehab_v13_device_batch_verifier' else hook(name,*args,**kwargs)
    denied(lambda:D.receive(resource.name,session.name,raw,mode='offline'),
           'Real unconfigured gateway cannot create receipt')
    with (
        patch.object(D,'collection_access',side_effect=S.value),
        patch.object(frappe,'get_hooks',side_effect=hooks),
        patch.object(D,'qa_vendor_verifier',create=True,new=lambda device,collection,rows:rows),
    ):
        offline=D.receive(resource.name,session.name,raw,mode='offline')
        ok(offline['status']=='Queued' and D.receive(resource.name,session.name,raw,mode='offline')['reused'],
           'Attested cached batch remains queued and repeated transmission reuses it')
        doc=S.read('10/03',offline['name'])
        replay=cmd('10/03','replay_offline',dict(name=doc.name,modified=str(doc.modified),confirmed=True))
        pieces=replay['content']['results']
        ok(replay['status']=='Partial' and [r['status'] for r in pieces]==['Received','Received','Isolated'],
           'Original cached batch gives explicit mixed success and isolation')
        ok(pieces[0]['name']==pieces[1]['name'] and pieces[1]['reused'],'Same source bytes produce one persistent packet')
        invalid=A.detail('10/03',pieces[2]['name'])
        ok('measurements' not in invalid['content']['raw'],'Raw untrusted values stay out of ordinary projections')
        checked=cmd('10/03','review_isolation',dict(name=invalid['name'],modified=str(invalid['modified']),
            reason='核对发现设备源单位与原冻结版本不一致',confirmed=True))
        ok(checked['status']=='Isolated' and len(checked['content']['checks'])==1,
           'Recheck notes append evidence without overwriting isolated original')
    (root/'device-workflow-result.json').write_text(json.dumps(dict(checks=checks,fixtures='synthetic-adapter-only'),ensure_ascii=False,indent=2))
    frappe.db.commit()
finally:
    frappe.db.rollback();frappe.destroy()
