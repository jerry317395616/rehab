"""Isolated rehab release with verified backups and source/permission rollback."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import traceback
import time
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler

B = Path('/home/zyd/frappe/rehab-bench')
O = Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
A = B / 'apps/rehab'
OLD = 'fc8c6110eb51c4992d47f2efb36df6778ac2c7f1'
SERVICES = ['frappe-rehab-web', 'frappe-rehab-socketio', 'frappe-rehab-worker-short-default',
            'frappe-rehab-worker-long', 'frappe-rehab-scheduler', 'frappe-rehab-proxy']
USER = ['/usr/sbin/runuser', '-u', 'zyd', '--', 'env',
        'PATH=/home/zyd/.local/opt/node24/bin:/home/zyd/.local/bin:/usr/bin:/bin']


def main():
    p = argparse.ArgumentParser(); p.add_argument('--commit', required=True); p.add_argument('--bundle', required=True)
    args = p.parse_args()
    assert len(args.commit) == 40 and all(c in '0123456789abcdef' for c in args.commit)
    bundle = Path(args.bundle).resolve(); assert bundle.parent == O and bundle.is_file()
    backup = O / ('antpro-v9-20261106-' + args.commit[:8] + '-backup')
    log = O / 'antpro-v9-production-release.log'
    os.umask(0o077)

    def run(cmd, owner=False, cwd=B):
        result = subprocess.run((USER if owner else []) + list(map(str, cmd)), cwd=cwd,
                                text=True, capture_output=True, timeout=300)
        with log.open('a', encoding='utf-8') as f:
            f.write(result.stdout + result.stderr)
        if result.returncode:
            raise RuntimeError('Release step failed: ' + str(cmd[0]) + ' (details in private release log)')
        return result.stdout.strip()

    def git(*cmd): return run(['git', '-C', A, *cmd], True)
    def helper(action): return run([B/'env/bin/python', O/'treatment_v9_site.py', action, '--backup', backup], True, B/'sites')
    def maintenance(value):
        run(['/home/zyd/.local/bin/bench', '--site', 'rehab.myyr.top', 'set-maintenance-mode', value], True)
        current=json.loads((B/'sites/rehab.myyr.top/site_config.json').read_text())
        assert current['db_name']=='rehab_20261022' and bool(current.get('maintenance_mode'))==(value=='on')

    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, request, file, code, message, headers, target): return None

    def get(path):
        request = Request('http://127.0.0.1:17084' + path,
                          headers={'Host': 'rehab.myyr.top', 'Accept-Encoding': 'identity'})
        try: response = build_opener(ProxyHandler({}), NoRedirect).open(request, timeout=20)
        except HTTPError as error: response = error
        with response: return response.status, response.headers, response.read()

    conf = json.loads((B/'sites/rehab.myyr.top/site_config.json').read_text())
    assert conf['db_name'] == 'rehab_20261022' and not conf.get('maintenance_mode')
    assert git('rev-parse', 'HEAD') == OLD and not git('status', '--porcelain')
    assert run(['systemctl', 'is-active', *SERVICES]).splitlines() == ['active'] * len(SERVICES)
    assert get('/login')[0] == 200, 'Origin Frappe login preflight failed'
    candidate = O/'v6-candidate'
    assert run(['git', '-C', candidate, 'rev-parse', 'HEAD'], True) == args.commit
    assert not run(['git', '-C', candidate, 'status', '--porcelain'], True)
    git('fetch', bundle, 'HEAD'); assert git('rev-parse', 'FETCH_HEAD') == args.commit
    git('merge-base', '--is-ancestor', OLD, args.commit)
    backup.mkdir(mode=0o700, exist_ok=False)
    os.chown(backup, A.stat().st_uid, A.stat().st_gid)
    on = stopped = False
    print('V9_TREATMENT_RELEASE_PREFLIGHT_OK', flush=True)
    try:
        maintenance('on'); on = True
        stopped = True; run(['systemctl', 'stop', *SERVICES])
        helper('snapshot')
        run(['/home/zyd/.local/bin/bench', '--site', 'rehab.myyr.top', 'backup', '--with-files',
             '--compress', '--ignore-backup-conf', '--backup-path', backup], True)
        db = list(backup.glob('*-database.sql.gz'))
        assert len(db) == 1 and db[0].stat().st_size > 10000
        assert len(list(backup.glob('*-site_config_backup.json'))) == 1
        run(['gzip', '-t', db[0]])
        archives = list(backup.glob('*.tgz')) + list(backup.glob('*.tar.gz')) + list(backup.glob('*.tar'))
        assert len(archives) == 2
        for archive in archives:
            with tarfile.open(archive) as contents: assert contents.getmembers()
        checksums = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in backup.iterdir() if f.is_file()}
        (backup/'backup-sha256.json').write_text(json.dumps(checksums, indent=2))
        print('V9_TREATMENT_DATABASE_AND_FILES_BACKUPS_VERIFIED', flush=True)
        git('merge', '--ff-only', 'FETCH_HEAD')
        helper('install'); helper('verify')
        manifest = json.loads((A/'rehab/public/frontend/manifest.json').read_text())
        for filename, checksum in manifest['files'].items():
            assert hashlib.sha256((A/'rehab/public/frontend'/filename).read_bytes()).hexdigest() == checksum
        assert not git('status', '--porcelain')
        run(['systemctl', 'start', *SERVICES]); stopped = False
        assert run(['systemctl', 'is-active', *SERVICES]).splitlines() == ['active'] * len(SERVICES)
        maintenance('off'); on = False
        deadline=time.monotonic()+60;status=None
        while True:
            try:status,headers,content=get('/login')
            except OSError:status=None;content=b''
            if status==200 and b'<html' in content.lower():break
            if time.monotonic()>=deadline:raise RuntimeError('Origin Frappe login did not become ready: '+str(status))
            time.sleep(1)
        print('V9_TREATMENT_ORIGIN_LOGIN_OK', flush=True)
        for path in ['/rehab/02/0'+str(c) for c in range(1,6)]+['/rehab/12/0'+str(c) for c in range(1,8)]+['/rehab/03/0'+str(c) for c in range(1,7)]+['/rehab/04/0'+str(c) for c in range(1,7)]+['/rehab/'+c for c in ('checkin-terminal','waiting-display','my-visit')]:
            status, headers, content = get(path)
            assert status in {301, 302, 303, 307, 308}, path + ': unexpected status ' + str(status)
            target = urlparse(headers['Location'])
            assert target.path == '/login' and parse_qs(target.query).get('redirect-to') == [path], path + ': login redirect did not preserve path'
        print('V9_TREATMENT_ORIGIN_27_DEEP_LINKS_OK', flush=True)
        for filename, checksum in manifest['files'].items():
            # Frappe serves the session shell at /rehab/, not the build's unused
            # standalone HTML. Public HTML may also be transformed by the edge.
            if not filename.endswith(('.js', '.css')): continue
            status, headers, content = get('/assets/rehab/frontend/' + filename)
            assert status == 200 and hashlib.sha256(content).hexdigest() == checksum, filename + ': origin asset status/hash mismatch ' + str(status)
        assert get('/api/method/rehab.treatment_v9_api.bootstrap')[0] == 401
        assert get('/api/method/rehab.patient_v7_api.bootstrap')[0] == 401
        assert get('/api/method/rehab.admin_api.bootstrap')[0] == 401, 'Guest bootstrap was not denied'
        print('V9_TREATMENT_ORIGIN_LOGIN_27_DEEP_LINKS_RUNTIME_ASSET_HASHES_AND_GUEST_AUTH_VERIFIED', flush=True)
        print('V9_TREATMENT_PRODUCTION_RELEASED ' + args.commit, flush=True)
    except Exception as error:
        with log.open('a', encoding='utf-8') as f: traceback.print_exc(file=f)
        print('V9_TREATMENT_RELEASE_FAILED ' + str(error), flush=True)
        try:
            # Re-establish isolation even when the failed command partially
            # changed maintenance/service state before returning an error.
            on=True
            try: maintenance('on')
            finally:
                stopped=True;run(['systemctl','stop',*SERVICES])
            head=git('rev-parse','HEAD')
            assert head in {OLD,args.commit},'Unexpected source head during recovery'
            if (backup/'treatment-before.json').exists():
                helper('restore-permissions')
            else:
                assert head==OLD,'Missing permission baseline after source activation'
            if head == args.commit:
                assert not git('status', '--porcelain')
                activity=json.loads(helper('activity'))
                if activity['new_business']:
                    # Keep the new backend guards for newly entered scoped holds
                    # and clinical evidence; only redirect the SPA to native Desk.
                    helper('fallback')
                    print('V9_TREATMENT_NEW_BUSINESS_RETAINED_NATIVE_DESK_FALLBACK',flush=True)
                else:
                    git('reset', '--hard', OLD)
                    run(['/home/zyd/.local/bin/bench', '--site', 'rehab.myyr.top', 'clear-cache'], True)
                    helper('sync-scheduler')
            if stopped: run(['systemctl', 'start', *SERVICES]); stopped=False
            assert run(['systemctl', 'is-active', *SERVICES]).splitlines() == ['active'] * len(SERVICES)
            if on: maintenance('off');on=False
            print('V9_TREATMENT_ROLLED_BACK_WITH_ALL_BUSINESS_HISTORY_RETAINED', flush=True)
        except Exception as recovery:
            with log.open('a',encoding='utf-8') as f:traceback.print_exc(file=f)
            # Never reopen an unverified permission/source state. Retry both
            # isolation operations independently if recovery itself failed.
            try:maintenance('on')
            except Exception:
                with log.open('a',encoding='utf-8') as f:traceback.print_exc(file=f)
            try:run(['systemctl','stop',*SERVICES])
            except Exception:
                with log.open('a',encoding='utf-8') as f:traceback.print_exc(file=f)
            print('V9_TREATMENT_MANUAL_RECOVERY_REQUIRED ' + str(recovery), flush=True)
        sys.exit(1)


if __name__ == '__main__':
    main()
