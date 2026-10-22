import frappe
from frappe.model.document import Document
from frappe.utils import cint, getdate
from rehab.state import CONTENT_FIELDS, PROTECTED_FIELDS, STATES, is_trusted_transition
from rehab.permissions import is_manager


class RehabOrder(Document):
    def before_insert(self):
        if self.requested_by and self.requested_by != frappe.session.user:
            frappe.throw("不能伪造医嘱开立人。", frappe.PermissionError)
        self.requested_by = frappe.session.user

    def validate(self):
        if self.docstatus != 0:
            frappe.throw("康复医嘱必须使用专属流程操作，不能直接提交或作废文档。")
        old = self.get_doc_before_save()
        if self.is_new():
            if self.status not in (None, "", "Draft"):
                frappe.throw("新医嘱必须从草稿开始。")
            for field in PROTECTED_FIELDS:
                if field not in ("status", "requested_by") and self.get(field):
                    frappe.throw("不能直接写入审核或签章字段。", frappe.PermissionError)
            self.status = "Draft"
        elif old and not is_trusted_transition():
            for field in PROTECTED_FIELDS:
                if str(self.get(field) or "") != str(old.get(field) or ""):
                    frappe.throw("状态、审核与签章信息只能通过受控流程更新。", frappe.PermissionError)
            if old.status == "Draft" and not is_manager() and old.requested_by != frappe.session.user:
                frappe.throw("只有开立人或康复管理员可以修改草稿内容。", frappe.PermissionError)
        if old and old.status != "Draft":
            for field in CONTENT_FIELDS:
                if str(self.get(field) or "") != str(old.get(field) or ""):
                    frappe.throw("已提交医嘱的临床内容不可修改，请撤销后重新开立。")
        if self.status not in STATES:
            frappe.throw("无效的医嘱状态。")
        if self.patient:
            self.patient_name = frappe.db.get_value("Patient", self.patient, "patient_name")
        if cint(self.sessions_planned) < 1 or cint(self.sessions_planned) > 10000:
            frappe.throw("计划治疗次数须为 1 至 10000 的整数。")
        if float(self.sessions_planned) != cint(self.sessions_planned):
            frappe.throw("计划治疗次数必须为整数。")
        if self.end_date and getdate(self.end_date) < getdate(self.start_date):
            frappe.throw("结束日期不能早于开始日期。")
        for doctype, name in (("Patient", self.patient), ("Company", self.company),
                              ("Therapy Type", self.therapy_type), ("Medical Department", self.clinical_department)):
            if name and not frappe.has_permission(doctype, "read", doc=frappe.get_doc(doctype, name)):
                frappe.throw("您无权使用医嘱关联的患者、机构或项目。", frappe.PermissionError)
        if self.therapy_type and frappe.db.get_value("Therapy Type", self.therapy_type, "disabled"):
            frappe.throw("不能使用已停用的治疗项目。")
        if self.clinical_reviewer:
            if not frappe.db.get_value("User", self.clinical_reviewer, "enabled"):
                frappe.throw("指定临床医生账号未启用。")
            if self.clinical_reviewer != "Administrator" and "Rehab Clinical Reviewer" not in frappe.get_roles(self.clinical_reviewer):
                frappe.throw("指定用户没有康复临床签收角色。")
        if self.assigned_therapist and self.assigned_therapist != "Administrator":
            if not frappe.db.get_value("User", self.assigned_therapist, "enabled") or "Rehab Therapist" not in frappe.get_roles(self.assigned_therapist):
                frappe.throw("指定治疗师须为启用的康复治疗师账号。")

    def on_trash(self):
        frappe.throw("康复医嘱保留审计记录，请使用撤销操作。")

    def before_discard(self):
        frappe.throw("康复医嘱不能直接丢弃，请使用需要填写原因的撤销操作。")

    def before_rename(self, old, new, merge=False):
        frappe.throw("康复医嘱编号用于签章与追溯，不允许重命名或合并。")

    def rename(self, *args, **kwargs):
        frappe.throw("康复医嘱不允许重命名或合并。", frappe.PermissionError)

