import json
import frappe
from frappe.utils import get_datetime, sanitize_html
from rehab.assessment_rules import digest
from rehab.care_masters import RetainedDocument
from rehab.care_rules import normalize_answers, operation, record_digest


class RehabClinicalRecord(RetainedDocument):
    def before_insert(self):
        if operation()!="record_create":frappe.throw("临床执行记录只能从治疗或护理工作台创建。",frappe.PermissionError)

    def before_validate(self):
        if operation() not in ("record_create","record_save","record_submit","record_cancel"):
            frappe.throw("请通过临床执行工作台填写记录。",frappe.PermissionError)
        for field in ("outcome","adverse_notes"):
            if self.get(field):self.set(field,sanitize_html(self.get(field)))
        for field in ("actual_start","actual_end"):
            if self.get(field):self.set(field,get_datetime(self.get(field)))

    def validate(self):
        action=operation();old=self.get_doc_before_save()
        if action not in ("record_create","record_save","record_submit","record_cancel"):frappe.throw("临床记录操作无效。",frappe.PermissionError)
        if self.is_new():
            if action!="record_create" or self.status!="Draft" or self.docstatus or self.recorded_by!=frappe.session.user:
                frappe.throw("新记录须由指定执行人创建草稿。",frappe.PermissionError)
        else:
            if not old or old.docstatus or old.status!="Draft":frappe.throw("已归档或取消的执行记录不能改写。",frappe.PermissionError)
            for key in ("treatment_task","nursing_task","rehab_order","patient","patient_name","company","department","care_setting",
                        "therapy_type","kind","template","recorded_by","schema_snapshot","template_digest","signature_status",
                        "care_course","course_session_index","record_schema"):
                if str(self.get(key) or "")!=str(old.get(key) or ""):frappe.throw("临床记录身份与表单快照不能改写。",frappe.PermissionError)
            if action in ("record_save","record_submit") and self.recorded_by!=frappe.session.user:frappe.throw("仅指定执行人可填写或提交。",frappe.PermissionError)
            expected={"record_save":("Draft",0),"record_submit":("Submitted",1),"record_cancel":("Cancelled",0)}.get(action)
            if expected!=(self.status,self.docstatus):frappe.throw("临床记录状态无效。")
            if action=="record_cancel":
                if not self.cancel_reason or self.cancelled_by!=frappe.session.user:frappe.throw("取消草稿须记录原因及操作人。")
                for key in ("answers_json","point_snapshots","outcome","adverse_event","adverse_notes","actual_start","actual_end"):
                    if str(self.get(key) or "")!=str(old.get(key) or ""):frappe.throw("取消不能改写已录入内容。")
        if self.signature_status!="Not Connected":frappe.throw("记录多方签章接口未接通，不能伪造签章状态。",frappe.PermissionError)
        if self.get('record_schema') not in (None,'','clinical-record-v2'):frappe.throw('执行记录内容版本无效。')
        if self.is_new() and self.get('record_schema')!='clinical-record-v2':frappe.throw('新执行记录须使用当前内容版本。')
        if self.get('record_schema') and self.kind=='TCM' and (not self.get('care_course') or not self.get('course_session_index')):
            frappe.throw('新中医执行记录须绑定已确认的疗程位置。')
        schema=json.loads(self.schema_snapshot or "{}")
        if digest(schema)!=self.template_digest:frappe.throw("临床表单快照校验失败。")
        try:normalized=normalize_answers(schema,json.loads(self.answers_json or "{}"),complete=action=="record_submit")
        except ValueError as error:frappe.throw(str(error))
        if normalized!=json.loads(self.answers_json or "{}"):frappe.throw("专项记录未按表单结构规范保存。")
        if action=="record_submit":
            if not (self.outcome or "").strip() or self.adverse_event not in ("No","Yes") or (self.adverse_event=="Yes" and not self.adverse_notes):
                frappe.throw("提交前须填写执行结论并核对不良事件。")
            if not self.submitted_at or not self.actual_start or not self.actual_end or self.actual_end<=self.actual_start:
                frappe.throw("提交执行记录须填写实际时间。")
            if self.content_digest!=record_digest(self):frappe.throw("归档临床内容摘要校验失败。")

    def before_update_after_submit(self):frappe.throw("已提交临床记录已冻结，不能改写。",frappe.PermissionError)
    def before_cancel(self):frappe.throw("已归档临床记录不能直接作废。",frappe.PermissionError)
