"""Patient-scoped clinical intent, preserving original specialty/nursing proof."""
import json
import frappe
from rehab.insurance_current import current_sources,read_doc
from rehab.insurance_action_sources import _identity,_policy,_ClinicalReader,_raw_records,_qualifications,fingerprint,RECORD_GROUPS
from rehab.insurance_history_sources import _collect_scope,scope_context
from rehab.insurance_history_rules import assemble
from rehab.insurance_care_rules import project_clinical
from rehab.insurance_fact_rules import service_occurrence
from rehab.insurance_encounter_sources import assemble_facts
from rehab.insurance_rules import evaluate
from rehab.funding_rules import in_period
from rehab.protocol_api import checked
from frappe.utils import now_datetime


def collect_clinical(doc,cfg,*,encounter_context=False):
    from rehab.care_rules import record_digest
    from rehab.assessment_rules import digest as clinical_digest
    from rehab.care_api import _point_snapshots
    with current_sources():
        task=read_doc('Rehab Treatment Task',doc.treatment_task);order=read_doc('Rehab Order',doc.rehab_order)
        if (doc.company,doc.patient,doc.therapy_type,doc.rehab_order)!=(task.company,task.patient,task.therapy_type,task.rehab_order):frappe.throw('实际专项或护理与原治疗任务不一致。')
        if not doc.actual_start or not doc.actual_end:frappe.throw('实时医保校验须有完整实际起止；空白草稿不代表执行授权。')
        template=read_doc('Rehab Clinical Template',doc.template)
        if template.status not in ('Published','Superseded') or (template.company,template.therapy_type,template.kind,template.schema_digest)!=(doc.company,doc.therapy_type,doc.kind,doc.template_digest) or clinical_digest(json.loads(template.schema_json))!=doc.template_digest or clinical_digest(json.loads(doc.schema_snapshot))!=doc.template_digest:frappe.throw('本次原始临床表单、适用范围或审核版本已变化，须重新核对。')
        points=_point_snapshots(json.loads(doc.schema_snapshot),json.loads(doc.answers_json),doc.company)
        if points!=json.loads(doc.point_snapshots or '{}'):frappe.throw('本次穴位的原始核验版本已变化，须重新核对实际执行内容。')
        intent=_identity(doc);on=str(doc.actual_start)[:10];checked(in_period,json.loads(cfg.content_json),on);route,p,payload=_policy(order,on)
        if doc.kind=='Nursing' and doc.docstatus==1:
            nursing=read_doc('Rehab Nursing Task',doc.nursing_task)
            if (nursing.treatment_task,nursing.assigned_to,nursing.patient,nursing.company)!=(task.name,frappe.session.user,doc.patient,doc.company):frappe.throw('本次护理完成目标与当前人员及原派工不一致。')
            nursing.status='Completed';nursing.completed_by=frappe.session.user;nursing.completed_at=doc.actual_end;intent['nursing_completion']=_identity(nursing)
        base=dict(schema='rehab-insurance-action-v1',intent=intent,stage='Execution',control=dict(name=cfg.name,content_digest=cfg.content_digest,source_digest=cfg.source_digest),routes=[dict(order=order.name,service_on=on,route=route)],actor=frappe.session.user,company=doc.company,patient=doc.patient,clock=str(now_datetime()),history_scope=json.loads(cfg.content_json)['history_scope'])
        base['clinical_dependencies']=dict(template={k:str(template.get(k)) for k in ('name','company','therapy_type','kind','status','revision','schema_digest')},points=points)
        if route['mode']=='Self Pay':
            base.update(result=dict(status='Self Pay',findings=[],applied_checks=0,can_declare_compliant=False,clinical_execution_authorized=False),facts=None,evidence=None,policies=[],qualifications=[])
        else:
            c=_collect_scope('task',task.name,task,_ClinicalReader(frappe.session.user));raw=_raw_records(c['evidence'])
            for row in raw['clinical_records']:
                if row['name']==doc.name or row.get('docstatus')!='1' or row.get('status')!='Submitted':continue
                native=read_doc('Rehab Clinical Record',row['name'])
                if record_digest(native)!=row.get('content_digest'):frappe.throw('同患者已归档专项或护理原始摘要不一致，不能按完整历史放行。')
            context=scope_context(c,doc.patient,doc.company,base['clock'])
            h,projected_raw,service=checked(project_clinical,checked(assemble,context,raw),raw,intent['data'])
            projected=dict(anchor=dict(kind='clinical',name=service['source_name'],patient=doc.patient,company=doc.company),history=h,evidence=dict(records={dt:projected_raw[group] for dt,group in RECORD_GROUPS.items()}))
            roles=sorted({role for r in payload['rules'] if r.get('enabled',True) and 'Execution' in r['stages'] and r['kind']=='qualification' for role in r['params']['roles']});qualifications=[];actors={service_occurrence(service):_qualifications(doc.company,order,service,roles,qualifications)}
            built=checked(assemble_facts,payload,projected,actors,clinical=True,orders=[order],force=encounter_context);result=checked(evaluate,payload,built['facts'])
            base.update(result=result,facts=built['facts'],evidence=c['evidence'],policy_content=payload,policies=[dict(name=p.name,content_digest=p.content_digest,source_digest=p.source_digest)],qualifications=qualifications,resolved_exclusions=built['resolved_exclusions'],unresolved_issues=built['unresolved_issues'],clinical_source=dict(kind=doc.kind,record=doc.name,task=task.name,native_session_created=False))
            if 'encounter_evidence' in built:base['encounter_evidence']=built['encounter_evidence']
        return dict(value=base,fingerprint=fingerprint(base))
