"""Billing transaction contracts on actual read-only execution sources.

Only this process substitutes unavailable CA/document eligibility and the HIS
price/transport contracts. Catalog approval/date invariants are tested by the
separate real catalog suite. No provider, signature or clinical row is changed.
"""
import json,os,sys,subprocess,time
from pathlib import Path
from contextlib import ExitStack,contextmanager
from decimal import Decimal,ROUND_HALF_UP
from unittest.mock import patch
from uuid import uuid4

BASE=Path('/home/zyd/frappe/operations/rehab-v11-20261106')

def connect():
    sys.path.insert(0,str(BASE/'candidate'));os.chdir('/home/zyd/frappe/rehab-bench/sites')
    import frappe
    frappe.init('test_rehab_v11_20261106');frappe.connect()
    assert Path(__file__).resolve().is_relative_to(BASE/'candidate') and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    return frappe

@contextmanager
def contracts(generations=None,provider=None):
    import frappe
    from rehab import billing_v11_billing as B,billing_v11_provider as H
    from rehab.billing_v11_rules import decimal,total
    versions=generations if generations is not None else {}
    def eligibility(source):
        if source['execution_status']!='Ended':frappe.throw('QA合约也不允许未结束的实际执行。')
        return True
    def quote(source,name=''):
        version=str(versions.get(source['task'],1))
        try:amount=Decimal(total(str(source['quantity']),'8.40')).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
        except ValueError:frappe.throw('QA合约缺少明确可计费实际量，不能补造计量。')
        return dict(mapping='SIMULATED-HIS-'+source['task'],modified=version,digest=version,catalog_record='SIMULATED-CATALOG',catalog_version=version,
            code='QA-SERVICE',name='【演示】进程内HIS报价合约',quantity=str(source['quantity']),unit=source['unit'],price='8.40',amount=str(amount),currency='CNY',amount_precision=2,rounding='HALF_UP')
    with ExitStack() as stack:
        stack.enter_context(patch.object(B,'billable',side_effect=eligibility));stack.enter_context(patch.object(B,'mapping',side_effect=quote))
        stack.enter_context(patch.object(frappe,'enqueue',return_value=None))
        if provider is not None:stack.enter_context(patch.object(H,'provider',return_value=provider))
        yield

def child(task,actor):
    frappe=connect()
    try:
        from rehab import billing_v11_api as A,billing_v11_billing as B
        frappe.set_user(actor)
        with contracts():
            preview=B.check(task);print('READY',flush=True)
            key=str(uuid4());data=dict(task=task,expected_digest=preview['expected_digest'],confirmed=True);retried=False;retry_status=None;retry_type=None
            try:result=A.command('billing.prepare',key,data)
            except frappe.ValidationError as error:
                if '当前记录正被其他操作处理' not in str(error):raise
                # Native optimistic snapshot isolation may reject a current
                # read after waiting on another transaction. This is a new
                # request transaction with the SAME id and payload, never an
                # in-transaction commit or an external-send retry.
                retry_status=getattr(error,'http_status_code',None);retry_type=type(error).__name__
                frappe.db.rollback();frappe.clear_messages();retried=True;result=A.command('billing.prepare',key,data)
            frappe.db.commit()
            print(json.dumps(dict(name=result['name'],already_exists=result.get('already_exists'),retried_native_snapshot=retried,retry_status=retry_status,retry_type=retry_type)),flush=True)
    finally:frappe.destroy()

def run():
    frappe=connect()
    try:
        from frappe.utils import now_datetime
        from rehab import billing_v11_api as A,billing_v11_billing as B,billing_v11_provider as H,billing_v11_store as S
        from rehab.billing_v11_sources import execution,candidates,billable
        fixture=json.loads((BASE/'v11-fixture.json').read_text());company=fixture['company'];users=fixture['users'];clerk=users['billing'];reviewer=users['compensation'];supervisor=users['reconcile'];checks=[]
        def switch(user):frappe.set_user(user);frappe.local.session.data.csrf_token='isolated-v11-billing-contract'
        def ok(test,label):assert test,label;checks.append(label)
        def deny(fn,label):
            point='qa_'+uuid4().hex[:12];frappe.db.savepoint(point)
            try:fn()
            except (frappe.ValidationError,frappe.PermissionError):frappe.db.rollback(save_point=point);frappe.clear_messages();checks.append(label);return
            raise AssertionError(label+' was not rejected')
        def command(action,data,key=None):return A.command(action,key or str(uuid4()),data)
        def modified(name):return str(S.read(name).modified)
        switch('Administrator');other='v11_pure_billing@example.invalid'
        assert frappe.db.exists('User',other);switch(clerk);sources=[];interrupted=None;resumed=None
        for row in S.complete(['Fee'],{'company':company}):
            if row['status']=='Failed' and row['source_doctype']=='Rehab Treatment Task' and row['content'].get('mapping',{}).get('code')=='QA-SERVICE' and not frappe.db.exists(S.RECORD,{'kind':'FeeCorrection','source_name':row['name']}):
                resumed=row;sources.append(execution(row['source_name']));break
        for task in candidates(dict(company=company)):
            if B.existing(task):continue
            try:source=execution(task)
            except (frappe.ValidationError,frappe.PermissionError):continue
            if source['execution_status']=='Ended' and len(sources)<2:sources.append(source)
            elif source['execution_status']=='Interrupted' and not interrupted:interrupted=source
        assert len(sources)==2 and interrupted,'Need two unbilled Ended and one Interrupted actual demo sources'
        sources.append(interrupted)
        a,b,c=[s['task'] for s in sources]
        original={(dt,name):str(frappe.db.get_value(dt,name,'modified')) for s in sources for dt,name in [('Rehab Treatment Task',s['task']),('Rehab Order',s['order']),('Rehab Treatment Execution',s['execution'])]}
        deny(lambda:billable(sources[0]),'Actual unavailable CA/document boundary rejects source before any QA substitution')
        class HIS:
            sends=0
            queries=[]
            query_states={}
            def response(self,payload,status):
                if status in ('Failed','Not Posted','Posted','Reversed'):return dict(payload,status=status,provider_receipt='SIMULATED-BILLING-'+payload['request']+'-'+status,occurred_at=str(now_datetime()),final=True)
                return dict(status=status)
            def send_charge(self,payload):self.sends+=1;return self.response(payload,'Failed')
            def query(self,payload):self.queries.append(payload['request']);return self.response(payload,self.query_states.get(payload['request'],'Failed'))
        service=HIS();generations={}
        with contracts(generations,service):
            preview=B.check(a);first=command('billing.prepare',dict(task=a,expected_digest=preview['expected_digest'],confirmed=True));fee=first['name']
            # The parent still holds the real task-row lock. A different actor's
            # simultaneous request must wait, then recover this exact fee.
            proc=subprocess.Popen([sys.executable,__file__,'--child',a,other],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            assert proc.stdout.readline().strip()=='READY';time.sleep(.4);ok(proc.poll() is None,'Concurrent second actor waits for original execution transaction')
            frappe.db.commit();stdout,stderr=proc.communicate(timeout=60)
            assert proc.returncode==0,stderr
            second=json.loads(stdout.strip().splitlines()[-1]);ok(second['name']==fee and second['already_exists'],'Concurrent/different requests produce one durable fee per actual task')
            repeated=command('billing.prepare',dict(task=a,expected_digest=preview['expected_digest'],confirmed=True));ok(repeated['name']==fee and repeated['already_exists'],'Same execution prepare reuses original fee across request IDs')
            doc=S.read(fee,True);doc.title='【演示】计费事务合约';S.save(doc,'QA Fixture Label')
            if resumed:sent=dict(request_name=S.value(S.read(fee))['request_name'])
            else:
                sent=command('billing.send',dict(name=fee,expected_modified=modified(fee),expected_digest=preview['expected_digest'],confirmed=True));frappe.db.commit();H.dispatch(sent['request_name'],clerk)
            ok(S.read(fee).status=='Failed','Only matching final non-posting proof enters explicit failure')
            previews={task:B.check(task) for task in (a,b,c)};generations[b]=2
            stale=command('billing.batch_send',dict(company=company,date=str(sources[1]['actual_start'])[:10],items=[dict(task=b,expected_digest=previews[b]['expected_digest'])],confirmed=True))
            ok(stale['outcomes'][0]['status']=='Blocked' and not B.existing(b),'Batch recheck blocks changed live pricing digest without leaving partial fee')
            generations[b]=1
            data=dict(company=company,date=str(sources[1]['actual_start'])[:10],items=[dict(task=task,expected_digest=previews[task]['expected_digest']) for task in (a,b,c)],confirmed=True)
            key=str(uuid4());batch=command('billing.batch_send',data,key);states={r['task']:r['status'] for r in batch['outcomes']}
            ok(states=={a:'Deduplicated',b:'Prepared',c:'Blocked'},'Batch independently deduplicates existing fee, prepares eligible row and blocks incomplete actual execution')
            before=frappe.db.count(S.RECORD,{'kind':'FeeRequest'});replay=command('billing.batch_send',data,key)
            ok(replay['name']==batch['name'] and frappe.db.count(S.RECORD,{'kind':'FeeRequest'})==before,'Batch request replay never repeats successful child sends')
            ok(not B.existing(c),'Blocked batch item leaves no partial fee')
            unknown=B.existing(b);unknown_request=S.value(unknown)['request_name'];H.apply(S.read(unknown_request),dict(status='Unknown'))
            deny(lambda:command('billing.correct',dict(name=unknown.name,expected_modified=modified(unknown.name),mapping='SIMULATED-HIS-'+b,reason='【演示】未知结果不可补偿',reviewer=reviewer,confirmed=True)),'Unknown original request cannot enter compensation')
            correction=command('billing.correct',dict(name=fee,expected_modified=modified(fee),mapping='SIMULATED-HIS-'+a,reason='【演示】明确未入账修正',reviewer=reviewer,confirmed=True));corr=correction['name']
            review_data=lambda:dict(name=corr,expected_modified=modified(corr),decision='Approve',reason='【演示】独立补偿复核',confirmed=True)
            deny(lambda:command('billing.correction_review',review_data()),'Ordinary author cannot approve own compensation')
            switch(reviewer);before=frappe.db.count(S.RECORD,{'kind':'FeeRequest'});service.query_states[sent['request_name']]='Posted'
            blocked=command('billing.correction_review',review_data())
            ok(blocked.get('blocked') and service.queries[-1]==sent['request_name'] and frappe.db.count(S.RECORD,{'kind':'FeeRequest'})==before,'Approval queries original request; newly reported posting stops compensation without resend')
            conflicts=[r for r in S.complete(['Difference'],{'source_name':fee}) if r['status']!='Closed']
            ok(conflicts and any(r['content']['kinds']==['Receipt Conflict'] for r in conflicts),'Blocked approval preserves contradictory receipt and source-linked investigation')
            service.query_states[sent['request_name']]='Failed'
            blocked=command('billing.correction_review',review_data());ok(blocked.get('blocked'),'Later non-posting response cannot bypass unresolved prior posting conflict')
            switch(clerk)
            receipt=next(row['name'] for row in S.complete(['FeeReceipt'],{'source_name':sent['request_name']}) if row['content']['response']['status']=='Failed')
            for row in conflicts:
                proof=command('difference.conclude',dict(name=row['name'],expected_modified=modified(row['name']),conclusion='Resolved',reason='【演示】核对模拟服务端最终未入账记录',reviewer=supervisor,evidence=[dict(doctype=S.RECORD,name=receipt)],confirmed=True))
                switch(supervisor);command('difference.review',dict(name=proof['name'],expected_modified=modified(proof['name']),decision='Approve',reason='【演示】独立核查冲突',confirmed=True));switch(clerk)
            switch(reviewer);generations[a]=2
            deny(lambda:command('billing.correction_review',review_data()),'Changed current quote/version blocks previously reviewed compensation proposal')
            generations[a]=1;query_count=len(service.queries);approved=command('billing.correction_review',review_data())
            ok(approved['request_name']!=sent['request_name'] and len(service.queries)==query_count+1 and service.queries[-1]==sent['request_name'],'Independent approval rechecks original non-posting and creates one new linked request')
            ok(S.read(sent['request_name']).status=='Failed' and S.value(S.read(fee))['correction']==corr,'Compensation preserves original failed request and reviewed correction ancestry')
        switch(clerk);ok(H.status()['his']=='Not Configured','All simulated adapters disappear after contract context')
        ok(original=={key:str(frappe.db.get_value(key[0],key[1],'modified')) for key in original},'All original tasks, orders and actual executions remain byte-for-byte version unchanged')
        deny(lambda:billable(execution(a)),'Real CA/document boundary is restored after acceptance test')
        frappe.db.commit();result=dict(checks=checks,count=len(checks),fee=fee,batch=batch['name'],correction=corr,unknown=unknown.name,tasks=[a,b,c],resumed_initial_race_fixture=bool(resumed),race=second,mocked_boundaries=['CA/document eligibility','HIS quotation contract','HIS transport'],actual_native_invoice_created=False,clinical_sources_unchanged=True)
        (BASE/'v11-billing-contract-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps(result,ensure_ascii=False,indent=2))
    finally:frappe.destroy()

def race_existing():
    frappe=connect()
    try:
        from rehab import billing_v11_store as S
        from rehab.billing_v11_sources import execution
        fixture=json.loads((BASE/'v11-fixture.json').read_text());result=json.loads((BASE/'v11-billing-contract-result.json').read_text())
        frappe.set_user(fixture['users']['billing']);task=result['tasks'][0];source=execution(task,True);fee=S.read(result['fee'],True)
        before={dt:str(frappe.db.get_value(dt,name,'modified')) for dt,name in [('Rehab Treatment Task',task),('Rehab Order',source['order']),('Rehab Treatment Execution',source['execution'])]}
        fee.title='【演示】并发恢复核对-'+uuid4().hex[:8];S.save(fee,'QA Concurrent Financial Title Change','仅演示费用标题变化，原临床未修改。')
        proc=subprocess.Popen([sys.executable,__file__,'--child',task,'v11_pure_billing@example.invalid'],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        assert proc.stdout.readline().strip()=='READY';time.sleep(.4);assert proc.poll() is None
        frappe.db.commit();stdout,stderr=proc.communicate(timeout=60);assert proc.returncode==0,stderr
        recovery=json.loads(stdout.strip().splitlines()[-1]);assert recovery['name']==fee.name and recovery['already_exists'] and recovery['retried_native_snapshot'] and recovery['retry_status']==409 and recovery['retry_type']=='BillingRetryError',recovery
        assert frappe.db.count(S.RECORD,{'identity_key':'fee:'+task})==1
        assert before=={dt:str(frappe.db.get_value(dt,name,'modified')) for dt,name in [('Rehab Treatment Task',task),('Rehab Order',source['order']),('Rehab Treatment Execution',source['execution'])]}
        value=dict(checks=['Concurrent actor waited for original task/fee transaction','Native changed snapshot produced typed HTTP 409, not 500','Same UUID and payload recovered the single original Fee after a new transaction','Original clinical task/order/execution versions stayed unchanged'],count=4,recovery=recovery)
        (BASE/'v11-billing-race-result.json').write_text(json.dumps(value,ensure_ascii=False,indent=2));print(json.dumps(value,ensure_ascii=False,indent=2));frappe.db.commit()
    finally:frappe.destroy()

if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='--child':child(sys.argv[2],sys.argv[3])
    elif len(sys.argv)>1 and sys.argv[1]=='--race-existing':race_existing()
    else:run()
