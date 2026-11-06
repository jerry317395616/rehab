"""Isolated rehab release with verified backups and source/permission rollback."""
import argparse
import fcntl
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
O = Path('/home/zyd/frappe/operations/rehab-v11-20261106')
A = B / 'apps/rehab'

SERVICES = ['frappe-rehab-web', 'frappe-rehab-socketio', 'frappe-rehab-worker-short-default',
            'frappe-rehab-worker-long', 'frappe-rehab-scheduler', 'frappe-rehab-proxy']
USER = ['/usr/sbin/runuser', '-u', 'zyd', '--', 'env',
        'PATH=/home/zyd/.local/opt/node24/bin:/home/zyd/.local/bin:/usr/bin:/bin']


def file_hash(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def main():
    p = argparse.ArgumentParser(); p.add_argument('--commit', required=True); p.add_argument('--bundle', required=True); p.add_argument('--baseline', required=True)
    args = p.parse_args()
    release_lock = (B / "sites/.rehab-release.lock").open("a")
    fcntl.flock(release_lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    # Honor the established administration release lock as well, so independently
    # reviewed workspaces cannot stop/start the same production units concurrently.
    admin_lock = Path('/home/zyd/frappe/operations/rehab-discharge-20261102/rehab-production-release.lock').open('a')
    fcntl.flock(admin_lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    OLD = args.baseline
    assert len(OLD) == 40 and all(c in '0123456789abcdef' for c in OLD)
    assert len(args.commit) == 40 and all(c in '0123456789abcdef' for c in args.commit)
    bundle = Path(args.bundle).resolve(); assert bundle.parent == O and bundle.is_file()
    backup = O / ('antpro-v11-20261106-' + args.commit[:8] + '-backup')
    log = O / 'antpro-v11-production-release.log'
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
    def helper(action): return run([B/'env/bin/python', O/'billing_v11_site.py', action, '--backup', backup], True, B/'sites')
    def maintenance(value): run(['/home/zyd/.local/bin/bench', '--site', 'rehab.myyr.top', 'set-maintenance-mode', value], True)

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
    candidate = O/'release-candidate'
    assert run(['git', '-C', candidate, 'rev-parse', 'HEAD'], True) == args.commit
    assert not run(['git', '-C', candidate, 'status', '--porcelain'], True)
    assert file_hash(O/'billing_v11_site.py') == file_hash(candidate/'tools/billing_v11_site.py')
    assert file_hash(Path(__file__)) == file_hash(candidate/'tools/billing_v11_release.py')
    git('fetch', bundle, 'HEAD'); assert git('rev-parse', 'FETCH_HEAD') == args.commit
    git('merge-base', '--is-ancestor', OLD, args.commit)
    backup.mkdir(mode=0o700, exist_ok=False)
    os.chown(backup, A.stat().st_uid, A.stat().st_gid)
    on = stopped = False
    print('V11_BILLING_RELEASE_PREFLIGHT_OK', flush=True)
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
        checksums = {f.name: file_hash(f) for f in backup.iterdir() if f.is_file()}
        (backup/'backup-sha256.json').write_text(json.dumps(checksums, indent=2))
        print('V11_BILLING_DATABASE_AND_FILES_BACKUPS_VERIFIED', flush=True)
        assert git('rev-parse','HEAD') == OLD and not git('status','--porcelain'), 'Production source changed during backup'
        git('merge', '--ff-only', 'FETCH_HEAD')
        helper('install'); helper('verify')
        manifest = json.loads((A/'rehab/public/frontend/manifest.json').read_text())
        for filename, checksum in manifest['files'].items():
            assert file_hash(A/'rehab/public/frontend'/filename) == checksum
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
        print('V11_BILLING_ORIGIN_LOGIN_OK', flush=True)
        for path in ['/rehab/02/0'+str(c) for c in range(1,6)]+['/rehab/12/0'+str(c) for c in range(1,8)]+['/rehab/03/0'+str(c) for c in range(1,7)]+['/rehab/04/0'+str(c) for c in range(1,7)]+['/rehab/'+c for c in ('checkin-terminal','waiting-display','my-visit')]+['/rehab/07/0'+str(c) for c in range(1,6)]+['/rehab/08/0'+str(c) for c in range(1,5)]:
            status, headers, content = get(path)
            assert status in {301, 302, 303, 307, 308}, path + ': unexpected status ' + str(status)
            target = urlparse(headers['Location'])
            assert target.path == '/login' and parse_qs(target.query).get('redirect-to') == [path], path + ': login redirect did not preserve path'
        print('V11_BILLING_ORIGIN_36_DEEP_LINKS_OK', flush=True)
        for filename, checksum in manifest['files'].items():
            # Frappe serves the session shell at /rehab/, not the build's unused
            # standalone HTML. Public HTML may also be transformed by the edge.
            if not filename.endswith(('.js', '.css')): continue
            status, headers, content = get('/assets/rehab/frontend/' + filename)
            assert status == 200 and hashlib.sha256(content).hexdigest() == checksum, filename + ': origin asset status/hash mismatch ' + str(status)
        assert get('/api/method/rehab.billing_v11_api.bootstrap')[0] == 401
        assert get('/api/method/rehab.document_v10_api.bootstrap')[0] == 401
        assert get('/rehab/document-sign')[0] == 200
        assert get('/api/method/rehab.treatment_v9_api.bootstrap')[0] == 401
        assert get('/api/method/rehab.patient_v7_api.bootstrap')[0] == 401
        assert get('/api/method/rehab.admin_api.bootstrap')[0] == 401, 'Guest bootstrap was not denied'
        print('V11_BILLING_ORIGIN_LOGIN_36_DEEP_LINKS_RUNTIME_ASSET_HASHES_AND_GUEST_AUTH_VERIFIED', flush=True)
        print('V11_BILLING_PRODUCTION_RELEASED ' + args.commit, flush=True)
    except Exception as error:
        with log.open('a', encoding='utf-8') as f: traceback.print_exc(file=f)
        print('V11_BILLING_RELEASE_FAILED ' + str(error), flush=True)
        try:
            if git('rev-parse', 'HEAD') == args.commit:
                if not on: maintenance('on'); on = True
                # A multi-unit start may have partially succeeded before failing.
                # Always quiesce every unit before changing source or grants.
                run(['systemctl', 'stop', *SERVICES]); stopped = True
                assert all(state in {'inactive', 'failed'} for state in
                           run(['systemctl', 'show', '--property=ActiveState', '--value', *SERVICES]).split())
                assert not git('status', '--porcelain')
                activity=json.loads(helper('activity'))
                if activity['new_business']:
                    # Preserve new document evidence and its backend guards.
                    # Isolate only the V11 workspace; existing V7/V8/V9 stays live.
                    helper('fallback')
                    print('V11_BILLING_NEW_BUSINESS_RETAINED_NATIVE_DESK_FALLBACK',flush=True)
                else:
                    helper('restore-permissions')
                    git('reset', '--hard', OLD)
                    run(['/home/zyd/.local/bin/bench', '--site', 'rehab.myyr.top', 'clear-cache'], True)
                    helper('sync-scheduler')
            if stopped: run(['systemctl', 'start', *SERVICES])
            assert run(['systemctl', 'is-active', *SERVICES]).splitlines() == ['active'] * len(SERVICES)
            if on: maintenance('off')
            print('V11_BILLING_ROLLED_BACK_WITH_ALL_BUSINESS_HISTORY_RETAINED', flush=True)
        except Exception as recovery:
            print('V11_BILLING_MANUAL_RECOVERY_REQUIRED ' + str(recovery), flush=True)
        sys.exit(1)


if __name__ == '__main__':
    main()
