"""Native message regressions on the isolated site, rolled back in full."""
import json
from uuid import uuid4
import frappe
from frappe.utils import now_datetime
from demo_message_workspace_seed import Seed,COMPANY,DEPARTMENT
from demo_personal_workspace_seed import acting


def run():
    from rehab import message_workspace_api as W,workbench_v15_store as S,workbench_v15_messages as M
    seed=Seed();users=seed.state['users'];checks=[];scope=dict(company=COMPANY,department=DEPARTMENT)
    def check(label,value):assert value,label;checks.append(label)
    def reject(label,fn):
        try:fn()
        except (frappe.PermissionError,frappe.ValidationError,frappe.TimestampMismatchError):frappe.clear_messages()
        else:raise AssertionError(label)
        checks.append(label)
    with acting(users['doctor']):
        a=W.queue(**scope);b=W.queue(page=2,**scope)
        check('native inbox provides actual distinct server pages',a['total']>=180 and len(a['rows'])==30 and not {r['name'] for r in a['rows']}&{r['name'] for r in b['rows']})
        check('read and unread each have at least fifty real cases',all(W.queue(values=dict(reading=value),**scope)['total']>=50 for value in ('Read','Unread')))
        check('grouped processing records use native event identities',W.queue(view='records',**scope)['total']>=180)
        identifier=seed.state['objects']['unread-1'];row=W.detail(identifier)
        check('detail preserves original task visit and episode',bool(row['task']['episode'] and row['task']['encounter'] and row['can_mark_read']))
        source=row['source'];before=frappe.db.get_value('Rehab Assessment Task',source,['status','assigned_to','modified'],as_dict=True)
        key=str(uuid4());body=dict(ids=[identifier,identifier,seed.state['objects']['read-1'],'missing-notice'],confirmed=True)
        reply=W.command('read',key,body);items=reply['result']['items']
        check('bulk reading deduplicates selections and returns per-item outcomes',len(items)==3 and items[0]['status'] in ('Read','Skipped') and items[1]['status']=='Skipped' and items[2]['status']=='Skipped')
        at=W.detail(identifier)['read_at'];check('actual reading marker is persisted',bool(at))
        same=W.command('read',key,body);check('same request cannot duplicate reading history',same==reply and W.detail(identifier)['read_at']==at)
        check('lost-response recovery returns current authorized readings',W.receipt('read',key)['result']['items'][0]['message']['read_at']==at)
        reject('same nonce cannot substitute another message',lambda:W.command('read',key,dict(body,ids=[seed.state['objects']['unread-2']])))
        reject('reading requires explicit confirmation',lambda:W.command('read',str(uuid4()),dict(ids=[identifier],confirmed=False)))
        reject('reading batches are limited to one hundred',lambda:W.command('read',str(uuid4()),dict(ids=['x']*101,confirmed=True)))
        reject('invalid filters are rejected',lambda:W.queue(values=dict(reading='Any'),**scope))
        reject('foreign institution access is blocked',lambda:W.queue(company='【演示】V11系统管理演练机构'))
        reject('clinical reader cannot enter operational failure queue',lambda:W.queue(view='failures',**scope))
        check('reading never changes the clinical source or assignee',before==frappe.db.get_value('Rehab Assessment Task',source,['status','assigned_to','modified'],as_dict=True))
        report=seed.personal['objects']['review-message-0']
        reject('one recipient cannot read another recipient notice',lambda:W.detail(report))
        check('search uses actual message identifiers',W.queue(values=dict(search=identifier),**scope)['total']==1)
        compact=next(r for r in W.queue(values=dict(search=identifier),**scope)['rows'])
        check('list does not prematurely project full clinical references',not compact['task'].get('episode') and not compact['task'].get('encounter'))
    with acting(users['manager']):
        value=W.detail(identifier,sender=1);check('original sender can inspect delivery without marking another inbox read',not value['can_mark_read'])
        refused=W.command('read',str(uuid4()),dict(ids=[identifier],confirmed=True))
        check('sender cannot acknowledge on behalf of the recipient',refused['result']['items'][0]['status']=='Skipped')
    # A controlled synthetic external failure is used only inside this rollback.
    # No provider is called, no formal provider receipt or account is seeded.
    from rehab import alert_api as A,alert_delivery_api as D
    from rehab.alert_rules import canonical
    from rehab.assessment_rules import digest
    with acting(users['manager']):
        policy=dict(kind='AssessmentOverdue',threshold=0,lookback_days=1,department=DEPARTMENT,recipient_mode='Assignee',recipients=[],priority='Normal')
        rule=A.create_rule(COMPANY,'【演示】回滚消息核验',policy,uuid4().hex)['rule']
        native=frappe.get_doc('Rehab Alert Rule',rule['name'])
        doc=frappe.get_doc('Rehab Assessment Task',source)
        alert=A.save(frappe.get_doc(dict(doctype='Rehab Alert',rule=native.name,family=native.family,kind=policy['kind'],company=COMPANY,department=DEPARTMENT,patient=doc.patient,
            source_doctype=doc.doctype,source_name=doc.name,recipient=users['doctor'],priority='Normal',status='Open',detected_at=now_datetime(),facts_json=canonical({'demonstration':True}),
            rule_snapshot=native.rule_json,rule_digest=native.rule_digest,in_app_status='Created')),'detect')
        binding=D.register(COMPANY,users['doctor'],'WeCom','rehab-demo-rollback-'+uuid4().hex,'【演示】仅回滚核验，不调用提供方',str(uuid4()))['binding']
    with acting(users['doctor']):
        D.confirm(binding['name'],binding['modified'],digest(D.POLICY),True)
    with acting('Administrator'):
        delivery=D.save(frappe.get_doc(dict(doctype=D.DELIVERY,binding=binding['name'],alert=alert.name,company=COMPANY,recipient=users['doctor'],channel='WeCom',
            delivery_key=digest([binding['name'],alert.name]),status='Waiting Configuration',created_at=now_datetime(),changed_at=now_datetime(),attempts=0)),'queue')
        delivery.update(dict(status='Sending',attempts=1,attempt_id=uuid4().hex,verification_profile='isolated-rollback-only'));D.save(delivery,'claim')
        delivery.update(dict(status='Unknown',outcome_code='ISOLATED_ROLLBACK_CASE'));D.save(delivery,'finish')
        actor=frappe.get_doc('User',users['manager']);actor.add_roles(S.OPS)
    with acting(users['manager']):
        current=W.detail(delivery.name,'channel');check('unknown provider result is never retryable',current['status']=='Unknown' and not current['can_retry'])
        reject('backend blocks unknown-result retry',lambda:W.command('retry',str(uuid4()),dict(name=delivery.name,version=current['version'],reason='【演示】回滚验证',confirmed=True)))
    # Switch the isolated fixture through a separate legitimate claim/finish cycle.
    # Its rows are scratch-only and rolled back by the runner.
    with acting('Administrator'):
        # A second alert gives a distinct native delivery key.
        copy=frappe.get_doc({**alert.as_dict(),'name':None,'__islocal':1,'active_key':None});copy.flags.ignore_links=False
        copy=A.save(copy,'detect')
        failed=D.save(frappe.get_doc(dict(doctype=D.DELIVERY,binding=binding['name'],alert=copy.name,company=COMPANY,recipient=users['doctor'],channel='WeCom',delivery_key=digest([binding['name'],copy.name]),
            status='Waiting Configuration',created_at=now_datetime(),changed_at=now_datetime(),attempts=0)),'queue')
        failed.update(dict(status='Sending',attempts=1,attempt_id=uuid4().hex,verification_profile='isolated-rollback-only'));D.save(failed,'claim')
        failed.update(dict(status='Failed',outcome_code='ISOLATED_ROLLBACK_CASE'));D.save(failed,'finish')
    with acting(users['manager']):
        current=W.detail(failed.name,'channel');check('explicit failed scratch receipt allows an authorized in-app fallback',current['can_retry'])
        reject('outdated channel version cannot be retried',lambda:W.command('retry',str(uuid4()),dict(name=failed.name,version='old',reason='【演示】回滚验证',confirmed=True)))
        key=str(uuid4());body=dict(name=failed.name,version=current['version'],reason='【演示】回滚验证',confirmed=True)
        result=W.command('retry',key,body);check('fallback appends an actual in-app attempt to the original event',result['result']['attempt']['status']=='Delivered' and result['result']['channel']['event']==copy.name)
        check('retry and receipt recovery preserve the original idempotent attempt',W.command('retry',key,body)==result and W.receipt('retry',key)['result']['attempt']['name']==result['result']['attempt']['name'])
        frappe.db.delete('Has Role',dict(parent=users['manager'],parenttype='User',role=S.OPS))
        reject('withdrawn operations role blocks recovery immediately',lambda:W.receipt('retry',key))
    with acting('Guest'):reject('guest has no inbox access',lambda:W.queue())
    return dict(passed=True,site=frappe.local.site,count=len(checks),checks=checks,rollback_only=True,outbound_messages=False)


if __name__=='__main__':
    frappe.init('test_rehab_adminv11_20261106');assert frappe.conf.db_name=='test_rehab_adminv11_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails;frappe.connect()
    try:frappe.set_user('Administrator');print(json.dumps(run(),ensure_ascii=False),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
