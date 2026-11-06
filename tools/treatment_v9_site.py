"""Add only private V9 treatment metadata; preserve hospital roles and custom permissions."""
import argparse,json,hashlib
from pathlib import Path
import frappe,rehab
O=Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
PROD=Path('/home/zyd/frappe/rehab-bench/apps/rehab')
TABLES=('Rehab Treatment Workspace','Rehab Treatment Workspace Event','Rehab Treatment Workspace Operation','Rehab Arrival Delegation','Rehab Arrival Delegation Event')
def counts():return {dt:frappe.db.count(dt) if frappe.db.table_exists(dt) else 0 for dt in TABLES}
def permissions():return hashlib.sha256(frappe.as_json(frappe.get_all('Custom DocPerm',fields=['*'],order_by='name')).encode()).hexdigest()
def main():
    p=argparse.ArgumentParser();p.add_argument('action',choices=['snapshot','install','verify','activity','fallback','sync-scheduler']);p.add_argument('--qa',action='store_true');p.add_argument('--backup');args=p.parse_args()
    root=O/'v6-candidate' if args.qa else PROD;assert Path(rehab.__file__).resolve().is_relative_to(root)
    backup=Path(args.backup).resolve() if args.backup else None
    if backup:assert backup.parent==O and backup.name.startswith('antpro-v9-')
    frappe.init('test_rehab_outday_20261101' if args.qa else 'rehab.myyr.top');frappe.connect();frappe.set_user('Administrator')
    try:
        assert frappe.conf.db_name==('test_rehab_outday_20261101' if args.qa else 'rehab_20261022')
        if args.qa:assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
        if args.action=='snapshot':
            assert not args.qa and frappe.conf.maintenance_mode and backup
            (backup/'treatment-before.json').write_text(json.dumps(dict(counts=counts(),permissions=permissions())))
        elif args.action=='install':
            assert args.qa or frappe.conf.maintenance_mode
            before=permissions()
            for slug in ('rehab_treatment_workspace','rehab_treatment_workspace_event','rehab_treatment_workspace_operation','rehab_arrival_delegation','rehab_arrival_delegation_event'):frappe.reload_doc('rehab','doctype',slug,force=True)
            from rehab.treatment_v9_install import install
            install()
            from frappe.core.doctype.scheduled_job_type.scheduled_job_type import sync_jobs
            sync_jobs();frappe.db.commit();frappe.clear_cache()
            assert before==permissions(),'Hospital custom permissions must remain unchanged'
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
        print('V9_TREATMENT_'+args.action.upper()+'_OK')
    finally:frappe.db.rollback();frappe.destroy()
if __name__=='__main__':main()
