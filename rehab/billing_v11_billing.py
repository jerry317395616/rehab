"""V11 billing queue, immutable source snapshots, and reviewed compensation."""
import frappe
from frappe.utils import now_datetime
from rehab import billing_v11_store as S,billing_v11_provider as H
from rehab.billing_v11_sources import execution,billable,candidates
from rehab.assessment_rules import digest
from rehab.protocol_api import version

ACTIONS={'billing.prepare','billing.send','billing.query','billing.batch_send','billing.correct','billing.correction_review','billing.remind'}

def checked(data):
    if data.get('confirmed') is not True:frappe.throw('请主动核对本次对象、数量和处理依据。')
def text(value,label='实际依据'):return S.rule(S.V.ident,value,label)
def existing(task,lock=False):
    if lock:
        rows=frappe.db.sql('select name from `tabRehab Billing Workspace` where identity_key=%s for update',('fee:'+task,),as_dict=True);name=rows[0].name if rows else None
    else:name=frappe.db.get_value(S.RECORD,{'identity_key':'fee:'+task},'name')
    return S.read(name,lock,'Fee') if name else None
def mapping(source,name=''):
    from rehab.billing_v11_catalog import resolve_mapping
    return resolve_mapping(source['company'],source['therapy_type'],str(source['actual_start']),str(source['quantity']),source['unit'],name,source['department'])
def check(task,mapping_name='',strict=False):
    source=dict(execution(task));blockers=[];price=None
    try:
        billable(source);demo=source.get('order_signature_status')=='Demo Verified';source['signature_status']='Demo Verified' if demo else 'Verified';source['signature_message']='【演示】原医嘱与各方执行文书已通过本地软件验证，不是医院 CA 签章。' if demo else '原生医嘱、执行文书及收费签署前置核验通过。'
    except frappe.ValidationError as e:
        blockers.append(str(e));source['signature_status']='Not Configured' if source.get('signature_status')=='Not Configured' else 'Unverified';source['signature_message']=str(e)
    if frappe.db.get_value('Rehab Order', source['order'], 'rehab_charge_snapshot'):
        blockers.append('该医嘱已关联收费方案，请在新前端的多项目计费页面核价并生成收费草稿。')
    else:
        try:price=mapping(source,mapping_name)
        except frappe.ValidationError as e:blockers.append(str(e))
    if strict and blockers:frappe.throw('；'.join(blockers))
    mappings=[]
    if price:mappings=[dict(value=price['mapping'],label=price['name']+' · '+price['code'])]
    result=dict(source=source,mapping=price,mappings=mappings,blockers=blockers,provider=H.status(source['company']),**source)
    result['checks']=[dict(label='实际执行',title='实际执行',passed=source['execution_status']=='Ended',status=source['execution_status']),dict(label='医嘱确认',title='医嘱确认',status=source['order_status']),dict(label='收费映射',title='收费映射',passed=bool(price),status='Ready' if price else 'Missing')]+[dict(label='前置阻断',title='前置阻断',passed=False,status='Blocked',message=x) for x in blockers]
    if price:result.update(amount=price['amount'],price=price['price'],currency=price['currency'],billing_quantity=price['quantity'])
    result['expected_digest']=digest([source,price]);result['eligible']=not blockers
    result['can_send']=result['eligible'] and result['provider']['his']=='Ready' and S.policy.can('billing',source['company'],source['department'])
    result['can_prepare']=result['eligible'] and S.policy.can('billing',source['company'],source['department'])
    return result
def verify_fee(doc):
    body=S.value(doc);fresh=check(body['task'],body['mapping'].get('mapping',''),True)
    if fresh['expected_digest']!=body['expected_digest']:frappe.throw('医嘱、执行、签署或收费映射已变化，请重新核对；原执行保持不变。')
    return fresh
def prepare(data):
    source=execution(data['task'],True);S.policy.require('billing',source['company'],source['department'])
    old=existing(source['task'],True)
    if old:return old,True
    fresh=check(source['task'],data.get('mapping',''),True)
    if fresh['expected_digest']!=data.get('expected_digest'):frappe.throw('候选来源已变化，请重新核对。')
    price=fresh['mapping'];body=dict(task=source['task'],execution=source['execution'],source=source,mapping=price,expected_digest=fresh['expected_digest'],quantity=str(price['quantity']),amount=str(price['amount']),currency=price['currency'],business_date=str(source['actual_start'])[:10])
    point='fee_identity_'+frappe.generate_hash(length=10);frappe.db.savepoint(point)
    try:doc=S.create('Fee','实际执行待计费',body,source['company'],source['patient'],source['encounter_key'],source['patient_episode'],'Rehab Treatment Task',source['task'],responsible=source['actor'],status='Prepared',department=source['department'],identity_key='fee:'+source['task'])
    except frappe.UniqueValidationError:
        frappe.db.rollback(save_point=point)
        # A preceding preview may have opened an older RR snapshot before we
        # waited on the real task lock. Recover the committed winner currently.
        rows=frappe.db.sql('select name from `tabRehab Billing Workspace` where identity_key=%s for update',('fee:'+source['task'],),as_dict=True)
        if not rows:raise
        frappe.clear_messages();return S.read(rows[0].name,True,'Fee'),True
    return doc,False
def send(doc,request):
    S.policy.require('billing',doc.company,doc.department or '')
    if doc.status=='Blocked':return H.resume(doc)
    if doc.status not in ('Prepared','Not Configured'):return dict(name=doc.name,status=doc.status,already_exists=True,message='该执行已有费用或原请求，请查询原流水。')
    verify_fee(doc);body=S.value(doc)
    return H.prepare(doc,'charge',dict(fee=doc.name,execution=body['execution'],patient=doc.patient,encounter=doc.encounter_key,company=doc.company,
        quantity=body['quantity'],amount=body['amount'],currency=body['currency'],catalog=body['mapping'],source_digest=body['expected_digest']),request)
def queue(filters,page):
    view=filters.get('view','all');kinds={'fees':['Fee'],'corrections':['FeeCorrection'],'batches':['BillingBatch']}.get(view,['Fee'])
    rows=[] if view=='candidates' else S.records(kinds,filters,1,2000)['rows']
    if view in ('all','candidates'):
        for name in candidates(filters):
            try:
                if existing(name):continue
                item=check(name)
                if filters.get('department') and item['source']['department']!=filters['department']:continue
                row=dict(name=name,kind='Execution',title='原执行待核对',status='Eligible' if item['eligible'] else 'Blocked',**item['source'],content=item,blockers=item['blockers'])
                if filters.get('status') and row['status']!=filters['status']:continue
                term=str(filters.get('search') or '').casefold()
                if term and term not in ' '.join(str(row.get(k) or '') for k in ('name','patient','patient_name','execution','therapy_type','order')).casefold():continue
                rows.append(row)
            except frappe.PermissionError:continue
            except frappe.ValidationError:continue
    stats=dict(prepared=sum(r['status'] in ('Prepared','Not Configured','Eligible') for r in rows),unknown=sum(r['status']=='Unknown' for r in rows),failed=sum(r['kind']=='Fee' and r['status'] in ('Failed','Not Posted') and bool(r['content'].get('result',{}).get('final')) for r in rows),blocked=sum(r['status']=='Blocked' for r in rows))
    return dict(rows=rows[(page-1)*20:page*20],total=len(rows),page=page,has_more=len(rows)>page*20,provider=H.status(filters.get('company')),stats=stats)
def detail(name):
    if not frappe.db.exists(S.RECORD,name):
        value=check(name);return dict(record=dict(name=name,kind='Execution',content=value,**value['source']),checks=value,history=[],provider=H.status(value['source']['company']),permissions=dict(prepare=S.policy.can('billing',value['source']['company'],value['source']['department'])))
    doc=S.read(name);body=S.value(doc);result=dict(record=S.public(doc),history=S.history(doc),provider=H.status(doc.company),permissions={k:S.policy.can(k,doc.company,doc.department or '') for k in ('billing','compensation')})
    result['permissions']['can_review']=doc.kind=='FeeCorrection' and doc.status=='Pending Review' and doc.reviewer==frappe.session.user and doc.author!=frappe.session.user and S.policy.can('compensation',doc.company,doc.department or '')
    if doc.kind=='Fee':
        result['checks']=check(body['task'],body['mapping'].get('mapping',''))
        result['requests']=S.records(['FeeRequest','FeeReceipt','FeeCorrection'],{'source_name':doc.name},1,100)['rows']
        if doc.status=='Blocked':
            result['unsent_request']=H.unsent_request(doc)
            result['permissions']['can_resume']=bool(result['unsent_request']['verified'] and result['permissions']['billing'] and result['checks']['eligible'] and result['checks']['expected_digest']==body.get('expected_digest'))
    elif doc.kind=='FeeCorrection':result['fee']=S.public(S.read(doc.source_name))
    return result
def preview(action,data):
    if action in ('billing.execution','billing.source'):
        task=data.get('task')
        if not task:
            doc=S.read(data.get('fee') or data['name'],kind='Fee');task=S.value(doc)['task']
        current=check(task)
        return dict(source=current['source'],blockers=current['blockers'],read_only=True,notice='依据原任务、医嘱、患者就诊与实际执行记录读取的费用岗位投影；此处不修改临床记录。')
    if action=='billing.check':
        if data.get('task'):return check(data['task'],data.get('mapping',''))
        doc=S.read(data['name'])
        if doc.kind=='FeeCorrection':doc=S.read(doc.source_name,kind='Fee')
        if doc.kind!='Fee':return dict(checks=[],mappings=[],can_send=False,can_prepare=False)
        return check(S.value(doc)['task'],data.get('mapping') or S.value(doc)['mapping'].get('mapping',''))
    if action=='billing.batch':
        S.policy.require('billing',data['company'],data.get('department',''))
        rows=[]
        for name in candidates(data):
            if existing(name):continue
            try:item=check(name)
            except frappe.PermissionError:continue
            except frappe.ValidationError:continue
            if data.get('department') and item['source']['department']!=data['department']:continue
            if item['eligible']:rows.append(dict(task=name,**item))
        return dict(rows=rows,provider=H.status(data['company']),generated_at=str(now_datetime()),candidate_only=True)
    frappe.throw('费用预览类型无效。')
def command(action,data,request):
    if action=='billing.prepare':
        checked(data);doc,old=prepare(data);result=dict(name=doc.name,status=doc.status,already_exists=old)
    elif action=='billing.batch_send':
        checked(data);S.policy.require('billing',data['company'],data.get('department',''));items=data.get('items')
        if not isinstance(items,list) or not 1<=len(items)<=100 or len({x['task'] for x in items})!=len(items):frappe.throw('批次须明确选择1至100笔不同原执行。')
        outcomes=[]
        for i,item in enumerate(items):
            source=execution(item['task'])
            if source['company']!=data['company'] or data.get('department') and source['department']!=data['department']:S.deny('批次来源超出选定机构科室。')
            point='v11_batch_'+str(i);frappe.db.savepoint(point)
            try:
                fee,old=prepare(item);outcome=dict(task=item['task'],fee=fee.name,**(dict(status='Deduplicated',original_status=fee.status) if old else send(fee,request)))
            except (frappe.ValidationError,frappe.PermissionError) as e:
                frappe.db.rollback(save_point=point);outcome=dict(task=item['task'],status='Blocked',reason=str(e))
            outcomes.append(outcome)
        for outcome in outcomes:
            source=execution(outcome['task'])
            outcome.update(execution=source['execution'],patient=source['patient'],patient_name=S.policy.native('Patient',source['patient'],{'patient_name'}).patient_name)
            if outcome.get('fee'):outcome['amount']=S.value(S.read(outcome['fee']))['amount']
            outcome['message']=outcome.get('message') or outcome.get('reason') or outcome['status']
        doc=S.create('BillingBatch','待计费批次处理回执',dict(items=outcomes,candidates=items,outcomes=outcomes,business_date=data.get('date'),source_refs=[dict(doctype='Rehab Treatment Task',name=x['task']) for x in items]),data['company'],status='Completed',department=data.get('department',''))
        result=dict(name=doc.name,status='Completed',outcomes=outcomes,items=outcomes)
    else:
        doc=S.read(data['name'],True)
        if action not in ('billing.query','billing.remind'):version(doc,data['expected_modified'])
        if action=='billing.query':
            if not any(S.policy.can(cap,doc.company,doc.department or '') for cap in ('billing','compensation','reconcile')):S.policy.require('billing',doc.company,doc.department or '')
        else:S.policy.require('compensation' if action=='billing.correction_review' else 'billing',doc.company,doc.department or '')
        if action=='billing.send':
            checked(data)
            if data.get('expected_digest')!=S.value(doc)['expected_digest']:frappe.throw('核对版本已变化。')
            result=send(doc,request)
        elif action=='billing.query':result=H.query(doc)
        elif action=='billing.correct':
            checked(data)
            if doc.kind!='Fee' or doc.status not in ('Not Posted','Failed'):frappe.throw('仅有最终未入账证据的费用可以修正。')
            body=S.value(doc);oldreq=S.read(body['request_name']);response=S.value(oldreq).get('response',{})
            if not response.get('provider_receipt') or response.get('final') is not True:frappe.throw('缺少最终未入账凭据。')
            fresh=check(body['task'],data['mapping'],True)
            reviewer=S.policy.reviewer(data['reviewer'],'compensation',doc.company,doc.department or '',doc.author)
            pending=S.records(['FeeCorrection'],{'source_name':doc.name},1,100)['rows']
            if any(r['status']=='Pending Review' for r in pending):frappe.throw('已有在途费用修正申请。')
            doc=S.child(doc,'FeeCorrection','费用修正复核',dict(previous_request=oldreq.name,previous_digest=body['expected_digest'],proposal=fresh,reason=text(data['reason'])),status='Pending Review',reviewer=reviewer)
            result=dict(name=doc.name,status=doc.status)
        elif action=='billing.correction_review':
            checked(data)
            if doc.kind!='FeeCorrection' or doc.status!='Pending Review' or doc.reviewer!=frappe.session.user or doc.author==frappe.session.user:S.deny('须由指定独立补偿复核人办理。')
            body=S.value(doc);reason=text(data['reason']);decision=data['decision']
            if decision not in ('Approve','Return'):frappe.throw('请选择明确复核结论。')
            fee=S.read(doc.source_name,True,'Fee')
            if decision=='Return':S.update(doc,dict(body,review_note=reason,reviewed_by=frappe.session.user),'Returned','Correction Returned');result=dict(name=doc.name,status='Returned')
            else:
                queried=H.query(fee);fee=S.read(fee.name,True)
                conflicts=[r for r in S.complete(['Difference'],{'source_name':fee.name}) if r['status']!='Closed' and 'Receipt Conflict' in r['content'].get('kinds',[])]
                if not queried.get('verified') or queried.get('status') not in ('Not Posted','Failed') or fee.status not in ('Not Posted','Failed') or conflicts:
                    # Preserve the newly received contradictory/unknown query evidence.
                    # Throwing here would roll it back with the failed approval.
                    S.log(doc,'Compensation Blocked','原请求未获得当前明确未入账结果或存在未关闭回执冲突。')
                    return dict(name=doc.name,status=doc.status,blocked=True,message='补偿已阻断；已保留原请求查询及冲突证据，须先完成核查。'),S.refs_for(doc),dict(patient=doc.patient or '',encounter=doc.encounter_key or '')
                proposal=check(body['proposal']['source']['task'],body['proposal']['mapping']['mapping'],True)
                if proposal['expected_digest']!=body['proposal']['expected_digest']:frappe.throw('拟补偿来源已变化，请退回重新申请。')
                old=S.value(fee);price=proposal['mapping'];new=dict(old,source=proposal['source'],mapping=price,expected_digest=proposal['expected_digest'],quantity=str(price['quantity']),amount=str(price['amount']),currency=price['currency'],correction=doc.name)
                S.update(doc,dict(body,review_note=reason,reviewed_by=frappe.session.user,reviewed_at=str(now_datetime())),'Approved','Compensation Approved')
                S.update(fee,new,'Prepared','Reviewed Correction Applied')
                # Approval authority does not implicitly grant ordinary clerk rights.
                result=H.prepare(fee,'charge',dict(fee=fee.name,execution=new['execution'],patient=fee.patient,encounter=fee.encounter_key,company=fee.company,quantity=new['quantity'],amount=new['amount'],currency=new['currency'],catalog=new['mapping'],source_digest=new['expected_digest']),request)
        elif action=='billing.remind':
            reason=text(data['reason']);body=S.value(doc);source=execution(body['task'])
            notice=S.V.notify_user(source['actor'],'请核对本人治疗文书及费用前置条件','/rehab/04/03?task='+source['task'],'Rehab Treatment Task',source['task'])
            S.log(doc,'Responsibility Reminder Registered',reason+' · '+str(notice.get('state')))
            result=dict(name=doc.name,status=doc.status,notice=notice,message='跟进及站内提醒结果已登记；未代签、未修改治疗。')
        else:frappe.throw('费用操作无效。')
    return result,S.refs_for(doc),dict(patient=doc.patient or '',encounter=doc.encounter_key or '')
