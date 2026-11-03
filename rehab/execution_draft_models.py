import frappe
from rehab.execution_models import Preserved
from rehab.execution_rules import action
from rehab.execution_draft_rules import content
from rehab.onsite_rules import canonical,digest


class ExecutionDraft(Preserved):
    def validate(self):
        if not self.is_new() or self.docstatus or action()!='draft-event' or self.actor!=frappe.session.user:
            frappe.throw('结束登记草稿只能由原执行人追加版本，不能覆盖或删除。',frappe.PermissionError)
        if self.status not in ('Saved','Prepared','Discarded','Consumed') or self.form_kind not in ('End','Interrupt') or not self.revision or self.revision<1:
            frappe.throw('草稿版本或状态无效。')
        try:raw=content(self.content_json)
        except ValueError as error:frappe.throw(str(error))
        if canonical(raw)!=self.content_json or digest(raw)!=self.content_digest:frappe.throw('草稿内容摘要不一致。')
