"""Provision the V14 loopback QA copy and install only its specialty metadata."""
import argparse
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess

BENCH = Path('/home/zyd/frappe/rehab-bench')
OPS = Path('/home/zyd/frappe/operations/rehab-v14-20261106')
OLD = 'test_rehab_v10_20261106'
NEW = 'test_rehab_v14_20261106'


def clone():
    source = BENCH / 'sites' / OLD
    target = BENCH / 'sites' / NEW
    config = json.loads((source / 'site_config.json').read_text())
    assert config['db_name'] == OLD and config.get('pause_scheduler') and config.get('mute_emails')
    assert not target.exists()
    OPS.mkdir(exist_ok=True, mode=0o700)
    os.umask(0o077)
    password = secrets.token_hex(24)
    sql = (f"CREATE DATABASE `{NEW}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci; "
           f"CREATE USER '{NEW}'@'localhost' IDENTIFIED BY '{password}'; "
           f"GRANT ALL ON `{NEW}`.* TO '{NEW}'@'localhost';")
    subprocess.run(['mariadb'], input=sql.encode(), check=True, capture_output=True)
    with subprocess.Popen(['mariadb-dump', '--single-transaction', '--skip-lock-tables', OLD], stdout=subprocess.PIPE) as proc:
        subprocess.run(['mariadb', NEW], stdin=proc.stdout, check=True)
        assert proc.wait() == 0
    target.mkdir()
    for folder in ('private', 'public', 'logs'):
        if (source / folder).exists():
            shutil.copytree(source / folder, target / folder)
        else:
            (target / folder).mkdir()
    config.update(db_name=NEW, db_user=NEW, db_password=password, pause_scheduler=1, mute_emails=1,
                  maintenance_mode=0, developer_mode=0, host_name='http://127.0.0.1:18099',
                  rehab_specialty_frontend_disabled=0, rehab_specialty_provider=None)
    (target / 'site_config.json').write_text(json.dumps(config, indent=2))
    subprocess.run(['chown', '-R', 'zyd:zyd', str(target)], check=True)
    subprocess.run(['chown', 'zyd:zyd', str(OPS)], check=True)
    print('V14_ISOLATED_QA_CREATED')


def install():
    import frappe
    import rehab
    from rehab.specialty_v14_install import install as install_metadata
    from rehab.specialty_v14_models import PRIVATE_TYPES
    assert Path(rehab.__file__).resolve().is_relative_to(OPS / 'candidate')
    frappe.init(NEW)
    frappe.connect()
    frappe.set_user('Administrator')
    try:
        assert frappe.conf.db_name == NEW and frappe.conf.pause_scheduler and frappe.conf.mute_emails
        for doctype in PRIVATE_TYPES:
            frappe.reload_doc('rehab', 'doctype', doctype.lower().replace(' ', '_'), force=True)
        install_metadata()
        assert all(frappe.db.table_exists(dt) and not frappe.get_meta(dt).permissions for dt in PRIVATE_TYPES)
        frappe.db.commit()
        frappe.clear_cache()
    finally:
        frappe.db.rollback()
        frappe.destroy()
    print('V14_QA_METADATA_READY')


def serve():
    site_config = json.loads((BENCH / 'sites' / NEW / 'site_config.json').read_text())
    assert site_config['db_name'] == NEW and site_config['pause_scheduler'] and site_config['mute_emails']
    reference = OPS.parent / 'rehab-v10-20261106' / 'v10_qa_wsgi.py'
    wrapper = reference.read_text().replace(OLD, NEW).replace(str(reference.parent / 'candidate'), str(OPS / 'candidate')).replace('18096','18099')
    assert NEW in wrapper and str(OPS / 'candidate') in wrapper
    (OPS / 'v14_qa_wsgi.py').write_text(wrapper)
    unit = Path('/run/systemd/system/rehab-v14-qa-web.service')
    unit.write_text(
        '[Unit]\nDescription=Rehab V14 isolated QA\n[Service]\nUser=zyd\n'
        f'WorkingDirectory={BENCH / "sites"}\nEnvironment=PYTHONPATH={OPS / "candidate"}:{OPS}\n'
        f'ExecStart={BENCH / "env/bin/gunicorn"} --bind 127.0.0.1:18099 --workers 2 --timeout 180 v14_qa_wsgi:application\n')
    subprocess.run(['systemctl', 'daemon-reload'], check=True)
    subprocess.run(['systemctl', 'restart', 'rehab-v14-qa-web.service'], check=True)
    subprocess.run(['systemctl', 'is-active', 'rehab-v14-qa-web.service'], check=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['clone', 'install', 'serve'])
    args = parser.parse_args()
    {'clone': clone, 'install': install, 'serve': serve}[args.action]()
