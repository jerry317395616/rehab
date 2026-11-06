"""Clinical output files are immutable and downloadable only through source rechecks."""
from posixpath import normpath
from urllib.parse import unquote,urlsplit
from contextlib import contextmanager
from contextvars import ContextVar
import frappe
from rehab.document_v10_models import _operation
RECORD='Rehab Document Workspace'
_read_file=ContextVar('rehab_document_v10_read_file',default=None)
_ingest_file=ContextVar('rehab_document_v10_ingest_file',default=None)

@contextmanager
def document_output_read(name):
    """Only the source-authorized downloader may open this one registered file."""
    name=name.name if hasattr(name,'name') else name
    if not isinstance(name,str) or not frappe.db.exists('File',{'name':name,'attached_to_doctype':RECORD}):
        frappe.throw('受控输出文件关联无效。',frappe.PermissionError)
    token=_read_file.set(name)
    try:yield
    finally:_read_file.reset(token)

def protected_reference(file_url=None,blob=None):
    path=normpath(unquote(urlsplit(file_url or '').path))
    if path.startswith('/private/files/'):
        if frappe.db.exists('File',{'file_url':path,'attached_to_doctype':RECORD}):return True
        # Storage v2 accepts any filename suffix for the same blob, including
        # signed native URLs; the protection belongs to the blob, not its label.
        from frappe.storage.url import parse_blob_url
        parsed=parse_blob_url(path)
        if parsed:blob=parsed[1]
    return bool(blob and frappe.db.exists('File',{'blob':blob,'attached_to_doctype':RECORD}))

def protected(doc):
    return bool(doc.attached_to_doctype==RECORD or
        doc.name and frappe.db.exists('File',{'name':doc.name,'attached_to_doctype':RECORD}) or
        protected_reference(doc.file_url,doc.get('blob')))

def read_guard(doc):
    if not protected(doc):return
    if _read_file.get() and _read_file.get()==doc.name:return
    if _ingest_file.get()==id(doc) and doc.is_new() and (not doc.name or not frappe.db.exists('File',doc.name)):return
    frappe.throw('诊疗输出须通过原业务的受控下载入口重新核验授权。',frappe.PermissionError)

class DocumentFileMixin:
    def get_content(self,*args,**kwargs):
        # Legacy save_file writes fresh bytes before File.insert; blob storage
        # supplies content directly. Permit ingestion of only this new object,
        # never an existing File, blob, or another output's physical locator.
        initial=bool(_operation.get() and self.attached_to_doctype==RECORD and self.is_new() and
            (not self.name or not frappe.db.exists('File',self.name)) and not self.get('blob') and
            not protected_reference(self.file_url) and
            (not self.file_url or not frappe.db.exists('File',{'file_url':self.file_url})))
        token=_ingest_file.set(id(self)) if initial else None
        try:
            read_guard(self)
            return super().get_content(*args,**kwargs)
        finally:
            if token is not None:_ingest_file.reset(token)
    def _read_content(self,*args,**kwargs):
        read_guard(self)
        return super()._read_content(*args,**kwargs)
    def _open_stored_bytes(self,*args,**kwargs):
        read_guard(self)
        return super()._open_stored_bytes(*args,**kwargs)
    def is_downloadable(self):
        return False if protected(self) else super().is_downloadable()
    def before_insert(self):
        if self.attached_to_doctype==RECORD and not _operation.get():frappe.throw('诊疗输出只能通过受控生成入口登记。',frappe.PermissionError)
        if self.attached_to_doctype!=RECORD and protected_reference(self.file_url,self.get('blob')):frappe.throw('诊疗输出禁止复制物理文件入口，请重新核验来源授权。',frappe.PermissionError)
        return super().before_insert()
    def validate(self):
        old=self.get_doc_before_save()
        if self.attached_to_doctype==RECORD or old and old.attached_to_doctype==RECORD:
            if not self.is_new() or not _operation.get() or not self.is_private:frappe.throw('诊疗输出须私有保存，不支持修改、公开或改挂对象。',frappe.PermissionError)
        elif protected_reference(self.file_url,self.get('blob')):frappe.throw('诊疗输出禁止改挂或复制物理文件入口。',frappe.PermissionError)
        return super().validate()
    def on_trash(self):
        if self.attached_to_doctype==RECORD:frappe.throw('诊疗输出及输出审计须保留。',frappe.PermissionError)
        return super().on_trash()

def permission(doc,*args,**kwargs):
    if doc.attached_to_doctype==RECORD:return False
    from rehab.treatment_v9_files import permission as file_permission
    return file_permission(doc,*args,**kwargs)

def query(user=None):
    from rehab.treatment_v9_files import query as file_query
    old=file_query(user);ours="coalesce(`tabFile`.attached_to_doctype,'')!='Rehab Document Workspace'"
    return ours+' and ('+old+')' if old else ours

def guard():
    request=getattr(frappe.local,'request',None)
    if request is None:return
    path=normpath(unquote(request.path))
    if path.startswith('/private/files/') and protected_reference(path):
        frappe.throw('诊疗输出须通过原业务的受控下载入口重新核验授权。',frappe.PermissionError)
