"""Dedicated-site regression for native owner/Admin file and blob bypasses."""
import io,json,zipfile
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import frappe,rehab
from frappe.utils import now_datetime
from werkzeug.exceptions import Forbidden
O=Path('/home/zyd/frappe/operations/rehab-v10-20261106')
assert Path(rehab.__file__).resolve().is_relative_to(O/'candidate')
frappe.init('test_rehab_v10_20261106');frappe.connect();checks=[];user=None
def check(label,condition=True):
    assert condition,label
    checks.append(label);print('PASS '+label,flush=True)
def denied(fn):
    mark='file_guard_'+uuid4().hex[:10];frappe.db.savepoint(mark)
    try:fn()
    except (frappe.PermissionError,frappe.ValidationError,frappe.AuthenticationError,Forbidden):
        frappe.db.rollback(save_point=mark);frappe.clear_messages();return True
    raise AssertionError('Expected private output rejection')
def zip_blocked(name):
    try:
        zip_files(json.dumps([name]))
    except (frappe.PermissionError,frappe.ValidationError):
        frappe.clear_messages();return True
    return not zipfile.ZipFile(io.BytesIO(frappe.local.response.filecontent)).namelist()
try:
    assert frappe.conf.db_name=='test_rehab_v10_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    frappe.clear_cache()
    from rehab import document_v10_api as A,document_v10_store as S,document_v10_output as Out,document_v10_files as F
    from frappe.core.api.file import zip_files
    from frappe.storage.serve import serve_private_file,has_file_permission
    from frappe.utils.file_manager import save_file
    frappe.set_user('Administrator');suffix=uuid4().hex[:8]
    fixture=json.loads(Path('/home/zyd/frappe/operations/rehab-discharge-20261102/v9-treatment-fixture.json').read_text())
    user='qa_v10_file_'+suffix+'@example.invalid'
    roles=sorted(set(frappe.get_roles(fixture['users']['doctor']['user']))|{'Rehab Manager','System Manager'})
    roles=[r for r in roles if r not in ('All','Guest')]
    frappe.get_doc(dict(doctype='User',email=user,first_name='【演示】输出旁路回归 '+suffix,enabled=1,user_type='System User',send_welcome_email=0,roles=[dict(role=r) for r in roles if frappe.db.exists('Role',r)])).insert(ignore_permissions=True)
    frappe.db.commit();frappe.set_user(user)
    cmd=lambda action,data:A.command(action,str(uuid4()),data)
    saved=cmd('document_save',dict(kind='Communication',patient=fixture['patient'],encounter=fixture['encounter'],episode=fixture['episode'],content=dict(occurred_at=str(now_datetime()),communication_target='【演示】测试沟通对象',participants='【演示】权限回归',body='【演示】仅软件输出安全回归 '+suffix,activity='【演示】输出回归',response='【演示】测试响应')))
    doc=S.read(saved['name']);result=cmd('document_export',dict(name=doc.name,expected_modified=str(doc.modified),mode='export',mask='code_only',purpose='【演示】输出旁路回归',format='html'))
    output=S.read(result['output']);file=frappe.get_doc('File',S.value(output)['file']);frappe.db.commit()
    check('current File class includes V9 and V10 guards',{'rehab.document_v10_files','rehab.treatment_v9_files'} <= {c.__module__ for c in type(file).__mro__})
    Out.download(output.name);check('authorized owner receives real controlled output',frappe.local.response.filecontent.startswith(b'<!DOCTYPE html>'))
    for actor in (user,'Administrator'):
        frappe.set_user(actor)
        check('native zip endpoint excludes protected output for '+('owner' if actor==user else 'Administrator'),zip_blocked(file.name))
        check('raw File.get_content denied for '+('owner' if actor==user else 'Administrator'),denied(lambda:frappe.get_doc('File',file.name).get_content()))
        check('native private download denied for '+('owner' if actor==user else 'Administrator'),not frappe.get_doc('File',file.name).is_downloadable())
    with S.controlled():check('broad create context cannot read stored output',denied(lambda:frappe.get_doc('File',file.name).get_content()))
    with F.document_output_read(file.name):check('dedicated file scope reads only validated file',bool(frappe.get_doc('File',file.name).get_content()))
    check('dedicated scope is reset after exit',denied(lambda:frappe.get_doc('File',file.name).get_content()))
    check('copying file URL to a new File is rejected',denied(lambda:frappe.get_doc(dict(doctype='File',file_name='qa-alias-'+suffix+'.html',file_url=file.file_url,is_private=1)).insert(ignore_permissions=True)))
    ordinary=save_file('qa-ordinary-'+suffix+'.txt',b'Unrelated QA attachment '+suffix.encode(),None,None,is_private=1)
    check('unrelated private attachment remains readable',bool(frappe.get_doc('File',ordinary.name).get_content()))
    alias=frappe.get_doc('File',ordinary.name);alias.file_url=file.file_url
    check('repointing an existing owner File is rejected',denied(lambda:alias.save(ignore_permissions=True)))
    # Make an actual private File Blob without changing the site's storage mode.
    from frappe.storage.blob import put_blob
    from frappe.storage.url import blob_url,signed_url
    blob=put_blob(io.BytesIO(b'V10 protected blob regression '+suffix.encode()),is_private=True,filename='qa-v10-blob.txt')
    with S.controlled():
        bf=frappe.get_doc(dict(doctype='File',file_name='qa-v10-blob.txt',blob=blob.name,file_url=blob_url(blob),is_private=1,attached_to_doctype=S.RECORD,attached_to_name=output.name))
        bf.flags.from_existing_blob=True;bf.insert(ignore_permissions=True)
    frappe.db.commit();alternate='/private/files/'+blob.name+'/different-name.txt'
    check('native blob owner permission is denied',not has_file_permission(blob.name))
    check('alternate blob filename rejected by native route',denied(lambda:serve_private_file(alternate)))
    original_request=getattr(frappe.local,'request',None)
    try:
        for path in (bf.file_url,alternate,signed_url(bf)):
            from urllib.parse import urlsplit
            frappe.local.request=SimpleNamespace(path=urlsplit(path).path)
            check('request guard rejects protected blob locator '+str(len(checks)),denied(F.guard))
    finally:frappe.local.request=original_request
    with F.document_output_read(file.name):check('scope cannot read a different protected blob',denied(lambda:frappe.get_doc('File',bf.name).get_content()))
    with F.document_output_read(bf.name):check('authorized blob bytes remain readable',frappe.get_doc('File',bf.name).get_content()=='V10 protected blob regression '+suffix)
    check('blob-only alias cannot attach protected bytes',denied(lambda:frappe.get_doc(dict(doctype='File',file_name='qa-alias.txt',blob=blob.name,file_url=alternate,is_private=1)).insert(ignore_permissions=True)))
    frappe.db.set_value('User',user,'enabled',0);frappe.db.commit();frappe.clear_cache(user=user);frappe.set_user(user)
    check('revoked output owner denied at controlled download',denied(lambda:Out.download(output.name)))
    check('revoked output owner blocked at native zip endpoint',zip_blocked(file.name))
    (O/'v10-file-guard-results.json').write_text(json.dumps(dict(checks=checks,failures=[])))
    print('RESULT '+str(len(checks))+' passed 0 failed',flush=True)
finally:
    frappe.db.rollback()
    if user:
        frappe.set_user('Administrator');frappe.db.set_value('User',user,'enabled',1);frappe.db.commit();frappe.clear_cache(user=user)
    frappe.destroy()
