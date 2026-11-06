"""Create one private, loopback-only administration QA clone without changing other sites."""
import json,os,pwd,secrets,shutil,subprocess
from pathlib import Path

B=Path('/home/zyd/frappe/rehab-bench')
O=Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
SOURCE='test_rehab_outday_20261101'
SITE='test_rehab_adminv11_20261106'
TARGET=B/'sites'/SITE
CANDIDATE=O/'admin-v11-candidate'
STAMP=O/'admin-v11-qa-environment.json'

def run(args,**kwargs):
    value=subprocess.run(list(map(str,args)),check=True,capture_output=True,**kwargs)
    return value.stdout

def main():
    assert os.getuid()==0 and TARGET.parent==B/'sites' and TARGET.name==SITE
    os.umask(0o077);user=pwd.getpwnam('zyd')
    source=json.loads((B/'sites'/SOURCE/'site_config.json').read_text())
    assert source['db_name']==SOURCE and source.get('pause_scheduler') and source.get('mute_emails')
    if STAMP.exists():
        saved=json.loads(STAMP.read_text());assert saved==dict(site=SITE,candidate=str(CANDIDATE),port=18115)
        config=json.loads((TARGET/'site_config.json').read_text());assert config['db_name']==SITE and config['pause_scheduler'] and config['mute_emails']
        print('ADMIN_V11_PRIVATE_QA_ALREADY_PROVISIONED');return
    assert not TARGET.exists() and not CANDIDATE.exists()
    exists=run(['mariadb','--batch','--skip-column-names','-e',f"SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME='{SITE}'"])
    assert not exists.strip(),'Target database already exists; do not replace it'
    dump=O/'admin-v11-qa-source.sql'
    with dump.open('xb') as stream:
        process=subprocess.run(['mariadb-dump','--single-transaction','--skip-lock-tables',SOURCE],stdout=stream,stderr=subprocess.PIPE)
        assert process.returncode==0,'Isolated QA dump failed'
    password=secrets.token_urlsafe(36)
    sql=f"CREATE DATABASE `{SITE}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci; CREATE USER '{SITE}'@'localhost' IDENTIFIED BY '{password}'; GRANT ALL PRIVILEGES ON `{SITE}`.* TO '{SITE}'@'localhost';"
    run(['mariadb'],input=sql.encode())
    with dump.open('rb') as stream:run(['mariadb',SITE],stdin=stream)
    TARGET.mkdir(mode=0o700)
    for part in ('private','public'):
        origin=B/'sites'/SOURCE/part
        if origin.exists():shutil.copytree(origin,TARGET/part)
        else:(TARGET/part).mkdir()
    for part in ('logs','locks'):(TARGET/part).mkdir(exist_ok=True)
    config={**source,'db_name':SITE,'db_user':SITE,'db_password':password,'db_host':'localhost',
            'pause_scheduler':1,'mute_emails':1,'disable_async':1,'maintenance_mode':0,
            'host_name':'http://127.0.0.1:18115','rehab_pro_frontend_disabled':0}
    (TARGET/'site_config.json').write_text(json.dumps(config,indent=2));(TARGET/'site_config.json').chmod(0o600)
    for directory,dirs,files in os.walk(TARGET):
        os.chown(directory,user.pw_uid,user.pw_gid)
        for name in files:os.chown(Path(directory)/name,user.pw_uid,user.pw_gid)
    run(['/usr/sbin/runuser','-u','zyd','--','git','clone','--no-hardlinks',B/'apps/rehab',CANDIDATE])
    original=(O/'rehab_antpro_v6_qa_wsgi.py').read_text()
    content=original.replace("SITE='test_rehab_outday_20261101'",f"SITE='{SITE}'").replace("/v6-candidate'","/admin-v11-candidate'").replace('18095','18115')
    wsgi=O/'rehab_admin_v11_qa_wsgi.py';wsgi.write_text(content);os.chown(wsgi,user.pw_uid,user.pw_gid)
    unit=Path('/etc/systemd/system/rehab-admin-v11-qa-web.service')
    assert not unit.exists()
    unit.write_text('[Unit]\nDescription=Isolated Rehab V11 Administration QA\nAfter=network.target\n\n[Service]\nUser=zyd\nWorkingDirectory='+str(B/'sites')+'\nEnvironment=PYTHONPATH='+str(CANDIDATE)+':'+str(O)+'\nExecStart='+str(B/'env/bin/gunicorn')+' --bind 127.0.0.1:18115 --workers 2 --timeout 180 rehab_admin_v11_qa_wsgi:application\nRestart=on-failure\n\n[Install]\nWantedBy=multi-user.target\n')
    run(['systemctl','daemon-reload']);run(['systemctl','start','rehab-admin-v11-qa-web'])
    STAMP.write_text(json.dumps(dict(site=SITE,candidate=str(CANDIDATE),port=18115)));STAMP.chmod(0o600)
    print('ADMIN_V11_PRIVATE_QA_PROVISIONED_LOOPBACK_18115')

if __name__=='__main__':main()
