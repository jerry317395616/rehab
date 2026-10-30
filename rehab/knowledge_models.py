"""Published content, rights declarations and media identity are immutable."""
import json
import frappe
from frappe.model.document import Document
from rehab.assessment_rules import digest
from rehab.followup_models import same
from rehab.knowledge_rules import ARTICLE, MEDIA, EVENT, operation, canonical, normalize, media_names, plain


class KnowledgeDocument(Document):
    def before_insert(self):
        self.allowed()

    def before_validate(self):
        self.allowed()

    def allowed(self):
        actions={ARTICLE:('create','edit','assign_editor','request_review','return','publish','supersede','withdraw','discard'), MEDIA:('upload','ready'), EVENT:('event',)}
        if self.docstatus or operation() not in actions.get(self.doctype,()):
            frappe.throw('知识资料须通过知识库工作台编辑、审核和发布。',frappe.PermissionError)

    def validate(self):
        self.allowed();old=self.get_doc_before_save();action=operation()
        if self.doctype==ARTICLE:
            value=normalize(self.content_json)
            if self.content_json!=canonical(value) or self.content_digest!=digest(value) or self.search_text!=plain(value):
                frappe.throw('知识内容摘要不一致。')
            for key in ('title','audience','category','impairment','public_access','review_due_on'):
                if (bool(self.get(key))!=value[key] if key=='public_access' else str(self.get(key) or '')!=str(value[key] or '')):
                    frappe.throw('知识检索字段与正文不一致。')
            if sorted(r.media for r in self.media)!=media_names(value) or self.version_key!=digest([self.family,self.version]):
                frappe.throw('知识版本或素材索引不一致。')
            if not old:
                if action!='create' or self.status!='Draft' or self.created_by!=frappe.session.user:
                    frappe.throw('知识建立操作无效。')
            else:
                fields={'draft_editor'} if action=='assign_editor' else {'content_json','content_digest','search_text','title','audience','category','impairment','public_access','review_due_on','media','last_edited_by','last_edited_at'} if action=='edit' else {
                    'status','reviewer','submitted_at','reviewed_by','reviewed_at','review_note','published_at','withdrawn_by','withdrawn_at','withdraw_reason','active_key'}
                same(self,old,fields)
                expected={'edit':'Draft','assign_editor':'Draft','request_review':'Draft','return':'In Review','publish':'In Review','supersede':'Published','withdraw':'Published','discard':'Draft'}
                if old.status!=expected.get(action):
                    frappe.throw('知识状态已变化，请刷新。')
            if self.status=='Published' and (not self.reviewed_by or self.reviewed_by in (self.created_by,self.last_edited_by,self.draft_editor) or not self.reviewed_at or not self.review_note or not self.published_at):
                frappe.throw('发布须有不同于作者的临床审核人及完整审核记录。')
            if (self.active_key or None)!=(digest([self.company,self.family]) if self.status=='Published' else None):
                frappe.throw('当前发布版本唯一键无效。')
        elif self.doctype==MEDIA:
            if self.contains_patient_information!='No':frappe.throw('知识库素材须经过核对，不包含可识别患者资料。')
            if old:
                if old.status!='Uploading' or action!='ready':
                    frappe.throw('已上传素材不能替换或改写。',frappe.PermissionError)
                same(self,old,{'file','storage_key','sha256','byte_size','mime_type','extension','media_kind','width','height','duration','status'})
            elif action!='upload' or self.status!='Uploading' or self.created_by!=frappe.session.user:
                frappe.throw('素材建立操作无效。')
            if self.status=='Ready' and (not self.file or not self.storage_key or not self.sha256 or not self.byte_size):
                frappe.throw('素材尚未保存完整。')
        elif old or self.actor!=frappe.session.user:
            frappe.throw('知识操作历史只能追加。',frappe.PermissionError)

    def on_trash(self,*args,**kwargs):
        frappe.throw('知识资料和审核记录须保留，请使用弃用或撤回操作。',frappe.PermissionError)

    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash

    def rename(self,*args,**kwargs):
        self.on_trash()
