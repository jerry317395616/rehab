import json,re
import frappe
from frappe.model.document import Document
from rehab.screening_rules import operation

class AssessmentReportEvent(Document):
    def guard(self,*args,**kwargs):
        if operation()!='assessment-report' or not self.is_new() or self.docstatus or self.actor!=frappe.session.user:frappe.throw('评估报告准备记录只可通过受控流程按本人实际操作追加。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    def validate(self):
        self.guard()
        if self.report_kind not in ('single','comparison') or self.scope not in ('episode','patient') or type(self.metric) is not int or self.metric<0 or not self.prepared_at:frappe.throw('报告准备记录无效。')
        if any(not isinstance(self.get(k),str) or not re.fullmatch('[0-9a-f]{64}',self.get(k)) for k in ('report_digest','identity_digest','request_key','request_digest')):frappe.throw('报告准备摘要无效。')
        rows=json.loads(self.sources_json)
        if not isinstance(rows,list) or not 1<=len(rows)<=500 or len({r.get('name') for r in rows})!=len(rows) or self.anchor not in {r.get('name') for r in rows}:frappe.throw('报告准备来源集合无效。')
        if any(set(r)!={'name','template_digest','record_digest','episode_digest'} or any(not isinstance(r[k],str) or not re.fullmatch('[0-9a-f]{64}',r[k]) for k in ('template_digest','record_digest','episode_digest')) for r in rows):frappe.throw('报告准备来源摘要无效。')
    def on_trash(self,*args,**kwargs):frappe.throw('评估报告准备记录需要保留追溯，不能修改、删除或改名。',frappe.PermissionError)
    before_cancel=on_trash
    before_discard=on_trash
    before_rename=on_trash
