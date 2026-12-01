"""Cryptographic local software proofs, only for individually registered demos.

These are not hospital CA signatures or insurer approvals. Every use verifies
the original native source, explicit site registry and actor's Ed25519 key;
neither a status field nor a company prefix alone authorizes a treatment.
"""
from rehab.function_access import business_functions
import json
import frappe
from frappe.utils import now_datetime
from rehab import adapter_proof_rules as R
from rehab.adapter_proof_models import operation
from rehab.demo_adapter_scope import assert_subject,actor_key,PROVIDER
from rehab.patient_portal_rules import canonical,digest

PROOF='Rehab Adapter Proof'


def source(doctype,name):
    if doctype=='Rehab Order':
        from rehab.state import content_digest
        doc=frappe.get_doc(doctype,name)
        if not doc.reviewed_at or not doc.submitted_at or doc.reviewed_by!=doc.clinical_reviewer or doc.order_digest!=content_digest(doc):frappe.throw('医嘱须保留一致的提交版本及指定医生确认记录。')
        value=dict(name=doc.name,content_schema=doc.content_schema,content_digest=content_digest(doc),reviewed_by=doc.reviewed_by,reviewed_at=str(doc.reviewed_at),submitted_at=str(doc.submitted_at))
        return doc,dict(company=doc.company,patient=doc.patient,actor=doc.clinical_reviewer,party='Physician',source_digest=digest(value))
    if doctype=='Rehab Consent Signature':
        from rehab.consent_rules import capture
        doc=frappe.get_doc(doctype,name);case=frappe.get_doc('Rehab Consent Case',doc.consent_case)
        snapshot=json.loads(case.snapshot_json);person=snapshot['participants'].get(doc.party) or {}
        value=json.loads(doc.capture_json)
        if (doc.company!=case.company or doc.snapshot_digest!=case.snapshot_digest or doc.actor!=person.get('user') or doc.actor_name!=person.get('name') or digest(value)!=doc.capture_digest or capture(value,person['name'])!=value or value['decision']!='Confirm'):frappe.throw('本次软件验证须绑定一致的本人确认、文书版本和原采集记录。')
        frozen={k:str(doc.get(k)) for k in ('name','consent_case','company','party','actor','actor_name','captured_at','snapshot_digest','capture_digest')}
        return doc,dict(company=case.company,patient=case.patient,actor=doc.actor,party=doc.party,source_digest=digest(frozen))
    frappe.throw('此来源不支持本地演示签署。')


def verify_proof(doc):
    value=R.payload(json.loads(doc.payload_json));native,expected=source(value['source_doctype'],value['source_name'])
    if doc.payload_json!=canonical(value) or any(str(doc.get(k))!=value[k] for k in ('scope','company','patient','source_doctype','source_name','source_digest','actor','party')):frappe.throw('原软件证明的字段及规范原文不一致。')
    from frappe.utils import get_datetime
    identity=digest([value[k] for k in ('scope','site','company','patient','source_doctype','source_name','source_digest','actor','party')])
    if doc.identity_key!=identity or get_datetime(doc.verified_at)!=get_datetime(value['signed_at']):frappe.throw('原软件证明的身份或签署时间不一致。')
    if value['site']!=frappe.local.site or any(value[k]!=str(expected[k]) for k in ('company','patient','actor','party','source_digest')):frappe.throw('演示软件证明的实际来源或站点归属不一致。')
    assert_subject(value['company'],value['patient'],value['actor'])
    proof={k:doc.get(k) for k in ('algorithm','key_id','signature','payload_digest')}
    try:return R.verify(value,proof,actor_key(value['actor']).public_key().public_bytes_raw())
    except ValueError as error:frappe.throw(str(error))


def issue(doctype,name):
    native,expected=source(doctype,name)
    assert_subject(expected['company'],expected['patient'],expected['actor'],signing=True)
    value=dict(schema=R.SCHEMA,scope=R.DEMO_SCOPE,site=frappe.local.site,source_doctype=doctype,source_name=name,**expected,signed_at=str(now_datetime()))
    identity=digest([value[k] for k in ('scope','site','company','patient','source_doctype','source_name','source_digest','actor','party')])
    existing=frappe.db.get_value(PROOF,{'identity_key':identity},'name')
    if existing:
        doc=frappe.get_doc(PROOF,existing);verify_proof(doc);return doc
    proof=R.sign(value,actor_key(value['actor'],create=True).private_bytes_raw())
    with operation('issue'):
        return frappe.get_doc(dict(doctype=PROOF,**{k:value[k] for k in ('scope','company','patient','source_doctype','source_name','source_digest','actor','party')},
            payload_json=canonical(value),verified_at=value['signed_at'],identity_key=identity,**proof)).insert(ignore_permissions=True)


class DemoSignatureProvider:
    name=PROVIDER
    scope=R.DEMO_SCOPE

    def request_order(self,order):
        if order.status=='Authorized':self.verify_order(order);return dict(name=order.name,status=order.status,scope=self.scope,reused=True,message='【演示】沿用原本地软件验证记录。')
        if order.status!='Awaiting Signature':frappe.throw('医嘱须先完成指定医生确认。')
        if order.clinical_reviewer!=frappe.session.user or 'Rehab Clinical Reviewer' not in business_functions():frappe.throw('须由本医嘱指定的演示临床审核人本人签署。',frappe.PermissionError)
        proof=issue('Rehab Order',order.name);value=json.loads(proof.payload_json)
        order.update(dict(status='Authorized',signature_provider=self.name,signature_reference=proof.name,signature_verified=1,signed_by=frappe.session.user,signed_at=value['signed_at']))
        from rehab.workflow import _save_transition
        result=_save_transition(order,'Demonstration Signed','Awaiting Signature','【演示】本地 Ed25519 软件身份验证；不是医院 CA 签章。')
        return dict(result,scope=self.scope,proof=proof.name,message='【演示】本地软件签署已验证，仅适用于登记的演示业务。')

    def verify_order(self,order):
        assert_subject(order.company,order.patient,order.clinical_reviewer)
        if order.status!='Authorized' or order.signature_provider!=self.name or not order.signature_reference:frappe.throw('本医嘱缺少原演示软件验证依据。')
        proof=frappe.get_doc(PROOF,order.signature_reference);value=json.loads(proof.payload_json)
        if (value['source_doctype'],value['source_name'],value['actor'],value['signed_at'])!=('Rehab Order',order.name,order.signed_by,str(order.signed_at)):frappe.throw('演示签署与原医嘱、本人或签署时间不一致。')
        verified=verify_proof(proof)
        return dict(verified,order_name=order.name,order_digest=order.order_digest,company=order.company,patient=order.patient)

    def capture(self,case,signature):
        if case.status not in ('Open','Collected'):frappe.throw('已关闭文书不能新增软件验证。')
        return issue('Rehab Consent Signature',signature.name)

    def document(self,case,snapshot,fresh):
        assert_subject(case.company,case.patient)
        result=dict(verified=False,scope=self.scope,provider=self.name,clinical_CA=False,label='【演示】本地软件验证待完成',proofs=[])
        if not fresh or case.status!='Collected':return result
        from rehab.consent_rules import SIGNATURE
        from rehab.execution_document_rules import capture_rows
        rows=frappe.get_all(SIGNATURE,filters={'consent_case':case.name},fields=['name','consent_case','party','actor','actor_name','captured_at','snapshot_digest','capture_digest','capture_json','signature_verified'],order_by='name',limit_page_length=5)
        for row in rows:row['capture']=json.loads(row.pop('capture_json'))
        try:captures=capture_rows(case,snapshot,rows)
        except ValueError as error:frappe.throw(str(error))
        if len(captures)!=len(snapshot['participants']) or any(c['decision']!='Confirm' for c in captures):return result
        for row in rows:
            _,expected=source(SIGNATURE,row.name)
            names=frappe.get_all(PROOF,filters=dict(source_doctype=SIGNATURE,source_name=row.name,source_digest=expected['source_digest'],actor=row.actor,scope=self.scope),pluck='name',limit_page_length=2)
            if len(names)!=1:return result
            proof=frappe.get_doc(PROOF,names[0]);verify_proof(proof);result['proofs'].append(dict(party=row.party,name=proof.name))
        result.update(verified=True,label='【演示】各方本人采集与本地软件验证完成',snapshot_digest=case.snapshot_digest,source_digest=case.source_digest)
        return result
