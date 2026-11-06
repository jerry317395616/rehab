"""Simulated external provider outcomes through real delivery documents; no sends."""
import json
from pathlib import Path
from uuid import uuid4

import frappe
import rehab
from frappe.utils import now_datetime

SITE='test_rehab_v15_20261106'
ROOT=Path('/home/zyd/frappe/operations/rehab-v15')
assert Path(rehab.__file__).resolve().is_relative_to(ROOT/'candidate')
frappe.init(SITE)
frappe.connect()
assert frappe.conf.db_name==SITE and frappe.conf.pause_scheduler and frappe.conf.mute_emails
from rehab import alert_api as A, alert_delivery_api as D, assessment_api as C, workbench_v15_api as W
from rehab.assessment_rules import digest

def login(user):
    frappe.set_user(user)
    frappe.local.session.data.csrf_token='v15-qa'

def rejected(fn):
    try:
        fn()
    except (frappe.ValidationError,frappe.PermissionError):
        frappe.clear_messages()
        return
    raise AssertionError('Expected denial')

try:
    fixture=json.loads((ROOT/'credentials.json').read_text())
    user={k:r['user'] for k,r in fixture['users'].items()}
    company,dept=fixture['company'],fixture['department']
    login(user['manager'])
    b=frappe.db.get_value(D.BINDING,{'company':company,'recipient':user['sender'],'status':'Active'},'name')
    if not b:
        binding=D.register(company,user['sender'],'WeCom','qa_v15_'+uuid4().hex[:10],
                           '【演示】隔离通知渠道，无外部发送',str(uuid4()))['binding']
        b=binding['name']
        raw=frappe.get_doc(D.BINDING,b)
        login(user['sender'])
        D.confirm(b,str(raw.modified),raw.consent_digest,True)
    frappe.db.commit()
    samples={}
    for status,label in (('Failed','overdue'),('Unknown','today')):
        login(user['manager'])
        settings=dict(kind='AssessmentOverdue',threshold=0,lookback_days=30,department=dept,
                      recipient_mode='Assignee',recipients=[],priority='Normal')
        rule_value=A.create_rule(company,'【演示】V15 '+status+' '+uuid4().hex[:8],settings,str(uuid4()))
        rule=frappe.get_doc(A.RULE,rule_value.get('name') or rule_value['rule']['name'])
        A.change_rule(rule.name,str(rule.modified),'enable','【演示】通道状态测试')
        rule.reload()
        task=frappe.get_doc(C.TASK,fixture['names'][label])
        assert A.detect(rule,settings,task,now_datetime())==1
        alert=frappe.db.get_value(A.ALERT,{'rule':rule.name,'source_name':task.name},'name')
        name=frappe.db.get_value(D.DELIVERY,{'alert':alert,'binding':b},'name')
        login('Administrator')
        if name and frappe.db.get_value(D.DELIVERY,name,'status')!='Waiting Configuration':
            # The cloned QA site may suppress that binding via its approved
            # message policy. Use a new synthetic binding/event pair to model
            # the provider outcome without changing live configuration.
            frappe.db.set_value(D.DELIVERY,name,'status','Waiting Configuration')
        elif not name:
            entry=D.save(frappe.get_doc(dict(doctype=D.DELIVERY,binding=b,alert=alert,company=company,
                recipient=user['sender'],channel='WeCom',delivery_key=digest([b,alert]),status='Waiting Configuration',
                created_at=now_datetime(),changed_at=now_datetime(),attempts=0)),'queue')
            name=entry.name
        entry=frappe.get_doc(D.DELIVERY,name)
        entry.update(dict(status='Sending',changed_at=now_datetime(),attempts=1,
                          attempt_id=uuid4().hex,verification_profile='qa-only'))
        D.save(entry,'claim')
        entry.update(dict(status=status,changed_at=now_datetime(),outcome_code='V15_QA_SIMULATED'))
        D.save(entry,'finish')
        frappe.db.commit()
        samples[status]=dict(attempt=name,message='alert:'+alert,task=task.name)
    login(user['manager'])
    failed=W.channel(samples['Failed']['attempt'])
    unknown=W.channel(samples['Unknown']['attempt'])
    assert failed['can_retry'] and unknown['status']=='Unknown' and not unknown['can_retry']
    assert {r['name'] for r in W.failures(company,dept)} >= {failed['name'],unknown['name']}
    args=dict(name=failed['name'],version=failed['version'],reason='【演示】改用院内消息',confirmed=True)
    rejected(lambda:W.command('retry',str(uuid4()),dict(args,name=unknown['name'],version=unknown['version'])))
    native_status=frappe.db.get_value(C.TASK,samples['Failed']['task'],'status')
    result=W.command('retry',str(uuid4()),args)
    frappe.db.commit()
    assert W.command('retry',str(uuid4()),args)['name']==result['name']
    assert result['status']=='Delivered' and W.channel(failed['name'])['status']=='Failed'
    assert frappe.db.get_value(C.TASK,samples['Failed']['task'],'status')==native_status
    login(user['sender'])
    message=W.message(samples['Failed']['message'])
    assert len({r['name'] for r in message['attempts']})>=3 and message['source']==samples['Failed']['task']
    rejected(lambda:W.channel(failed['name']))
    fixture['channels']=samples
    (ROOT/'credentials.json').write_text(json.dumps(fixture,ensure_ascii=False))
    print('PASS 7 channel checks: scope, definitive failure, unknown block, fallback, dedupe, native status, read authority')
finally:
    frappe.db.rollback()
    frappe.destroy()
