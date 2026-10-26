"""Own immutable AI request/evidence models; generic APIs grant no authority."""
import json
import frappe
from frappe.model.document import Document
from rehab.screening_rules import operation
from rehab.followup_models import same
from rehab.insurance_coverage_rules import mutation_fields
from rehab.assistant_rules import POLICY,SESSION,TURN,EVENT,MODES,normalize_policy,TERMINAL
from rehab.patient_portal_rules import canonical,digest


class AssistantDocument(Document):
    def guard(self,*args,**kwargs):
        if self.docstatus or operation()!='assistant':frappe.throw('康复助手口径、私有会话及引用证据仅可通过受控接口操作。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    def validate(self):
        self.guard();old=self.get_doc_before_save()
        if self.doctype==EVENT:
            if old or self.actor!=frappe.session.user or self.reference_doctype not in (POLICY,SESSION,TURN):frappe.throw('助手事件只能由实际操作者追加。')
            d=frappe.get_doc(self.reference_doctype,self.reference_name)
            if d.company!=self.company:frappe.throw('助手事件所属机构不一致。')
            return
        if not self.request_key or not self.request_digest:frappe.throw('助手记录缺少服务器请求身份。')
        if not old and self.created_by!=frappe.session.user:frappe.throw('助手记录须由真实当前身份建立。')
        if self.doctype==POLICY:
            v=normalize_policy(json.loads(self.content_json));source=json.loads(self.source_json)
            if canonical(v)!=self.content_json or digest(v)!=self.content_digest or canonical(source)!=self.source_json or digest(source)!=self.source_digest:frappe.throw('助手冻结内容或来源摘要不一致。')
            if any(str(self.get(k) or '')!=str(v[k]) for k in ('company','title','valid_from','valid_to','review_due_on')) or self.family!=digest(['assistant',self.company]) or self.version_key!=digest([self.family,self.version]):frappe.throw('助手口径版本身份不一致。')
            if not old and (self.status!='Draft' or self.reviewed_at):frappe.throw('助手使用口径须从未审核草稿开始。')
            if old:
                try:mutable=mutation_fields(old.status,self.status,'Published',set())
                except ValueError as e:frappe.throw(str(e))
                same(self,old,mutable)
            if self.status=='Pending Review' and (not self.reviewer or self.reviewer==self.created_by or not self.submitted_at):frappe.throw('须提交另一名审核人。')
            if self.status in ('Published','Rejected') and (not old or old.status!='Pending Review' or self.reviewed_by!=self.reviewer or self.reviewed_by!=frappe.session.user or self.reviewed_by==self.created_by or not self.reviewed_at or not self.review_note):frappe.throw('须由指定独立审核人记录实际结论。')
            if self.status=='Withdrawn' and not self.withdraw_reason:frappe.throw('停止使用须保留依据。')
        elif self.doctype==SESSION:
            if self.mode not in MODES or self.audience not in ('Staff','Patient') or bool(self.patient_access)!=(self.audience=='Patient'):frappe.throw('助手会话身份或场景无效。')
            if self.audience=='Patient' and self.mode not in ('Education','Plan'):frappe.throw('患者助手场景无效。')
            if not old and self.status!='Open':frappe.throw('须从新会话开始。')
            if old:
                if old.status!='Open' or self.status!='Archived':frappe.throw('会话只能归档并保留。')
                same(self,old,{'status'})
        elif self.doctype==TURN:
            parent=frappe.get_doc(SESSION,self.session)
            if (self.company,self.created_by)!=(parent.company,parent.created_by) or self.sequence_key!=digest([self.session,self.sequence]):frappe.throw('问题与会话身份不一致。')
            agreed=json.loads(self.consent_json)
            if not self.data_consent or canonical(agreed)!=self.consent_json or digest(agreed)!=self.consent_digest or agreed.get('policy')!=self.policy or agreed.get('question_digest')!=digest(self.question):frappe.throw('本次问题及模型处理同意的冻结摘要不一致。')
            if not old and (self.status!='Queued' or self.answer_json or self.source_json):frappe.throw('须由真实提问建立待处理请求。')
            if old:
                transitions={'Queued':{'Running','Cancelled','Failed','Stale','Declined'},'Running':set(TERMINAL)}
                if self.status==old.status and old.status in TERMINAL:mutable={'feedback','feedback_note'}
                elif self.status in transitions.get(old.status,set()):mutable={'status','source_json','source_digest','answer_json','answer_digest','run_key','started_at','completed_at','error_code','policy'}
                else:frappe.throw('助手请求状态不能重写或重复执行。')
                same(self,old,mutable)
            for field in ('source','answer'):
                body=self.get(field+'_json')
                if body and (canonical(json.loads(body))!=body or digest(json.loads(body))!=self.get(field+'_digest')):frappe.throw('助手请求证据摘要不一致。')
            if self.status=='Ready' and (not self.answer_json or not self.source_json or not self.completed_at):frappe.throw('完成回答须保留实际引用与完成证据。')
    def on_trash(self,*args,**kwargs):frappe.throw('康复助手记录和证据须保留，不可删除、作废或重命名。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
