import frappe
from frappe.model.document import Document

from rehab.assessment_rules import (ACTIVE_STATES, ALGORITHM, current_operation,
    digest, snapshot_from_task)

IMMUTABLE_FIELDS = ("patient", "patient_name", "company", "department", "care_setting",
    "assessment_template", "stage", "due_date", "assigned_to", "assigned_role", "assigned_by",
    "remarks", "template_name_snapshot", "template_description", "template_digest", "score_algorithm", "scale_min", "scale_max",
    "request_key", "request_payload_digest", "assignment_index", "assignment_key",
    "inpatient_record", "patient_encounter", "context_schema", "scoring_profile_json", "rule_context_json")


class RehabAssessmentTask(Document):
    def before_insert(self):
        if current_operation() != "assign":
            frappe.throw("评估任务只能通过康复评估工作台派工。", frappe.PermissionError)

    def before_validate(self):
        if current_operation() not in ("assign", "save", "submit", "cancel", "receive_workbench_transfer"):
            frappe.throw("评估任务只能通过康复评估工作台操作。", frappe.PermissionError)

    def validate(self):
        operation = current_operation()
        if operation not in ("assign", "save", "submit", "cancel", "receive_workbench_transfer"):
            frappe.throw("评估任务只能通过康复评估工作台操作。", frappe.PermissionError)
        old = self.get_doc_before_save()
        if self.is_new():
            if operation != "assign" or self.docstatus != 0 or self.status != "Assigned":
                frappe.throw("新评估任务必须通过派工创建。", frappe.PermissionError)
            if self.assigned_by != frappe.session.user:
                frappe.throw("派工人不能伪造。", frappe.PermissionError)
        else:
            if not old or old.docstatus != 0 or old.status not in ACTIVE_STATES:
                frappe.throw("已关闭或已提交的评估不可修改。", frappe.PermissionError)
            for field in IMMUTABLE_FIELDS:
                if operation == "receive_workbench_transfer" and field == "assigned_to":
                    continue
                if str(old.get(field) or "") != str(self.get(field) or ""):
                    frappe.throw("派工信息和量表快照不可修改。", frappe.PermissionError)
            if operation in ("save", "submit"):
                if self.assigned_to != frappe.session.user:
                    frappe.throw("只有指定执行人可以填写和提交评估。", frappe.PermissionError)
                expected = "Completed" if operation == "submit" else "In Progress"
                if self.status != expected or self.docstatus != (1 if operation == "submit" else 0):
                    frappe.throw("评估任务状态无效。")
            elif operation == "receive_workbench_transfer":
                if self.assigned_to != frappe.session.user or old.assigned_to == self.assigned_to:
                    frappe.throw("只能由指定接收人确认评估交接。", frappe.PermissionError)
                for field in ("status", "docstatus", "conclusion", "recommendations", "total_score",
                              "submitted_by", "submitted_at", "assessed_at", "signature_status", "rule_result_json"):
                    if old.get(field) != self.get(field):
                        frappe.throw("交接不能改写评估结果。", frappe.PermissionError)
                if [r.as_dict(no_nulls=True) for r in old.responses] != [r.as_dict(no_nulls=True) for r in self.responses]:
                    # Child-row save timestamps are bookkeeping; compare clinical values only.
                    fields = ("idx", "parameter", "description", "minimum_score", "maximum_score",
                              "answered", "score", "allowed_scores_json")
                    if [tuple(r.get(k) for k in fields) for r in old.responses] != [
                        tuple(r.get(k) for k in fields) for r in self.responses
                    ]:
                        frappe.throw("交接不能改写评估评分。", frappe.PermissionError)
            elif operation == "cancel":
                if self.status != "Cancelled" or self.docstatus != 0 or not self.cancel_reason:
                    frappe.throw("取消任务必须填写原因。")
                for field in ("conclusion", "recommendations", "total_score", "submitted_by", "submitted_at", "assessed_at", "rule_result_json"):
                    if str(self.get(field) or "") != str(old.get(field) or ""):
                        frappe.throw("取消任务不能改写评估内容。")
                before = [(r.idx, r.answered, r.score) for r in old.responses]
                after = [(r.idx, r.answered, r.score) for r in self.responses]
                if before != after:
                    frappe.throw("取消任务不能改写评分。")
            else:
                frappe.throw("评估任务操作无效。", frappe.PermissionError)
        from rehab.assessment_context import validate_document
        validate_document(self, operation)
        snapshot = snapshot_from_task(self)
        from rehab.assessment_profile_rules import ALGORITHM as OPTIONS,frozen_snapshot
        if self.score_algorithm not in (ALGORITHM,OPTIONS) or digest(snapshot) != self.template_digest:
            frappe.throw("评估量表快照校验失败。")
        if self.score_algorithm==OPTIONS:
            try:frozen_snapshot(snapshot)
            except ValueError as error:frappe.throw(str(error))
        if self.signature_status != "Not Connected" or self.signature_verified:
            frappe.throw("CA 接口尚未接通，不能标记签章已验证。", frappe.PermissionError)
        responses = [{"idx": row.idx, "answered": row.answered,
                      "score": row.score if row.answered else None} for row in self.responses]
        try:
            from rehab.assessment_runtime import checked_result
            _, total, _ = checked_result(self, responses, complete=operation == "submit", snapshot=snapshot)
        except ValueError as error:
            frappe.throw(str(error))
        if total != self.total_score:
            frappe.throw("评估总分校验失败。")
        if operation == "submit":
            if not (self.conclusion or "").strip() or self.submitted_by != frappe.session.user or not self.submitted_at:
                frappe.throw("提交评估需要填写结论，并由指定执行人确认。")
        elif self.submitted_by or self.submitted_at:
            frappe.throw("未提交评估不能存在提交确认记录。")

    def before_update_after_submit(self):
        frappe.throw("已提交评估已冻结，不能更改。", frappe.PermissionError)

    def before_cancel(self):
        frappe.throw("已提交评估不能直接作废；待完成任务请使用有原因的取消操作。", frappe.PermissionError)

    def on_trash(self):
        frappe.throw("评估任务需要保留追溯记录，不能删除。", frappe.PermissionError)

    def before_discard(self):
        frappe.throw("评估任务不能丢弃，请使用取消操作。", frappe.PermissionError)

    def before_rename(self, old, new, merge=False):
        frappe.throw("评估编号用于追溯，不能重命名或合并。", frappe.PermissionError)

    def rename(self, *args, **kwargs):
        frappe.throw("评估编号用于追溯，不能重命名或合并。", frappe.PermissionError)
