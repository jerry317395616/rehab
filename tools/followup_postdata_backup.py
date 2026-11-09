"""Final formal data backup, including the private local-demo proof key registry."""
import fcntl,hashlib,importlib.util,json,os,re,subprocess,sys,tarfile,time
from pathlib import Path
assert os.getuid()==0
expected=sys.argv[1]
assert len(expected)==40 and all(c in "0123456789abcdef" for c in expected)
APP=Path('/home/zyd/frappe/rehab-bench/apps/rehab')
spec=importlib.util.spec_from_file_location('release',APP/'tools/integrated_v15_release.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
B=m.B;SITE=m.S;services=m.SERVICES;timers=m.TIMERS;dispatch=m.DISPATCH
os.umask(0o077)
output=m.O/('data-backup-'+time.strftime('%Y%m%d-%H%M%S')+'-'+expected[:10]);output.mkdir(mode=0o700);os.chown(output,APP.stat().st_uid,APP.stat().st_gid)
log=output/'steps.log'
def run(args,owner=False,timeout=300):
    r=subprocess.run((m.USER if owner else [])+list(map(str,args)),cwd=B,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=timeout)
    with log.open('a') as stream:stream.write(r.stdout)
    if r.returncode:raise RuntimeError('Backup step failed: '+str(args[0])+'; see private steps log')
    return r.stdout.strip()
def active():assert run(['systemctl','is-active',*services]).splitlines()==['active']*len(services)
def maintenance(flag):
    run([m.BENCH,'--site',SITE,'set-maintenance-mode','on' if flag else 'off'],owner=True)
    config=json.loads(m.CONFIG.read_text());assert config['db_name']=='rehab_20261022' and bool(config.get('maintenance_mode'))==flag
locks=[]
for p in (B/'sites/.rehab-release.lock',B.parent/'operations/rehab-discharge-20261102/rehab-production-release.lock'):
    stream=p.open('a');fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB);locks.append(stream)
active()
assert run(['git','-C',APP,'rev-parse','HEAD'],True)==expected
assert not run(['git','-C',APP,'status','--porcelain'],True)
config=json.loads(m.CONFIG.read_text());assert config['db_name']=='rehab_20261022' and not config.get('maintenance_mode')
timer_states={t:run(['systemctl','show',t,'-p','ActiveState','--value']) for t in timers}
assert set(timer_states.values())<=set(('active','inactive'))
state=json.loads((B/'sites'/SITE/'private/files/rehab-demo-followup-workspace/REHAB_DEMO_FOLLOWUP_WORKSPACE_20261108_V1-state.json').read_text())
assert all(k in state['objects'] for k in ('active-plan-59','completed-record-59','editable-record-59','manager-review-59'))
bank_state=json.loads((B/'sites'/SITE/'private/files/rehab-demo-followup-bank/REHAB_DEMO_FOLLOWUP_BANK_20261108_V1-state.json').read_text())
assert bank_state['site']==SITE and bank_state['dataset']=='REHAB_DEMO_FOLLOWUP_BANK_20261108_V1'
assert all(k in bank_state['objects'] for k in ('question-Choice-59','draft-question-MultiChoice-59',
    'question-Text-59','question-Scale-59','question-YesNo-59','questionnaire-59','draft-questionnaire-59',
    'active-plan-59','draft-plan-59','completed-record-59','editable-record-59'))
personal_dataset=sys.argv[2] if len(sys.argv)>2 else None
personal_path=None
if personal_dataset:
    assert re.fullmatch(r'REHAB_DEMO_PERSONAL_\d{8}_V1',personal_dataset)
    personal_path=B/'sites'/SITE/'private/files/rehab-demo-personal'/(personal_dataset+'-state.json')
    personal=json.loads(personal_path.read_text())
    assert personal['site']==SITE and personal['dataset']==personal_dataset and len(personal['sources'])==60
    assert all(k in personal['objects'] for k in ('task-pending-59','task-completed-59','task-receiver-59',
        'task-transfer-59','task-extra-0','review-59','review-message-59','transfer-59'))
started=False
message_dataset=sys.argv[3] if len(sys.argv)>3 else None
message_path=None
if message_dataset:
    assert re.fullmatch(r'REHAB_DEMO_MESSAGES_\d{8}_V1',message_dataset)
    message_path=B/'sites'/SITE/'private/files/rehab-demo-messages'/(message_dataset+'-state.json')
    messages=json.loads(message_path.read_text())
    assert messages['site']==SITE and messages['dataset']==message_dataset
    assert all(k in messages['objects'] for k in ('unread-59','read-59'))
department_dataset=sys.argv[4] if len(sys.argv)>4 else None
department_path=None
if department_dataset:
    assert re.fullmatch(r'REHAB_DEMO_DEPARTMENT_\d{8}_V1',department_dataset)
    department_path=B/'sites'/SITE/'private/files/rehab-demo-department'/(department_dataset+'-state.json')
    department=json.loads(department_path.read_text())
    assert department['site']==SITE and department['dataset']==department_dataset
    assert all(k in department['objects'] for k in ('assessment-physician-completed-59','assessment-therapist-completed-59','review-59','treatment-59','work-order-59'))
nursing_dataset=sys.argv[5] if len(sys.argv)>5 else None
nursing_path=None
if nursing_dataset:
    assert re.fullmatch(r'REHAB_DEMO_NURSING_\d{8}_V1',nursing_dataset)
    nursing_path=B/'sites'/SITE/'private/files/rehab-demo-nursing'/(nursing_dataset+'-state.json')
    nursing=json.loads(nursing_path.read_text())
    assert nursing['site']==SITE and nursing['dataset']==nursing_dataset
    assert all(k in nursing['objects'] for k in ('nursing-verify-59','record-completed-59','record-draft-59','handover-Rechecked-59','output-59','treatment-unassigned-59'))
sheet_dataset=sys.argv[6] if len(sys.argv)>6 else None
sheet_path=None
if sheet_dataset:
    assert re.fullmatch(r'REHAB_DEMO_NURSING_SHEET_\d{8}_V1',sheet_dataset)
    sheet_path=B/'sites'/SITE/'private/files/rehab-demo-nursing-sheet'/(sheet_dataset+'-state.json')
    sheets=json.loads(sheet_path.read_text());assert sheets['site']==SITE and sheets['dataset']==sheet_dataset
    assert all(k in sheets['objects'] for k in ('bed-59','sheet-59'))
assessment_dataset=sys.argv[7] if len(sys.argv)>7 else None
assessment_path=None
if assessment_dataset:
    assert re.fullmatch(r'REHAB_DEMO_ASSESSMENT_\d{8}_V1',assessment_dataset)
    assessment_path=B/'sites'/SITE/'private/files/rehab-demo-assessment'/(assessment_dataset+'-state.json')
    assessment=json.loads(assessment_path.read_text());assert assessment['site']==SITE and assessment['dataset']==assessment_dataset
    assert all(k in assessment['objects'] for k in ('baseline-59','progress-59','cancelled-59','planned-59','signing-59','submitted-59'))
try:
    started=True;maintenance(True);run(['systemctl','stop',*timers,*dispatch,*services])
    print('All formal writers stopped; producing consistent database and file backup',flush=True)
    run([m.BENCH,'--site',SITE,'backup','--with-files','--compress','--ignore-backup-conf','--backup-path',output],True,2700)
    databases=list(output.glob('*-database.sql.gz'));configs=list(output.glob('*-site_config_backup.json'))
    archives=[p for p in output.iterdir() if p.name.endswith(('.tgz','.tar.gz','.tar'))]
    assert len(databases)==1 and databases[0].stat().st_size>10000 and len(configs)==1 and len(archives)==2
    run(['gzip','-t',databases[0]],timeout=600)
    for path in archives:
        with tarfile.open(path) as archive:assert archive.getmembers()
    if personal_path:
        suffix='rehab-demo-personal/'+personal_dataset+'-state.json';included=False
        for path in archives:
            with tarfile.open(path) as archive:
                members=[entry for entry in archive.getmembers() if entry.isfile() and entry.name.endswith(suffix)]
                if members:
                    assert len(members)==1 and archive.extractfile(members[0]).read()==personal_path.read_bytes()
                    included=True
        assert included,'The private personal dataset state must be present in the consistent file archive'
    if message_path:
        suffix='rehab-demo-messages/'+message_dataset+'-state.json';included=False
        for path in archives:
            with tarfile.open(path) as archive:
                members=[entry for entry in archive.getmembers() if entry.isfile() and entry.name.endswith(suffix)]
                if members:
                    assert len(members)==1 and archive.extractfile(members[0]).read()==message_path.read_bytes()
                    included=True
        assert included,'The private message dataset state must be present in the consistent file archive'
    if department_path:
        suffix='rehab-demo-department/'+department_dataset+'-state.json';included=False
        for path in archives:
            with tarfile.open(path) as archive:
                members=[entry for entry in archive.getmembers() if entry.isfile() and entry.name.endswith(suffix)]
                if members:
                    assert len(members)==1 and archive.extractfile(members[0]).read()==department_path.read_bytes()
                    included=True
        assert included,'The private department dataset state must be present in the consistent file archive'
    if nursing_path:
        suffix='rehab-demo-nursing/'+nursing_dataset+'-state.json';included=False
        for path in archives:
            with tarfile.open(path) as archive:
                members=[entry for entry in archive.getmembers() if entry.isfile() and entry.name.endswith(suffix)]
                if members:
                    assert len(members)==1 and archive.extractfile(members[0]).read()==nursing_path.read_bytes()
                    included=True
        assert included,'The private nursing dataset state must be present in the consistent file archive'
    if sheet_path:
        suffix='rehab-demo-nursing-sheet/'+sheet_dataset+'-state.json';included=False
        for path in archives:
            with tarfile.open(path) as archive:
                members=[entry for entry in archive.getmembers() if entry.isfile() and entry.name.endswith(suffix)]
                if members:
                    assert len(members)==1 and archive.extractfile(members[0]).read()==sheet_path.read_bytes()
                    included=True
        assert included,'The private ward treatment sheet dataset must be included in the consistent archive'
    if assessment_path:
        suffix='rehab-demo-assessment/'+assessment_dataset+'-state.json';included=False
        for path in archives:
            with tarfile.open(path) as archive:
                members=[entry for entry in archive.getmembers() if entry.isfile() and entry.name.endswith(suffix)]
                if members:
                    assert len(members)==1 and archive.extractfile(members[0]).read()==assessment_path.read_bytes()
                    included=True
        assert included,'The bedside assessment dataset state must be included in the consistent archive'
    source=B/'sites'/SITE/'private/rehab-demo-adapters';assert source.is_dir() and not source.is_symlink()
    members=list(source.iterdir());assert all(p.is_file() and not p.is_symlink() and p.stat().st_size<=2_000_000 for p in members)
    registry=output/'rehab-demo-adapters.tar.gz'
    with tarfile.open(registry,'w:gz') as archive:archive.add(source,arcname='private/rehab-demo-adapters')
    with tarfile.open(registry) as archive:
        entries=archive.getmembers();assert len(entries)==len(members)+1
        assert all(p.name=='private/rehab-demo-adapters' or p.name.startswith('private/rehab-demo-adapters/') and p.isfile() for p in entries)
    files=[*databases,*configs,*archives,registry]
    for p in files:p.chmod(0o600)
    checksums={p.name:m.sha(p) for p in files}
    (output/'backup-sha256.json').write_text(json.dumps(checksums,indent=2))
    print('Database, public/private files and private proof registry verified',flush=True)
finally:
    if started:
        run(['systemctl','start',*services]);active();maintenance(False)
        previous=[t for t,v in timer_states.items() if v=='active']
        if previous:run(['systemctl','start',*previous])
        assert all(run(['systemctl','show',t,'-p','ActiveState','--value'])==v for t,v in timer_states.items())
verification=dict(passed=True,stage='post-data-consistent-backup',commit=expected,backup_files=len(files),private_demo_registry_included=True,structured_bank_dataset_included=True,personal_workbench_dataset_included=bool(personal_dataset),message_dataset_included=bool(message_dataset),department_workbench_dataset_included=bool(department_dataset),nursing_workbench_dataset_included=bool(nursing_dataset),ward_treatment_sheet_dataset_included=bool(sheet_dataset),dispatch_timers_restored=True,services=len(services),**m.probes(APP,17084,SITE))
verification['bedside_assessment_dataset_included']=bool(assessment_dataset)
(output/'verification.json').write_text(json.dumps(verification,indent=2))
print(json.dumps(dict(location=str(output),**verification)),flush=True)
