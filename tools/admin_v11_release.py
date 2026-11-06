"""Reviewed, compare-and-swap release of only the rehab V11 administration app.

--qa only installs/verifies metadata on the isolated site and probes its loopback
web service. It never switches production source or controls production services.
Production execution is an explicit final step by the coordinating operator.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import time
import traceback
from urllib.error import HTTPError
from urllib.parse import parse_qs,urlparse
from urllib.request import HTTPRedirectHandler,ProxyHandler,Request,build_opener

B=Path('/home/zyd/frappe/rehab-bench')
O=Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
A=B/'apps/rehab'
CANDIDATE=O/'admin-v11-candidate'
PROD_SITE='rehab.myyr.top'
QA_SITE='test_rehab_adminv11_20261106'
SERVICES=('frappe-rehab-web','frappe-rehab-socketio','frappe-rehab-worker-short-default',
          'frappe-rehab-worker-long','frappe-rehab-scheduler','frappe-rehab-proxy','frappe-rehab-video-worker')
DISPATCH=('frappe-rehab-alert-dispatch','frappe-rehab-wecom-dispatch','frappe-rehab-wechat-dispatch')
TIMERS=tuple(name+'.timer' for name in DISPATCH)
USER=['/usr/sbin/runuser','-u','zyd','--','env','PATH=/home/zyd/.local/opt/node24/bin:/home/zyd/.local/bin:/usr/bin:/bin']
ROUTES=['/rehab']+['/rehab/02/0'+str(i) for i in range(1,6)]+[f'/rehab/12/{i:02}' for i in range(1,11)]+['/rehab/03/0'+str(i) for i in range(1,7)]+['/rehab/04/0'+str(i) for i in range(1,7)]+['/rehab/'+p for p in ('checkin-terminal','waiting-display','my-visit')]
ROUTES+=['/rehab/07/0'+str(i) for i in range(1,6)]
ROUTES+=['/rehab/08/0'+str(i) for i in range(1,5)]
assert len(ROUTES)==40


def sha(path):
    value=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):value.update(chunk)
    return value.hexdigest()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,request,file,code,message,headers,target):return None


def manifest(root):
    directory=(root/'rehab/public/frontend').resolve()
    result=json.loads((directory/'manifest.json').read_text())
    assert result['schema']==1 and str(result['version']).startswith('v11-administration-')
    assert isinstance(result['files'],dict) and result['files']
    for name,checksum in result['files'].items():
        target=(directory/name).resolve()
        assert not Path(name).is_absolute() and target.is_relative_to(directory) and target.is_file()
        assert sha(target)==checksum,'Candidate frontend hash mismatch: '+name
    return result


def origin_checks(root,host,port):
    def get(path):
        headers={'Accept-Encoding':'identity'}
        if host:headers['Host']=host
        request=Request('http://127.0.0.1:'+str(port)+path,headers=headers)
        try:reply=build_opener(ProxyHandler({}),NoRedirect).open(request,timeout=20)
        except HTTPError as error:reply=error
        with reply:return reply.status,reply.headers,reply.read()
    deadline=time.monotonic()+55
    while True:
        try:status,headers,content=get('/login')
        except OSError:status=None;content=b''
        if status==200 and b'<html' in content.lower():break
        if time.monotonic()>=deadline:raise RuntimeError('Frappe login did not become ready')
        time.sleep(1)
    assert b'admin_login_help.js' in content,'Frappe login is missing the app-owned help link script'
    for path in ROUTES:
        status,headers,content=get(path)
        assert status in {301,302,303,307,308},'Guest deep link did not redirect: '+path
        target=urlparse(headers['Location'])
        assert target.path=='/login' and parse_qs(target.query).get('redirect-to')==[path], 'Deep link lost its exact login return path: '+path
    status,headers,content=get('/rehab-login-help')
    assert status==200 and '医院账号登录与认证异常'.encode() in content
    assert '本页不代办启用'.encode() in content and b'<input' not in content.lower()
    for path in ('/api/method/rehab.admin_api.bootstrap','/api/method/rehab.patient_v7_api.bootstrap',
                 '/api/method/rehab.clinical_v8_api.bootstrap','/api/method/rehab.treatment_v9_api.bootstrap',
                 '/api/method/rehab.document_v10_api.bootstrap',
                 '/api/method/rehab.billing_v11_api.bootstrap',
                 '/api/method/rehab.admin_v11_api.workspace?module=05&view=12-05-01'):
        status,headers,content=get(path)
        expected=403 if 'admin_v11_api.workspace' in path else 401
        assert status==expected,'Guest API access was not denied: '+path
        body=json.loads(content)
        assert body.get('exc_type')==('PermissionError' if expected==403 else 'AuthenticationError')
        assert not isinstance(body.get('message'),(dict,list)),'Guest refusal contains business data'
    status,headers,content=get('/rehab/document-sign')
    assert status==200 and b'<html' in content.lower(),'V10 public signing shell is unavailable'
    for name,checksum in manifest(root)['files'].items():
        if not name.endswith(('.js','.css')):continue
        status,headers,content=get('/assets/rehab/frontend/'+name)
        assert status==200 and hashlib.sha256(content).hexdigest()==checksum,'Runtime asset hash mismatch: '+name
    status,headers,content=get('/assets/rehab/js/admin_login_help.js?v=20261106')
    assert status==200 and hashlib.sha256(content).hexdigest()==sha(root/'rehab/public/js/admin_login_help.js')
    return dict(protected_routes=len(ROUTES),total_rehab_routes=len(ROUTES)+1,public_signing_shell=True,public_login_help=True,guest_guards=7,asset_hashes=True)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--commit',required=True);parser.add_argument('--base',required=True);parser.add_argument('--bundle');parser.add_argument('--qa',action='store_true');parser.add_argument('--preflight',action='store_true')
    args=parser.parse_args();assert len(args.commit)==40 and all(c in '0123456789abcdef' for c in args.commit)
    OLD=args.base
    assert len(OLD)==40 and all(c in '0123456789abcdef' for c in OLD) and OLD!=args.commit
    assert args.qa or args.bundle,'Production requires the reviewed exact-commit Git bundle'
    os.umask(0o077)
    stamp=time.strftime('%Y%m%d-%H%M%S')
    backup=O/('admin-v11-'+('qa-' if args.qa else 'release-')+stamp+'-'+args.commit[:10])
    log=O/('admin-v11-'+('qa' if args.qa else 'production')+'-release.log')
    def run(command,owner=False,cwd=B,timeout=300):
        value=subprocess.run((USER if owner else [])+list(map(str,command)),cwd=cwd,text=True,capture_output=True,timeout=timeout)
        with log.open('a',encoding='utf-8') as stream:stream.write(value.stdout+value.stderr)
        if value.returncode:raise RuntimeError('Release step failed: '+str(command[0])+'; details are in the private release log')
        return value.stdout.strip()
    def git(root,*command):return run(['git','-C',root,*command],True)
    def exact(root,head):
        assert git(root,'rev-parse','HEAD')==head,'Source HEAD changed concurrently; refusing to overwrite it'
        assert not git(root,'status','--porcelain'),'Source tree changed concurrently; refusing to overwrite it'
    def helper(action,commit):
        command=['env','PYTHONPATH='+str(CANDIDATE if args.qa else A),str(B/'env/bin/python'),str(backup/'admin_v11_site.py'),action,'--backup',str(backup),'--base',OLD,'--expected-commit',commit]+(['--qa'] if args.qa else [])
        return run(command,True,B/'sites',600)
    def maintenance(value):
        assert not args.qa
        run(['/home/zyd/.local/bin/bench','--site',PROD_SITE,'set-maintenance-mode',value],True)
        current=json.loads((B/'sites'/PROD_SITE/'site_config.json').read_text())
        assert current['db_name']=='rehab_20261022' and bool(current.get('maintenance_mode'))==(value=='on')
    def other_services():
        units=run(['systemctl','list-units','--all','--type=service','--no-legend','--plain']).splitlines()
        names=sorted(row.split()[0] for row in units if row.split() and ('frappe' in row.split()[0] or 'child' in row.split()[0]) and row.split()[0].removesuffix('.service') not in (*SERVICES,*DISPATCH))
        result={}
        for name in names:
            kind=run(['systemctl','show',name,'--property=Type','--value'])
            # A timer's normal oneshot invocation is not a hospital server restart.
            # Keep its identity under observation without freezing its normal clock.
            properties='LoadState,FragmentPath,Type' if kind=='oneshot' else 'LoadState,Type,ActiveState,MainPID,ExecMainStartTimestampMonotonic'
            result[name]=run(['systemctl','show',name,'--property='+properties])
        return result
    def dispatch_states():
        for name in (*SERVICES,*DISPATCH):
            directory=run(['systemctl','show',name,'--property=WorkingDirectory','--value'])
            assert Path(directory).resolve()==B,'Service does not belong to the rehab bench: '+name
        values={}
        for name in TIMERS:
            assert run(['systemctl','show',name,'--property=LoadState','--value'])=='loaded'
            assert run(['systemctl','show',name,'--property=Triggers','--value'])==name.removesuffix('.timer')+'.service'
            state=run(['systemctl','show',name,'--property=ActiveState','--value'])
            assert state in {'active','inactive'},'Timer is transitioning; retry before maintenance: '+name
            values[name]=state
        return values
    def pause_dispatch():
        run(['systemctl','stop',*TIMERS])
        run(['systemctl','stop',*DISPATCH])
    def resume_dispatch(before):
        names=[name for name,state in before.items() if state=='active']
        if names:run(['systemctl','start',*names])
        for name,state in before.items():
            assert run(['systemctl','show',name,'--property=ActiveState','--value'])==state,'Original dispatch timer state was not restored'
    def switch(expected,target):
        # Atomic compare-and-swap of the Git ref; read-tree refuses dirty local
        # changes instead of force-resetting another operator's source/worktree.
        exact(A,expected)
        git(A,'update-ref','-m','V11 reviewed administration release','HEAD',target,expected)
        assert git(A,'rev-parse','HEAD')==target
        git(A,'read-tree','-u','-m',expected,target)
        exact(A,target)

    # Both modes verify the candidate before importing its helper or metadata.
    exact(CANDIDATE,args.commit);manifest(CANDIDATE)
    git(CANDIDATE,'merge-base','--is-ancestor',OLD,args.commit)
    backup.mkdir(mode=0o700,exist_ok=False);os.chown(backup,CANDIDATE.stat().st_uid,CANDIDATE.stat().st_gid)
    pinned=backup/'admin_v11_site.py'
    pinned.write_bytes((CANDIDATE/'tools/admin_v11_site.py').read_bytes());os.chown(pinned,CANDIDATE.stat().st_uid,CANDIDATE.stat().st_gid)
    assert sha(pinned)==sha(CANDIDATE/'tools/admin_v11_site.py');exact(CANDIDATE,args.commit)
    if args.qa:
        helper('snapshot',args.commit);helper('install',args.commit);helper('verify',args.commit)
        result=origin_checks(CANDIDATE,None,18115)
        exact(CANDIDATE,args.commit)
        (backup/'qa-verification.json').write_text(json.dumps(dict(commit=args.commit,production_touched=False,**result),indent=2))
        print('V11_ADMIN_QA_METADATA_AND_41_ROUTES_VERIFIED '+str(backup),flush=True);return

    lock=os.open(O/'rehab-production-release.lock',os.O_WRONLY|os.O_CREAT,0o600)
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    bundle=Path(args.bundle).resolve();assert bundle.parent==O and bundle.is_file()
    config=json.loads((B/'sites'/PROD_SITE/'site_config.json').read_text())
    assert config['db_name']=='rehab_20261022' and not config.get('maintenance_mode') and not config.get('rehab_pro_frontend_disabled')
    exact(A,OLD)
    assert run(['systemctl','is-active',*SERVICES]).splitlines()==['active']*len(SERVICES)
    peers=other_services();timers=dispatch_states()
    git(A,'fetch',bundle,'HEAD');assert git(A,'rev-parse','FETCH_HEAD')==args.commit
    git(A,'merge-base','--is-ancestor',OLD,args.commit);exact(A,OLD)
    (backup/'release-input.json').write_text(json.dumps(dict(base=OLD,commit=args.commit,bundle_sha256=sha(bundle),peer_services=peers,dispatch_timers=timers,controlled_services=list(SERVICES),restore_targets=config.get('rehab_admin_restore_targets') or []),indent=2))
    if args.preflight:
        os.close(lock)
        print('V11_ADMIN_READ_ONLY_PRODUCTION_PREFLIGHT_OK '+str(backup),flush=True);return
    changed=False
    print('V11_ADMIN_PRODUCTION_PREFLIGHT_OK',flush=True)
    try:
        exact(A,OLD);exact(CANDIDATE,args.commit)
        maintenance('on');pause_dispatch();run(['systemctl','stop',*SERVICES])
        exact(A,OLD);assert other_services()==peers,'Another hospital service changed during isolation'
        helper('snapshot',OLD)
        run(['/home/zyd/.local/bin/bench','--site',PROD_SITE,'backup','--with-files','--compress','--ignore-backup-conf','--backup-path',backup],True,timeout=3600)
        databases=list(backup.glob('*-database.sql.gz'));assert len(databases)==1 and databases[0].stat().st_size>10000
        assert len(list(backup.glob('*-site_config_backup.json')))==1
        run(['gzip','-t',databases[0]],timeout=1800)
        archives=[path for path in backup.iterdir() if path.name.endswith(('.tgz','.tar.gz','.tar'))]
        assert len(archives)==2,'Expected complete public and private file backups'
        for archive in archives:
            with tarfile.open(archive) as contents:assert contents.getmembers()
            if archive.name.endswith(('.gz','.tgz')):run(['gzip','-t',archive],timeout=1800)
        (backup/'backup-sha256.json').write_text(json.dumps({path.name:sha(path) for path in backup.iterdir() if path.is_file()},indent=2))
        exact(A,OLD);exact(CANDIDATE,args.commit);assert other_services()==peers
        print('V11_ADMIN_COMPLETE_DATABASE_AND_FILES_BACKUPS_VERIFIED',flush=True)
        switch(OLD,args.commit);changed=True
        helper('install',args.commit);helper('verify',args.commit);manifest(A);exact(A,args.commit)
        assert other_services()==peers
        run(['systemctl','start',*SERVICES]);assert run(['systemctl','is-active',*SERVICES]).splitlines()==['active']*len(SERVICES)
        maintenance('off')
        resume_dispatch(timers)
        verification=origin_checks(A,PROD_SITE,17084)
        exact(A,args.commit);assert other_services()==peers
        (backup/'release-verification.json').write_text(json.dumps(dict(commit=args.commit,peer_services_unchanged=True,dispatch_timers_restored=True,**verification),indent=2))
        print('V11_ADMIN_PRODUCTION_RELEASED '+args.commit,flush=True)
    except Exception as error:
        with log.open('a',encoding='utf-8') as stream:traceback.print_exc(file=stream)
        print('V11_ADMIN_RELEASE_FAILED '+str(error),flush=True)
        try:
            try:maintenance('on')
            finally:pause_dispatch();run(['systemctl','stop',*SERVICES])
            head=git(A,'rev-parse','HEAD')
            assert head in {OLD,args.commit},'Concurrent production HEAD detected; manual recovery required, source untouched'
            exact(A,head)
            if (backup/'admin-before.json').exists():
                activity=json.loads(helper('activity',head))
                if activity['new_business']:
                    assert head==args.commit,'Business changed before this release activated; require manual review'
                    helper('fallback',head)
                    print('V11_ADMIN_NEW_BUSINESS_RETAINED_WITH_NATIVE_DESK_FALLBACK',flush=True)
                else:
                    helper('restore-permissions',head)
                    if head==args.commit:switch(args.commit,OLD);head=OLD
                    helper('restore-location',head);helper('sync-scheduler',head)
            else:assert head==OLD and not changed,'No metadata baseline available for activated source'
            exact(A,head)
            run(['systemctl','start',*SERVICES]);assert run(['systemctl','is-active',*SERVICES]).splitlines()==['active']*len(SERVICES)
            maintenance('off')
            resume_dispatch(timers)
            if other_services()!=peers:print('V11_ADMIN_PEER_CHANGE_RECORDED_OWN_SERVICE_RECOVERED',flush=True)
            print('V11_ADMIN_RECOVERY_COMPLETE_BUSINESS_HISTORY_PRESERVED',flush=True)
        except Exception as recovery:
            with log.open('a',encoding='utf-8') as stream:traceback.print_exc(file=stream)
            try:maintenance('on')
            except Exception:pass
            try:pause_dispatch();run(['systemctl','stop',*SERVICES])
            except Exception:pass
            print('V11_ADMIN_MANUAL_RECOVERY_REQUIRED '+str(recovery),flush=True)
        sys.exit(1)
    finally:os.close(lock)


if __name__=='__main__':main()
