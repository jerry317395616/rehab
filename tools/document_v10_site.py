"""Install only V10 metadata; retain hospital permissions and all business history."""
import argparse,json,hashlib
from pathlib import Path
import frappe,rehab
TABLES=('Rehab Document Workspace','Rehab Document Workspace Event','Rehab Document Workspace Operation')
O=Path('/home/zyd/frappe/operations/rehab-v10-20261106')

def counts():return {dt:frappe.db.count(dt) if frappe.db.table_exists(dt) else 0 for dt in TABLES}
def permissions():return hashlib.sha256(frappe.as_json(frappe.get_all('Custom DocPerm',fields=['*'],order_by='name')).encode()).hexdigest()
def main():
    p=argparse.ArgumentParser();p.add_argument('--qa',action='store_true');p.add_argument('--backup');p.add_argument('action',choices=['snapshot','install','verify','activity','fallback','sync-scheduler']);args=p.parse_args()
    backup=Path(args.backup).resolve() if args.backup else None
    if backup:assert backup.parent==O and backup.name.startswith('antpro-v10-')
    site='test_rehab_v10_20261106' if args.qa else 'rehab.myyr.top';frappe.init(site);frappe.connect();frappe.set_user('Administrator')
    try:
        assert frappe.conf.db_name==('test_rehab_v10_20261106' if args.qa else 'rehab_20261022')
        if args.qa:assert frappe.conf.pause_scheduler and frappe.conf.mute_emails and Path(rehab.__file__).resolve().is_relative_to('/home/zyd/frappe/operations/rehab-v10-20261106/candidate')
        else:assert frappe.conf.maintenance_mode and Path(rehab.__file__).resolve().is_relative_to('/home/zyd/frappe/rehab-bench/apps/rehab')
        before=permissions()
        if args.action=='snapshot':
            assert backup and not args.qa
            (backup/'document-before.json').write_text(json.dumps(dict(counts=counts(),permissions=before)))
        elif args.action=='install':
            for slug in ('rehab_document_workspace','rehab_document_workspace_event','rehab_document_workspace_operation'):frappe.reload_doc('rehab','doctype',slug,force=True)
            from rehab.document_v10_install import install
            install()
            from frappe.core.doctype.scheduled_job_type.scheduled_job_type import sync_jobs
            sync_jobs();frappe.db.commit();frappe.clear_cache()
        elif args.action=='activity':
            assert backup
            prior=json.loads((backup/'document-before.json').read_text())['counts']
            print(json.dumps(dict(new_business=any(v>prior[k] for k,v in counts().items()))));return
        elif args.action=='fallback':
            from frappe.installer import update_site_config
            update_site_config('rehab_document_frontend_disabled',1);frappe.clear_cache()
        elif args.action=='sync-scheduler':
            from frappe.core.doctype.scheduled_job_type.scheduled_job_type import sync_jobs
            sync_jobs();frappe.db.commit()
        if args.action in ('install','verify'):
            for dt in TABLES:assert frappe.db.table_exists(dt) and not frappe.get_meta(dt).permissions
            assert frappe.db.exists('Scheduled Job Type',{'method':'rehab.document_v10_metrics.activate_due_rules'})
            file_mixins={cls.__name__ for cls in type(frappe.get_doc(dict(doctype='File'))).__mro__}
            assert {'DocumentFileMixin','TreatmentFileMixin'}<=file_mixins,'Private output guards were not loaded'
            if backup:
                prior=json.loads((backup/'document-before.json').read_text())
                assert prior['permissions']==permissions(),'Hospital custom permissions changed'
                assert prior['counts']==counts(),'Installation created unexpected business records'
            if not args.qa:assert not frappe.db.exists('User',{'name':['like','qa_v10_%']})
        assert permissions()==before,'Existing hospital permissions changed'
        print('V10_METADATA_'+args.action.upper()+'_OK')
    finally:frappe.db.rollback();frappe.destroy()
if __name__=='__main__':main()
