import json
import frappe
from frappe.model.document import Document
from rehab.followup_models import same
from rehab.screening_rules import operation,canonical
from rehab.assessment_rules import digest
from rehab.quality_data_rules import LEDGER,DATASET,EVENT,resource_content,snapshot_digest,summarize

class QualityDataDocument(Document):
    def guard(self):
        if self.docstatus or operation()!='quality-data':frappe.throw('请通过质控数据工作台操作，来源与核验记录不得直接改写。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    def validate(self):
        self.guard();old=self.get_doc_before_save()
        if self.doctype==EVENT:
            if old:frappe.throw('质控数据事件只能追加。',frappe.PermissionError)
            return
        if self.doctype==LEDGER:
            c=resource_content(self.content_json)
            if digest(c)!=self.content_digest or canonical(c)!=self.content_json or str(self.period_start)!=c['start'] or str(self.period_end)!=c['end'] or self.basis!=c['basis']:frappe.throw('资源台账内容、期间或摘要不一致。')
            if old:
                submitting=old.status=='Draft' and self.status=='In Review'
                same(self,old,{'content_json','content_digest','basis','period_start','period_end','last_edited_by','status','reviewer','reviewed_by','reviewed_at','review_note','active_key'}|({'review_requested_at','review_cycle'} if submitting else set()))
                if submitting and (not self.review_requested_at or not self.review_cycle or self.review_cycle==old.get('review_cycle')):frappe.throw('每次资源台账送审须记录实际时间及新批次。')
                if old.status not in ('Draft','In Review','Verified'):frappe.throw('资源归档版只能建立修订。')
                if old.status!='Draft' and self.content_digest!=old.content_digest:frappe.throw('提交审核后的资源量不可改写。')
            elif self.status!='Draft' or self.created_by!=frappe.session.user or self.review_requested_at or self.review_cycle:frappe.throw('资源台账须从本人未送审草稿建立。')
            expected=digest([self.company,c['start'],c['end'],c['basis']]) if self.status=='Verified' else None
            if (self.active_key or None)!=expected:frappe.throw('资源台账有效版键不一致。')
        else:
            if self.status=='Completed':
                data=json.loads(self.data_json);refs=json.loads(self.refs_json)
                if snapshot_digest(data,refs)!=self.data_digest or digest(summarize(data['rows'],data['resources']))!=digest(data['summary']):frappe.throw('冻结队列或统计摘要无效。')
                if any(str(self.get(k) or '')!=str(data[v] or '') for k,v in (('company','company'),('department','department'),('period_start','start'),('period_end','end'),('mode','mode'))):frappe.throw('队列检索字段与冻结口径不一致。')
                expected=dict(admissions=[{k:r['admission_snapshot'][k] for k in ('name','patient','company','department')} for r in data['rows']],cases=[dict(name=r['case_snapshot']['name'],patient=r['patient'],company=self.company) for r in data['rows'] if r.get('case_snapshot')])
                if digest(refs)!=digest(expected):frappe.throw('队列来源索引不一致。')
            if old:
                submitting=old.status=='Completed' and old.review_status in ('Draft','Returned') and self.review_status=='In Review'
                same(self,old,({'status','finished_at','error_note','refs_json','data_json','data_digest','review_status'} if old.status=='Queued' else {'review_status','reviewer','reviewed_by','reviewed_at','review_note'})|({'review_requested_at','review_cycle'} if submitting else set()))
                if submitting and (not self.review_requested_at or not self.review_cycle or self.review_cycle==old.get('review_cycle')):frappe.throw('每次数据集送审须记录实际时间及新批次。')
                if old.status=='Queued' and self.status not in ('Completed','Failed'):frappe.throw('采集状态变更无效。')
                if old.status=='Failed':frappe.throw('失败请求须重新采集，不能改写。')
            elif self.status!='Queued' or self.actor!=frappe.session.user or self.review_requested_at or self.review_cycle:frappe.throw('数据集须由本人提交未送审的后台采集。')
        state=self.status if self.doctype==LEDGER else self.review_status
        if state in ('Verified','Approved'):
            creator=self.created_by if self.doctype==LEDGER else self.actor
            if not self.reviewed_at or not self.reviewed_by or self.reviewed_by in (creator,self.get('last_edited_by')) or not self.review_note:frappe.throw('须由独立临床审核人核验。')
    def on_trash(self,*args,**kwargs):frappe.throw('资源台账、冻结数据集与核验事件须保留，不能删除或重命名。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
