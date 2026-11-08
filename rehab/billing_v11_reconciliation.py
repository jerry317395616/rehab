"""Complete HIS statement snapshots, independent discrepancy review and refunds."""
import csv,io
from decimal import Decimal,localcontext
import frappe
from frappe.utils import now_datetime
from rehab import billing_v11_store as S,billing_v11_provider as H
from rehab.billing_v11_billing import checked,text
from rehab.billing_v11_rules import dates,compare,refund_balance,refund_amount,decimal,number
from rehab.assessment_rules import digest
from rehab.protocol_api import version

ACTIONS={'reconciliation.start','difference.manual','difference.assign','difference.conclude','difference.review','refund.save','refund.submit','refund.cancel','refund.review','refund.query','reconciliation.close','reconciliation.export'}
KINDS=['Reconciliation','Difference','DifferenceReview','Refund','ReconciliationReport']

def statement_scope(data):
    value=dict(data)
    if not data.get('scope_fee'):
        if data.get('patient') or data.get('encounter'):frappe.throw('请从原费用选择明确的患者就诊范围。')
        return value
    original=S.read(data['scope_fee'],kind='Fee')
    if original.company!=data['company'] or data.get('department') and original.department!=data['department']:S.deny('范围来源不属于当前机构科室。')
    if not original.patient or not original.encounter_key:frappe.throw('范围来源须保留明确的患者及原就诊。')
    for key,actual in (('patient',original.patient),('encounter',original.encounter_key)):
        if data.get(key) and data[key]!=actual:S.deny('所选就诊范围与原费用不一致。')
        value[key]=actual
    return value
def local_rows(data):
    result=[]
    criteria={'company':data['company']}
    if data.get('department'):criteria['department']=data['department']
    if data.get('patient'):criteria['patient']=data['patient']
    if data.get('encounter'):criteria['encounter_key']=data['encounter']
    for row in S.complete(['Fee','Refund'],criteria):
        body=row['content'];response=body.get('result',{});on=str(response.get('occurred_at') or body.get('business_date',''))[:10]
        if row['kind']=='Refund' and row['status'] not in ('Reversed','Pending Receipt','Unknown'):continue
        if data['starts_on']<=on<=data['ends_on']:
            result.append(dict(fee=row['name'],kind=row['kind'],original_fee=row['source_name'] if row['kind']=='Refund' else None,execution=body['execution'],quantity=body['quantity'],amount=body['amount'],currency=body['currency'],status=row['status'],content_digest=row['content_digest'],modified=str(row['modified']),request=body.get('request_name')))
    return result
def statement(data):
    data=statement_scope(data)
    S.policy.require('reconcile',data['company'],data.get('department',''));S.rule(dates,data['starts_on'],data['ends_on'])
    if data.get('basis','Posting Date')!='Posting Date':frappe.throw('本次对账须采用双方已确认的过账日期口径。')
    service=H.provider(data['company'])
    if not service:return dict(status='Not Configured',message='HIS账单接口未接通，不能把缺少账单视为零笔。')
    parameters=dict(company=data['company'],department=data.get('department',''),starts_on=data['starts_on'],ends_on=data['ends_on'],basis='Posting Date',statement=data['statement'])
    for key in ('patient','encounter'):
        if data.get(key):parameters[key]=data[key]
    result=service.statement(parameters)
    if not isinstance(result,dict) or result.get('complete') is not True or not result.get('version') or not result.get('source') or not result.get('received_at') or result.get('basis')!='Posting Date':frappe.throw('HIS账单缺少完整期间、版本或来源证明。')
    for k in ('company','starts_on','ends_on'):
        if result.get(k)!=data[k]:frappe.throw('HIS账单机构或期间与本次对账不一致。')
    if (result.get('department') or '')!=(data.get('department') or ''):frappe.throw('HIS账单科室范围不一致。')
    if any(result.get(key)!=data[key] for key in ('patient','encounter') if data.get(key)):frappe.throw('接口账单没有证明所选患者及原就诊范围完整，不能按零笔处理。')
    if not isinstance(result.get('rows'),list) or len(result['rows'])>5000:frappe.throw('完整账单超出本次在线范围，不能截断核对。')
    local=local_rows(data);comparison=S.rule(compare,local,result['rows'])
    refs=[dict(doctype=S.RECORD,name=row['fee']) for row in local]
    if data.get('scope_fee'):refs.append(dict(doctype=S.RECORD,name=data['scope_fee']))
    for row in result['rows']:
        if frappe.db.exists(S.RECORD,row['fee']):
            origin=S.read(row['fee'])
            if origin.company!=data['company'] or data.get('department') and origin.department!=data['department']:S.deny('账单行超出当前机构科室。')
            refs.append(dict(doctype=S.RECORD,name=origin.name))
        else:
            if not row.get('patient') or not row.get('encounter_key'):frappe.throw('HIS独有流水缺少已核对的患者和就诊关联，不能创建不完整对账。')
            visit=S.context(row['patient'],row['encounter_key'])
            if visit.company!=data['company']:S.deny('账单患者不属于本机构。')
            S.policy.require('reconcile',data['company'],visit.get('medical_department') or '')
            refs.extend([dict(doctype='Patient',name=row['patient']),dict(doctype=visit.doctype,name=visit.name)])
    unique={(r['doctype'],r['name']):r for r in refs}
    return dict(status='Ready',local=local,statement=result,comparison=comparison,source_refs=list(unique.values()),expected_digest=digest([local,result]),parameters=parameters)
def balances(fee,exclude=''):
    doc=S.read(fee,True,'Fee');body=S.value(doc)
    if doc.status!='Posted' or not body.get('result',{}).get('provider_receipt'):frappe.throw('退费须选择具有最终HIS入账回执的原费用。')
    rows=S.complete(['Refund'],{'source_name':fee})
    flat=[dict(name=r['name'],status=r['status'],quantity=r['content']['quantity']) for r in rows]
    return doc,S.rule(refund_balance,body,flat,exclude)
def refund_values(data,exclude=''):
    fee,balance=balances(data['fee'],exclude);body=S.value(fee);qty=S.rule(decimal,str(data['quantity']),True)
    if qty>S.rule(decimal,balance['remaining']):frappe.throw('退费量超过剩余可退数量；在途申请占用数量，不能重复提交。')
    if Decimal(balance['pending'])>0:frappe.throw('原费用存在在途退费，请先查询其结果。')
    previous=[r['content'] for r in S.complete(['Refund'],{'source_name':fee.name}) if r['status']=='Reversed' and r['name']!=exclude]
    amount=S.rule(refund_amount,body,number(qty),previous)
    return fee,dict(fee=fee.name,execution=body['execution'],quantity=number(qty),amount=amount,currency=body['currency'],original_receipt=body['result']['provider_receipt'],original_request=body['request_name'],original_digest=fee.content_digest,balance=balance)
def check_refund(doc):
    body=S.value(doc);fee,now=refund_values(dict(fee=doc.source_name,quantity=body['quantity']),doc.name)
    if any(now[k]!=body[k] for k in ('execution','amount','currency','original_receipt','original_digest')):frappe.throw('原费用或剩余量已变化，须重新核对退费申请。')
    return fee,now
def evidence(refs,company,independent=False,subject=None):
    if not isinstance(refs,list) or not refs or len(refs)>20:frappe.throw('须关联真实证据，不能只填写结论。')
    distinct=set();expected=set();patient=''
    if subject:
        body=S.value(subject);expected={r.get('execution') for r in body.get('local',[])+body.get('external',[]) if r.get('execution')}
        if body.get('fee') and frappe.db.exists(S.RECORD,body['fee']):patient=S.read(body['fee']).patient or ''
    for ref in refs:
        if not isinstance(ref,dict) or set(ref)!={'doctype','name'}:frappe.throw('证据引用格式无效。')
        if ref['doctype'] not in ('Rehab Treatment Task','File',S.RECORD):frappe.throw('请关联实际执行、原费用回执或受控证据文件。')
        source=S.source(ref['doctype'],ref['name'])
        if ref['doctype']==S.RECORD and (source.company!=company or source.kind not in ('FeeReceipt','Refund','Fee') or source.status not in ('Completed','Posted','Reversed')):frappe.throw('所选记录不是本机构已确认的费用业务证据。')
        if ref['doctype']==S.RECORD and patient and source.patient!=patient:frappe.throw('证据与原差异患者不一致。')
        if ref['doctype']==S.RECORD and source.kind=='FeeReceipt' and S.value(source).get('response',{}).get('status') not in ('Posted','Reversed','Not Posted','Failed'):frappe.throw('待处理或未知回执不能作为已完成的业务依据。')
        if ref['doctype']=='Rehab Treatment Task':
            if source['company']!=company or source['execution_status']!='Ended':frappe.throw('非重复结论须引用同机构的完整实际执行。')
            if patient and source['patient']!=patient or expected and source['execution'] not in expected:frappe.throw('实际执行不属于本次差异已核对的来源。')
            distinct.add(source['execution'])
    if independent and (len(expected)<2 or len(distinct)<2 or not expected.issubset(distinct)):frappe.throw('非重复结论须逐笔关联本次差异中至少两份不同的真实执行证据，不能引用无关治疗。')
    return refs
def queue(filters,page):
    kinds={'batches':['Reconciliation'],'differences':['Difference','DifferenceReview'],'refunds':['Refund'],'reports':['ReconciliationReport']}.get(filters.get('view'),KINDS)
    return dict(S.records(kinds,filters,page),provider=H.status(filters.get('company')))
def can_export(report):
    if report.kind!='ReconciliationReport' or not S.policy.can('report',report.company,report.department or ''):return False
    for row in S.value(report)['current']:
        fee=S.read(row['fee'])
        if fee.patient and not frappe.has_permission('Patient','export',doc=fee.patient):return False
    return True
def detail(name):
    doc=S.read(name);result=dict(record=S.public(doc),history=S.history(doc),provider=H.status(doc.company),permissions={k:S.policy.can(k,doc.company,doc.department or '') for k in ('billing','reconcile','refund_review','report')})
    review_cap='refund_review' if doc.kind=='Refund' else 'reconcile' if doc.kind=='DifferenceReview' else None
    result['permissions']['can_review']=bool(review_cap and doc.status in ('Pending Review','Approved') and doc.reviewer==frappe.session.user and doc.author!=frappe.session.user and S.policy.can(review_cap,doc.company,doc.department or ''))
    result['permissions']['export']=can_export(doc) if doc.kind=='ReconciliationReport' else False
    if doc.kind=='Reconciliation':result['differences']=S.records(['Difference'],{'source_name':doc.name},1,2000)['rows']
    if doc.kind=='Refund':
        result['permissions']['can_edit']=bool(doc.author==frappe.session.user and doc.status in ('Draft','Returned') and result['permissions']['billing'])
        result['permissions']['can_cancel']=bool(result['permissions']['can_edit'] and not S.value(doc).get('request_name'))
        result['refund_balance']=balances(doc.source_name)[1];result['editable_balance']=balances(doc.source_name,doc.name)[1]
        result['current_reserved']=doc.status not in ('Draft','Returned','Rejected','Cancelled','Failed','Not Posted','Reversed');result['fee']=S.public(S.read(doc.source_name))
        if doc.status=='Blocked':
            result['unsent_request']=H.unsent_request(doc);body=S.value(doc)
            result['permissions']['can_resume']=bool(result['unsent_request']['verified'] and result['permissions']['refund_review'] and doc.reviewer==frappe.session.user==body.get('reviewed_by') and doc.author!=frappe.session.user and doc.reviewed_at)
    if doc.kind=='Difference':result['reviews']=S.records(['DifferenceReview'],{'source_name':doc.name},1,100)['rows']
    return result
def preview(action,data):
    if action=='reconciliation.start':return statement(data)
    if action=='reconciliation.options':
        S.policy.require('reconcile',data['company'],data.get('department',''));service=H.provider(data['company'])
        return dict(provider=H.status(data['company']),statements=service.statements(data) if service else [])
    if action=='reconciliation.scope_options':
        S.policy.require('reconcile',data['company'],data.get('department',''))
        rows=S.records(['Fee'],dict(company=data['company'],status='Posted',search=data.get('search') or '',**({'department':data['department']} if data.get('department') else {})),1,20)['rows']
        choices=[dict(value=r['name'],label=f"{r.get('patient_name') or r['patient']} · {r['encounter_key']} · {r['name']}") for r in rows]
        if data.get('selected') and data['selected'] not in {r['value'] for r in choices}:
            selected=S.read(data['selected'],kind='Fee')
            if selected.company==data['company'] and selected.status=='Posted' and (not data.get('department') or selected.department==data['department']):choices.append(dict(value=selected.name,label=f'{selected.patient} · {selected.encounter_key} · {selected.name}'))
        return dict(options=choices)
    if action=='refund.options':return dict(fees=[dict(value=r['name'],label=f"{r.get('patient_name') or r['patient']} · {r['encounter_key']} · {r['name']} · {r['content']['amount']} {r['content']['currency']}",quantity=r['content']['quantity'],amount=r['content']['amount']) for r in S.records(['Fee'],dict(data,status='Posted'),1,2000)['rows']])
    if action=='refund.check':
        fee,values=refund_values(data,data.get('name',''));return dict(values,fee=S.public(fee))
    if action=='difference.evidence':
        doc=S.read(data['name'],kind='Difference');choices=[];body=S.value(doc)
        for row in S.complete(['Fee','Refund','FeeReceipt'],{'company':doc.company}):
            related=row['name']==body['fee'] or row['source_name']==body['fee']
            if row['kind']=='FeeReceipt':
                related=S.read(row['source_name']).source_name==body['fee']
                if row['content'].get('response',{}).get('status') not in ('Posted','Reversed','Not Posted','Failed'):continue
            if row['status'] in ('Completed','Posted','Reversed') and related:choices.append(dict(value=S.RECORD+'|'+row['name'],label=row['title']+' · '+row['name']))
        from rehab.billing_v11_sources import candidates,execution
        for name in candidates(dict(company=doc.company)):
            try:item=execution(name)
            except frappe.PermissionError:continue
            except frappe.ValidationError:continue
            if item['execution_status']=='Ended':choices.append(dict(value='Rehab Treatment Task|'+name,label=item['therapy_type']+' · '+name))
        files=S.records(['Evidence'],{'source_name':doc.name},1,100)['rows']
        for item in files:
            name=item['content'].get('file') or item['content'].get('file_name')
            if name:choices.append(dict(value='File|'+name,label=item['title']))
        return dict(options=choices,rows=choices)
    if action=='reconciliation.report':return detail(data['name'])
    frappe.throw('对账预览类型无效。')
def command(action,data,request):
    if action=='difference.manual':
        checked(data);fee=S.read(data['name'],True,'Fee');version(fee,data['expected_modified']);S.policy.require('billing',fee.company,fee.department or '')
        body=S.value(fee);query_result=None
        if fee.status in ('Unknown','Pending','Pending Receipt') and body.get('request_name'):query_result=H.query(fee)
        responsible=data.get('responsible') or frappe.session.user;S.policy.require('billing',fee.company,fee.department or '',responsible)
        reason=text(data['reason']);old=S.records(['Difference'],{'source_name':fee.name},1,100)['rows'];open_rows=[r for r in old if r['status']!='Closed']
        if open_rows:
            doc=S.read(open_rows[0]['name']);S.log(doc,'Manual Investigation Repeated',reason);result=dict(name=doc.name,status=doc.status,already_exists=True)
        else:
            fee=S.read(fee.name);body=S.value(fee)
            doc=S.child(fee,'Difference','费用人工核查',dict(fee=fee.name,kinds=['Manual Investigation'],local=[dict(execution=body.get('execution'),status=fee.status,request=body.get('request_name'))],external=[],reason=reason,query_result=query_result),status='Open',responsible=responsible)
            result=dict(name=doc.name,status=doc.status)
    elif action=='reconciliation.start':
        checked(data);data=statement_scope(data);value=statement(data)
        if value['status']!='Ready':return value,[dict(kind='company',name=data['company'])],{}
        if data.get('expected_digest') and data['expected_digest']!=value['expected_digest']:frappe.throw('账单或本地流水已变化，请重新预览。')
        parameters={k:data.get(k,'') for k in ('company','department','starts_on','ends_on','basis','statement')}
        if data.get('scope_fee'):parameters.update({k:data[k] for k in ('scope_fee','patient','encounter')})
        body=dict(starts_on=data['starts_on'],ends_on=data['ends_on'],local_count=value['comparison']['local_count'],external_count=value['comparison']['external_count'],difference_count=len(value['comparison']['differences']),**value)
        body['parameters']=parameters
        doc=S.create('Reconciliation','日终对账批次',body,data['company'],patient=data.get('patient',''),encounter=data.get('encounter',''),status='Open',department=data.get('department',''))
        for item in value['comparison']['differences']:
            S.child(doc,'Difference','对账差异 · '+','.join(item['kinds']),item,status='Open',responsible=frappe.session.user)
        result=dict(name=doc.name,status='Open',difference_count=len(value['comparison']['differences']))
    elif action=='refund.save':
        fee,body=refund_values(data,data.get('name',''));S.policy.require('billing',fee.company,fee.department or '')
        body.update(reason=text(data['reason']),difference=data.get('difference') or '')
        if body['difference']:
            diff=S.read(body['difference'],kind='Difference')
            if diff.company!=fee.company or S.value(diff)['fee']!=fee.name:S.deny('退费与对账差异不一致。')
        reviewer=S.policy.reviewer(data['reviewer'],'refund_review',fee.company,fee.department or '')
        if data.get('name'):
            doc=S.read(data['name'],True,'Refund');version(doc,data['expected_modified'])
            if doc.author!=frappe.session.user or doc.status not in ('Draft','Returned') or doc.source_name!=fee.name:S.deny('仅申请人可补充原退费草稿。')
            doc.reviewer=reviewer;S.update(doc,body,'Draft','Refund Draft Saved')
        else:doc=S.child(fee,'Refund','原费用退费申请',body,reviewer=reviewer)
        result=dict(name=doc.name,status=doc.status)
    else:
        if action.startswith('refund.'):
            identity=frappe.db.get_value(S.RECORD,data['name'],['kind','source_name'],as_dict=True)
            if identity and identity.kind=='Refund':S.read(identity.source_name,True,'Fee')
        doc=S.read(data['name'],True);body=S.value(doc)
        if action!='refund.query':version(doc,data['expected_modified'])
        if action.startswith('difference.'):
            S.policy.require('reconcile' if action=='difference.review' else 'billing',doc.company,doc.department or '')
            if action=='difference.assign':
                if doc.kind!='Difference' or doc.status=='Closed':frappe.throw('仅未关闭差异可指派。')
                S.policy.require('billing',doc.company,doc.department or '',data['responsible']);doc.responsible=data['responsible'];S.save(doc,'Assigned',text(data['reason']));result=dict(name=doc.name,status=doc.status)
            elif action=='difference.conclude':
                checked(data)
                if doc.kind!='Difference' or doc.status=='Closed':frappe.throw('当前差异不可提交处理结论。')
                conclusion=data['conclusion']
                if conclusion not in ('Not Duplicate','Resolved'):frappe.throw('结论无效。')
                refs=evidence(data['evidence'],doc.company,conclusion=='Not Duplicate',doc)
                reviewer=S.policy.reviewer(data['reviewer'],'reconcile',doc.company,doc.department or '')
                doc=S.child(doc,'DifferenceReview','对账差异处理复核',dict(conclusion=conclusion,reason=text(data['reason']),source_refs=refs,original_digest=doc.content_digest),status='Pending Review',reviewer=reviewer)
                result=dict(name=doc.name,status=doc.status)
            else:
                checked(data)
                if doc.kind!='DifferenceReview' or doc.status!='Pending Review' or doc.reviewer!=frappe.session.user or doc.author==frappe.session.user:S.deny('须由指定独立对账复核人办理。')
                diff=S.read(doc.source_name,True,'Difference');reason=text(data['reason'])
                if data['decision']=='Return':S.update(doc,dict(body,review_note=reason),'Returned','Conclusion Returned')
                elif data['decision']=='Approve':
                    if body['original_digest']!=diff.content_digest:frappe.throw('原差异已变化。')
                    evidence(body['source_refs'],doc.company,body['conclusion']=='Not Duplicate',diff)
                    S.update(doc,dict(body,review_note=reason,reviewed_by=frappe.session.user,reviewed_at=str(now_datetime())),'Approved','Conclusion Approved')
                    S.update(diff,dict(S.value(diff),resolution=doc.name),'Closed','Difference Closed')
                else:frappe.throw('复核结论无效。')
                result=dict(name=doc.name,status=doc.status)
        elif action.startswith('refund.'):
            if action=='refund.query':
                if not any(S.policy.can(cap,doc.company,doc.department or '') for cap in ('billing','refund_review','reconcile')):S.policy.require('billing',doc.company,doc.department or '')
            else:S.policy.require('refund_review' if action=='refund.review' else 'billing',doc.company,doc.department or '')
            if doc.kind!='Refund':frappe.throw('请选择退费申请。')
            if action=='refund.submit':
                checked(data)
                if doc.author!=frappe.session.user or doc.status not in ('Draft','Returned'):S.deny('仅申请人可提交草稿。')
                check_refund(doc);S.policy.require('refund_review',doc.company,doc.department or '',doc.reviewer)
                doc.submitted_at=now_datetime();S.update(doc,body,'Pending Review','Refund Submitted');result=dict(name=doc.name,status=doc.status)
            elif action=='refund.cancel':
                checked(data)
                if doc.author!=frappe.session.user or doc.status not in ('Draft','Returned'):S.deny('仅原申请人可作废未提交或退回的退费草稿；已批准及已冲正记录保留原流程。')
                if body.get('request_name'):frappe.throw('已有发送请求的退费不能按草稿作废。')
                S.update(doc,dict(body,cancel_reason=text(data['reason']),cancelled_by=frappe.session.user,cancelled_at=str(now_datetime())),'Cancelled','Refund Draft Cancelled')
                result=dict(name=doc.name,status=doc.status)
            elif action=='refund.review':
                checked(data)
                if doc.status not in ('Pending Review','Approved','Blocked') or doc.reviewer!=frappe.session.user or doc.author==frappe.session.user:S.deny('须由指定独立退费审批人办理。')
                reason=text(data['reason']);decision=data['decision']
                if decision=='Return':
                    if doc.status!='Pending Review':frappe.throw('已批准申请不能改写为退回。')
                    S.update(doc,dict(body,review_note=reason),'Returned','Refund Returned');result=dict(name=doc.name,status=doc.status)
                elif decision=='Approve':
                    if doc.status=='Blocked':
                        if reason!=body.get('review_note'):frappe.throw('恢复原冲正必须沿用原审批意见，不能重新审批或改写依据。')
                        result=H.resume(doc)
                        return result,S.refs_for(doc),dict(patient=doc.patient or '',encounter=doc.encounter_key or '')
                    check_refund(doc)
                    if doc.status=='Approved' and reason!=body.get('review_note'):frappe.throw('已批准记录只能沿原审批依据继续发送。')
                    if doc.status!='Approved':
                        doc.reviewed_at=now_datetime();S.update(doc,dict(body,review_note=reason,reviewed_by=frappe.session.user),'Approved','Refund Approved')
                    result=H.prepare(doc,'refund',dict(fee=doc.source_name,refund=doc.name,execution=body['execution'],quantity=body['quantity'],amount=body['amount'],currency=body['currency'],original_receipt=body['original_receipt'],company=doc.company,patient=doc.patient),request)
                else:frappe.throw('退费审核结论无效。')
            else:result=H.query(doc)
        elif action=='reconciliation.close':
            checked(data);S.policy.require('reconcile',doc.company,doc.department or '')
            if doc.kind!='Reconciliation':frappe.throw('请选择对账批次。')
            if doc.author==frappe.session.user:frappe.throw('对账报告须由另一位主管独立复核。')
            differences=S.complete(['Difference'],{'source_name':doc.name})
            if any(r['status']!='Closed' for r in differences):frappe.throw('仍有未关闭差异，不能确认对账完成。')
            current=local_rows(body['parameters']);snapshot=digest(current)
            if any(r['status'] not in ('Posted','Reversed','Failed','Not Posted') for r in current):frappe.throw('本期间仍有未取得最终业务回执的费用或冲正，不能确认对账完成。')
            fee_names={r['fee'] for r in current}
            related=S.complete(['Difference'],{'company':doc.company,'source_name':['in',sorted(fee_names)],**({'department':doc.department} if doc.department else {})}) if fee_names else []
            if any(r['status']!='Closed' for r in related):frappe.throw('本期间原费用仍有关联人工核查或回执冲突未完成独立复核，不能确认对账完成。')
            differences+=related
            if snapshot!=digest(body['local']):
                changed=S.rule(compare,current,body['statement']['rows'])
                if changed['differences']:frappe.throw('新回执改变了对账依据且仍有差异，请生成新的对账复核批次，原报告保留。')
            previous=S.records(['ReconciliationReport'],{'source_name':doc.name},1,100)['rows'];last=previous[0] if previous else None
            if last and last['content']['current_digest']==snapshot:
                if doc.status!='Closed':doc.status='Closed';S.save(doc,'Report Confirmed',last['name'])
                return dict(name=last['name'],status='Completed',already_exists=True),S.refs_for(S.read(last['name'])),{}
            report=S.child(doc,'ReconciliationReport','对账独立复核报告',dict(original=body,current=current,current_digest=snapshot,differences=[dict(name=r['name'],digest=r['content_digest'],resolution=r['content'].get('resolution')) for r in differences],reason=text(data['reason']),reviewer=frappe.session.user,reviewed_at=str(now_datetime()),previous_report=last['name'] if last else None),status='Completed')
            # The original day-close snapshot stays intact; each new result is a new report.
            if doc.status!='Closed':doc.status='Closed';S.save(doc,'Report Confirmed',report.name)
            else:S.log(doc,'Report Confirmed',report.name)
            result=dict(name=report.name,status='Completed');doc=report
        elif action=='reconciliation.export':
            checked(data);S.policy.require('report',doc.company,doc.department or '')
            if doc.kind!='ReconciliationReport':frappe.throw('请导出已独立确认的对账报告。')
            if not can_export(doc):S.deny('需具备报告内每位原患者当前的原生导出授权；尚未创建导出记录。')
            output=S.child(doc,'Output','授权对账报告导出',dict(report=doc.name,report_digest=doc.content_digest,purpose=text(data['reason'])),status='Completed')
            result=dict(name=output.name,download_url='/api/method/rehab.billing_v11_api.download_report?name='+output.name);doc=output
        else:frappe.throw('对账操作无效。')
    return result,S.refs_for(doc),dict(patient=doc.patient or '',encounter=doc.encounter_key or '')

def download(name):
    out=S.read(name,kind='Output');report=S.read(out.source_name,kind='ReconciliationReport');S.policy.require('report',report.company,report.department or '')
    if S.value(out)['report_digest']!=report.content_digest:frappe.throw('导出报告版本已变化。')
    if not can_export(report):S.deny('当前原患者导出权限不足。')
    data=S.value(report);buffer=io.StringIO(newline='');writer=csv.writer(buffer)
    demo=any(S.value(S.read(row['fee'])).get('result',{}).get('scope')=='Demonstration' for row in data['current'])
    writer.writerow((['数据范围'] if demo else [])+['费用','执行','状态','数量','金额','币种'])
    for row in data['current']:
        fee=S.read(row['fee'])
        if fee.patient:S.policy.native('Patient',fee.patient,{'name'})
        cells=([('【演示】本地沙盒，非医院结算' if S.value(fee).get('result',{}).get('scope')=='Demonstration' else '医院接口')] if demo else [])+[str(row.get(k,'')) for k in ('fee','execution','status','quantity','amount','currency')]
        writer.writerow(["'"+v if v.startswith(('=','+','-','@','\t','\r')) else v for v in cells])
    S.log(out,'Downloaded','当前权限重新核验通过。');frappe.local.response.update(type='download',filename=('demonstration-' if demo else '')+'reconciliation-'+report.name+'.csv',filecontent=('\ufeff'+buffer.getvalue()).encode('utf-8'),content_type='text/csv; charset=utf-8',display_content_as='attachment')
