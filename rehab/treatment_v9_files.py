"""Clinical output files are immutable and downloadable only through source rechecks."""
from posixpath import normpath
from urllib.parse import unquote,urlsplit
import frappe
from rehab.treatment_v9_models import _operation
RECORD='Rehab Treatment Workspace'

class TreatmentFileMixin:
    def before_insert(self):
        if self.attached_to_doctype==RECORD and not _operation.get():frappe.throw('诊疗输出只能通过受控生成入口登记。',frappe.PermissionError)
        if self.file_url and not _operation.get():
            path=normpath(unquote(urlsplit(self.file_url).path))
            if path.startswith('/private/files/') and frappe.db.exists('File',{'file_url':path,'attached_to_doctype':RECORD}):frappe.throw('诊疗输出禁止复制物理文件入口，请重新核验来源授权。',frappe.PermissionError)
        return super().before_insert()
    def validate(self):
        old=self.get_doc_before_save()
        if self.attached_to_doctype==RECORD or old and old.attached_to_doctype==RECORD:
            if not self.is_new() or not _operation.get() or not self.is_private:frappe.throw('诊疗输出须私有保存，不支持修改、公开或改挂对象。',frappe.PermissionError)
        return super().validate()
    def on_trash(self):
        if self.attached_to_doctype==RECORD:frappe.throw('诊疗输出及输出审计须保留。',frappe.PermissionError)
        return super().on_trash()

def permission(doc,*args,**kwargs):
    if doc.attached_to_doctype==RECORD:return False
    from rehab.clinical_v8_files import permission as file_permission
    return file_permission(doc,*args,**kwargs)

def query(user=None):
    from rehab.clinical_v8_files import query as file_query
    old=file_query(user);ours="coalesce(`tabFile`.attached_to_doctype,'')!='Rehab Treatment Workspace'"
    return ours+' and ('+old+')' if old else ours

def guard():
    request=getattr(frappe.local,'request',None)
    if request is None:return
    path=normpath(unquote(request.path))
    if path.startswith('/private/files/') and frappe.db.exists('File',{'file_url':path,'attached_to_doctype':RECORD}):
        frappe.throw('诊疗输出须通过原业务的受控下载入口重新核验授权。',frappe.PermissionError)
