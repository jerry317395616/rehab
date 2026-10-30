import json
import frappe
from frappe.model.document import Document
from rehab.followup_models import same
from rehab.assessment_rules import digest
from rehab.screening_rules import operation,canonical
from rehab.quality_case_rules import CASE,EVENT,normalize,result

class QualityCaseDocument(Document):
    def guard(self):
        if self.docstatus or operation()!='quality-case':frappe.throw('请通过质控病例工作台操作，不能改写来源和审核记录。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    def validate(self):
        self.guard();old=self.get_doc_before_save()
        if self.doctype==EVENT:
            if old:frappe.throw('病例证据事件只能追加。',frappe.PermissionError)
            return
        if not all(self.get(k) for k in ('content_json','source_json','refs_json','content_digest','source_digest','result_json')):frappe.throw('病例证据与来源快照必须完整。')
        c=normalize(self.content_json);s=json.loads(self.source_json);r=result(c,s['assessments'])
        refs=dict(assessments=sorted([dict(name=a['name'],patient=a['patient'],company=a['company'],department=a['department'] or '') for a in s['assessments'].values()],key=lambda r:r['name']))
        intervention=s.get('intervention')
        if intervention:
            session=intervention['session'];order=intervention['order']
            if c['first_intervention'].get('therapy_session')!=session['name'] or c['first_intervention']['at']!=session['occurred_at']:frappe.throw('治疗来源与病例时间不一致。')
            from rehab.quality_event_rules import order_matches
            if session['docstatus']!=1 or session['rehab_order']!=order['name'] or not order_matches(order,s['admission'],session):frappe.throw('治疗来源与住院身份不一致。')
            refs['interventions']=[dict(session=session['name'],order=order['name'],patient=session['patient'],company=session['company'],department=order['clinical_department'] or '')]
        elif c['first_intervention'].get('therapy_session'):frappe.throw('治疗来源快照缺失。')
        assessment=s.get('assessment_intervention')
        if assessment:
            from rehab.quality_event_rules import assessment_matches
            if (c['first_intervention'].get('assessment_task')!=assessment['name'] or c['first_intervention']['at']!=assessment['assessed_at'] or
                not assessment_matches(assessment,s['admission'])):frappe.throw('评估来源与病例身份或时间不一致。')
            refs['intervention_assessments']=[dict(name=assessment['name'],patient=assessment['patient'],company=assessment['company'],department=assessment['department'])]
        elif c['first_intervention'].get('assessment_task'):frappe.throw('评估来源快照缺失。')
        mapping=s.get('diagnosis_mapping')
        if mapping:
            from rehab.quality_diagnosis_rules import normalize as mapping_definition,matches
            definition=mapping_definition(mapping['definition'])
            if (c.get('diagnosis_map')!=mapping['name'] or mapping['company']!=self.company or digest(definition)!=mapping['definition_digest'] or
                matches(definition,s['admission']['diagnoses'])!=mapping['matches'] or not mapping['matches'] or
                any(c['classification'][row['group']]['state']!='Yes' for row in mapping['matches'])):frappe.throw('病种映射快照与病例声明不一致。')
            refs['diagnosis_maps']=[dict(name=mapping['name'],company=mapping['company'])]
        elif c.get('diagnosis_map'):frappe.throw('病种映射来源快照缺失。')
        scale_sources=s.get('scale_mappings',{})
        bound_names={row.get('scale_map') for row in c['bindings'] if row.get('scale_map')}
        if set(scale_sources)!=bound_names:frappe.throw('量表映射来源索引不一致。')
        if scale_sources:
            from rehab.quality_scale_rules import normalize as scale_definition,check_binding
            for name,value in scale_sources.items():
                definition=scale_definition(value['definition'])
                if name!=value['name'] or value['company']!=self.company or digest(definition)!=value['definition_digest']:frappe.throw('量表映射版本摘要不一致。')
            for row in c['bindings']:
                if row.get('scale_map'):check_binding(scale_sources[row['scale_map']],s['assessments'][row['task']],row['purpose'],c['adl'])
            refs['scale_maps']=[dict(name=name,company=value['company'],template=value['definition']['template']) for name,value in sorted(scale_sources.items())]
        if digest(json.loads(self.refs_json))!=digest(refs):frappe.throw('评估来源索引不一致。')
        if digest(c)!=self.content_digest or digest(s)!=self.source_digest or canonical(r)!=self.result_json:frappe.throw('病例证据、归档来源或计算结果不一致。')
        if any(self.get(k)!=s['admission'][v] for k,v in (('patient','patient'),('company','company'),('department','department'),('inpatient_record','name'))):frappe.throw('病例住院身份与来源不一致。')
        if old:
            submitting=old.status=='Draft' and self.status=='In Review'
            same(self,old,{'content_json','content_digest','source_json','source_digest','refs_json','result_json','last_edited_by','status','reviewer','reviewed_by','reviewed_at','review_note','active_key'}|({'department'} if old.status=='Draft' else set())|({'review_requested_at','review_cycle'} if submitting else set()))
            if submitting and (not self.review_requested_at or not self.review_cycle or self.review_cycle==old.get('review_cycle')):frappe.throw('每次送审须记录实际时间及新的送审批次。')
            if old.status not in ('Draft','In Review','Verified'):frappe.throw('已归档病例版本不可改写。')
            if old.status!='Draft' and (self.content_digest!=old.content_digest or self.source_digest!=old.source_digest):frappe.throw('提交后不能改写病例事实与依据。')
        elif self.status!='Draft' or self.created_by!=frappe.session.user or self.review_requested_at or self.review_cycle:frappe.throw('病例证据须从本人未送审草稿建立。')
        if self.status=='Verified' and (not self.reviewed_by or self.reviewed_by in (self.created_by,self.last_edited_by) or not self.reviewed_at or not self.review_note):frappe.throw('病例须经独立临床审核。')
        if (self.active_key or None)!=(digest([self.company,self.inpatient_record]) if self.status=='Verified' else None):frappe.throw('病例有效版本键不一致。')
    def on_trash(self,*args,**kwargs):frappe.throw('病例证据及事件须保留，请使用撤回或修订。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
