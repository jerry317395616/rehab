"""Durable local ledger behind the normal billing outbox and refund approvals.

No HTTP, insurer approval or cash movement is performed. Every response is
marked Demonstration and signed over its original native request and amounts.
"""
import json
from decimal import Decimal
import frappe
from frappe.utils import now_datetime,nowdate
from rehab import adapter_proof_rules as R
from rehab.adapter_proof_models import operation
from rehab.demo_adapter_scope import assert_subject,actor_key,PROVIDER
from rehab.patient_portal_rules import canonical,digest

ENTRY='Rehab Demo HIS Entry'


def request_source(name,expected_payload=None,write=False):
    from rehab import billing_v11_store as S
    req=S.read(name,lock=write);body=S.value(req)
    if req.kind not in ('FeeRequest','RefundRequest') or body.get('operation') not in ('charge','refund') or not isinstance(body.get('payload'),dict):frappe.throw('须使用已登记的原费用或退费请求。')
    if (req.kind=='FeeRequest')!=(body['operation']=='charge'):frappe.throw('沙盒请求方向与原请求类别不一致。')
    if expected_payload is not None and canonical(body['payload'])!=canonical(expected_payload):frappe.throw('沙盒原请求内容、数量或金额不一致。')
    source=S.read(req.source_name)
    if (source.kind,source.company)!=(('Fee' if body['operation']=='charge' else 'Refund'),req.company):frappe.throw('沙盒请求与原业务范围不一致。')
    assert_subject(source.company,source.patient,req.author,signing=write)
    capability=('compensation' if S.value(source).get('correction') else 'billing') if body['operation']=='charge' else 'refund_review'
    S.policy.require(capability if write else 'read',source.company,source.department or '')
    if write and req.author!=frappe.session.user:frappe.throw('须沿原办理账号发送本次沙盒请求。',frappe.PermissionError)
    if body['payload'].get('request')!=req.name:frappe.throw('沙盒请求缺少不可替换的原请求身份。')
    return req,source,body


def verify_entry(doc,creating=False):
    request=json.loads(doc.request_json);response=json.loads(doc.response_json);signed=json.loads(doc.signed_payload)
    req,source,body=request_source(doc.request_name,write=creating)
    if doc.request_json!=canonical(request) or doc.response_json!=canonical(response) or canonical(request)!=canonical(body['payload']):frappe.throw('沙盒流水与原请求的冻结内容不一致。')
    identity=digest(['rehab-demo-his-entry-v1',frappe.local.site,req.name])
    expected=dict(scope=R.DEMO_SCOPE,company=source.company,patient=source.patient,source_doctype=ENTRY,source_name=identity,actor=req.author,party=body['operation'],source_digest=digest([request,response]),site=frappe.local.site,schema=R.SCHEMA,signed_at=str(doc.occurred_at))
    if signed!=expected or doc.signed_payload!=canonical(signed) or doc.identity_key!=identity or doc.name!=identity:frappe.throw('沙盒流水的身份、范围或原文证明不一致。')
    if any(str(doc.get(k) or '')!=str(v) for k,v in dict(company=source.company,patient=source.patient,encounter_key=source.encounter_key,source_name=source.name,actor=req.author,operation=body['operation'],execution=request['execution'],department=source.department or '').items()):frappe.throw('沙盒流水头与原业务不一致。')
    from rehab.billing_v11_rules import receipt
    state=receipt(request,response,body['operation'])
    if state!=('Posted' if body['operation']=='charge' else 'Reversed') or response.get('scope')!=R.DEMO_SCOPE or response.get('provider')!=PROVIDER or response.get('software_only') is not True:frappe.throw('沙盒流水不能伪装为医院 HIS 回执。')
    proof={k:doc.get(k) for k in ('algorithm','key_id','signature','payload_digest')}
    try:R.verify(signed,proof,actor_key(req.author).public_key().public_bytes_raw())
    except ValueError as error:frappe.throw(str(error))
    return response


class DemoHISProvider:
    scope=R.DEMO_SCOPE
    name=PROVIDER
    def __init__(self,company):self.company=company

    def _request(self,payload,kind):
        req,source,body=request_source(payload.get('request'),payload,True)
        if source.company!=self.company or body['operation']!=kind:frappe.throw('此请求不属于所选沙盒机构或业务方向。')
        identity=digest(['rehab-demo-his-entry-v1',frappe.local.site,req.name])
        existing=frappe.db.get_value(ENTRY,{'identity_key':identity},'name')
        if existing:return verify_entry(frappe.get_doc(ENTRY,existing))
        if req.status!='Unknown':frappe.throw('沙盒发送须由普通费用出站流程登记实际发送标记。')
        if kind=='charge':
            from rehab.billing_v11_billing import verify_fee
            verify_fee(source)
        else:
            from rehab.billing_v11_reconciliation import check_refund
            check_refund(source)
            original=frappe.db.sql('select name from `tabRehab Demo HIS Entry` where source_name=%s and operation=%s for update',(payload['fee'],'charge'),pluck=True)
            if len(original)!=1:frappe.throw('沙盒退费须有唯一的原沙盒收款流水。')
            charge=verify_entry(frappe.get_doc(ENTRY,original[0]))
            if charge['provider_receipt']!=payload.get('original_receipt'):frappe.throw('沙盒冲正未引用原收款回执。')
            rows=frappe.get_all(ENTRY,filters={'company':self.company,'operation':'refund'},fields=['name','request_json'],limit_page_length=5001)
            if len(rows)>5000:frappe.throw('沙盒退款历史超出完整核对范围。')
            total=Decimal(0)
            for row in rows:
                value=json.loads(row.request_json)
                if value.get('fee')==payload['fee']:total+=Decimal(verify_entry(frappe.get_doc(ENTRY,row.name))['quantity'])
            if total+Decimal(payload['quantity'])>Decimal(charge['quantity']):frappe.throw('沙盒冲正数量超过原收款数量。')
        now=str(now_datetime())
        response=dict(status='Posted' if kind=='charge' else 'Reversed',provider_receipt='DEMO-HIS-'+identity,occurred_at=now,
            **{k:payload[k] for k in ('request','fee','execution','quantity','amount','currency')},scope=self.scope,provider=self.name,software_only=True,
            message='【演示】本地沙盒已保存收款流水；没有医院 HIS 入账或真实收款。' if kind=='charge' else '【演示】本地沙盒已保存原流水的冲正；没有向医院 HIS 发起退费。')
        signed=dict(schema=R.SCHEMA,scope=self.scope,site=frappe.local.site,company=source.company,patient=source.patient,source_doctype=ENTRY,
            source_name=identity,source_digest=digest([payload,response]),actor=req.author,party=kind,signed_at=now)
        proof=R.sign(signed,actor_key(req.author,create=True).private_bytes_raw())
        with operation('demo-his'):
            doc=frappe.get_doc(dict(doctype=ENTRY,identity_key=identity,company=source.company,patient=source.patient,encounter_key=source.encounter_key,department=source.department or '',request_name=req.name,
                source_name=source.name,actor=req.author,operation=kind,execution=payload['execution'],occurred_at=now,request_json=canonical(payload),response_json=canonical(response),signed_payload=canonical(signed),**proof)).insert(ignore_permissions=True)
        return verify_entry(doc)

    def send_charge(self,payload):return self._request(payload,'charge')
    def send_refund(self,payload):return self._request(payload,'refund')

    def query(self,payload):
        req,source,body=request_source(payload.get('request'),payload)
        if source.company!=self.company:frappe.throw('原请求不属于所选沙盒机构。')
        identity=digest(['rehab-demo-his-entry-v1',frappe.local.site,req.name])
        name=frappe.db.get_value(ENTRY,{'identity_key':identity},'name')
        if name:return verify_entry(frappe.get_doc(ENTRY,name))
        return dict(status='Not Posted',final=True,provider_receipt='DEMO-NOT-POSTED-'+identity,occurred_at=str(now_datetime()),
            **{k:payload[k] for k in ('request','fee','execution','quantity','amount','currency')},scope=self.scope,provider=self.name,software_only=True,
            message='【演示】本地完整流水中没有该原请求的收付记录；未查询医院 HIS。')

    def statements(self,data):return [dict(value='DEMO-LOCAL-LEDGER',label='【演示】本地沙盒完整收付账单')]

    def statement(self,data):
        if data.get('company')!=self.company or data.get('statement')!='DEMO-LOCAL-LEDGER':frappe.throw('请选择本机构明确的本地演示账单。')
        from rehab.billing_v11_rules import dates
        dates(data['starts_on'],data['ends_on'])
        filters=dict(company=self.company,occurred_at=['between',[data['starts_on']+' 00:00:00',data['ends_on']+' 23:59:59.999999']])
        if data.get('department'):filters['department']=data['department']
        if data.get('patient'):filters['patient']=data['patient']
        if data.get('encounter'):filters['encounter_key']=data['encounter']
        names=frappe.get_all(ENTRY,filters=filters,pluck='name',order_by='occurred_at,name',limit_page_length=5001)
        if len(names)>5000:frappe.throw('沙盒账单超出完整在线范围，不能截断。')
        rows=[]
        for name in names:
            doc=frappe.get_doc(ENTRY,name);response=verify_entry(doc)
            rows.append(dict(fee=doc.source_name,kind='Refund' if doc.operation=='refund' else 'Fee',execution=doc.execution,
                **{k:response[k] for k in ('quantity','amount','currency','status','request','provider_receipt')},scope=self.scope))
        value=dict(complete=True,company=self.company,department=data.get('department') or '',starts_on=data['starts_on'],ends_on=data['ends_on'],basis='Posting Date',
            rows=rows,scope=self.scope,source='【演示】站点本地签名流水，非医院 HIS 账单',received_at=str(now_datetime()))
        if data.get('patient'):value['patient']=data['patient']
        if data.get('encounter'):value['encounter']=data['encounter']
        value['version']=digest({k:v for k,v in value.items() if k!='received_at'})
        # Stable observation time: repeated read-only previews of an unchanged
        # ledger must not invalidate the normal expected-digest confirmation.
        value['received_at']=max((str(frappe.db.get_value(ENTRY,name,'occurred_at')) for name in names),default=data['ends_on']+' 00:00:00')
        return value
