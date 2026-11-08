"""Append-only operation identity; no clinical data copied into the receipt."""
import frappe
from frappe.model.document import Document
from rehab.followup_rules import operation
from rehab.followup_workspace_api import ACTIONS,request_key


class RehabFollowupCommand(Document):
    def validate(self):
        if (operation()!='command_create' or not self.is_new() or self.actor!=frappe.session.user
                or self.identity_key!=request_key(self.request_id) or self.name!=self.identity_key or self.action not in ACTIONS
                or self.target_doctype!=ACTIONS[self.action][1] or not self.target_name
                or not self.request_digest or not self.applied_version):
            frappe.throw('随访回执只能由原办理账号受控追加。',frappe.PermissionError)

    def before_insert(self):
        if operation()!='command_create' or self.actor!=frappe.session.user:
            frappe.throw('随访回执只能由原办理账号受控追加。',frappe.PermissionError)
    before_validate=before_insert

    def on_trash(self,*args,**kwargs):
        frappe.throw('随访原操作回执不能删除或改写。',frappe.PermissionError)
    before_cancel=on_trash
    before_rename=on_trash
