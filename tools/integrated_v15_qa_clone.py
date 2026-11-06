"""Prepare the dedicated integrated acceptance site from V15 synthetic fixtures."""
import json
import os
import secrets
import shutil
import subprocess
from pathlib import Path

B = Path('/home/zyd/frappe/rehab-bench')
O = B.parent/'operations/rehab-integrated-v15'
P = O.parent/'rehab-v15'
OLD = 'test_rehab_v15_20261106'
NEW = 'test_rehab_release_v15_20261106'
sites = B/'sites'
source = sites/OLD
target = sites/NEW
assert os.getuid()==0
config = json.loads((source/'site_config.json').read_text())
assert config['db_name']==OLD and config.get('pause_scheduler') and config.get('mute_emails')
assert not target.exists() and not O.exists()
os.umask(0o077)
O.mkdir(mode=0o700)
pw=secrets.token_hex(24)
sql=f"CREATE DATABASE `{NEW}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci; CREATE USER '{NEW}'@'localhost' IDENTIFIED BY '{pw}'; GRANT ALL ON `{NEW}`.* TO '{NEW}'@'localhost';"
subprocess.run(['mariadb'],input=sql,text=True,capture_output=True,check=True)
with (O/'qa-synthetic.sql').open('wb') as f:
    subprocess.run(['mariadb-dump','--single-transaction','--skip-lock-tables',OLD],stdout=f,check=True)
with (O/'qa-synthetic.sql').open('rb') as f:
    subprocess.run(['mariadb',NEW],stdin=f,capture_output=True,check=True)
target.mkdir(mode=0o700)
for name in ('public','private','logs'):
    if (source/name).is_dir():
        shutil.copytree(source/name,target/name)
    else:
        (target/name).mkdir()
config.update(db_name=NEW,db_user=NEW,db_password=pw,host_name='http://127.0.0.1:18123',
              pause_scheduler=1,mute_emails=1,rehab_discipline_operations_enabled=1)
(target/'site_config.json').write_text(json.dumps(config))
shell=(P/'v15_qa_wsgi.py').read_text().replace(OLD,NEW).replace(str(P),str(O)).replace('18119','18123')
(O/'integrated_wsgi.py').write_text(shell)
shutil.copyfile(P/'credentials.json',O/'qa-credentials.json')
for directory in (O,target):
    subprocess.run(['chown','-R','zyd:zyd',directory],check=True)
Path('/run/systemd/system/rehab-integrated-v15-qa-web.service').write_text(
    f'[Unit]\nDescription=Integrated Rehab V15 isolated acceptance\n[Service]\nUser=zyd\n'
    f'WorkingDirectory={sites}\nEnvironment=PYTHONPATH={O/"candidate"}:{O}\n'
    f'ExecStart={B/"env/bin/gunicorn"} --bind 127.0.0.1:18123 --workers 2 --timeout 120 integrated_wsgi:application\n')
subprocess.run(['systemctl','daemon-reload'],check=True)
print('Integrated synthetic site prepared; production untouched')
