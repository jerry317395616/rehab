"""Focused regression for actual V9 CSV bytes and restored-source download.

Uses existing synthetic execution fixtures only. Does not alter clinical facts,
signature providers, or current user permissions. The full lifecycle suite already
verified source revocation; this confirms the download after restoration too.
"""
import base64
import json
import os
import traceback
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import frappe
import rehab
from frappe.utils import nowdate

O=Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
assert Path(rehab.__file__).resolve().is_relative_to(O/'v6-candidate')
frappe.init('test_rehab_outday_20261101');frappe.connect()
checks=[];failures=[]


def ok(value):assert value


def step(label,fn):
    try:
        result=fn();frappe.db.commit();checks.append(label);print('PASS',label,flush=True);return result
    except Exception:
        frappe.db.rollback();failures.append(label);traceback.print_exc();print('FAIL',label,flush=True)


def denied(fn):
    point='v9_export_denied_'+uuid4().hex[:10];frappe.db.savepoint(point)
    try:fn()
    except (frappe.ValidationError,frappe.PermissionError):
        frappe.db.rollback(save_point=point);frappe.clear_messages();return True
    raise AssertionError('Expected a controlled output rejection')


def switch(user):
    frappe.set_user(user);frappe.local.session.data.csrf_token='isolated-v9-qa-only'


try:
    assert frappe.conf.db_name=='test_rehab_outday_20261101' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import treatment_v9_api as A,treatment_v9_store as S,treatment_v9_records as R,treatment_v9_files as F
    from rehab.assessment_rules import digest
    f=json.loads((O/'v9-treatment-fixture.json').read_text())
    assert frappe.db.get_value('Patient',f['patient'],'patient_name').startswith('【演示】')
    therapist=f['users']['therapist']['user'];receiver=f['users']['receiver']['user'];outsider=f['users']['outsider']['user']
    switch(therapist)
    filters=dict(patient=f['patient'],encounter=f['encounter'],patient_episode=f['episode'],therapy_type=f['v9_execution_project'],
        starts_on=nowdate(),ends_on=nowdate(),time_basis='actual',view='all')
    data=dict(filters=filters,fields=['task','patient','patient_name','actual_start','actual_end','amount','unit','status','reason'],
        mask='code_only',purpose='【演示】CSV完整性针对性回归')
    preview=step('restored patient source and native export authorization allow preview',lambda:A.preview('06','export',data))
    if preview:
        request=str(uuid4());payload=dict(data,token=preview['token'])
        result=step('ordinary authorized therapist creates original private CSV',lambda:A.command('record_export',request,payload))
        if result:
            output=S.read(result['name']);value=json.loads(output.content_json);file=frappe.get_doc('File',value['file'])
            raw=Path(file.get_full_path()).read_bytes()
            step('unscoped export does not inherit a default patient',lambda:ok(not output.patient and not output.encounter_key))
            step('stored bytes retain generated payload digest',lambda:ok(digest(base64.b64encode(raw).decode())==value['file_digest']))
            step('CSV retains UTF-8 BOM and record separators',lambda:ok(raw.startswith(b'\xef\xbb\xbf') and b'\r\n' in raw))
            step('source-bound download rechecks original authorization',lambda:R.download(output.name))
            downloaded=frappe.local.response.pop('filecontent',b'');frappe.local.response.pop('type',None)
            step('controlled download returns exact immutable bytes',lambda:ok(downloaded==raw))
            content=downloaded.decode('utf-8-sig') if isinstance(downloaded,bytes) else downloaded
            patient_name=frappe.db.get_value('Patient',f['patient'],'patient_name')
            step('CSV contains requested units and masks patient name',lambda:ok('单位' in content and '已隐去姓名' in content and patient_name not in content))
            step('same export request returns the same output',lambda:ok(A.command('record_export',request,payload)['name']==output.name))
            step('source restoration permits controlled download again',lambda:R.download(output.name))
            frappe.local.response.pop('filecontent',None);frappe.local.response.pop('type',None)
            def raw_path():
                with patch.object(frappe.local,'request',SimpleNamespace(path=file.file_url),create=True):F.guard()
            step('raw private URL remains blocked for output author',lambda:denied(raw_path))
            switch(receiver)
            step('different clinician cannot download another authors output',lambda:denied(lambda:R.download(output.name)))
            switch(outsider)
            step('unrelated user cannot download private output',lambda:denied(lambda:R.download(output.name)))
            switch(therapist)
            if not failures:
                path=O/'v9-treatment-fixture.json';current=json.loads(path.read_text());current['v9_execution_output']=output.name
                os.umask(0o077);path.write_text(json.dumps(current,ensure_ascii=False));path.chmod(0o600)
    switch(f['users']['nurse']['user'])
    printing=dict(task=f['v9_nursing_task'],purpose='【演示】文件保存修复后的护理条码HTML验收',copies=1,
        mask='code_only',reprint_reason='【演示】仅隔离环境重新核对输出完整性')
    print_preview=step('new nursing HTML preview binds actual nursing source',lambda:A.preview('05','nursing_print',printing))
    if print_preview:
        printed=step('actual nursing barcode HTML uses the new byte-preserving store',lambda:A.command('nursing_print',str(uuid4()),dict(printing,token=print_preview['token'])))
        if printed:
            doc=S.read(printed['name']);value=json.loads(doc.content_json);file=frappe.get_doc('File',value['file'])
            raw=Path(file.get_full_path()).read_bytes()
            step('nursing HTML checksum equals stored original bytes',lambda:ok(value['format']=='html' and digest(base64.b64encode(raw).decode())==value['file_digest']))
            step('nurse controlled HTML download still rechecks original scope',lambda:R.download(doc.name))
            downloaded=frappe.local.response.pop('filecontent',b'');frappe.local.response.pop('type',None)
            step('nursing HTML download is byte-exact readable output',lambda:ok(downloaded==raw and b'<html' in raw.lower()))
    path=O/'v9-export-integrity-results.json'
    os.umask(0o077)
    path.write_text(json.dumps(dict(checks=checks,failures=failures,
        resolves=['source-bound download rechecks original authorization','CSV contains requested units and masks patient name','source restoration permits controlled download again'],
        full_lifecycle_results='v9-execution-records-results.json'),ensure_ascii=False));path.chmod(0o600)
    print('RESULT',len(checks),'passed',len(failures),'failed',flush=True)
    if failures:raise SystemExit(1)
finally:
    frappe.db.rollback();frappe.destroy()
