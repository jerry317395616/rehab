"""Private PDF evidence for administration, checked against the parent on every read."""
import hashlib
import json
import uuid
import frappe
from rehab.admin_policy import RECORD,COMMAND,canonical,digest,controlled,_writing,identifier
from rehab.screening_api import atomic

@frappe.whitelist(methods=['POST'])
@atomic
def upload(module,name,expected_version,request_id):
    from rehab.admin_api import authority,project,save_doc,append_event,parsed
    actor=authority(module,True)
    try:identifier(name)
    except ValueError as error:frappe.throw(str(error))
    doc=frappe.get_doc(RECORD,name,for_update=True)
    if doc.module_code!=module:frappe.throw('附件与当前业务不一致。',frappe.PermissionError)
    authority(module,True,doc.company)
    if doc.status not in {'Draft','Returned','In Progress','Pending Verification'}:frappe.throw('当前版本不能新增实施附件。')
    if doc.status=='In Progress' and doc.assigned_to!=actor['user']:frappe.throw('仅实际责任人可提交实施材料。',frappe.PermissionError)
    try:uuid.UUID(str(request_id))
    except (ValueError,TypeError):frappe.throw('附件请求号无效。')
    uploaded=frappe.request.files.get('file')
    if not uploaded:frappe.throw('请先选择PDF文件。')
    content=uploaded.read(16*1024*1024+1);filename=str(uploaded.filename or '').replace('\\','/').split('/')[-1][:180]
    if len(content)>16*1024*1024 or not filename.lower().endswith('.pdf') or not content.startswith(b'%PDF-'):frappe.throw('请提交16MB以内的正式PDF证据文件。')
    frappe.db.sql('select name from tabUser where name=%s for update',(actor['user'],))
    key=digest([actor['user'],request_id]);fingerprint=digest([name,expected_version,filename,hashlib.sha256(content).hexdigest()])
    if frappe.db.exists(COMMAND,key):
        old=frappe.get_doc(COMMAND,key)
        if old.request_digest!=fingerprint:frappe.throw('同一附件请求号不能改换文件或版本。')
        return parsed(old.receipt_json)
    if str(doc.modified)!=expected_version:frappe.throw('记录已更新，请刷新后重新核对附件所属版本。')
    before=project(doc)
    with controlled():file=frappe.get_doc(dict(doctype='File',file_name=filename,is_private=1,attached_to_doctype=RECORD,attached_to_name=name,content=content)).insert(ignore_permissions=True)
    result=parsed(doc.result_json,{})
    result['attachments']=(result.get('attachments') or [])+[dict(name=file.name,file_name=file.file_name,sha256=hashlib.sha256(content).hexdigest(),data_digest=digest(parsed(doc.data_json,{})),uploaded_by=actor['user'],size=len(content))]
    doc.result_json=canonical(result);doc.revision=int(doc.revision or 0)+1;save_doc(doc)
    append_event(doc,'Evidence Uploaded',request_id,before,'提交私有PDF证据，文件内容与对象权限分别核对。')
    receipt=dict(success=True,status=doc.status,name=doc.name,version=str(doc.modified),request_id=request_id,message='附件已保存。',result=project(doc))
    save_doc(frappe.get_doc(dict(doctype=COMMAND,name=key,actor=actor['user'],request_id=request_id,request_digest=fingerprint,record=name,receipt_json=canonical(receipt))))
    return receipt

@frappe.whitelist(methods=['GET'])
def download(name,file):
    from rehab.admin_api import project,parsed
    try:identifier(name);identifier(file,'附件编号')
    except ValueError as error:frappe.throw(str(error))
    doc=frappe.get_doc(RECORD,name);project(doc)
    attachments=parsed(doc.result_json,{}).get('attachments') or []
    if file not in {a['name'] for a in attachments}:frappe.throw('此文件不属于所选管理记录。',frappe.PermissionError)
    attached=frappe.get_doc('File',file)
    if attached.attached_to_doctype!=RECORD or attached.attached_to_name!=name or not attached.is_private:frappe.throw('附件来源不一致。',frappe.PermissionError)
    content=attached.get_content()
    reference=next(a for a in attachments if a['name']==file)
    if hashlib.sha256(content).hexdigest()!=reference.get('sha256'):frappe.throw('附件完整性校验未通过，已阻止下载。')
    frappe.local.response.filename=attached.file_name
    frappe.local.response.filecontent=content
    frappe.local.response.type='download'
    frappe.local.response.display_content_as='attachment'

def has_pdf(doc):
    attachments=json.loads(doc.result_json or '{}').get('attachments') or []
    for row in attachments:
        if row.get('data_digest')!=digest(json.loads(doc.data_json or '{}')):continue
        if not frappe.db.exists('File',row['name']):continue
        file=frappe.get_doc('File',row['name'])
        if file.attached_to_doctype==RECORD and file.attached_to_name==doc.name and file.is_private and hashlib.sha256(file.get_content()).hexdigest()==row.get('sha256'):return True
    return False

class AdminFileMixin:
    def before_insert(self):
        if self.attached_to_doctype==RECORD and not _writing.get():frappe.throw('管理附件须通过当前对象的受控证据入口上传。',frappe.PermissionError)
        if self.file_url and not _writing.get():
            from urllib.parse import urlsplit,unquote
            from posixpath import normpath
            path=normpath(unquote(urlsplit(self.file_url).path))
            if path.startswith('/private/files/'):
                if frappe.db.exists('File',{'file_url':path,'attached_to_doctype':RECORD}):frappe.throw('管理证据不开放通用文件复制，请在原管理记录中按当前权限查看或下载。',frappe.PermissionError)
        return super().before_insert()
    def validate(self):
        old=self.get_doc_before_save()
        if self.attached_to_doctype==RECORD or (old and old.attached_to_doctype==RECORD):
            if not self.is_new() or not _writing.get():frappe.throw('管理证据附件仅通过受控入口登记，不能修改内容或改挂业务对象。',frappe.PermissionError)
        return super().validate()
    def on_trash(self):
        if self.attached_to_doctype==RECORD:frappe.throw('管理证据须持续保留，不支持删除。',frappe.PermissionError)
        return super().on_trash()

def file_permission(doc,ptype=None,user=None,permission_type=None,**kwargs):
    if doc.attached_to_doctype==RECORD:
        if frappe.session.user=='Guest':return False
        mode=ptype or permission_type or 'read'
        if mode!='read' or (user and user!=frappe.session.user):return False
        from rehab.admin_api import project
        try:project(frappe.get_doc(RECORD,doc.attached_to_name));return True
        except (frappe.PermissionError,frappe.DoesNotExistError):return False
    from rehab.discipline_media import file_permission as previous
    return previous(doc,ptype,user,permission_type=permission_type,**kwargs)

def file_query(user=None):
    from rehab.discipline_media import file_query as previous
    original=previous(user)
    rule="coalesce(`tabFile`.attached_to_doctype,'')!='Rehab Admin Record'"
    return rule+' and ('+original+')' if original else rule
