"""Opt-in native encounter lineage for encounter-scoped insurance conditions.

Legacy calendar checks keep their original source/fact contracts. New encounter
rules collect original order/episode identities inside the same transaction;
neither a browser supplied patient nor a date serves as an encounter identifier.
"""
import copy
import frappe
from rehab.insurance_current import read_doc,source_visible,remember
from rehab.protocol_permissions import fields_allowed
from rehab.insurance_sources import deny
from rehab.insurance_fact_rules import assemble_facts as assemble_calendar
from rehab.insurance_rules import normalize_policy

ORDER_FIELDS={'name','patient','company','care_setting','inpatient_record','patient_encounter'}
EPISODE_FIELDS={'name','patient','company','inpatient_record'}


def required(policy):
    return any(r.get('enabled',True) and r['params'].get('period')=='Encounter' for r in policy['rules'])


def assemble_facts(policy,collected,actors=None,*,clinical=False,orders=None,force=False):
    p=normalize_policy(policy)
    if not required(p) and not force:return assemble_calendar(p,collected,actors)
    raw=collected['evidence']['records'];order_rows={r['name']:r for r in raw.get('Rehab Order',[])}
    overrides={d.name:d for d in (orders or [])}
    if collected['anchor']['kind']=='order':
        proposal=collected['proposal'];order_rows[collected['anchor']['name']]=proposal
    contexts={};proof={}
    def source(dt,name,fields):
        key=dt+'\0'+name
        if key in proof:return proof[key]['fields']
        if not clinical and (not fields_allowed(dt,fields) or not source_visible(dt,name)):deny('缺少按次就诊核验所需的原始医嘱或就诊读取权限。')
        d=read_doc(dt,name);row={k:str(d.get(k)) if d.get(k) not in (None,'') else None for k in sorted(fields)}
        proof[key]=dict(doctype=dt,name=name,fields=row);remember(dt,row);return row
    for name,original in sorted(order_rows.items()):
        if name in overrides:
            d=overrides[name];o={k:str(d.get(k)) if d.get(k) not in (None,'') else None for k in ORDER_FIELDS}
        else:o=source('Rehab Order',name,ORDER_FIELDS)
        if any(str(original.get(k) or '')!=str(o.get(k) or '') for k in ('patient','company','care_setting','inpatient_record')):frappe.throw('完整历史与当前原医嘱的患者、机构或就诊关联已变化，请重新采集。')
        if o['company']!=p['company']:frappe.throw('原医嘱不属于本次医保核验机构。')
        dt='Inpatient Record' if o['care_setting'] in ('Inpatient','Bedside') else 'Patient Encounter'
        episode=o['inpatient_record'] if dt=='Inpatient Record' else o['patient_encounter']
        contexts[name]=None
        if not episode:continue  # Unknown in the engine; never invent a visit.
        if dt=='Patient Encounter' and o['inpatient_record']:frappe.throw('门诊医嘱不能混用住院标识。')
        fields=EPISODE_FIELDS-{'inpatient_record'} if dt=='Inpatient Record' else EPISODE_FIELDS
        e=source(dt,episode,fields)
        if (e['company'],e['patient'])!=(o['company'],o['patient']):frappe.throw('实际就诊与原医嘱的患者或机构不一致。')
        if dt=='Patient Encounter' and e['inpatient_record']:frappe.throw('住院接诊不能作为独立门诊就诊计算。')
        contexts[name]=dict(doctype=dt,name=episode,patient=e['patient'],company=e['company'])
    built=assemble_calendar(p,collected,actors)
    sources={('task:' if planned else 'clinical:' if s.get('source_type')=='Rehab Clinical Record' else 'session:')+s['source_name']:s for planned,rows in ((False,collected['history']['services']),(True,collected['history']['plans'])) for s in rows}
    for e in built['facts']['current']+built['facts']['history']:
        order=collected['anchor']['name'] if e['domain']=='Order' else (sources.get(e['occurrence']) or {}).get('rehab_order')
        e['encounter']=copy.deepcopy(contexts.get(order))
    built['encounter_evidence']=proof
    return built
