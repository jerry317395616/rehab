import json
import frappe
from frappe.model.document import Document
from rehab.assessment_rules import digest
from rehab.screening_rules import operation,canonical
from rehab.quality_case_batch_rules import BATCH,parameters,references

class QualityCaseBatchDocument(Document):
    def guard(self):
        if self.docstatus or operation()!='quality-case-batch' or self.get_doc_before_save():frappe.throw('病例采集批次为不可覆盖事实，请通过工作台建立并保留。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    def validate(self):
        self.guard();p=parameters(self.params_json);rows=json.loads(self.results_json);refs=json.loads(self.refs_json)
        if (not isinstance(rows,list) or len(rows)!=len(p['admissions']) or sorted(r['admission'] for r in rows)!=p['admissions'] or
            references(rows)!=refs or digest([self.company,p,rows,refs])!=self.data_digest or self.actor!=frappe.session.user):frappe.throw('采集批次参数、结果与来源索引不一致。')
        for row in rows:
            if row['action'] not in ('Create','Skip') or row['company']!=self.company:frappe.throw('采集结果状态或机构无效。')
            case=frappe.get_doc('Rehab Quality Case',row['case'])
            if any(case.get(k)!=row[v] for k,v in (('inpatient_record','admission'),('patient','patient'),('company','company'),('department','department'))):frappe.throw('病例与采集来源身份不一致。')
        for row in refs['assessments']:
            source=frappe.get_doc('Rehab Assessment Task',row['name'])
            if any(str(source.get(k) or '')!=str(row[v] or '') for k,v in (('patient','patient'),('company','company'),('department','department'),('inpatient_record','admission'))):frappe.throw('候选评估与采集来源身份不一致。')
        if self.created_count!=sum(r['action']=='Create' for r in rows) or self.skipped_count!=sum(r['action']=='Skip' for r in rows):frappe.throw('采集批次计数不一致。')
        if canonical(p)!=self.params_json or canonical(rows)!=self.results_json or canonical(refs)!=self.refs_json:frappe.throw('批次须使用规范来源格式。')
    def on_trash(self,*args,**kwargs):frappe.throw('病例采集批次须保留，不能删除、取消或重命名。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
