"""Clinical catalog and template governance without seeding unreviewed content."""
import re
import uuid
import frappe
from frappe.model.document import Document
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.care_rules import build_schema, operation
from rehab.permissions import is_manager


def deny_changes():
    frappe.throw("临床配置及记录须保留追溯，不能删除、丢弃或重命名。", frappe.PermissionError)


class RetainedDocument(Document):
    def on_trash(self):deny_changes()
    def before_discard(self):deny_changes()
    def before_rename(self,*args,**kwargs):deny_changes()
    def rename(self,*args,**kwargs):deny_changes()


def check_company(doc):
    if not _visible_link("Company", doc.company):
        frappe.throw("无权使用所选机构。", frappe.PermissionError)


class CategoryDocument(RetainedDocument):
    def validate(self):
        if not is_manager():frappe.throw("仅康复管理者可维护中医分类。",frappe.PermissionError)
        check_company(self)
        self.category_code=(self.category_code or "").strip().upper()
        if not re.fullmatch(r"[A-Z0-9_-]{2,40}",self.category_code):frappe.throw("分类编码须为 2 至 40 位字母、数字或下划线。")
        expected=digest([self.company,self.category_code])
        old=self.get_doc_before_save()
        if old and old.category_key!=expected:frappe.throw("已有分类的机构和编码不能改写。")
        self.category_key=expected


class AcupointDocument(RetainedDocument):
    def validate(self):
        action=operation()
        if not is_manager() and action!="dictionary_review":
            frappe.throw("仅康复管理者可维护字典，临床审核请使用核验操作。",frappe.PermissionError)
        check_company(self)
        self.standard_code=(self.standard_code or "").strip().upper()
        if not re.fullmatch(r"[A-Z0-9_.:-]{1,40}",self.standard_code):frappe.throw("请填写有效的标准或院内扩展编码。")
        expected=digest([self.company,self.entry_kind,self.standard_code])
        old=self.get_doc_before_save()
        if old and old.entry_key!=expected:frappe.throw("词条机构、类型和编码不能改写，请新建词条。")
        archive_fields=("archived_at","archived_by","archive_note")
        if old and old.archived_at:
            frappe.throw("已删除词条保留供追溯，不能再修改。",frappe.PermissionError)
        if action=="dictionary_archive":
            if not old or old.enabled or self.enabled or not self.archived_at or self.archived_by!=frappe.session.user or not self.archive_note:
                frappe.throw("仅未启用词条可办理删除。")
        elif any((self.get(key) or None)!=((old.get(key) or None) if old else None) for key in archive_fields):
            frappe.throw("请使用穴位字典的删除操作。",frappe.PermissionError)
        if self.entry_kind not in ("Meridian","Body","Ear"):frappe.throw("字典词条类型无效。")
        if self.meridian:
            parent=frappe.get_doc("Rehab Acupoint",self.meridian,for_update=True)
            parent.check_permission("read")
            if parent.entry_kind!="Meridian" or parent.company!=self.company or self.entry_kind=="Meridian" or parent.archived_at:
                frappe.throw("所属经络须为同机构的经络词条。")
        if action!="dictionary_review":
            if old and old.enabled:frappe.throw("已核验词条不可改写，请先停用，再修改并重新核验。")
            if self.enabled or self.reviewed_by or self.reviewed_at:frappe.throw("词条启用状态只能通过临床核验操作设置。")
            if old and self.review_note!=old.review_note:frappe.throw("核验说明不能直接改写。")
        self.entry_key=expected


class TemplateDocument(RetainedDocument):
    def before_insert(self):
        if not is_manager():frappe.throw("仅康复管理者可新建临床表单。",frappe.PermissionError)
        if operation()!="template_clone":
            self.family_key=uuid.uuid4().hex;self.revision=1;self.previous_template=None
        self.version_key=digest([self.family_key,self.revision])
        self.status="Draft";self.schema_json=None;self.schema_digest=None
        self.reviewed_by=None;self.reviewed_at=None;self.review_note=None

    def validate(self):
        check_company(self)
        old=self.get_doc_before_save()
        controlled=operation() in ("template_publish","template_status")
        if not controlled and not is_manager():frappe.throw("仅康复管理者可编辑表单草稿。",frappe.PermissionError)
        if old:
            for key in ("family_key","revision","previous_template","version_key"):
                if self.get(key)!=old.get(key):frappe.throw("表单版本身份不能改写。")
            if old.status!="Draft" or operation()=="template_status":
                for key in ("template_title","company","kind","therapy_type","category","clinical_reference","schema_json","schema_digest"):
                    if self.get(key)!=old.get(key):frappe.throw("已发布表单内容已冻结，请复制为新版本。")
                if [r.as_dict(no_nulls=False) for r in self.form_fields]!=[r.as_dict(no_nulls=False) for r in old.form_fields]:
                    # Child modified timestamps are not clinical definitions.
                    keys=("field_key","field_label","value_type","is_required","unit","use_bounds","minimum_value","maximum_value","choices")
                    if [[r.get(k) for k in keys] for r in self.form_fields]!=[[r.get(k) for k in keys] for r in old.form_fields]:
                        frappe.throw("已发布表单字段已冻结。")
            if not controlled:
                for key in ("status","schema_json","schema_digest","reviewed_by","reviewed_at","review_note"):
                    if self.get(key)!=old.get(key):frappe.throw("请使用临床审核或停用操作变更发布状态。")
        if self.docstatus:frappe.throw("表单状态请通过发布或停用操作管理。")
        if not _visible_link("Therapy Type",self.therapy_type):frappe.throw("无权使用该治疗项目。",frappe.PermissionError)
        if self.kind=="TCM":
            if not self.category:frappe.throw("中医治疗表单必须绑定中医分类。")
            category=frappe.get_doc("Rehab TCM Category",self.category);category.check_permission("read")
            if category.company!=self.company or not category.enabled and operation()!="template_status":
                frappe.throw("请选择同机构启用的中医分类。")
        used={row.field_key for row in self.form_fields if row.field_key}
        counter=1
        for row in self.form_fields:
            if not row.field_key:
                while f"f{counter:03d}" in used:counter+=1
                row.field_key=f"f{counter:03d}";used.add(row.field_key)
        try:build_schema(self.as_dict())
        except ValueError as error:frappe.throw(str(error))


class ClinicalField(Document):
    def validate(self):
        frappe.throw("请在所属临床表单内维护字段，不能单独改写字段行。",frappe.PermissionError)
    def on_trash(self):deny_changes()
    def before_rename(self,*args,**kwargs):deny_changes()
    def rename(self,*args,**kwargs):deny_changes()
    def before_discard(self):deny_changes()
