"""Explicit hospital-provider boundary. Unknown is never signed or delivered."""
import json
import frappe
from rehab import clinical_v8_store as S
from rehab.protocol_api import version


def command(action,data,request):
    if data.get('doctype')=='Rehab Order':
        from rehab.clinical_v8_orders import native
        doc,key=native(data['name'],True);version(doc,data['expected_modified'])
        if action=='signature_request':
            if doc.clinical_reviewer!=frappe.session.user or not S.clinical() or doc.status!='Awaiting Signature':S.deny('须由本医嘱实际临床主管本人办理待签版本。')
        refs=[dict(kind='order',name=doc.name)];patient=doc.patient;encounter=key
    else:
        doc=S.read(data['name'],True);version(doc,data['expected_modified']);refs=S.refs_for(doc);patient=doc.patient;encounter=doc.encounter_key
        if action=='signature_request':
            if doc.status!='Pending Signature':frappe.throw('当前版本不在待签状态。')
            parties=set(json.loads(doc.content_json).get('signers',[]))|({doc.reviewer} if doc.reviewer else set())
            if frappe.session.user not in parties:S.deny('不能代其他医护或患者签署。')
    if action not in ('signature_request','external_query'):frappe.throw('外部请求类型无效。')
    # Preserve this actor/request as local evidence. There is deliberately no
    # fabricated certificate, public callback, arbitrary endpoint or success flag.
    return dict(name=doc.name,status='Not Configured',blocked=True,provider_request=None,verified=False,
        message='医院CA或HIS厂商尚未接通；已记录本次核对，原版本继续保持待签或未同步状态。'),refs,dict(patient=patient,encounter=encounter,external_request_sent=False,external_success_proven=False)
