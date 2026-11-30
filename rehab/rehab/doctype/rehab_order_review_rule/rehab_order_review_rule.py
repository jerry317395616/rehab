import frappe
from frappe.model.document import Document

from rehab.order_review_policy import ORDER_KINDS


class RehabOrderReviewRule(Document):
    def validate(self):
        old = self.get_doc_before_save()
        if old and old.company != self.company:
            frappe.throw("规则所属机构不能更改，请在目标机构新增规则。")
        self._lock_company()
        if self.order_kind not in ("全部", *ORDER_KINDS.values()):
            frappe.throw("请选择有效的医嘱类型。")
        if (self.therapy_type or self.order_item) and self.order_kind != ORDER_KINDS["Treatment"]:
            frappe.throw("限定治疗项目或医嘱项目时，请选择康复医嘱。")
        if self.assessment_template and self.order_kind != ORDER_KINDS["Assessment"]:
            frappe.throw("限定评估量表时，请选择评估医嘱。")
        if self.enabled and self.issuing_user:
            from rehab.medical_staff import doctor_account

            if not doctor_account(self.issuing_user, self.company):
                frappe.throw("限定开立医师须选择本机构启用的医师账号。")
        if self.enabled and self.issuer_role:
            from frappe.permissions import AUTOMATIC_ROLES

            if self.issuer_role in AUTOMATIC_ROLES or frappe.db.get_value("Role", self.issuer_role, "disabled"):
                frappe.throw("请选择启用的、可分配给开立医师的角色。")

    def on_trash(self):
        self._lock_company()

    def _lock_company(self):
        if not frappe.has_permission("Company", "read", doc=self.company):
            frappe.throw("无权维护该机构的医嘱复核规则。", frappe.PermissionError)
        frappe.db.sql("select name from `tabCompany` where name=%s for update", (self.company,))
