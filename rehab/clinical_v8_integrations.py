"""Explicit hospital-provider boundary. Unknown is never signed or delivered."""
import frappe
from rehab import clinical_v8_store as S
from rehab.protocol_api import version


def command(action,data,request):
    if data.get('doctype')=='Rehab Order':
        from rehab.clinical_v8_orders import native
        doc,key=native(data['name'],True);version(doc,data['expected_modified'])
        refs=[dict(kind='order',name=doc.name)];patient=doc.patient;encounter=key
    else:
        doc=S.read(data['name'],True);version(doc,data['expected_modified']);refs=S.refs_for(doc);patient=doc.patient;encounter=doc.encounter_key
    if action != 'external_query':frappe.throw('外部请求类型无效。')
    # Preserve this actor/request as local evidence. There is deliberately no
    # fabricated certificate, public callback, arbitrary endpoint or success flag.
    return dict(name=doc.name,status='Not Configured',blocked=True,provider_request=None,verified=False,
        message='医院 HIS 服务尚未接通；本次查询已记录。'),refs,dict(patient=patient,encounter=encounter,external_request_sent=False,external_success_proven=False)
