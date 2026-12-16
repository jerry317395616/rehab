from rehab.function_access import company_function, business_functions
import frappe
from frappe.model.document import Document
from frappe.utils import cint, getdate
from rehab.state import CONTENT_FIELDS, CONTENT_SCHEMAS, CURRENT_CONTENT_SCHEMA, PROTECTED_FIELDS, STATES, is_trusted_transition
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
            if self.get("content_schema") != old.get("content_schema"):
                frappe.throw("已提交医嘱的签署版本不能改写。")
            for field in CONTENT_FIELDS:
                if str(self.get(field) or "") != str(old.get(field) or ""):
                    frappe.throw("已提交医嘱的临床内容不可修改，请撤销后重新开立。")
        if self.is_new() or (old and old.status == "Draft"):
            # Only unsigned drafts can move to the new payload. Migrations never
            # backfill these fields or change historical signed digests.
            self.content_schema = CURRENT_CONTENT_SCHEMA
        if old and old.status=='Draft' and old.get('prescription_json') and self.get('prescription_json')==old.get('prescription_json') and any(self.get(key)!=old.get(key) for key in ('patient','company','therapy_type')):
            frappe.throw('更换患者、机构或治疗项目后须重新核对结构化规则与临床风险。')
        if self.get("content_schema") not in (None, "", *CONTENT_SCHEMAS):
            frappe.throw("医嘱签署内容版本无效。")
        if self.content_schema==CURRENT_CONTENT_SCHEMA and self.get('prescription_json') and (self.is_new() or (old and old.status=='Draft')):
            from rehab.prescription_rules import canonical,safety_error,normalize
            try:
                value=normalize(self.prescription_json)
                from rehab.treatment_execution_role import freeze, project_role
                freeze(value, project_role(self.therapy_type))
                from frappe.utils import now_datetime
                error=safety_error(value,now_datetime())
                if error and value['risk']['disposition']!='Do Not Treat':frappe.throw(error)
                from frappe.utils import get_datetime
                if get_datetime(value['risk']['assessed_at'])>now_datetime():frappe.throw('风险核对时间不能晚于当前时间。')
                self.prescription_json=canonical(value)
            except ValueError as error:frappe.throw(str(error))
        if self.get("order_term") not in (None, "", "Long Term", "Temporary"):
            frappe.throw("医嘱期限分类无效。")
        if self.get('patient_encounter') and self.get('inpatient_record'):
            frappe.throw('一次医嘱只能关联一次住院或一次门诊接诊。')
        if self.get('patient_encounter') and (self.is_new() or (old and old.status == 'Draft')):
            from rehab.order_encounter import validate_binding
            validate_binding(self.patient,self.company,self.care_setting,self.patient_encounter)
        if self.get("inpatient_record") and (self.is_new() or (old and old.status == "Draft")):
            if self.care_setting not in ("Inpatient", "Bedside"):
                frappe.throw("门诊医嘱不能关联住院记录。")
            admission = frappe.get_doc("Inpatient Record", self.inpatient_record)
            admission.check_permission("read")
            if admission.patient != self.patient or admission.company != self.company or admission.docstatus == 2:
                frappe.throw("住院关联须与医嘱患者和机构一致，且未作废。")
            if admission.status not in ("Admitted", "Discharge Scheduled"):
                frappe.throw("新开立的住院医嘱须关联当前在院记录。")
            if frappe.db.get_value("Patient", self.patient, "inpatient_record") != admission.name:
                frappe.throw("住院记录不是该患者当前在院记录，请核对后重新选择。")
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
        if self.therapy_type and (self.is_new() or old and old.status == "Draft" and (
            self.therapy_type != old.therapy_type or self.status not in ("Draft", "Cancelled")
        )):
            from rehab.project_availability import require_active
            require_active([self.therapy_type], lock=True)
        if self.clinical_reviewer:
            if not frappe.db.get_value("User", self.clinical_reviewer, "enabled"):
                frappe.throw("指定临床医生账号未启用。")
            if self.clinical_reviewer not in ("Administrator", self.requested_by) and ("Rehab Clinical Reviewer" not in business_functions(self.clinical_reviewer) and not company_function("Rehab Clinical Reviewer",self.company,self.clinical_reviewer)):
                frappe.throw("指定医生尚未获得临床复核授权。")
        if self.assigned_therapist and self.assigned_therapist != "Administrator":
            if not frappe.db.get_value("User", self.assigned_therapist, "enabled") or "Rehab Therapist" not in frappe.get_roles(self.assigned_therapist):
                frappe.throw("指定治疗师须为启用的康复治疗师账号。")
        if self.assigned_therapist and (self.is_new() or old and old.status == "Draft" and self.status != "Cancelled"):
            from rehab.staff_project_scope import assert_allowed
            from rehab.treatment_execution_role import require
            assert_allowed(self.assigned_therapist, self.company, self.therapy_type, lock=True)
            require(self, self.assigned_therapist)

    def on_trash(self):
        frappe.throw("康复医嘱保留审计记录，请使用撤销操作。")

    def before_discard(self):
        frappe.throw("康复医嘱不能直接丢弃，请使用需要填写原因的撤销操作。")

    def before_rename(self, old, new, merge=False):
        frappe.throw("康复医嘱编号用于签章与追溯，不允许重命名或合并。")

    def rename(self, *args, **kwargs):
        frappe.throw("康复医嘱不允许重命名或合并。", frappe.PermissionError)

