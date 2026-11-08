"""Published bank versions and their audit events cannot be rewritten."""
import frappe
from frappe.model.document import Document
from rehab.followup_models import same
from rehab.followup_rules import operation
from rehab.followup_bank_permissions import EVENT


def deny():frappe.throw('随访题库及问卷须通过受控题库工作台办理。', frappe.PermissionError)


class FollowupBankDocument(Document):
    def before_insert(self):
        if operation() not in ('bank_create', 'bank_event'):deny()

    def before_validate(self):
        if operation() not in ('bank_create', 'bank_save', 'bank_publish', 'bank_retire', 'bank_event'):deny()

    def validate(self):
        from rehab import followup_bank_api as B
        if self.docstatus:deny()
        old = self.get_doc_before_save();action = operation()
        if self.doctype == EVENT:
            if action != 'bank_event' or old or self.actor != frappe.session.user:deny()
            B.validate_event(self)
            return
        if not old:
            if action != 'bank_create' or self.status != 'Draft' or self.created_by != frappe.session.user:deny()
        else:
            if old.status == 'Retired':deny()
            if action == 'bank_save':
                if old.status != 'Draft' or self.status != 'Draft' or not B.editable(old):deny()
                mutable = {'title', 'kind', 'diagnoses', 'definition_json', 'items', 'content_digest', 'reference'}
            elif action == 'bank_publish':
                if old.status != 'Draft' or self.status != 'Published' or not B.can_publish():deny()
                mutable = {'status', 'published_by', 'published_at', 'review_note'}
            elif action == 'bank_retire':
                if self.status != 'Retired' or not B.changeable(old):deny()
                mutable = {'status', 'retired_by', 'retired_at', 'retirement_reason'}
            else:deny()
            # Native child timestamps change on a parent save; compare their
            # business payload rather than Python document representations.
            same(self, old, mutable | {'diagnoses', 'items'})
            if action in ('bank_publish', 'bank_retire') and B.body(self) != B.body(old):deny()
        B.validate_document(self)
        if self.status == 'Published' and (self.published_by != frappe.session.user and action == 'bank_publish' or not self.published_at or not self.review_note):deny()
        if self.status == 'Retired' and (self.retired_by != frappe.session.user or not self.retired_at or not self.retirement_reason):deny()

    def on_trash(self):
        from rehab import followup_bank_api as B
        if self.doctype == EVENT or operation() != 'bank_delete' or self.status != 'Draft' or not B.editable(self):deny()

    def before_rename(self, *args, **kwargs):deny()
    before_cancel = before_rename
    before_discard = before_rename


class FollowupBankChild(Document):
    def validate(self):
        from rehab.followup_bank_permissions import DISEASE, ITEM, QUESTION, QUESTIONNAIRE
        valid = (self.doctype == DISEASE and self.parenttype in (QUESTION, QUESTIONNAIRE, EVENT) and self.parentfield == 'diagnoses'
                 or self.doctype == ITEM and self.parenttype == QUESTIONNAIRE and self.parentfield == 'items')
        if not valid or operation() not in ('bank_create', 'bank_save', 'bank_publish', 'bank_retire', 'bank_event'):deny()

    before_insert = validate
    before_validate = validate

    def on_trash(self):
        if operation() != 'bank_delete':deny()

    def before_rename(self, *args, **kwargs):deny()
    before_cancel = before_rename
    before_discard = before_rename
