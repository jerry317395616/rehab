"""Focused V10 list/source/communication checks; all new business rolls back."""
import json
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch
import frappe,rehab
from frappe.utils import now_datetime

O=Path('/home/zyd/frappe/operations/rehab-v10-20261106')
assert Path(rehab.__file__).resolve().is_relative_to(O/'candidate')
frappe.init('test_rehab_v10_20261106');frappe.connect();checks=[]
def check(label,condition=True):
    assert condition,label
    checks.append(label);print('PASS '+label,flush=True)
def denied(fn):
    mark='list_'+uuid4().hex[:10];frappe.db.savepoint(mark)
    try:fn()
    except (frappe.PermissionError,frappe.ValidationError):
        frappe.db.rollback(save_point=mark);frappe.clear_messages();return True
    raise AssertionError('Expected rejected request')
try:
    assert frappe.conf.db_name=='test_rehab_v10_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import document_v10_api as A,document_v10_store as S,document_v10_documents as D,document_v10_sources as Src,document_v10_signing as G
    from rehab.assessment_rules import digest
    f=json.loads(Path('/home/zyd/frappe/operations/rehab-discharge-20261102/v9-treatment-fixture.json').read_text())
    frappe.set_user('Administrator');frappe.local.session.data.csrf_token='v10-qa-only'
    filters=dict(patient=f['patient'],encounter=f['encounter'])
    all_rows=[];page=1
    while True:
        result=A.queue('01',filters,page,100);all_rows.extend(result['rows'])
        if not result['has_more']:break
        page+=1
    check('authorized list reports full pre-pagination total',len(all_rows)==result['total'] and len({r['name'] for r in all_rows})==len(all_rows))
    for size in (20,50,100):
        result=A.queue('01',filters,1,size)
        check('real API honors '+str(size)+' row page size',result['page_size']==size and result['rows']==all_rows[:size] and result['total']==len(all_rows) and result['has_more']==(len(all_rows)>size))
    check('unsupported page size rejected',denied(lambda:A.queue('01',filters,1,21)))
    sources=[r for r in all_rows if r['kind']=='Source'];check('fixture contains authorized native sources',bool(sources))
    check('unfrozen sources never claim a document version',all(r['document_name'] is None and r['document_revision'] is None and r['revision'] is None for r in sources))
    for row in sources:
        expected=frappe.db.get_value(row['source_doctype'],row['source_name'],'revision') if row['source_doctype']=='Rehab Clinical Workspace' else None
        assert row['source_revision']==expected and row['source_modified']==row['modified']
    check('source versions come only from actual native revision metadata')
    documents=[r for r in all_rows if r['kind']!='Source']
    check('formal document identity and version remain distinct',all(r['document_name']==r['name'] and r['document_revision']==r['revision'] for r in documents))
    team_rows=[r for r in all_rows if r['team_ids']];check('fixture has an actual linked responsibility team',bool(team_rows))
    team=team_rows[0]['team_ids'][0]
    expected={r['name'] for r in all_rows if team in r['team_ids']}
    actual=D.queue(dict(filters,team=team),1,None)
    check('team filtering uses real relations before pagination',{r['name'] for r in actual['rows']}==expected and actual['total']==len(expected))
    native_teams=[]
    for row in sources:
        if row['source_doctype']=='Rehab Treatment Task':
            assigned=frappe.db.get_value('Rehab Treatment Task',row['source_name'],'therapy_team')
            if assigned:native_teams.append((assigned,row))
    check('native task team is exposed only through its actual task',bool(native_teams) and all(team in row['team_ids'] for team,row in native_teams))
    native_visible=S._visible_link
    with patch.object(S,'_visible_link',side_effect=lambda dt,name,*args,**kwargs:False if dt=='Rehab Therapy Team' and name==team else native_visible(dt,name,*args,**kwargs)):
        check('permission fault injection denies unauthorized explicit team',denied(lambda:A.queue('01',dict(filters,team=team),1,20)))
        hidden=D.queue(filters,1,None)
        check('permission fault injection hides revoked team metadata',all(team not in row['team_ids'] for row in hidden['rows']))
    for state in {r['current_status'] for r in all_rows}:
        actual=D.queue(dict(filters,current_status=state),1,None)
        check('semantic status filter '+state+' uses whole authorized set',{r['name'] for r in actual['rows']}=={r['name'] for r in all_rows if r['current_status']==state})
    for row in documents:
        if row['current_status']=='PatientPending':assert any(r['role']=='Patient' and r['status']=='Pending' for r in row['chain']) and all(r['status']!='Pending' for r in row['chain'] if r['role']!='Patient')
        if row['current_status']=='ArchiveFailed':assert row['archive_status']=='Failed'
    check('display states preserve actual chain and archive facts')
    legacy=next(S.read(r['name']) for r in documents if r['kind']=='Communication' and r['author']=='Administrator' and not r['content'].get('communication_target') and r['workflow_status'] not in ('Draft','Returned'))
    old=S.value(legacy);before_digest=legacy.content_digest
    labels={'occurred_at':'实际发生时间','participants':'参与人','activity':'具体诊疗活动','notice':'告知内容','risks':'风险与替代方案','response':'患者意见与理解','body':'沟通内容','late_reason':'补记原因'}
    old_sections=[Src.section(label,old[key]) for key,label in labels.items() if old.get(key)]
    current=Src.read_source(S.RECORD,legacy.name)
    check('legacy frozen canonical body and source digest unchanged',current['sections']==old_sections and current['digest']==digest([S.RECORD,legacy.name,legacy.patient,legacy.encounter_key,legacy.patient_episode or '',old_sections]) and S.read(legacy.name).content_digest==before_digest)
    check('real authorized document exposes independent print and export rights',G.progress(legacy)['permissions']['print'] and G.progress(legacy)['permissions']['export'])
    native_permission=frappe.has_permission
    with patch('frappe.has_permission',side_effect=lambda *args,**kwargs:False if (args[1] if len(args)>1 else kwargs.get('ptype','read'))=='export' else native_permission(*args,**kwargs)):
        cap=G.progress(legacy)['permissions']
        check('permission fault injection revokes export without revoking print',cap['print'] is True and cap['export'] is False)
    operation=frappe.get_all(S.OP,filters={'actor':'Administrator','action':'document_save','target':legacy.name},fields=['name','request_id','receipt_json'],limit_page_length=1)
    check('legacy receipt fixture is available',bool(operation))
    receipt=A.receipt(operation[0].request_id)
    check('legacy command receipt still restores without new field',receipt['found'] and receipt['operation']==operation[0].name and receipt['name']==legacy.name)
    cmd=lambda action,data:A.command(action,str(uuid4()),data)
    payload=dict(kind='Communication',patient=f['patient'],encounter=f['encounter'],episode=f['episode'],content=dict(occurred_at=str(now_datetime()),participants='【演示】列表专项回归',body='【演示】仅验证原型沟通对象字段。'))
    check('new communication rejects a missing target',denied(lambda:cmd('document_save',payload)))
    payload['content']['communication_target']='【演示】本次患者与已核验家属'
    saved=cmd('document_save',payload);name=saved['name'];detail=D.detail(name)
    check('actual communication target persists and renders in canonical body',detail['content']['communication_target']==payload['content']['communication_target'] and any(section['title']=='沟通对象' and section['text']==payload['content']['communication_target'] for section in detail['sections']))
    check('existing draft edit also rejects missing target',denied(lambda:cmd('document_save',dict(payload,name=name,expected_modified=str(S.read(name).modified),content={k:v for k,v in payload['content'].items() if k!='communication_target'}))))
    check('communication never invents follow-up facts',detail['followup_rows']==[] and bool(detail['followup_message']))
    summary=next((r for r in sources if r['type']=='Summary'),None)
    if summary:
        detail=D.detail(summary['name']);native=S.V8.read(summary['source_name']);body=json.loads(native.content_json)
        check('summary projections match native evidence and unfinished text',detail['summary']['unfinished']==body.get('unfinished','') and {r['source'] for r in detail['summary']['checks']}=={r['name'] for r in body.get('evidence',[])} and detail['summary']['followup_url'] is None)
    # No user, role, source, or new document change is committed by this suite.
    frappe.db.rollback();(O/'v10-document-list-results.json').write_text(json.dumps(dict(checks=checks,failures=[]),ensure_ascii=False))
    print('RESULT '+str(len(checks))+' passed 0 failed; all new business rolled back',flush=True)
finally:frappe.db.rollback();frappe.destroy()
