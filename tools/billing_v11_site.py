"""V11-only metadata install, preserving existing hospital grants and evidence."""
import argparse,json
from pathlib import Path
import frappe,rehab
TABLES=('Rehab Billing Workspace','Rehab Billing Workspace Event','Rehab Billing Workspace Operation')
O=Path('/home/zyd/frappe/operations/rehab-v11-20261106')
GRANT_KEYS=('rehab_v11_source_permission_manifest','rehab_v11_source_permission_last_result')

def counts():return {dt:frappe.db.count(dt) if frappe.db.table_exists(dt) else 0 for dt in TABLES}
def permissions():return {row.name:dict(row) for row in frappe.get_all('Custom DocPerm',fields=['*'],order_by='name')}
def preserved(before,after):
    assert all(name in after and row==after[name] for name,row in before.items()),'Existing hospital custom permission rows changed'

def main():
    p=argparse.ArgumentParser();p.add_argument('--qa',action='store_true');p.add_argument('--backup');p.add_argument('action',choices=['snapshot','install','verify','activity','fallback','sync-scheduler','restore-permissions']);args=p.parse_args()
    backup=Path(args.backup).resolve() if args.backup else None
    if backup:assert backup.parent==O and backup.name.startswith('antpro-v11-')
    site='test_rehab_v11_20261106' if args.qa else 'rehab.myyr.top';frappe.init(site);frappe.connect();frappe.set_user('Administrator')
    try:
        assert frappe.conf.db_name==('test_rehab_v11_20261106' if args.qa else 'rehab_20261022')
        if args.qa:assert frappe.conf.pause_scheduler and frappe.conf.mute_emails and Path(rehab.__file__).resolve().is_relative_to(O)
        else:assert frappe.conf.maintenance_mode and Path(rehab.__file__).resolve().is_relative_to('/home/zyd/frappe/rehab-bench/apps/rehab')
        before=permissions()
        if args.action=='snapshot':
            assert backup and not args.qa
            (backup/'billing-before.json').write_text(frappe.as_json(dict(counts=counts(),permissions=before,grant_globals={key:frappe.db.get_global(key) for key in GRANT_KEYS})))
        elif args.action=='install':
            try:
                from rehab.billing_v11_install import install
                install()
                for slug in ('rehab_billing_workspace','rehab_billing_workspace_event','rehab_billing_workspace_operation'):frappe.reload_doc('rehab','doctype',slug,force=True)
                install()
                from frappe.core.doctype.scheduled_job_type.scheduled_job_type import sync_jobs
                sync_jobs();preserved(before,permissions());frappe.db.commit();frappe.clear_cache()
            finally:
                if backup:
                    # Record exact installed rows, including a partial DDL install,
                    # so rollback never deletes a later hospital permission edit.
                    (backup/'billing-installed-permissions.json').write_text(frappe.as_json(permissions()))
        elif args.action=='restore-permissions':
            assert backup and not args.qa
            prior=json.loads((backup/'billing-before.json').read_text())
            assert prior['counts']==counts(),'New financial business prevents permission rollback'
            current=json.loads(frappe.as_json(permissions()));preserved(prior['permissions'],current)
            installed_path=backup/'billing-installed-permissions.json'
            if installed_path.exists():installed=json.loads(installed_path.read_text())
            else:
                assert current==prior['permissions'],'Installation changed grants without a recovery snapshot'
                installed=current
            added=set(installed)-set(prior['permissions'])
            for name in added:
                assert name not in current or current[name]==installed[name],'A new grant was subsequently edited; manual review required'
            for name in added:frappe.db.delete('Custom DocPerm',{'name':name})
            for key in GRANT_KEYS:frappe.db.set_global(key,prior.get('grant_globals',{}).get(key) or '{}')
            preserved(prior['permissions'],json.loads(frappe.as_json(permissions())))
            frappe.db.commit();frappe.clear_cache()
        elif args.action=='activity':
            assert backup
            prior=json.loads((backup/'billing-before.json').read_text())['counts']
            print(json.dumps(dict(new_business=any(v>prior[k] for k,v in counts().items()))));return
        elif args.action=='fallback':
            from frappe.installer import update_site_config
            update_site_config('rehab_billing_frontend_disabled',1);frappe.clear_cache()
        elif args.action=='sync-scheduler':
            from frappe.core.doctype.scheduled_job_type.scheduled_job_type import sync_jobs
            sync_jobs();frappe.db.commit()
        if args.action in ('install','verify'):
            from importlib.metadata import version
            from pypdf import PdfReader
            from frappe.utils.background_jobs import get_queues_timeout
            assert (frappe.conf.get('rehab_billing_queue') or 'default') in get_queues_timeout(),'Billing queue is not configured for this site'
            assert (6,10)<=tuple(map(int,version('pypdf').split('.')[:2]))<(7,0),'Validated passive PDF reader is unavailable'
            for dt in TABLES:assert frappe.db.table_exists(dt) and not frappe.get_meta(dt).permissions
            assert frappe.db.exists('Scheduled Job Type',{'method':'rehab.billing_v11_provider.recover_prepared'})
            file_mixins={cls.__name__ for cls in type(frappe.get_doc(dict(doctype='File'))).__mro__}
            assert {'BillingFileMixin','DocumentFileMixin','TreatmentFileMixin'}<=file_mixins,'Private evidence guards not loaded'
            if backup:
                prior=json.loads((backup/'billing-before.json').read_text())
                preserved(prior['permissions'],json.loads(frappe.as_json(permissions())))
                assert prior['counts']==counts(),'Installation created unexpected business records'
            if not args.qa:
                assert not frappe.db.exists('User',{'name':['like','v11_%@example.invalid']})
                assert not frappe.db.exists('User',{'name':['like','qa_v11_%@example.invalid']})
        if args.action!='restore-permissions':preserved(before,permissions())
        print('V11_METADATA_'+args.action.upper()+'_OK')
    finally:frappe.db.rollback();frappe.destroy()
if __name__=='__main__':main()
