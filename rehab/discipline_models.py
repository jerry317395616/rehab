"""Retained authored revisions and operation history, through the controlled service."""
import json
import frappe
from frappe.model.document import Document
from rehab.discipline_rules import PROJECT,WORK,REVISION,ASSET,EVENT,OPERATION,project,work,revision,canonical,digest
from rehab.followup_models import same

class DisciplineDocument(Document):
    def allowed(self):
        if self.docstatus or OPERATION.get() not in ('create','project','work','revision','review','asset','event'):
            frappe.throw('学科运营资料须通过运营工作台办理。',frappe.PermissionError)
    before_insert=allowed
    before_validate=allowed

    def validate(self):
        self.allowed();old=self.get_doc_before_save();action=OPERATION.get()
        if self.doctype==ASSET and self.get('derived_video_edit'):
            from rehab.video_edit_sources import validate_generated_asset
            validate_generated_asset(self)
        if self.doctype==ASSET and self.get('derived_brand_design'):
            from rehab.brand_sources import validate_generated_asset
            validate_generated_asset(self)
        if self.doctype in (PROJECT,WORK,REVISION):
            fn={PROJECT:project,WORK:work,REVISION:revision}[self.doctype];v=fn(self.content_json)
            if self.content_json!=canonical(v) or self.content_digest!=digest(v):frappe.throw('运营正文摘要不一致。')
            keys={PROJECT:('company','title','starts_on','ends_on','native_project'),WORK:('title','kind','assigned_to','due_on','native_task'),REVISION:()}[self.doctype]
            if any(str(self.get(k) or '')!=str(v[k]) for k in keys):frappe.throw('运营检索字段与正文不一致。')
            if self.doctype==REVISION:
                if self.version_key!=digest([self.work,self.version]):frappe.throw('成果版本索引无效。')
                frozen=json.loads(self.source_json)
                if self.source_json!=canonical(frozen) or self.source_digest!=digest(frozen):frappe.throw('运营依据摘要不一致。')
                if self.status=='Approved' and (not self.reviewed_by or self.reviewed_by==self.created_by or not self.reviewed_at or not self.review_note):frappe.throw('成果须由另一名指定审核人确认。')
        if not old:
            if self.doctype!=EVENT and self.created_by!=frappe.session.user:frappe.throw('运营建立人无效。')
            return
        editable={PROJECT:{'title','starts_on','ends_on','native_project','content_json','content_digest','status','close_reason'},WORK:{'title','kind','assigned_to','due_on','native_task','content_json','content_digest','status','latest_revision','approved_revision','close_reason'},REVISION:{'status','reviewer','submitted_at','reviewed_by','reviewed_at','review_note','source_json','source_digest'},ASSET:{'status','file','storage_key','sha256','byte_size','mime_type','extension','media_kind','width','height','duration'},EVENT:set()}
        if self.doctype in (ASSET,EVENT) and (self.doctype==EVENT or old.status!='Uploading'):frappe.throw('运营素材和操作历史不能替换或改写。',frappe.PermissionError)
        same(self,old,editable[self.doctype])
        if self.doctype==REVISION:
            valid={'Draft':('In Review',),'In Review':('Returned','Approved'),'Approved':('Withdrawn','Superseded')}
            if action!='review' or self.status not in valid.get(old.status,()):frappe.throw('成果正文及版本不可改写，请建立新版本。')

    def on_trash(self,*args,**kwargs):frappe.throw('运营版本及证据须保留，请使用关闭或撤回。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
    rename=on_trash
