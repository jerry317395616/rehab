"""Release the integrated app, with full backup and compare-and-swap rollback."""
import argparse
import fcntl
import hashlib
import json
import os
import subprocess
import sys
import tarfile
import time
import traceback
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

B = Path('/home/zyd/frappe/rehab-bench')
O = B.parent/'operations/rehab-integrated-v15'
A = B/'apps/rehab'
C = O/'candidate'
S = 'rehab.myyr.top'
QA = 'test_rehab_release_v15_20261106'
CONFIG = B/'sites'/S/'site_config.json'
BENCH = '/home/zyd/.local/bin/bench'
USER = ['runuser','-u','zyd','--','env','PATH=/home/zyd/.local/opt/node24/bin:/home/zyd/.local/bin:/usr/bin:/bin']
SERVICES = ('frappe-rehab-web','frappe-rehab-socketio','frappe-rehab-worker-short-default',
            'frappe-rehab-worker-long','frappe-rehab-scheduler','frappe-rehab-proxy','frappe-rehab-video-worker')
DISPATCH = ('frappe-rehab-alert-dispatch','frappe-rehab-wecom-dispatch','frappe-rehab-wechat-dispatch')
TIMERS = tuple(x+'.timer' for x in DISPATCH)
FLAG = 'rehab_discipline_operations_enabled'
ROUTES = ['/rehab', '/rehab/06/01', '/rehab/06/05'] + [f'/rehab/{group}/{i:02}' for group,count in
    [('01',3),('02',5),('03',6),('04',6),('05',6),('07',5),('08',4),('09',4),('10',3),('12',10)]
    for i in range(1,count+1)] + ['/rehab/06/02','/rehab/06/03','/rehab/11/02','/rehab/11/03',
                                '/rehab/checkin-terminal','/rehab/waiting-display','/rehab/my-visit','/rehab/my-education']


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def manifest(root):
    directory = (root/'rehab/public/frontend').resolve()
    value = json.loads((directory/'manifest.json').read_text())
    assert value['schema']==1 and value['version'].startswith('v15-integrated-')
    assert value['files'] and value['scripts']
    for name, expected in value['files'].items():
        file=(directory/name).resolve()
        assert file.is_relative_to(directory) and file.is_file() and sha(file)==expected, name
    return value


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


def probes(root, port, host):
    opener=build_opener(ProxyHandler({}),NoRedirect)
    def get(path):
        q=Request(f'http://127.0.0.1:{port}'+path,headers={'Host':host,'Accept-Encoding':'identity'})
        try:
            r=opener.open(q,timeout=12)
        except HTTPError as e:
            r=e
        with r:
            return r.status,r.headers,r.read()
    deadline=time.monotonic()+75
    while True:
        try:
            status, _, body=get('/login')
            if status==200 and b'admin_login_help.js' in body:
                break
        except OSError:
            pass
        if time.monotonic()>=deadline:
            raise RuntimeError('登录入口未恢复')
        time.sleep(2)
    for path in ROUTES:
        status, headers, _=get(path)
        target=urlparse(headers.get('Location',''))
        assert status in (301,302,303,307,308) and target.path=='/login' and (
            parse_qs(target.query).get('redirect-to')==[path]), path
    for path in ('/rehab/document-sign','/rehab/vr-prepare','/rehab-login-help'):
        assert get(path)[0]==200, path
    apis=('workbench_v15_api.bootstrap','specialty_v14_api.bootstrap','operations_v13_api.bootstrap',
          'billing_v11_api.bootstrap','document_v10_api.bootstrap','admin_api.bootstrap','followup_workspace_api.options','followup_workspace_api.queue',
          'followup_workspace_api.bank_options','followup_workspace_api.bank_queue',
          'workbench_workspace_api.options','workbench_workspace_api.queue',
          'message_workspace_api.options','message_workspace_api.queue',
          'department_workspace_api.options','department_workspace_api.overview',
          'nursing_workspace_api.options','nursing_workspace_api.queue',
          'nursing_workspace_api.sheet_preview','ward_nursing_api.detail',
          'assessment_workspace_api.options','assessment_workspace_api.queue')
    for name in apis:
        status, _, body=get('/api/method/rehab.'+name)
        expected=(401,403) if name.startswith(('followup_workspace_api.','workbench_workspace_api.','message_workspace_api.','department_workspace_api.','nursing_workspace_api.','ward_nursing_api.','assessment_workspace_api.')) else (401,)
        assert status in expected and not isinstance(json.loads(body).get('message'),(list,dict)), name
    for name in ('workbench_v15_api.task?kind=assessment&name=not-owned','operations_v13_api.detail?section=10/02&name=not-owned',
                 'specialty_v14_api.options?menu=01'):
        assert get('/api/method/rehab.'+name)[0] in (401,403,405), name
    files=0
    for name,digest in manifest(root)['files'].items():
        if name.endswith(('.js','.css')):
            status, _, body=get('/assets/rehab/frontend/'+name)
            assert status==200 and hashlib.sha256(body).hexdigest()==digest, name
            files+=1
    return dict(protected_routes=len(ROUTES),public_routes=3,assets=files,guest_bootstrap_checks=len(apis))


def main():
    p=argparse.ArgumentParser()
    p.add_argument('mode',choices=('qa','preflight','deploy'))
    p.add_argument('--base',required=True)
    p.add_argument('--commit',required=True)
    p.add_argument('--bundle',required=True)
    args=p.parse_args()
    assert all(len(x)==40 and all(c in '0123456789abcdef' for c in x) for x in (args.base,args.commit))
    assert args.base!=args.commit and os.getuid()==0
    bundle=Path(args.bundle).resolve()
    assert bundle.parent==O and bundle.is_file()
    os.umask(0o077)
    output=O/(f'{args.mode}-{time.strftime("%Y%m%d-%H%M%S")}-{args.commit[:10]}')
    output.mkdir(mode=0o700)
    os.chown(output,C.stat().st_uid,C.stat().st_gid)
    log=output/'steps.log'
    def run(command,owner=False,timeout=240,cwd=B):
        result=subprocess.run((USER if owner else [])+list(map(str,command)),cwd=cwd,
            stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,errors='replace',timeout=timeout)
        with log.open('a',encoding='utf-8') as stream:
            stream.write(result.stdout)
        if result.returncode:
            raise RuntimeError(f'{Path(command[0]).name} step failed ({result.returncode}); private log: {log}')
        return result.stdout.strip()
    def git(root,*command):
        return run(['git','-C',root,*command],owner=True)
    def exact(root,expected):
        assert git(root,'rev-parse','HEAD')==expected and not git(root,'status','--porcelain'), f'unexpected checkout: {root}'
    def command(*parts):
        return run(parts)
    def active(names):
        assert command('systemctl','is-active',*names).splitlines()==['active']*len(names)
    def maintenance(on):
        run([BENCH,'--site',S,'set-maintenance-mode','on' if on else 'off'],owner=True)
        v=json.loads(CONFIG.read_text())
        assert v['db_name']=='rehab_20261022' and bool(v.get('maintenance_mode'))==on
    def flag(site,value):
        if value is None:
            script="""import json, os, sys, tempfile
from pathlib import Path
p=Path(sys.argv[1])
d=json.loads(p.read_text())
assert d['db_name']=='rehab_20261022'
d.pop(sys.argv[2],None)
fd,path=tempfile.mkstemp(prefix='.v15-recovery-',dir=p.parent)
with os.fdopen(fd,'w') as out:
    json.dump(d,out,indent=2)
    out.write('\\n')
os.replace(path,p)
"""
            assert site==S
            run(['python3','-c',script,CONFIG,FLAG],owner=True)
        else:
            run([BENCH,'--site',site,'set-config',FLAG,str(value),'--parse'],owner=True)
    def migrate(site,root):
        run(['env','PYTHONPATH='+str(root),BENCH,'--site',site,'migrate','--skip-search-index'],owner=True,timeout=1200)
    def check(site,root):
        value=run(['env','PYTHONPATH='+str(root),B/'env/bin/python',C/'tools/integrated_v15_site.py',site,root],
            owner=True,cwd=B/'sites')
        return json.loads(value.splitlines()[-1])
    def switch(old,new):
        exact(A,old)
        # Keep the repo's branch identity and reject any concurrent revision.
        git(A,'update-ref','-m','Integrated V15 release','HEAD',new,old)
        git(A,'read-tree','-u','-m',old,new)
        exact(A,new)
    def result(data):
        (output/'verification.json').write_text(json.dumps(data,ensure_ascii=False,indent=2))
        print(json.dumps(dict(location=str(output),**data),ensure_ascii=False),flush=True)

    exact(C,args.commit)
    git(C,'merge-base','--is-ancestor',args.base,args.commit)
    manifest(C)
    if args.mode=='qa':
        v=json.loads((B/'sites'/QA/'site_config.json').read_text())
        assert v['db_name']==QA and v.get('pause_scheduler') and v.get('mute_emails')
        flag(QA,1)
        migrate(QA,C)
        metadata=check(QA,C)
        command('systemctl','restart','rehab-integrated-v15-qa-web')
        web=probes(C,18123,'127.0.0.1:18123')
        auth=run(['python3',C/'tools/integrated_v15_http_qa.py'],owner=True,timeout=300)
        result(dict(stage='qa',commit=args.commit,metadata=metadata,**web,**json.loads(auth.splitlines()[-1])))
        return

    locks=[]
    for path in (B/'sites/.rehab-release.lock',B.parent/'operations/rehab-discharge-20261102/rehab-production-release.lock'):
        handle=path.open('a')
        fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        locks.append(handle)
    before=json.loads(CONFIG.read_text())
    assert before['db_name']=='rehab_20261022' and not before.get('maintenance_mode') and not before.get('rehab_pro_frontend_disabled')
    exact(A,args.base)
    active(SERVICES)
    for service in (*SERVICES,*DISPATCH):
        assert Path(command('systemctl','show',service,'-p','WorkingDirectory','--value')).resolve()==B
    timer_states={x:command('systemctl','show',x,'-p','ActiveState','--value') for x in TIMERS}
    assert all(x in ('active','inactive') for x in timer_states.values())
    git(A,'fetch',bundle,'HEAD')
    assert git(A,'rev-parse','FETCH_HEAD')==args.commit
    git(A,'merge-base','--is-ancestor',args.base,args.commit)
    if args.mode=='preflight':
        result(dict(stage='preflight',base=args.base,commit=args.commit,assets=manifest(C)['version']))
        return

    def resume_timers():
        previously_active=[k for k,v in timer_states.items() if v=='active']
        if previously_active:
            command('systemctl','start',*previously_active)
        for k,v in timer_states.items():
            assert command('systemctl','show',k,'-p','ActiveState','--value')==v
    source_touched=False
    activated=False
    try:
        print('Production preflight passed; preparing consistent backup',flush=True)
        maintenance(True)
        command('systemctl','stop',*TIMERS,*DISPATCH,*SERVICES)
        exact(A,args.base)
        run([BENCH,'--site',S,'backup','--with-files','--compress','--ignore-backup-conf',
             '--backup-path',output],owner=True,timeout=2700)
        database=list(output.glob('*-database.sql.gz'))
        archives=[f for f in output.iterdir() if f.name.endswith(('.tgz','.tar.gz','.tar'))]
        assert len(database)==1 and database[0].stat().st_size>10000
        assert len(archives)==2 and len(list(output.glob('*-site_config_backup.json')))==1
        run(['gzip','-t',database[0]],timeout=1800)
        for archive in archives:
            with tarfile.open(archive) as t:
                assert t.getmembers()
        # Bench's private archive covers private/files. The signing registry is
        # deliberately outside that web-served directory and needs its own
        # consistent backup while every writer is stopped.
        adapter_root=B/'sites'/S/'private'/'rehab-demo-adapters'
        if adapter_root.exists():
            assert adapter_root.is_dir() and not adapter_root.is_symlink()
            entries=list(adapter_root.iterdir())
            assert all(p.is_file() and not p.is_symlink() and p.stat().st_size<=2_000_000 for p in entries)
            adapter_archive=output/'rehab-demo-adapters.tar.gz'
            with tarfile.open(adapter_archive,'w:gz') as archive:
                archive.add(adapter_root,arcname='private/rehab-demo-adapters',recursive=True)
            adapter_archive.chmod(0o600)
            with tarfile.open(adapter_archive) as archive:
                members=archive.getmembers()
                assert len(members)==len(entries)+1
                assert all(m.name=='private/rehab-demo-adapters' or
                           m.name.startswith('private/rehab-demo-adapters/') and m.isfile()
                           for m in members)
            archives.append(adapter_archive)
        checksums={f.name:sha(f) for f in [*database,*archives,*output.glob('*-site_config_backup.json')]}
        (output/'backup-sha256.json').write_text(json.dumps(checksums,indent=2))
        print('Database and public/private archives verified',flush=True)
        exact(C,args.commit)
        source_touched=True
        switch(args.base,args.commit)
        flag(S,1)
        migrate(S,A)
        metadata=check(S,A)
        manifest(A)
        exact(A,args.commit)
        print('Schema migration and active feature metadata verified',flush=True)
        proxy_buffers=json.loads(command('python3',C/'tools/nginx_private_buffers.py'))
        command('systemctl','start',*SERVICES)
        active(SERVICES)
        maintenance(False)
        activated=True
        live=probes(A,17084,S)
        resume_timers()
        exact(A,args.commit)
        result(dict(stage='deployed',commit=args.commit,previous=args.base,backup_files=len(checksums),
                    dispatch_timers_restored=True,proxy_buffers=proxy_buffers,metadata=metadata,**live))
    except Exception as error:
        with log.open('a',encoding='utf-8') as stream:
            traceback.print_exc(file=stream)
        print(f'Release verification failed: {error}',flush=True)
        if activated:
            # Once traffic resumed, a restore can discard newly committed
            # operations. Keep the verified migration and live service intact.
            try:
                resume_timers()
            finally:
                result(dict(stage='active-needs-verification',commit=args.commit,previous=args.base))
        else:
            try:
                head=git(A,'rev-parse','HEAD')
                assert head in (args.base,args.commit)
                if head==args.commit:
                    switch(args.commit,args.base)
                elif source_touched:
                    exact(A,args.base)
                flag(S,None if before.get(FLAG) is None else int(bool(before[FLAG])))
                if source_touched:
                    migrate(S,A)
                command('systemctl','start',*SERVICES)
                active(SERVICES)
                maintenance(False)
                resume_timers()
                result(dict(stage='rolled-back',commit=args.base,failed_candidate=args.commit))
            except Exception:
                with log.open('a',encoding='utf-8') as stream:
                    traceback.print_exc(file=stream)
                print('Automatic rollback did not complete; inspect the private release log',flush=True)
        sys.exit(1)
    finally:
        for handle in locks:
            handle.close()


if __name__=='__main__':
    main()
