"""Only dedicated workflow may create or transition these retained records."""
import json
import frappe
from frappe.model.document import Document
from rehab.followup_models import same
from rehab.case_note_rules import NOTE,EVENT,OPERATION,canonical,digest,parse,validate_kind

class CaseNoteDocument(Document):
    def allowed(self):
        valid={NOTE:('create','edit','archive'),EVENT:('event',)}
        if self.docstatus or OPERATION.get() not in valid.get(self.doctype,()):
            frappe.throw('病例记录须通过专用患者工作台操作。',frappe.PermissionError)
    before_insert=allowed
    before_validate=allowed
    def validate(self):
        self.allowed();old=self.get_doc_before_save();action=OPERATION.get()
        if self.doctype==EVENT:
            if old or self.actor!=frappe.session.user or self.snapshot_digest!=digest(json.loads(self.snapshot_json)):
                frappe.throw('病例记录事件无效。',frappe.PermissionError)
            return
        payload=parse(self.payload_json)
        if self.payload_json!=canonical(payload) or self.payload_digest!=digest(payload):frappe.throw('病例记录内容摘要不一致。')
        validate_kind(self.kind,payload,self.status in ('Posted','Archived'))
        if not old:
            if action!='create' or self.author!=frappe.session.user or self.revision!=1 or self.status!=('Posted' if self.kind=='Discussion' else 'Draft'):
                frappe.throw('病例记录初始状态无效。',frappe.PermissionError)
            return
        if old.author!=frappe.session.user or old.kind!='Summary' or old.status!='Draft' or action not in ('edit','archive'):
            frappe.throw('已发布沟通和已归档小结不可改写。',frappe.PermissionError)
        allowed={'payload_json','payload_digest','revision'} if action=='edit' else {'status','revision','completed_at'}
        same(self,old,allowed)
        if self.revision!=old.revision+1 or (action=='edit' and self.status!='Draft') or (action=='archive' and (self.status!='Archived' or not self.completed_at)):
            frappe.throw('小结版本或状态无效。')
    def on_trash(self,*args,**kwargs):frappe.throw('病例记录及其历史须保留，不可删除或更名。',frappe.PermissionError)
    before_rename=on_trash
    before_discard=on_trash
    before_cancel=on_trash
