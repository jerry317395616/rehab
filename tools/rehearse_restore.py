#!/usr/bin/env python3
"""Offline, least-privilege Frappe backup restore rehearsal; never launches a site.

Run with the bench Python as the server administrator. Full restored bytes and
temporary credentials stay under a root-owned /root directory and are removed.
Only an aggregate, patient-free report remains. No production write connection
is handed to the dump loader, and no Frappe worker, scheduler or HTTP is started.
"""
from pathlib import Path
import argparse,gzip,hashlib,json,os,re,secrets,shutil,signal,stat,subprocess,sys,tarfile,time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from rehab.recovery_rules import digest,identifier,inventory,manifest_entries,quote
ADMIN_JOURNAL=None


def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def admin(sql):
    p=subprocess.Popen(['/usr/bin/mariadb','--protocol=socket','--user=root','--batch','--skip-column-names'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    try:
        if ADMIN_JOURNAL:
            root,journal=ADMIN_JOURNAL
            journal['native_admin_process']=dict(pid=p.pid,process_start=process_start(p.pid));journal_write(root,journal)
        # No privileged SQL is written before the child's identity is durable.
        out,err=p.communicate(sql,timeout=60)
        if p.returncode:raise RuntimeError('Local database administration failed; no SQL or credential is printed')
        return out.strip()
    finally:
        if p.poll() is None:p.kill();p.wait()
        if ADMIN_JOURNAL:
            root,journal=ADMIN_JOURNAL;journal['native_admin_process']=None;journal_write(root,journal)


def private_json(path,value):
    with path.open('x',encoding='utf-8') as f:
        os.fchmod(f.fileno(),0o600);json.dump(value,f,ensure_ascii=False,indent=2,default=str)


def process_start(pid):
    try:return Path('/proc/'+str(int(pid))+'/stat').read_text().rsplit(') ',1)[1].split()[19]
    except FileNotFoundError:return None


def drop_temporary(database,account):
    identifier(database)
    if account!='rr'+database[7:]:raise ValueError('Temporary account does not match the generated database')
    # Withdraw authentication first, terminate only that unique rehearsal user's
    # existing connections, then drop only its explicitly generated database.
    admin("DROP USER IF EXISTS '"+account+"'@'localhost';")
    ids=admin("SELECT ID FROM information_schema.PROCESSLIST WHERE USER='"+account+"';").splitlines()
    for raw in ids:
        if not raw.isdecimal():raise RuntimeError('Unexpected connection identifier')
        try:admin('KILL CONNECTION '+raw+';')
        except RuntimeError:
            if admin("SELECT COUNT(*) FROM information_schema.PROCESSLIST WHERE USER='"+account+"' AND ID="+raw+';')!='0':raise
    admin('DROP DATABASE IF EXISTS '+quote(database)+';')
    return admin("SELECT COUNT(*) FROM information_schema.SCHEMATA WHERE SCHEMA_NAME='"+database+"'; SELECT COUNT(*) FROM mysql.user WHERE User='"+account+"';").splitlines()==['0','0']


def journal_write(root,value):
    p=root/'journal.json';q=root/'journal.next'
    if q.exists() or q.is_symlink():
        s=q.lstat()
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or s.st_mode&0o077:raise ValueError('Untrusted interrupted journal write')
        q.unlink()
    private_json(q,value);os.replace(q,p)


def cleanup_interrupted(args):
    if os.getuid()!=0:raise ValueError('Only the local administrator can clean a rehearsal')
    root=Path(args.cleanup_run)
    if not root.is_absolute() or root.is_symlink() or not root.resolve().is_relative_to(Path('/root')) or not re.fullmatch('[0-9a-f]{24}',root.name):raise ValueError('An exact private rehearsal directory is required')
    for p in (root,*[p for p in root.parents if p!=Path('/')]):
        s=p.lstat()
        if not stat.S_ISDIR(s.st_mode) or s.st_uid!=0 or s.st_mode&0o077:raise ValueError('Rehearsal path is not root-owned and private')
    journal=root/'journal.json';s=journal.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or s.st_mode&0o077:raise ValueError('Untrusted rehearsal journal')
    j=json.loads(journal.read_text());database=identifier(j['database']);account=j['account']
    if j['tool']!='rehab.offline-restore.v1' or database==j['source_db'] or account!='rr'+database[7:]:raise ValueError('Rehearsal journal identity mismatch')
    current=process_start(j['pid'])
    if current is not None and current==j['process_start']:raise RuntimeError('The original rehearsal process is still live; cleanup is refused')
    native=j.get('native_admin_process')
    if native and process_start(native['pid']) is not None and process_start(native['pid'])==native['process_start']:raise RuntimeError('The recorded native database operation is still live; wait for that exact process before cleanup')
    before=source_state(Path(j['bench']),j['site'])
    if j['state']=='Cleaned':
        if (root/'data').exists():raise RuntimeError('Unexpected private data appeared after completed cleanup')
        removed=admin("SELECT COUNT(*) FROM information_schema.SCHEMATA WHERE SCHEMA_NAME='"+database+"'; SELECT COUNT(*) FROM mysql.user WHERE User='"+account+"';").splitlines()==['0','0']
    elif j['state']=='Allocation planned':removed=drop_temporary(database,account)
    else:raise ValueError('Journal does not authorize database cleanup')
    data=root/'data'
    if data.exists():
        if data.is_symlink() or data.resolve().parent!=root.resolve():raise ValueError('Unexpected private cleanup path')
        shutil.rmtree(data)
    preserved=source_state(Path(j['bench']),j['site'])==before
    if not removed or not preserved:raise RuntimeError('Interrupted-run cleanup could not be fully verified')
    j['state']='Cleaned';journal_write(root,j)
    result=dict(passed=True,interrupted_rehearsal_cleanup_verified=True,temporary_database_and_account_removed=removed,restored_patient_bytes_and_temporary_credentials_removed=not data.exists(),production_test_common_configs_and_existing_services_preserved=preserved)
    path=root/('cleanup-'+secrets.token_hex(6)+'.json');private_json(path,result);print(json.dumps(dict(report=str(path),passed=True)),flush=True)


def source_state(bench,site):
    paths=[bench/'sites/common_site_config.json',bench/'sites'/site/'site_config.json',bench/'sites/test_rehab_v040_20261027/site_config.json',bench/'config/frappe-rehab-nginx.conf']
    paths.extend(bench.parent.glob('*/sites/child.myyr.top/site_config.json'))
    files={str(p):sha(p) for p in paths if p.is_file()}
    names=['frappe-rehab-'+n for n in ('web','socketio','worker-short-default','worker-long','scheduler','proxy','video-worker')]+['frappe-rehab-'+n+'-dispatch.timer' for n in ('alert','wecom','wechat')]+['frappe-native-web']
    services=subprocess.check_output(['systemctl','is-active',*names],text=True).splitlines()
    if services!=['active']*len(names):raise RuntimeError('Existing site services must be healthy before and after rehearsal')
    return dict(files=files,services=services)


def restore_files(archive,target,capacity):
    """Inspect the entire archive first; extract only regular files by exclusive opens."""
    target.mkdir(parents=True,mode=0o700,exist_ok=False)
    with tarfile.open(archive) as t:
        members=t.getmembers();entries,total,count=inventory(members,capacity);lookup={e.path:e for e in entries}
        for entry in sorted(entries,key=lambda e:(len(Path(e.path).parts),e.path)):
            p=target/entry.path
            if entry.directory:p.mkdir(parents=True,mode=0o700,exist_ok=True)
        hashes={}
        from rehab.recovery_rules import member_path
        for member in members:
            if not member.isfile():continue
            name=member_path(member.name);entry=lookup[name];p=target/name;p.parent.mkdir(parents=True,mode=0o700,exist_ok=True)
            if not p.parent.resolve().is_relative_to(target.resolve()):raise RuntimeError('Archive destination changed')
            flags=os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW;fd=os.open(p,flags,0o600)
            h=hashlib.sha256();written=0
            with os.fdopen(fd,'wb') as out,t.extractfile(member) as inp:
                for block in iter(lambda:inp.read(1024*1024),b''):
                    written+=len(block)
                    if written>entry.size:raise RuntimeError('Archive file exceeded its declared size')
                    h.update(block);out.write(block)
            if written!=entry.size or sha(p)!=h.hexdigest():raise RuntimeError('Restored file byte verification failed')
            hashes[name]=h.hexdigest()
    return dict(files=count,bytes=total,all_restored_file_bytes_verified=True,inventory_sha256=digest(hashes))


def run(args):
    global ADMIN_JOURNAL
    started=time.monotonic();report=dict(passed=False,production_database_writes=False,production_site_started=False,full_disaster_recovery_acceptance=False)
    if os.getuid()!=0:raise ValueError('Run only as the local server administrator')
    bench=Path(args.bench).resolve(strict=True)
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9.-]+',args.site):raise ValueError('An explicit site name is required')
    config=bench/'sites'/args.site/'site_config.json';source_config=json.loads(config.read_text());source_db=source_config['db_name']
    if not isinstance(source_db,str) or not re.fullmatch(r'[A-Za-z0-9_]{1,64}',source_db):raise ValueError('Invalid source database name')
    work_root=Path(args.work_root)
    if not work_root.is_absolute() or not work_root.resolve().is_relative_to(Path('/root')) or work_root.is_symlink():raise ValueError('Private work root must be below /root')
    work_root.mkdir(mode=0o700,parents=True,exist_ok=True)
    for p in (work_root,*[x for x in work_root.parents if x!=Path('/')]):
        s=p.lstat()
        if not stat.S_ISDIR(s.st_mode) or s.st_uid!=0 or s.st_mode&0o077:raise ValueError('All private work-root ancestors must be root-owned and private')
    run_root=work_root/secrets.token_hex(12);run_root.mkdir(mode=0o700);data=run_root/'data';data.mkdir(mode=0o700)
    temporary=identifier('rehabrr'+secrets.token_hex(8));account='rr'+temporary[7:];password=secrets.token_hex(32);attempted=False;connection=None;before=None;journal=None
    try:
        before=source_state(bench,args.site)
        manifest=json.loads(Path(args.manifest).read_text());inputs=manifest_entries(manifest,bench/'sites'/args.site/'private/backups')
        cfg=json.loads(inputs['configuration'].read_text())
        if cfg.get('db_name')!=source_db or not isinstance(cfg.get('encryption_key'),str) or len(cfg['encryption_key'])<32:raise ValueError('Backup configuration does not match the source database or encryption key is missing')
        archive_bytes=0
        for kind in ('public','private'):
            with tarfile.open(inputs[kind]) as t:archive_bytes+=inventory(t.getmembers(),args.max_bytes)[1]
        sql_hash=hashlib.sha256();sql_bytes=0
        with gzip.open(inputs['database'],'rb') as f:
            for block in iter(lambda:f.read(1024*1024),b''):
                sql_bytes+=len(block);sql_hash.update(block)
                if sql_bytes+archive_bytes>args.max_bytes:raise ValueError('Full restore exceeds the explicit rehearsal byte budget')
        if shutil.disk_usage(data).free<archive_bytes*2+sql_bytes*2+256*1024*1024:raise ValueError('Insufficient free disk for a complete rehearsal')
        database_directory=Path(admin('SELECT @@datadir;')).resolve(strict=True)
        source_capacity=admin("SELECT COUNT(*),COALESCE(SUM(DATA_LENGTH+INDEX_LENGTH),0) FROM information_schema.TABLES WHERE TABLE_SCHEMA='"+source_db+"';").split('\t')
        if len(source_capacity)!=2 or not all(s.isdecimal() for s in source_capacity):raise RuntimeError('Source database storage cannot be checked')
        required=max(sql_bytes*4,int(source_capacity[1])*2)+int(source_capacity[0])*256*1024+512*1024*1024
        if shutil.disk_usage(database_directory).free<required:raise ValueError('Insufficient free space on the database filesystem; the production reserve must remain available')
        metadata=admin("SELECT COUNT(*) FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA='"+source_db.replace("'","''")+"'; SELECT COUNT(*) FROM information_schema.ROUTINES WHERE ROUTINE_SCHEMA='"+source_db.replace("'","''")+"'; SELECT COUNT(*) FROM information_schema.EVENTS WHERE EVENT_SCHEMA='"+source_db.replace("'","''")+"';")
        if metadata.splitlines()!=['0','0','0']:raise ValueError('DBA review is required for triggers, routines or scheduled database events; this tool never activates them')
        if admin("SELECT COUNT(*) FROM information_schema.SCHEMATA WHERE SCHEMA_NAME='"+temporary+"'; SELECT COUNT(*) FROM mysql.user WHERE User='"+account+"';").splitlines()!=['0','0']:raise RuntimeError('Temporary identities already exist; no existing object may be reused')
        socket=admin("SELECT @@socket;")
        if not socket.startswith('/') or '\n' in socket:raise RuntimeError('A local database socket is required')
        journal=dict(tool='rehab.offline-restore.v1',database=temporary,account=account,source_db=source_db,bench=str(bench),site=args.site,pid=os.getpid(),process_start=process_start(os.getpid()),state='Allocation planned');journal_write(run_root,journal)
        ADMIN_JOURNAL=(run_root,journal)
        print(json.dumps(dict(private_rehearsal_directory=str(run_root),pid=os.getpid())),flush=True)
        attempted=True
        admin('CREATE DATABASE '+quote(temporary)+" CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci; CREATE USER '"+account+"'@'localhost' IDENTIFIED BY '"+password+"'; GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, ALTER, INDEX, LOCK TABLES, REFERENCES, CREATE VIEW, SHOW VIEW ON "+quote(temporary)+".* TO '"+account+"'@'localhost';")
        import pymysql
        from frappe.database.mariadb.database import MariaDBDatabase
        # Match the application's real decimal/datetime representation when
        # checking its frozen hashes. Importing the driver initializes no site.
        connection=pymysql.connect(unix_socket=socket,user=account,password=password,database=temporary,charset='utf8mb4',collation='utf8mb4_unicode_ci',conv=MariaDBDatabase.CONVERSION_MAP,autocommit=True,local_infile=False,cursorclass=pymysql.cursors.DictCursor)
        with connection.cursor() as c:
            c.execute('SELECT CURRENT_USER() AS actor,DATABASE() AS db');r=c.fetchone()
            if r['actor']!=account+'@localhost' or r['db']!=temporary:raise RuntimeError('Restore connection identity mismatch')
            c.execute('SHOW GRANTS');grants=[next(iter(r.values())) for r in c.fetchall()]
            if len(grants)!=2 or not any('GRANT USAGE ON *.*' in s for s in grants) or not any(' ON '+quote(temporary)+'.* ' in s for s in grants):raise RuntimeError('Restore privileges are broader than the generated database')
            try:c.execute('SELECT 1 FROM '+quote(source_db)+'.`tabUser` LIMIT 0')
            except pymysql.err.OperationalError as e:
                if e.args[0] not in (1044,1142):raise
            else:raise RuntimeError('The isolated restore identity can read the source database')
        report['restore_identity_source_access_denied']=True
        client=data/'client.private.cnf'
        with client.open('x') as f:
            os.fchmod(f.fileno(),0o600);f.write('[client]\nuser='+account+'\npassword='+password+'\nprotocol=socket\nsocket='+socket+'\nlocal-infile=0\n')
        loader_args=['/usr/bin/mariadb','--defaults-file='+str(client),'--binary-mode','--skip-reconnect','--database='+temporary]
        actual=subprocess.run([*loader_args,'--batch','--skip-column-names','--execute','SELECT CURRENT_USER(),DATABASE();'],text=True,capture_output=True,check=True)
        if actual.stdout.strip()!=account+'@localhost\t'+temporary:raise RuntimeError('Native loader is not using the isolated database identity')
        errors=data/'import.private.log';loader=decompressor=None
        with errors.open('xb') as err:
            os.fchmod(err.fileno(),0o600)
            try:
                decompressor=subprocess.Popen(['/usr/bin/gzip','-dc','--',str(inputs['database'])],stdout=subprocess.PIPE,stderr=err)
                loader=subprocess.Popen(loader_args,stdin=decompressor.stdout,stdout=subprocess.DEVNULL,stderr=err)
                decompressor.stdout.close()
                if loader.wait(timeout=args.timeout)!=0 or decompressor.wait(timeout=30)!=0:
                    err.flush()
                    report['database_import_error_codes']=re.findall(r'ERROR \d+ \([A-Z0-9]+\)(?: at line \d+)?',errors.read_text(errors='replace'))
                    raise RuntimeError('Database load failed; only error codes and line numbers remain after private cleanup')
            finally:
                for p in (loader,decompressor):
                    if p and p.poll() is None:p.kill();p.wait()
        report.update(database_dump_loaded_without_error=True,uncompressed_database_bytes=sql_bytes,uncompressed_database_sha256=sql_hash.hexdigest())
        with connection.cursor() as c:
            c.execute('SHOW FULL TABLES');tables=c.fetchall();report['restored_database_objects']=len(tables)
            if not tables:raise RuntimeError('Restored database is empty')
            if args.baseline:
                baseline=json.loads(Path(args.baseline).read_text());row_count=0
                for dt,value in baseline['tables'].items():
                    c.execute('SELECT '+','.join(quote(x) for x in value['columns'])+' FROM '+quote(temporary)+'.'+quote('tab'+dt)+' ORDER BY `name`')
                    rows=c.fetchall()
                    if len(rows)!=value['count'] or digest(rows)!=value['hash']:raise RuntimeError('Frozen business table verification failed: '+dt)
                    row_count+=len(rows)
                c.execute('SHOW COLUMNS FROM `tabRole`');role_columns=[r['Field'] for r in c.fetchall() if r['Field'] not in ('creation','modified','modified_by','owner','idx','docstatus')]
                c.execute('SELECT '+','.join(quote(x) for x in role_columns)+' FROM `tabRole` ORDER BY `name`');roles=digest(c.fetchall())
                c.execute('SELECT parent,parenttype,parentfield,role FROM `tabHas Role` ORDER BY parent,parenttype,parentfield,role');assignments=digest(c.fetchall())
                c.execute('SELECT name,enabled,user_type,full_name FROM `tabUser` ORDER BY name');accounts=digest(c.fetchall())
                if dict(roles=roles,assignments=assignments,accounts=accounts)!=baseline['authority']:raise RuntimeError('Frozen accounts, roles or assignments did not recover exactly')
                report.update(frozen_business_tables_matched=len(baseline['tables']),frozen_business_rows_matched=row_count,accounts_roles_and_assignments_matched=True)
        assets={}
        for kind in ('public','private'):assets[kind]=restore_files(inputs[kind],data/'restored'/kind/'files',args.max_bytes)
        physical=hashed=custom=0
        from rehab.recovery_rules import member_path
        from urllib.parse import unquote
        with connection.cursor() as c:
            c.execute('SELECT file_url,content_hash,is_folder FROM `tabFile`')
            for row in c.fetchall():
                if row['is_folder']:continue
                url=row['file_url'] or '';kind=prefix=None
                for k,prefix_value in (('private','/private/files/'),('public','/files/')):
                    if url.startswith(prefix_value):kind,prefix=k,prefix_value;break
                if not kind:
                    if url.startswith('/api/method/rehab.'):custom+=1
                    continue
                relative=member_path(url[len(prefix):]);base=data/'restored'/kind/'files';path=base/relative
                if not path.is_file():path=base/member_path(unquote(relative))
                if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(base.resolve()):raise RuntimeError('A registered attachment is missing from the restored files')
                physical+=1
                expected=row['content_hash'] or ''
                if re.fullmatch('[0-9a-f]{32}',expected):
                    h=hashlib.md5(usedforsecurity=False)
                    with path.open('rb') as inp:
                        for block in iter(lambda:inp.read(1024*1024),b''):h.update(block)
                    if h.hexdigest()!=expected:raise RuntimeError('A restored attachment differs from the database file hash')
                    hashed+=1
        report.update(registered_physical_files_found=physical,registered_native_file_hashes_matched=hashed,custom_api_file_references_requiring_application_smoke_test=custom)
        recovered_config=data/'restored/site_config.original.private.json';recovered_config.write_bytes(inputs['configuration'].read_bytes());recovered_config.chmod(0o600)
        if sha(recovered_config)!=sha(inputs['configuration']):raise RuntimeError('Original configuration bytes did not recover exactly')
        manifest_entries(manifest,bench/'sites'/args.site/'private/backups')
        report.update(passed=True,backup_files_verified=4,configuration_bytes_preserved=True,original_encryption_key_preserved=True,assets=assets,site_or_scheduler_never_started=True,external_delivery_or_models_never_enabled=True)
    except Exception as e:
        report['error_type']=type(e).__name__;report['error']=str(e)
        raise
    finally:
        cleanup_errors=[]
        try:
            if connection:connection.close()
            if attempted:
                identifier(temporary)
                if temporary==source_db:raise RuntimeError('Cleanup target cannot be the source database')
                gone=drop_temporary(temporary,account)
                report['temporary_database_and_account_removed']=gone
                if not gone:cleanup_errors.append('Temporary database identity removal was not confirmed')
        except Exception as e:cleanup_errors.append('Database cleanup: '+type(e).__name__)
        try:
            if data.exists():
                if data.is_symlink() or data.resolve().parent!=run_root.resolve():raise RuntimeError('Unexpected cleanup path')
                shutil.rmtree(data)
        except Exception as e:cleanup_errors.append('Private bytes cleanup: '+type(e).__name__)
        report['restored_patient_bytes_and_temporary_credentials_removed']=not data.exists()
        if before:
            try:report['production_test_common_configs_and_existing_services_preserved']=source_state(bench,args.site)==before
            except Exception as e:
                report['production_test_common_configs_and_existing_services_preserved']=False;cleanup_errors.append('Service/configuration verification: '+type(e).__name__)
            if not report['production_test_common_configs_and_existing_services_preserved']:report['passed']=False
        if cleanup_errors:report['cleanup_errors']=cleanup_errors;report['passed']=False
        if journal and not cleanup_errors:journal['state']='Cleaned';journal_write(run_root,journal)
        report['elapsed_seconds']=round(time.monotonic()-started,3)
        private_json(run_root/'report.json',report)
        print(json.dumps(dict(report=str(run_root/'report.json'),passed=report['passed'],temporary_data_removed=not data.exists()),ensure_ascii=False),flush=True)
    if not report['passed']:raise RuntimeError('Restore rehearsal did not satisfy all checks')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--bench');p.add_argument('--site');p.add_argument('--manifest');p.add_argument('--cleanup-run')
    p.add_argument('--baseline');p.add_argument('--work-root',default='/root/rehab-recovery');p.add_argument('--timeout',type=int,default=300);p.add_argument('--max-bytes',type=int,default=10*1024**3)
    a=p.parse_args()
    if a.cleanup_run:return cleanup_interrupted(a)
    if not all((a.bench,a.site,a.manifest)):p.error('An explicit bench, source site and backup manifest are required')
    if a.timeout<1 or a.max_bytes<1:p.error('Positive timeout and complete-rehearsal capacity are required')
    def terminate(signum,frame):raise KeyboardInterrupt('Restore interrupted; the normal cleanup path will run')
    signal.signal(signal.SIGTERM,terminate)
    run(a)


if __name__=='__main__':main()
