"""Add only private V9 treatment metadata; preserve hospital roles and custom permissions."""
import argparse,json,hashlib,os
from pathlib import Path
import frappe,rehab
O=Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
PROD=Path('/home/zyd/frappe/rehab-bench/apps/rehab')
TABLES=('Rehab Treatment Workspace','Rehab Treatment Workspace Event','Rehab Treatment Workspace Operation','Rehab Arrival Delegation','Rehab Arrival Delegation Event')
def counts():return {dt:frappe.db.count(dt) if frappe.db.table_exists(dt) else 0 for dt in TABLES}
def permission_rows():return frappe.get_all('Custom DocPerm',fields=['*'],order_by='name')

def permissions(rows=None):return hashlib.sha256(frappe.as_json(permission_rows() if rows is None else rows).encode()).hexdigest()

def write_snapshot(backup):
    rows=permission_rows()
    value=dict(version=1,site='rehab.myyr.top',db_name=frappe.conf.db_name,
               counts=counts(),permissions=permissions(rows),permission_rows=rows)
    target=backup/'treatment-before.json'
    # Refuse overwriting the original baseline; rows include original audit times.
    fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w',encoding='utf-8') as stream:
        stream.write(frappe.as_json(value));stream.flush();os.fsync(stream.fileno())

def restore_permissions(backup):
    assert frappe.conf.maintenance_mode,'Permission recovery requires maintenance mode'
    value=json.loads((backup/'treatment-before.json').read_text(encoding='utf-8'))
    assert value.get('version')==1 and value.get('site')=='rehab.myyr.top'
    assert value.get('db_name')==frappe.conf.db_name=='rehab_20261022'
    rows=value.get('permission_rows')
    assert isinstance(rows,list) and permissions(rows)==value['permissions'],'Invalid permission snapshot'
    columns=[row[0] for row in frappe.db.sql('SHOW COLUMNS FROM `tabCustom DocPerm`')]
    assert 'name' in columns and all(column.replace('_','').isalnum() for column in columns)
    assert all(isinstance(row,dict) and set(row)==set(columns) and isinstance(row.get('name'),str) and row['name'] for row in rows)
    expected={row['name']:row for row in rows}
    assert len(expected)==len(rows),'Duplicate permission snapshot identity'
    current=frappe.db.sql('SELECT * FROM `tabCustom DocPerm` ORDER BY `name` FOR UPDATE',as_dict=True)
    actual={row['name']:row for row in current}
    for name in set(actual)-set(expected):
        frappe.db.sql('DELETE FROM `tabCustom DocPerm` WHERE `name`=%s',(name,))
    mutable=[column for column in columns if column!='name']
    assignments=', '.join('`'+column+'`=%s' for column in mutable)
    fields=', '.join('`'+column+'`' for column in columns)
    placeholders=', '.join(['%s']*len(columns))
    for name,row in expected.items():
        if name not in actual:
            frappe.db.sql('INSERT INTO `tabCustom DocPerm` ('+fields+') VALUES ('+placeholders+')',tuple(row[column] for column in columns))
        elif permissions([actual[name]])!=permissions([row]):
            # SQL restores exact saved audit fields; Document.save/set_value would
            # replace modified/modified_by and no longer match hospital history.
            frappe.db.sql('UPDATE `tabCustom DocPerm` SET '+assignments+' WHERE `name`=%s',tuple(row[column] for column in mutable)+(name,))
    assert permissions()==value['permissions'],'Permission recovery did not match its saved baseline'
    frappe.db.commit();frappe.clear_cache()
def main():
    p=argparse.ArgumentParser();p.add_argument('action',choices=['snapshot','install','verify','activity','fallback','sync-scheduler','restore-permissions']);p.add_argument('--qa',action='store_true');p.add_argument('--backup');args=p.parse_args()
    root=O/'v6-candidate' if args.qa else PROD;assert Path(rehab.__file__).resolve().is_relative_to(root)
    backup=Path(args.backup).resolve() if args.backup else None
    if backup:assert backup.parent==O and backup.name.startswith('antpro-v9-')
    frappe.init('test_rehab_outday_20261101' if args.qa else 'rehab.myyr.top');frappe.connect();frappe.set_user('Administrator')
    try:
        assert frappe.conf.db_name==('test_rehab_outday_20261101' if args.qa else 'rehab_20261022')
        if args.qa:assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
        if args.action=='snapshot':
            assert not args.qa and frappe.conf.maintenance_mode and backup
            write_snapshot(backup)
        elif args.action=='install':
            assert args.qa or frappe.conf.maintenance_mode
            before=permissions()
            for slug in ('rehab_treatment_workspace','rehab_treatment_workspace_event','rehab_treatment_workspace_operation','rehab_arrival_delegation','rehab_arrival_delegation_event'):frappe.reload_doc('rehab','doctype',slug,force=True)
            from rehab.treatment_v9_install import install
            install()
            from frappe.core.doctype.scheduled_job_type.scheduled_job_type import sync_jobs
            sync_jobs()
            assert before==permissions(),'Hospital custom permissions must remain unchanged'
            frappe.db.commit();frappe.clear_cache()
        elif args.action=='verify':
            for dt in TABLES:
                assert frappe.db.table_exists(dt) and not frappe.get_meta(dt).permissions
            assert frappe.db.exists('Scheduled Job Type',{'method':'rehab.clinical_v8_activation.tick'})
            if not args.qa:
                assert backup and json.loads((backup/'treatment-before.json').read_text())['permissions']==permissions()
                assert not frappe.db.exists('User',{'name':['like','qa_v9_%']})
        elif args.action=='activity':
            assert backup;before=json.loads((backup/'treatment-before.json').read_text())['counts']
            print(json.dumps(dict(new_business=any(v>before[k] for k,v in counts().items()))));return
        elif args.action=='fallback':
            from frappe.installer import update_site_config
            update_site_config('rehab_pro_frontend_disabled',1);frappe.clear_cache()
        elif args.action=='sync-scheduler':
            from frappe.core.doctype.scheduled_job_type.scheduled_job_type import sync_jobs
            sync_jobs();frappe.db.commit()
        elif args.action=='restore-permissions':
            assert not args.qa and frappe.conf.maintenance_mode and backup
            restore_permissions(backup)
        print('V9_TREATMENT_'+args.action.upper()+'_OK')
    finally:frappe.db.rollback();frappe.destroy()
if __name__=='__main__':main()
