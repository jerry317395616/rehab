"""Real, synthetic administration operations acceptance on the isolated QA site only."""
from io import BytesIO
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import uuid
import frappe,rehab
from frappe.utils import now_datetime,add_to_date,today

SITE='test_rehab_adminv11_20261106'
O=Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
CANDIDATE=O/'admin-v11-candidate'
PREFIX='QA-V11-OPERATIONS-'


def main():
    assert Path(rehab.__file__).resolve().is_relative_to(CANDIDATE)
    frappe.init(SITE);frappe.connect();frappe.set_user('Administrator')
    checks=[]
    try:
        assert frappe.conf.db_name==SITE and frappe.conf.pause_scheduler and frappe.conf.mute_emails
        f=json.loads((O/'admin-v11-fixture.json').read_text());nonce=uuid.uuid4().hex[:8]
        from rehab import admin_api as A,admin_v11_api as W,admin_v11_operations as P
        from rehab.admin_policy import RECORD,canonical,digest,controlled
        company=f['company'];department=f['department'];ops=f['users']['ops']['user'];security=f['users']['security']['user']
        def user(key):frappe.set_user(f['users'][key]['user']);frappe.local.session.data.csrf_token='isolated-operations-qa'
        def yes(label):checks.append(label);print('PASS '+label,flush=True)
        def reject(fn,label):
            try:fn()
            except (frappe.ValidationError,frappe.PermissionError,frappe.AuthenticationError):yes(label);return
            raise AssertionError('Expected rejection: '+label)
        def save(module,kind,data):
            value=A.command(module,kind,'save',str(uuid.uuid4()),data=dict(title=PREFIX+nonce+'-'+kind,company=company,department=department,**data));frappe.db.commit();return value
        def act(record,action,extra=None,data=None,request_id=None):
            value=A.command(record['result']['module'],record['result']['kind'],action,request_id or str(uuid.uuid4()),name=record['name'],expected_version=record['version'],extra=extra or {},data=data or {});frappe.db.commit();return value
        def fresh(record):
            doc=frappe.get_doc(RECORD,record['name']);return dict(name=doc.name,version=str(doc.modified),result=A.project(doc),status=doc.status)
        def attach(record,label='evidence'):
            from reportlab.pdfgen import canvas
            from werkzeug.datastructures import FileStorage
            from rehab.admin_evidence import upload
            buffer=BytesIO();pdf=canvas.Canvas(buffer);pdf.drawString(35,760,'SYNTHETIC QA EVIDENCE - NO REAL REMOTE CONNECTION OR CLINICAL RECORD');pdf.drawString(35,740,nonce+' '+label);pdf.save()
            source=FileStorage(stream=BytesIO(buffer.getvalue()),filename=PREFIX+nonce+'-'+label+'.pdf',content_type='application/pdf')
            with patch.object(frappe,'request',SimpleNamespace(files={'file':source})):value=upload(record['result']['module'],record['name'],record['version'],str(uuid.uuid4()))
            frappe.db.commit();return value
        def approved(module,kind,data):
            user('admin');value=save(module,kind,dict(reviewer=security,**data));value=act(value,'submit')
            user('security');return act(value,'approve',dict(reason='【演示】独立审核实际范围和来源'))
        user('admin');existing=save('07','incident',dict(scope='【演示】隔离应用',responsible=ops,severity='中',channel='院内工单',occurred_at=str(now_datetime()),reason='【演示】已登记的实际测试问题'))
        existing_before=frappe.get_doc(RECORD,existing['name']);status_before=existing_before.status;assignee_before=existing_before.assigned_to
        def remote_plan(mode='ReadOnly',window=None):
            return dict(provider='【演示】未连接远程平台',responsible=ops,purpose='【演示】只登记隔离验证证据',scope='【演示】QA应用配置',access_mode=mode,
                valid_from=str(window[0] if window else add_to_date(now_datetime(),minutes=-5)),valid_to=str(window[1] if window else add_to_date(now_datetime(),hours=1)),related_incident=existing['name'])
        session=approved('06','remote_session',remote_plan());user('admin')
        reject(lambda:act(session,'start'),'administrator cannot replace the actual remote operator')
        user('ops');session=act(session,'start')
        assert session['status']=='In Progress' and session['result']['result']['remote_connection_opened'] is False
        yes('independent approval starts registration without claiming an external connection')
        reject(lambda:act(session,'feedback',dict(reason='【演示】无外平台',evidence_reference='QA')),'generic feedback cannot manufacture a completed remote session')
        session=attach(session,'remote-recording-index');started=str(now_datetime())
        entry=dict(session_id=PREFIX+nonce+'-SESSION',started_at=started,finished_at=str(now_datetime()),recording_reference='QA-RECORDING-'+nonce,evidence_reference='QA-REMOTE-PDF-'+nonce,reason='【演示】仅核验登记，不代表外平台录像已播放')
        reject(lambda:act(session,'record_remote_session',dict(entry,finished_at=str(add_to_date(now_datetime(),hours=2)))),'remote record rejects future or outside-window evidence')
        reject(lambda:act(session,'record_remote_session',dict(entry,recording_url='https://not-approved.invalid/recording')),'remote recording URL requires an existing hospital-approved host')
        session=act(session,'record_remote_session',entry);assert session['status']=='Pending Verification'
        stored=session['result']['result']['remote_session'];assert stored['approval']['record']==session['name'] and not stored['recording_viewed'] and not stored['recording_verified']
        yes('actual session evidence remains bound to its precise independent approval and time window')
        reject(lambda:act(session,'verify_remote_session',dict(reason='【演示】本人核验',evidence_reference='QA')),'remote operator cannot verify own registration')
        user('security');session=act(session,'verify_remote_session',dict(reason='【演示】核验登记与原单关联，不声称查看录像',evidence_reference='QA-VERIFY-'+nonce))
        assert session['status']=='Completed' and session['result']['result']['provider_status']=='NotConfigured' and not session['result']['result']['recording_verified']
        yes('independent remote registration verification preserves unconfigured provider truth')
        projected=W.workspace('06','12-06-04',record=session['name'],mode='records',company=company)['datasets']
        assert projected['remote_sessions'][0]['name']==entry['session_id'] and projected['remote_sessions'][0]['related_incident']==existing['name']
        yes('remote session prototype projects real source and associated incident')
        repeated=approved('06','remote_session',remote_plan('Repair'));user('ops');repeated=act(repeated,'start');repeated=attach(repeated,'duplicate-source')
        duplicate=dict(entry,started_at=str(now_datetime()),finished_at=str(now_datetime()))
        reject(lambda:act(repeated,'record_remote_session',duplicate),'same provider session ID cannot be reused for a different approval or repair scope')
        expired=approved('06','remote_session',remote_plan(window=(add_to_date(now_datetime(),hours=-2),add_to_date(now_datetime(),hours=-1))));user('ops')
        reject(lambda:act(expired,'start'),'expired remote approval window cannot be started')
        plan=dict(scheduled_on=today(),responsible=ops,scope='【演示】QA应用',checks=[dict(key='original',name='已有问题检查'),dict(key='new',name='新增问题检查'),dict(key='optional',name='不适用项')])
        inspection=approved('07','inspection',plan);user('ops');inspection=act(inspection,'start');inspection=attach(inspection,'inspection-report')
        draft=dict(reason='【演示】已检查部分项目，尚未提交',inspection_checks=[dict(key='original',state='NotChecked')])
        previous_data=inspection['result']['data'];inspection=act(inspection,'save_feedback',draft)
        assert inspection['status']=='In Progress' and inspection['result']['data']==previous_data and inspection['result']['result']['attachments']
        yes('in-progress inspection feedback draft preserves approved plan status and PDF history')
        user('reviewer');reject(lambda:act(inspection,'save_feedback',draft),'unassigned administrator cannot write another operator feedback draft');user('ops')
        proof=dict(reason='【演示】实际检查结论',evidence_reference='QA-INSPECTION-'+nonce)
        reject(lambda:act(inspection,'feedback',dict(proof,inspection_checks=[dict(key=r['key'],state='NotChecked') for r in plan['checks']])),'unchecked inspection rows cannot be silently treated as normal')
        actual=[dict(key='original',state='Fail',evidence='【演示】原问题仍待处理',occurred_at=str(now_datetime()),problem_key='EXISTING-'+nonce,existing_issue=existing['name'],responsible=ops,severity='中'),
            dict(key='new',state='Fail',evidence='【演示】本次发现新的隔离测试故障',occurred_at=str(now_datetime()),problem_key='NEW-'+nonce,responsible=ops,severity='高'),
            dict(key='optional',state='NotApplicable',reason='【演示】当前隔离服务未配置此项')]
        no_reason=[dict(row) for row in actual];no_reason[-1].pop('reason')
        reject(lambda:act(inspection,'feedback',dict(proof,inspection_checks=no_reason)),'not-applicable inspection result requires an explicit actual reason')
        inspection=act(inspection,'feedback',dict(proof,inspection_checks=actual));assert inspection['status']=='Pending Verification'
        yes('complete inspection stores explicit outcomes and actual evidence for every plan item')
        inspection=act(inspection,'inspection_issue',dict(check_key='original',reason='【演示】复用原问题追加本次证据'))
        target=frappe.get_doc(RECORD,existing['name']);assert target.status==status_before and target.assigned_to==assignee_before and len(json.loads(target.result_json)['inspection_evidence'])==1
        yes('existing incident receives source evidence without changing its status or acceptance')
        inspection=act(inspection,'inspection_issue',dict(check_key='original',reason='【演示】重复点击仍复用同一次证据'))
        assert len(json.loads(frappe.get_doc(RECORD,existing['name']).result_json)['inspection_evidence'])==1
        yes('repeated existing-incident association does not duplicate inspection evidence')
        inspection=act(inspection,'inspection_issue',dict(check_key='new',reason='【演示】新增待受理问题'))
        created=inspection['result']['result']['related_incident'];target=frappe.get_doc(RECORD,created)
        assert target.kind=='incident' and target.status=='Draft' and not inspection['result']['result']['incident_accepted']
        yes('new inspection problem creates a real draft incident without claiming acceptance')
        again=act(inspection,'inspection_issue',dict(check_key='new',reason='【演示】重试同一故障'))
        assert again['result']['result']['related_incident']==created and len(json.loads(frappe.get_doc(RECORD,created).result_json)['inspection_evidence'])==1
        inspection=again;yes('same inspection problem is idempotently tied to one original incident')
        later=approved('07','inspection',plan);user('ops');later=act(later,'start');later=attach(later,'later-inspection');later=act(later,'feedback',dict(proof,inspection_checks=actual))
        later=act(later,'inspection_issue',dict(check_key='new',reason='【演示】下次巡检复用同一故障'))
        assert later['result']['result']['related_incident']==created and len(json.loads(frappe.get_doc(RECORD,created).result_json)['inspection_evidence'])==2
        yes('later inspection of the same fault reuses the incident and appends distinct actual check evidence')
        projected=W.workspace('07','12-07-05',record=inspection['name'],mode='records',company=company)['datasets']
        assert len(projected['checks'])==3 and any(row['existing_issue']==created for row in projected['impact'])
        yes('inspection outcomes and real incident links populate the required prototype columns')
        stale=inspection;inspection=act(inspection,'inspection_issue',dict(check_key='new',reason='【演示】刷新版本'))
        reject(lambda:act(stale,'inspection_issue',dict(check_key='new',reason='【演示】旧版本不能写入')),'stale inspection version cannot overwrite current evidence relationships')
        user('ops');reject(lambda:act(session,'save_feedback',dict(reason='【演示】非法草稿')),'completed remote session cannot be rewritten through generic feedback draft')
        # Keep source-bound synthetic records at exact UI task states for browser acceptance.
        pending=approved('06','remote_session',remote_plan());user('ops');pending=act(pending,'start');pending=attach(pending,'ui-pending-session')
        pending=act(pending,'record_remote_session',dict(entry,session_id=PREFIX+nonce+'-UI-PENDING',started_at=str(now_datetime()),finished_at=str(now_datetime())))
        in_progress=approved('07','inspection',plan);user('ops');in_progress=act(in_progress,'start');in_progress=attach(in_progress,'ui-inspection-progress')
        responsible=f['users']['responsible']['user']
        check=approved('06','security_check',dict(scope='【演示】QA安全检查',responsible=responsible,scheduled_on=today()))
        user('responsible');check=act(check,'start');check=attach(check,'ui-security-source');check=act(check,'feedback',dict(reason='【演示】实际检查来源',evidence_reference='QA-UI-SOURCE-'+nonce,report_date=today()))
        user('security');check=act(check,'verify',dict(reason='【演示】独立核验来源',evidence_reference='QA-UI-SOURCE-VERIFY-'+nonce))
        issue=approved('06','security_issue',dict(scope='【演示】QA整改',responsible=responsible,due_on=today(),evidence_reference='QA-UI-ISSUE-'+nonce,check_record=check['name']))
        user('responsible');issue=act(issue,'start')
        for label in ('change_approval','implementation','selftest'):issue=attach(issue,'ui-'+label)
        ui_fixture=dict(synthetic=True,site=SITE,nonce=nonce,remote_in_progress=repeated['name'],remote_pending_verification=pending['name'],remote_completed=session['name'],inspection_in_progress=in_progress['name'],inspection_reported=inspection['name'],security_issue_in_progress=issue['name'],existing_incident=existing['name'],new_incident=created,users={key:f['users'][key]['user'] for key in ('admin','ops','security','responsible')})
        fixture_path=O/'admin-v11-operations-fixture.json';fixture_path.write_text(json.dumps(ui_fixture,ensure_ascii=False,indent=2));fixture_path.chmod(0o600)
        yes('isolated browser fixtures retain real assigned remote inspection and security task states')
        report=dict(site=SITE,synthetic=True,production_touched=False,passed=len(checks),checks=checks,source_hashes={str(path.relative_to(CANDIDATE)):hashlib.sha256(path.read_bytes()).hexdigest() for path in [CANDIDATE/'rehab/admin_v11_operations.py',CANDIDATE/'rehab/admin_api.py',CANDIDATE/'tools/admin_v11_operations_qa.py']})
        (O/'admin-v11-operations-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print('ADMIN_V11_OPERATIONS_QA_PASS '+str(len(checks)),flush=True)
    finally:frappe.db.rollback();frappe.destroy()


if __name__=='__main__':main()
